"""
tests/test_aer_phase7_email_delivery.py
=======================================
Comprehensive Phase 7 test suite for SMBFlow AER Reliable Asynchronous Email Delivery:
  1. Job lifecycle: claim, delivered on SMTP 250, retry backoff, max attempts, future skip, active/expired leases
  2. Concurrency & fencing: competing workers, ownership tokens, stale-worker rejection, heartbeat renewal, graceful shutdown
  3. SMTP classification & MIME: success, auth fail, refused recipient, connect error, ambiguous timeout,
     missing config, attachment too large, missing PDF, corrupted checksum, XSS HTML escaping, plain-text alt, stable Message-ID
  4. Idempotency: duplicate enqueue prevention, already-delivered skip, crash-after-SMTP at-least-once retry
  5. Tenant isolation & verified identity: cross-tenant rejection, unverified/autonomous suppression
  6. Stale rendering & delivery recovery scheduling, plus Migration 013 readiness checks
"""

from __future__ import annotations

import asyncio
import email
import smtplib
import socket
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles

from api.main import check_aer_schema_readiness
from core.reporting import (
    AERDeliveryConfig,
    AEREmailSender,
    DELIVERY_STATUS_DELIVERED,
    DELIVERY_STATUS_FAILED,
    DELIVERY_STATUS_RETRY_SCHEDULED,
    DELIVERY_STATUS_SKIPPED,
    JOB_STATUS_COMPLETED,
    JOB_STATUS_FAILED,
    JOB_STATUS_PROCESSING,
    JOB_STATUS_QUEUED,
    JOB_STATUS_RETRY_SCHEDULED,
    JOB_STATUS_SUPPRESSED,
    ReportDeliveryOwnershipError,
    ReportDeliveryService,
    ReportDeliveryWorker,
    ReportService,
    ReportStorage,
    SMTPDeliveryResult,
    TenantAccessError,
    create_default_registry,
    validate_recipient_email,
)
from core.reporting.delivery.delivery_service import (
    _EXECUTION_REPORT_RENDERING_UNDEFER,
    _REPORT_JOB_UNDEFER,
    compute_retry_backoff_seconds,
)
from core.state_manager import Base as StateBase, WorkflowInstance as StateWorkflowInstance
from db.models.core import (
    Base as CoreBase,
    ExecutionReport,
    Organization,
    ReportDeliveryLog,
    ReportJob,
)


@compiles(JSONB, "sqlite")
def _compile_jsonb_sqlite(type_, compiler, **kw):
    return "JSON"


@pytest_asyncio.fixture
async def db_env(tmp_path: Path):
    """File-backed SQLite async engine & sessionmaker supporting multi-session concurrency tests."""
    db_file = tmp_path / "phase7_aer.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(StateBase.metadata.create_all)
        await conn.run_sync(CoreBase.metadata.create_all)

    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    yield engine, session_factory, tmp_path / "reports", db_file
    await engine.dispose()


async def _seed_report_and_job(
    session_factory,
    *,
    org_id: uuid.UUID | None = None,
    inst_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    email_addr: str | None = "initiator@acme.io",
    initiation_source: str = "user",
    workflow_name: str = "custom_delivery_flow",
    max_attempts: int = 5,
    next_run_at: datetime | None = None,
    enqueue_job: bool = True,
):
    org_u = org_id or uuid.uuid4()
    inst_u = inst_id or uuid.uuid4()
    uid = user_id if initiation_source == "user" else None
    if initiation_source == "user" and uid is None:
        uid = uuid.uuid4()

    svc = ReportService(registry=create_default_registry())
    async with session_factory() as db:
        existing_org = (await db.execute(select(Organization).where(Organization.id == org_u))).scalar_one_or_none()
        if existing_org is None:
            db.add(
                Organization(
                    id=org_u,
                    name=f"Org {str(org_u)[:6]}",
                    industry="saas",
                    enabled_modules=[],
                    profile_config={},
                )
            )
        db.add(
            StateWorkflowInstance(
                id=inst_u,
                tenant_id=org_u,
                workflow_name=workflow_name,
                trigger_signal={"source": "manual"},
                status="completed",
                agent_runs=[
                    {
                        "node_id": "n1",
                        "node_name": "Analyze <script>alert(1)</script>",
                        "status": "completed",
                        "output": {"summary": "All checks <img onerror=alert(1)> finished cleanly."},
                    }
                ],
                initiated_by_user_id=uid,
                initiated_by_email=email_addr,
                initiation_source=initiation_source,
                started_at=datetime.now(timezone.utc) - timedelta(seconds=15),
                completed_at=datetime.now(timezone.utc),
                finalized_at=datetime.now(timezone.utc),
            )
        )
        await db.commit()

        enq_res = None
        if enqueue_job:
            enq_res = await svc.enqueue_report_job(
                db, inst_u, org_u, max_attempts=max_attempts
            )
            if next_run_at is not None and enq_res.job_id:
                await db.execute(
                    text("UPDATE report_jobs SET next_run_at = :nr WHERE id = :jid"),
                    {"nr": next_run_at.replace(tzinfo=None), "jid": uuid.UUID(enq_res.job_id).hex},
                )
                await db.commit()

    return org_u, inst_u, enq_res


def _smtp_config(**overrides) -> AERDeliveryConfig:
    params = dict(
        email_enabled=True,
        smtp_host="smtp.example.test",
        smtp_port=587,
        smtp_user="mailer@example.test",
        smtp_password="app-secret-password",
        smtp_from="reports@example.test",
        smtp_starttls=True,
        worker_poll_interval_seconds=0.1,
        worker_batch_size=5,
        worker_concurrency=2,
        job_lease_seconds=30.0,
        job_heartbeat_seconds=10.0,
        delivery_max_attempts=5,
        retry_base_seconds=5.0,
        retry_max_seconds=60.0,
        max_attachment_bytes=5 * 1024 * 1024,
        stale_render_recovery_interval_seconds=30.0,
    )
    params.update(overrides)
    return AERDeliveryConfig(**params)


class FakeSuccessSMTP:
    """In-memory mock SMTP server capturing sent EmailMessages without network calls."""

    def __init__(self) -> None:
        self.messages: list[email.message.EmailMessage] = []
        self.login_calls: list[tuple[str, str]] = []
        self.tls_started = False

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def starttls(self, context=None):
        self.tls_started = True

    def login(self, user, password):
        self.login_calls.append((user, password))

    def send_message(self, msg):
        self.messages.append(msg)
        return {}


# ---------------------------------------------------------------------------
# 1. Job Lifecycle, Retries, Backoff & Lease Reclamation
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_job_lifecycle_delivery_success_mime_and_xss_escaping(db_env, monkeypatch):
    _, session_factory, reports_dir, _ = db_env
    org_id, inst_id, enq = await _seed_report_and_job(session_factory)
    assert enq is not None and enq.enqueued is True

    fake_smtp = FakeSuccessSMTP()
    monkeypatch.setattr(smtplib, "SMTP", lambda *a, **kw: fake_smtp)

    cfg = _smtp_config()
    storage = ReportStorage(root_dir=reports_dir)
    delivery_svc = ReportDeliveryService(config=cfg, storage=storage)
    worker = ReportDeliveryWorker(
        config=cfg,
        delivery_service=delivery_svc,
        session_factory=session_factory,
        worker_id="worker-success-01",
    )

    outcomes = await worker.run_once(run_maintenance=False)
    assert len(outcomes) == 1
    out = outcomes[0]
    assert out.delivered is True
    assert out.job_status == JOB_STATUS_COMPLETED
    assert out.delivery_status == DELIVERY_STATUS_DELIVERED
    assert len(fake_smtp.messages) == 1
    assert fake_smtp.tls_started is True

    sent_msg = fake_smtp.messages[0]
    assert sent_msg["To"] == "initiator@acme.io"
    assert sent_msg["From"] == "reports@example.test"
    assert sent_msg["Message-ID"] == out.message_id

    # Inspect HTML, plain text alternative, and verified PDF attachment
    plain_part = sent_msg.get_body(preferencelist=("plain",))
    html_part = sent_msg.get_body(preferencelist=("html",))
    assert plain_part is not None and html_part is not None
    html_payload = html_part.get_content()
    assert "<script>alert(1)</script>" not in html_payload
    assert str(reports_dir) not in html_payload
    assert str(reports_dir) not in plain_part.get_content()

    attachments = list(sent_msg.iter_attachments())
    assert len(attachments) == 1
    att = attachments[0]
    assert att.get_content_type() == "application/pdf"
    assert att.get_filename().endswith(".pdf")
    assert "/" not in att.get_filename() and "\\" not in att.get_filename()
    assert att.get_payload(decode=True).startswith(b"%PDF-")

    async with session_factory() as db:
        job_row = (
            await db.execute(
                select(ReportJob).options(*_REPORT_JOB_UNDEFER).where(ReportJob.id == uuid.UUID(enq.job_id))
            )
        ).scalar_one()
        rep_row = (
            await db.execute(select(ExecutionReport).where(ExecutionReport.id == uuid.UUID(enq.report_id)))
        ).scalar_one()
        logs = (await db.execute(select(ReportDeliveryLog).where(ReportDeliveryLog.report_id == rep_row.id))).scalars().all()

        assert job_row.status == JOB_STATUS_COMPLETED
        assert job_row.attempts == 1
        assert job_row.owner_token is None
        assert job_row.completed_at is not None
        assert rep_row.delivery_status == DELIVERY_STATUS_DELIVERED
        assert rep_row.delivery_attempts == 1
        assert rep_row.delivered_at is not None
        assert len(logs) == 1
        assert logs[0].attempt_status == DELIVERY_STATUS_DELIVERED
        assert logs[0].provider_message_id == job_row.message_id


@pytest.mark.asyncio
async def test_retry_backoff_future_skip_and_max_attempts_exhaustion(db_env, monkeypatch):
    _, session_factory, reports_dir, _ = db_env
    # Seed one future job that must NOT be claimed yet, and one due job with max_attempts=2
    _, _, future_enq = await _seed_report_and_job(
        session_factory,
        next_run_at=datetime.now(timezone.utc) + timedelta(minutes=10),
    )
    org_id, _, due_enq = await _seed_report_and_job(session_factory, org_id=None, max_attempts=2)

    class FailingConnectSMTP:
        def __enter__(self):
            raise smtplib.SMTPConnectError(421, b"Service temporarily unavailable")

        def __exit__(self, exc_type, exc, tb):
            return False

    monkeypatch.setattr(smtplib, "SMTP", lambda *a, **kw: FailingConnectSMTP())

    cfg = _smtp_config(delivery_max_attempts=2, retry_base_seconds=5.0)
    storage = ReportStorage(root_dir=reports_dir)
    svc = ReportDeliveryService(config=cfg, storage=storage)
    worker = ReportDeliveryWorker(config=cfg, delivery_service=svc, session_factory=session_factory)

    # Attempt 1 -> retry_scheduled (future job untouched!)
    outcomes1 = await worker.run_once(run_maintenance=False)
    assert len(outcomes1) == 1
    assert outcomes1[0].job_id == due_enq.job_id
    assert outcomes1[0].job_status == JOB_STATUS_RETRY_SCHEDULED
    assert outcomes1[0].delivery_status == DELIVERY_STATUS_RETRY_SCHEDULED
    assert outcomes1[0].retry_scheduled is True

    # Calling immediately again must NOT prematurely claim either retry_scheduled or future job
    outcomes_early = await worker.run_once(run_maintenance=False)
    assert outcomes_early == []

    # Fast-forward next_run_at -> Attempt 2 hits max_attempts=2 -> permanently failed!
    async with session_factory() as db:
        await db.execute(
            text("UPDATE report_jobs SET next_run_at = :past WHERE id = :jid"),
            {"past": (datetime.now(timezone.utc) - timedelta(seconds=5)).replace(tzinfo=None), "jid": uuid.UUID(due_enq.job_id).hex},
        )
        await db.commit()

    outcomes2 = await worker.run_once(run_maintenance=False)
    assert len(outcomes2) == 1
    assert outcomes2[0].job_status == JOB_STATUS_FAILED
    assert outcomes2[0].delivery_status == DELIVERY_STATUS_FAILED

    async with session_factory() as db:
        fut_job = (await db.execute(select(ReportJob).where(ReportJob.id == uuid.UUID(future_enq.job_id)))).scalar_one()
        assert fut_job.status == JOB_STATUS_QUEUED
        assert fut_job.attempts == 0

        due_job = (await db.execute(select(ReportJob).where(ReportJob.id == uuid.UUID(due_enq.job_id)))).scalar_one()
        assert due_job.status == JOB_STATUS_FAILED
        assert due_job.attempts == 2

    # Validate exponential backoff bounds + jitter
    b1 = compute_retry_backoff_seconds(1, base_seconds=10.0, max_seconds=60.0, jitter_ratio=0.0)
    b2 = compute_retry_backoff_seconds(2, base_seconds=10.0, max_seconds=60.0, jitter_ratio=0.0)
    b5 = compute_retry_backoff_seconds(5, base_seconds=10.0, max_seconds=60.0, jitter_ratio=0.0)
    assert b1 == 10.0 and b2 == 20.0 and b5 == 60.0


# ---------------------------------------------------------------------------
# 2. Concurrency, Atomic Claims, Lease Renewal, Fencing & Graceful Shutdown
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_concurrent_workers_single_claim_and_ownership_fencing(db_env, monkeypatch):
    _, session_factory, reports_dir, _ = db_env
    _, _, enq = await _seed_report_and_job(session_factory)
    cfg = _smtp_config()
    svc = ReportDeliveryService(config=cfg, storage=ReportStorage(root_dir=reports_dir))

    async def _claim(wname: str):
        async with session_factory() as db:
            return await svc.claim_next_jobs(db, worker_id=wname, batch_size=5, lease_seconds=60.0)

    c1, c2 = await asyncio.gather(_claim("worker-A"), _claim("worker-B"))
    all_claimed = c1 + c2
    assert len(all_claimed) == 1
    claimed_job = all_claimed[0]

    # Active lease CANNOT be stolen by another worker
    c3 = await _claim("worker-C")
    assert c3 == []

    # Simulate another worker taking over ownership before worker A finishes -> worker A is FENCED
    async with session_factory() as db:
        await db.execute(
            text("UPDATE report_jobs SET owner_token = 'worker-C:winner123' WHERE id = :jid"),
            {"jid": claimed_job.job_id.hex},
        )
        await db.commit()

    monkeypatch.setattr(smtplib, "SMTP", lambda *a, **kw: FakeSuccessSMTP())
    with pytest.raises(ReportDeliveryOwnershipError):
        await svc.process_claimed_job(claimed_job, session_factory=session_factory)

    # Confirm fenced worker did NOT mark ExecutionReport delivered or insert delivery log
    async with session_factory() as db:
        rep = (await db.execute(select(ExecutionReport).where(ExecutionReport.id == claimed_job.report_id))).scalar_one()
        logs = (await db.execute(select(ReportDeliveryLog).where(ReportDeliveryLog.report_id == claimed_job.report_id))).scalars().all()
        assert rep.delivery_status != DELIVERY_STATUS_DELIVERED
        assert logs == []


@pytest.mark.asyncio
async def test_lease_renewal_expired_reclaim_heartbeat_loss_and_graceful_shutdown(db_env, monkeypatch):
    _, session_factory, reports_dir, _ = db_env
    _, _, enq = await _seed_report_and_job(session_factory)
    cfg = _smtp_config(job_lease_seconds=12.0, job_heartbeat_seconds=0.05)
    svc = ReportDeliveryService(config=cfg, storage=ReportStorage(root_dir=reports_dir))

    # 1. Lease renewal succeeds with right token and fails with wrong token
    async with session_factory() as db:
        claims = await svc.claim_next_jobs(db, worker_id="w-hb", batch_size=1, lease_seconds=12.0)
    assert len(claims) == 1
    job = claims[0]

    async with session_factory() as db:
        assert await svc.renew_job_lease(
            db, job_id=job.job_id, organization_id=job.organization_id, owner_token=job.owner_token, lease_seconds=30.0
        ) is True
        assert await svc.renew_job_lease(
            db, job_id=job.job_id, organization_id=job.organization_id, owner_token="wrong-token", lease_seconds=30.0
        ) is False

    # 2. Simulate lease expiration -> another worker reclaims expired processing job safely
    async with session_factory() as db:
        await db.execute(
            text("UPDATE report_jobs SET lease_expires_at = :past WHERE id = :jid"),
            {"past": (datetime.now(timezone.utc) - timedelta(minutes=2)).replace(tzinfo=None), "jid": job.job_id.hex},
        )
        await db.commit()

    async with session_factory() as db:
        reclaimed = await svc.claim_next_jobs(db, worker_id="w-reclaimer", batch_size=1, lease_seconds=30.0)
    assert len(reclaimed) == 1
    assert reclaimed[0].attempts == 2
    assert reclaimed[0].owner_token != job.owner_token

    # 3. Graceful shutdown releases an unstarted job without losing an attempt
    async with session_factory() as db:
        released = await svc.release_job_before_smtp(db, reclaimed[0], reason="graceful shutdown")
        assert released is True
        row = (await db.execute(select(ReportJob).where(ReportJob.id == job.job_id))).scalar_one()
        assert row.status == JOB_STATUS_RETRY_SCHEDULED
        assert row.attempts == 1  # attempt restored!

    # 4. Losing lease during heartbeat cancels processing immediately before SMTP
    async with session_factory() as db:
        claims2 = await svc.claim_next_jobs(db, worker_id="w-lost-hb", batch_size=1, lease_seconds=12.0)
    slow_job = claims2[0]

    smtp_called = False

    class BlockingSMTP(FakeSuccessSMTP):
        def send_message(self, msg):
            nonlocal smtp_called
            smtp_called = True
            return {}

    monkeypatch.setattr(smtplib, "SMTP", lambda *a, **kw: BlockingSMTP())
    # Force renew_job_lease to return False on first heartbeat while delaying _execute_job_steps slightly
    async def _lost_renew(*args, **kwargs):
        return False

    orig_gen = svc.report_service.generate_report

    async def _slow_gen(*args, **kwargs):
        await asyncio.sleep(0.15)
        return await orig_gen(*args, **kwargs)

    monkeypatch.setattr(svc, "renew_job_lease", _lost_renew)
    monkeypatch.setattr(svc.report_service, "generate_report", _slow_gen)

    with pytest.raises(ReportDeliveryOwnershipError):
        await svc.process_claimed_job(slow_job, session_factory=session_factory)
    assert smtp_called is False


# ---------------------------------------------------------------------------
# 3. SMTP Scenarios, Config, Size Limits, Missing/Corrupt PDFs
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_smtp_error_classifications_and_missing_config(db_env, monkeypatch):
    _, session_factory, reports_dir, _ = db_env
    storage = ReportStorage(root_dir=reports_dir)

    # A. Authentication failure (535) -> permanent failed, NOT retried
    _, _, enq_auth = await _seed_report_and_job(session_factory)

    class AuthFailSMTP:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self, context=None):
            pass

        def login(self, u, p):
            raise smtplib.SMTPAuthenticationError(535, b"5.7.8 Authentication credentials invalid")

    monkeypatch.setattr(smtplib, "SMTP", lambda *a, **kw: AuthFailSMTP())
    w_auth = ReportDeliveryWorker(
        config=_smtp_config(),
        delivery_service=ReportDeliveryService(config=_smtp_config(), storage=storage),
        session_factory=session_factory,
    )
    res_auth = await w_auth.run_once(run_maintenance=False)
    assert res_auth[0].job_status == JOB_STATUS_FAILED
    assert res_auth[0].error_category == "smtp_auth_failed"
    assert "app-secret-password" not in (res_auth[0].error_message or "")

    # B. Invalid recipient refused -> permanent failed
    _, _, enq_recip = await _seed_report_and_job(session_factory, email_addr="bounced@acme.io")

    class RefusedRecipSMTP(FakeSuccessSMTP):
        def send_message(self, msg):
            raise smtplib.SMTPRecipientsRefused({"bounced@acme.io": (550, b"No such user")})

    monkeypatch.setattr(smtplib, "SMTP", lambda *a, **kw: RefusedRecipSMTP())
    res_recip = await ReportDeliveryWorker(
        config=_smtp_config(),
        delivery_service=ReportDeliveryService(config=_smtp_config(), storage=storage),
        session_factory=session_factory,
    ).run_once(run_maintenance=False)
    assert res_recip[0].job_status == JOB_STATUS_FAILED
    assert res_recip[0].error_category == "invalid_recipient"

    # C. Timeout -> retry_scheduled + ambiguous_acceptance=True + same Message-ID
    _, _, enq_to = await _seed_report_and_job(session_factory, email_addr="slow@acme.io")

    class TimeoutSMTP(FakeSuccessSMTP):
        def send_message(self, msg):
            raise socket.timeout("timed out waiting for 250 OK")

    monkeypatch.setattr(smtplib, "SMTP", lambda *a, **kw: TimeoutSMTP())
    res_to = await ReportDeliveryWorker(
        config=_smtp_config(),
        delivery_service=ReportDeliveryService(config=_smtp_config(), storage=storage),
        session_factory=session_factory,
    ).run_once(run_maintenance=False)
    assert res_to[0].job_status == JOB_STATUS_RETRY_SCHEDULED
    assert res_to[0].error_category == "smtp_timeout_ambiguous"
    assert res_to[0].message_id is not None

    async with session_factory() as db:
        log_to = (
            await db.execute(select(ReportDeliveryLog).where(ReportDeliveryLog.job_id == uuid.UUID(enq_to.job_id)))
        ).scalar_one()
        assert log_to.metadata_.get("ambiguous_acceptance") is True
        # Clear retryable timeout job so next worker test runs cleanly on fresh job
        await db.execute(text("UPDATE report_jobs SET status = 'cancelled' WHERE id = :jid"), {"jid": uuid.UUID(enq_to.job_id).hex})
        await db.commit()

    # D. Missing SMTP configuration -> fails visibly without fake delivery or infinite retry
    _, _, enq_nocfg = await _seed_report_and_job(session_factory)
    no_smtp_cfg = _smtp_config(smtp_host="", smtp_from="")
    res_nocfg = await ReportDeliveryWorker(
        config=no_smtp_cfg,
        delivery_service=ReportDeliveryService(config=no_smtp_cfg, storage=storage),
        session_factory=session_factory,
    ).run_once(run_maintenance=False)
    assert res_nocfg[0].job_status == JOB_STATUS_FAILED
    assert res_nocfg[0].error_category == "smtp_not_configured"
    assert res_nocfg[0].delivered is False


@pytest.mark.asyncio
async def test_attachment_size_limit_missing_pdf_and_corrupted_checksum(db_env, monkeypatch):
    _, session_factory, reports_dir, _ = db_env
    storage = ReportStorage(root_dir=reports_dir)
    fake_smtp = FakeSuccessSMTP()
    monkeypatch.setattr(smtplib, "SMTP", lambda *a, **kw: fake_smtp)

    # 1. Attachment exceeds AER_MAX_ATTACHMENT_BYTES -> permanent failure, never silently omitted
    _, _, enq_big = await _seed_report_and_job(session_factory)
    tiny_limit_cfg = _smtp_config(max_attachment_bytes=1200)
    res_big = await ReportDeliveryWorker(
        config=tiny_limit_cfg,
        delivery_service=ReportDeliveryService(config=tiny_limit_cfg, storage=storage),
        session_factory=session_factory,
    ).run_once(run_maintenance=False)
    assert res_big[0].job_status == JOB_STATUS_FAILED
    assert res_big[0].error_category == "attachment_too_large"
    assert len(fake_smtp.messages) == 0

    # 2. Corrupted PDF checksum on disk -> checksum_mismatch failure, never attached!
    org_c, inst_c, enq_corrupt = await _seed_report_and_job(session_factory)
    async with session_factory() as db:
        bundle = await ReportService(registry=create_default_registry()).render_and_store_report(
            db, inst_c, org_c, formats=["pdf"], storage=storage
        )
        pdf_path = storage.root_dir / bundle.artifacts["pdf"].storage_ref
        pdf_path.write_bytes(b"%PDF-corrupted-payload")

    res_corrupt = await ReportDeliveryWorker(
        config=_smtp_config(),
        delivery_service=ReportDeliveryService(config=_smtp_config(), storage=storage),
        session_factory=session_factory,
    ).run_once(run_maintenance=False)
    assert res_corrupt[0].job_status == JOB_STATUS_FAILED
    assert res_corrupt[0].error_category == "checksum_mismatch"
    assert len(fake_smtp.messages) == 0

    # 3. Missing PDF when PDF renderer fails -> TXT fallback runs, missing_pdf blocks misleading email
    _, _, enq_nopdf = await _seed_report_and_job(session_factory)
    from core.reporting.rendering import PDFReportRenderer, RenderingService

    class BrokenPDF(PDFReportRenderer):
        def render(self, report, structured):
            raise RuntimeError("PDF engine crashed")

    res_nopdf = await ReportDeliveryWorker(
        config=_smtp_config(),
        delivery_service=ReportDeliveryService(
            config=_smtp_config(),
            storage=storage,
            rendering_service=RenderingService(renderers={"pdf": BrokenPDF(), "html": None, "txt": None}),
        ),
        session_factory=session_factory,
    ).run_once(run_maintenance=False)
    assert res_nopdf[0].job_status == JOB_STATUS_FAILED
    assert res_nopdf[0].error_category == "missing_pdf"
    assert len(fake_smtp.messages) == 0


# ---------------------------------------------------------------------------
# 4. Idempotency, Crash After SMTP, Tenant Isolation & Recovery
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_idempotency_uq_constraint_and_crash_after_smtp(db_env, monkeypatch):
    _, session_factory, reports_dir, _ = db_env
    org_id, inst_id, enq1 = await _seed_report_and_job(session_factory)
    storage = ReportStorage(root_dir=reports_dir)

    # Duplicate enqueue returns already_claimed and DB blocks duplicate (report_id, job_type)
    svc_rep = ReportService(registry=create_default_registry())
    async with session_factory() as db:
        enq2 = await svc_rep.enqueue_report_job(db, inst_id, org_id)
        assert enq2.status == "already_claimed"
        assert enq2.enqueued is False

        db.add(
            ReportJob(
                id=uuid.uuid4(),
                report_id=uuid.UUID(enq1.report_id),
                organization_id=org_id,
                job_type="generate_and_deliver",
            )
        )
        with pytest.raises(IntegrityError):
            await db.commit()
        await db.rollback()

    # Simulate crash AFTER SMTP 250 OK and BEFORE DB finalization -> expired lease retries cleanly with same Message-ID
    sent_msg_ids: list[str] = []

    class RecordMessageIDSMTP(FakeSuccessSMTP):
        def send_message(self, msg):
            sent_msg_ids.append(str(msg["Message-ID"]))
            return super().send_message(msg)

    monkeypatch.setattr(smtplib, "SMTP", lambda *a, **kw: RecordMessageIDSMTP())

    cfg = _smtp_config()
    ds = ReportDeliveryService(config=cfg, storage=storage)
    orig_fin = ds._finalize_outcome

    async def _crash_once_finalize(*args, **kwargs):
        raise RuntimeError("Simulated power loss after SMTP 250 before DB commit")

    monkeypatch.setattr(ds, "_finalize_outcome", _crash_once_finalize)
    worker1 = ReportDeliveryWorker(config=cfg, delivery_service=ds, session_factory=session_factory)
    async with session_factory() as db:
        claimed = await ds.claim_next_jobs(db, worker_id="w-crash", batch_size=1)
    assert len(claimed) == 1

    # Restore finalize AFTER the SMTP-commit crash occurs, or intercept only on the delivered write:
    monkeypatch.undo()
    monkeypatch.setattr(smtplib, "SMTP", lambda *a, **kw: RecordMessageIDSMTP())

    # Simulate the exact window: process calls _finalize_outcome once cleanly? Better: fail first commit inside fin_db
    orig_process_fin = ds._finalize_outcome
    fin_calls = {"n": 0}

    async def _fail_first_fin(*args, **kwargs):
        fin_calls["n"] += 1
        if fin_calls["n"] == 1:
            raise ReportDeliveryOwnershipError("Simulated process crash right before DB commit")
        return await orig_process_fin(*args, **kwargs)

    monkeypatch.setattr(ds, "_finalize_outcome", _fail_first_fin)
    with pytest.raises(ReportDeliveryOwnershipError):
        await ds.process_claimed_job(claimed[0], session_factory=session_factory)

    # Lease expires -> recovered and delivered cleanly using the EXACT same Message-ID
    async with session_factory() as db:
        await db.execute(
            text("UPDATE report_jobs SET lease_expires_at = :past WHERE id = :jid"),
            {"past": (datetime.now(timezone.utc) - timedelta(minutes=2)).replace(tzinfo=None), "jid": claimed[0].job_id.hex},
        )
        await db.commit()

    worker2 = ReportDeliveryWorker(config=cfg, delivery_service=ds, session_factory=session_factory)
    outcomes_retry = await worker2.run_once(run_maintenance=True)
    assert len(outcomes_retry) == 1
    assert outcomes_retry[0].delivered is True
    assert len(sent_msg_ids) == 2
    assert sent_msg_ids[0] == sent_msg_ids[1]


@pytest.mark.asyncio
async def test_tenant_isolation_and_unverified_autonomous_suppression(db_env, monkeypatch):
    _, session_factory, reports_dir, _ = db_env
    storage = ReportStorage(root_dir=reports_dir)
    fake_smtp = FakeSuccessSMTP()
    monkeypatch.setattr(smtplib, "SMTP", lambda *a, **kw: fake_smtp)

    # 1. Autonomous system run (no verified user) must be suppressed cleanly, never emailed
    org_auto, _, enq_auto = await _seed_report_and_job(
        session_factory,
        email_addr="bot@system.internal",
        initiation_source="system",
    )
    cfg = _smtp_config()
    ds = ReportDeliveryService(config=cfg, storage=storage)
    w = ReportDeliveryWorker(config=cfg, delivery_service=ds, session_factory=session_factory)
    out_auto = await w.run_once(run_maintenance=False)
    assert out_auto[0].job_status == JOB_STATUS_SUPPRESSED
    assert out_auto[0].delivery_status == DELIVERY_STATUS_SKIPPED
    assert len(fake_smtp.messages) == 0

    # 2. Synthetic fallback email must fail validation & never be emailed
    ok_syn, _, syn_reason = validate_recipient_email(f"{uuid.uuid4()}@smbflow.com")
    assert ok_syn is False

    # 3. Cross-tenant job tampering rejected immediately with TenantAccessError
    org_a, _, enq_a = await _seed_report_and_job(session_factory)
    org_b = uuid.uuid4()
    async with session_factory() as db:
        claims = await ds.claim_next_jobs(db, worker_id="w-tenant", batch_size=1)
    assert len(claims) == 1
    tampered = type(claims[0])(
        job_id=claims[0].job_id,
        report_id=claims[0].report_id,
        organization_id=org_b,  # mismatched org!
        job_type=claims[0].job_type,
        attempts=claims[0].attempts,
        max_attempts=claims[0].max_attempts,
        worker_id=claims[0].worker_id,
        owner_token=claims[0].owner_token,
        idempotency_key=claims[0].idempotency_key,
        message_id=claims[0].message_id,
    )
    with pytest.raises((TenantAccessError, ReportDeliveryOwnershipError)):
        await ds.process_claimed_job(tampered, session_factory=session_factory)
    assert len(fake_smtp.messages) == 0


@pytest.mark.asyncio
async def test_worker_schedules_stale_rendering_recovery_and_migration_013_readiness(db_env):
    engine, session_factory, reports_dir, _ = db_env
    storage = ReportStorage(root_dir=reports_dir)

    # Full schema check includes Migration 013 readiness
    readiness_full = await check_aer_schema_readiness(engine)
    assert readiness_full["migration_013_ready"] is True
    assert readiness_full["phase7_ready"] is True
    assert readiness_full["ready"] is True

    # Seed one expired rendering report + one active unexpired rendering report + one stale exhausted job
    org_id, inst_exp, enq_exp = await _seed_report_and_job(session_factory)
    _, inst_act, enq_act = await _seed_report_and_job(session_factory, org_id=org_id)

    async with session_factory() as db:
        await db.execute(
            text(
                "UPDATE execution_reports SET rendering_status = 'rendering', "
                "rendering_owner_token = 'dead:1', rendering_lease_expires_at = :past "
                "WHERE id = :rid"
            ),
            {"past": (datetime.now(timezone.utc) - timedelta(minutes=5)).replace(tzinfo=None), "rid": uuid.UUID(enq_exp.report_id).hex},
        )
        await db.execute(
            text(
                "UPDATE execution_reports SET rendering_status = 'rendering', "
                "rendering_owner_token = 'alive:2', rendering_lease_expires_at = :future "
                "WHERE id = :rid"
            ),
            {"future": (datetime.now(timezone.utc) + timedelta(minutes=5)).replace(tzinfo=None), "rid": uuid.UUID(enq_act.report_id).hex},
        )
        # Mark enq_act job as stale exhausted processing lease -> maintenance sweep marks failed!
        await db.execute(
            text(
                "UPDATE report_jobs SET status = 'processing', attempts = 5, max_attempts = 5, "
                "owner_token = 'dead-deliv:1', lease_expires_at = :past WHERE id = :jid"
            ),
            {"past": (datetime.now(timezone.utc) - timedelta(minutes=5)).replace(tzinfo=None), "jid": uuid.UUID(enq_act.job_id).hex},
        )
        await db.commit()

    cfg = _smtp_config(stale_render_recovery_interval_seconds=1.0)
    worker = ReportDeliveryWorker(
        config=cfg,
        delivery_service=ReportDeliveryService(config=cfg, storage=storage),
        session_factory=session_factory,
    )
    renders_rec, jobs_rec = await worker.run_maintenance_sweep(force=True)
    assert renders_rec == 1
    assert jobs_rec == 1

    async with session_factory() as db:
        exp_rep = (
            await db.execute(
                select(ExecutionReport)
                .options(*_EXECUTION_REPORT_RENDERING_UNDEFER)
                .where(ExecutionReport.id == uuid.UUID(enq_exp.report_id))
            )
        ).scalar_one()
        act_rep = (
            await db.execute(
                select(ExecutionReport)
                .options(*_EXECUTION_REPORT_RENDERING_UNDEFER)
                .where(ExecutionReport.id == uuid.UUID(enq_act.report_id))
            )
        ).scalar_one()
        act_job = (await db.execute(select(ReportJob).where(ReportJob.id == uuid.UUID(enq_act.job_id)))).scalar_one()
        assert exp_rep.rendering_status == "failed"
        assert act_rep.rendering_status == "rendering"  # active render untouched!
        assert act_job.status == JOB_STATUS_FAILED

    # Verify Migration 013 SQL vs ORM parity + readiness detection when 013 is missing
    mig13 = Path("db/migrations/013_aer_email_delivery.sql").read_text(encoding="utf-8")
    for col in ("owner_token", "idempotency_key", "message_id", "started_at", "completed_at"):
        assert col in mig13
        assert hasattr(ReportJob, col)
    for col in ("attempt_number", "worker_id", "error_category", "smtp_response_code", "completed_at"):
        assert col in mig13
        assert hasattr(ReportDeliveryLog, col)
    assert "uq_report_jobs_report_job_type" in mig13
    assert "chk_report_jobs_status" in mig13

    # Pre-013 DB still allows Phase 3/5 enqueue_report_job & readiness reports migration_013_ready=False
    pre_engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    try:
        async with pre_engine.begin() as conn:
            await conn.run_sync(StateBase.metadata.create_all)
            pre_tables = [t for n, t in CoreBase.metadata.tables.items() if n not in ("report_jobs", "report_delivery_logs")]
            await conn.run_sync(lambda sc: CoreBase.metadata.create_all(sc, tables=pre_tables))
            await conn.execute(
                text(
                    """
                    CREATE TABLE report_jobs (
                        id TEXT PRIMARY KEY,
                        report_id TEXT NOT NULL,
                        organization_id TEXT NOT NULL,
                        job_type VARCHAR(50) NOT NULL DEFAULT 'generate_and_deliver',
                        status VARCHAR(50) NOT NULL DEFAULT 'queued',
                        attempts INTEGER NOT NULL DEFAULT 0,
                        max_attempts INTEGER NOT NULL DEFAULT 5,
                        next_run_at DATETIME NOT NULL,
                        locked_by VARCHAR(120) NULL,
                        locked_at DATETIME NULL,
                        heartbeat_at DATETIME NULL,
                        lease_expires_at DATETIME NULL,
                        last_error TEXT NULL,
                        created_at DATETIME NOT NULL,
                        updated_at DATETIME NOT NULL
                    )
                    """
                )
            )
            await conn.execute(
                text(
                    """
                    CREATE TABLE report_delivery_logs (
                        id TEXT PRIMARY KEY,
                        report_id TEXT NOT NULL,
                        job_id TEXT NULL,
                        organization_id TEXT NOT NULL,
                        recipient VARCHAR(255) NULL,
                        delivery_channel VARCHAR(50) NOT NULL DEFAULT 'smtp',
                        attempt_status VARCHAR(50) NOT NULL,
                        error_details TEXT NULL,
                        provider_message_id VARCHAR(255) NULL,
                        attempted_at DATETIME NOT NULL,
                        metadata JSON NOT NULL DEFAULT '{}'
                    )
                    """
                )
            )
        r_pre = await check_aer_schema_readiness(pre_engine)
        assert r_pre["migration_009_ready"] is True
        assert r_pre["migration_012_ready"] is True
        assert r_pre["migration_013_ready"] is False
        assert r_pre["phase7_ready"] is False
        assert "owner_token" in r_pre["missing_delivery_job_columns"]

        # Pre-013 Phase 5 enqueue_report_job remains functional thanks to deferred columns
        pre_sf = async_sessionmaker(pre_engine, class_=AsyncSession, expire_on_commit=False)
        org_p, inst_p, enq_p = await _seed_report_and_job(pre_sf)
        assert enq_p is not None and enq_p.enqueued is True
    finally:
        await pre_engine.dispose()


@pytest.mark.asyncio
async def test_worker_recovery_resilience_graceful_stop_and_password_reset_mailer(
    db_env, monkeypatch
):
    _, session_factory, reports_dir, _ = db_env
    storage = ReportStorage(root_dir=reports_dir)
    cfg = _smtp_config(worker_poll_interval_seconds=0.05, stale_render_recovery_interval_seconds=0.05)
    ds = ReportDeliveryService(config=cfg, storage=storage)

    # Inject a transient recovery failure -> worker logs & survives instead of crashing
    async def _broken_recover(*args, **kwargs):
        raise RuntimeError("Transient recovery query failure")

    monkeypatch.setattr(ds.report_service, "recover_stale_rendering_reports", _broken_recover)
    worker = ReportDeliveryWorker(config=cfg, delivery_service=ds, session_factory=session_factory)
    r_rec, j_rec = await worker.run_maintenance_sweep(force=True)
    assert r_rec == 0 and j_rec == 0

    task = asyncio.create_task(worker.run_forever())
    await asyncio.sleep(0.12)
    health_running = worker.get_health_status()
    assert health_running["running"] is True
    assert "app-secret-password" not in str(health_running)

    worker.request_stop()
    await asyncio.wait_for(task, timeout=3.0)
    assert worker.get_health_status()["running"] is False

    # Password reset mailer behavior remains intact & unconfigured-honest
    from api import mailer

    monkeypatch.delenv("SMTP_HOST", raising=False)
    monkeypatch.delenv("SMTP_FROM", raising=False)
    assert mailer.send_password_reset_email("user@example.com", "https://app.test/reset?t=1") is False

    fake_smtp = FakeSuccessSMTP()
    monkeypatch.setenv("SMTP_HOST", "smtp.example.test")
    monkeypatch.setenv("SMTP_FROM", "noreply@example.test")
    monkeypatch.setattr(smtplib, "SMTP", lambda *a, **kw: fake_smtp)
    assert mailer.send_password_reset_email("user@example.com", "https://app.test/reset?t=1") is True
    assert len(fake_smtp.messages) == 1
    assert "Reset your SMBFlow password" == fake_smtp.messages[0]["Subject"]


# ---------------------------------------------------------------------------
# 7. Corrective Audit Fixes: SMTP Classification, Advisory Locks, Status & Semaphore
# ---------------------------------------------------------------------------


def test_corrective_smtp_error_classification_matrix():
    from core.reporting.delivery.smtp_sender import (
        classify_recipients_refused_map,
        classify_smtp_exception,
        classify_smtp_response,
        extract_enhanced_status_code,
    )

    assert extract_enhanced_status_code(b"4.2.1 Temporary deferral") == "4.2.1"
    assert extract_enhanced_status_code("550 5.1.1 User unknown") == "5.1.1"
    assert extract_enhanced_status_code("Plain response without enhanced code") is None

    # 1. SMTPRecipientsRefused: 450, 451, 452 must retry as temporary_recipient_failure
    for code in (450, 451, 452):
        exc = smtplib.SMTPRecipientsRefused(
            {"user@acme.io": (code, f"{code} 4.2.1 Temporary mailbox issue".encode("ascii"))}
        )
        res = classify_smtp_exception(exc)
        assert res.accepted is False
        assert res.retryable is True
        assert res.error_category == "temporary_recipient_failure"
        assert res.smtp_response_code == code

    # 2. SMTPRecipientsRefused: genuine permanent 550 5.1.1 -> invalid_recipient (non-retryable)
    exc_perm = smtplib.SMTPRecipientsRefused(
        {"nouser@acme.io": (550, b"5.1.1 The email account does not exist")}
    )
    res_perm = classify_smtp_exception(exc_perm)
    assert res_perm.retryable is False
    assert res_perm.error_category == "invalid_recipient"
    assert res_perm.smtp_response_code == 550

    # 3. Multi-recipient: all-4xx & mixed [450 + 550 5.1.1]
    res_all_4xx = classify_recipients_refused_map(
        {
            "a@acme.io": (450, b"4.2.1 Try again"),
            "b@acme.io": (451, b"4.3.0 Server busy"),
        }
    )
    assert res_all_4xx.retryable is True
    assert res_all_4xx.error_category == "temporary_recipient_failure"
    assert res_all_4xx.smtp_response_code in (450, 451)

    res_mixed = classify_recipients_refused_map(
        {
            "bad@acme.io": (550, b"5.1.1 User unknown"),
            "temp@acme.io": (450, b"4.2.1 Greylisted"),
        }
    )
    assert res_mixed.retryable is False
    assert res_mixed.error_category == "invalid_recipient"
    assert res_mixed.smtp_response_code == 550

    # 4. SMTPDataError & SMTPSenderRefused: 4xx retry vs 5xx permanent
    res_data_temp = classify_smtp_exception(smtplib.SMTPDataError(451, b"4.3.0 Temporary storage limit"))
    assert res_data_temp.retryable is True
    assert res_data_temp.error_category == "smtp_temporary_failure"
    assert res_data_temp.smtp_response_code == 451

    res_data_perm = classify_smtp_exception(smtplib.SMTPDataError(554, b"5.7.1 Message rejected by policy"))
    assert res_data_perm.retryable is False
    assert res_data_perm.error_category == "smtp_permanent_rejection"
    assert res_data_perm.smtp_response_code == 554

    res_sender_temp = classify_smtp_exception(
        smtplib.SMTPSenderRefused(452, b"4.3.1 Insufficient system storage", "reports@example.test")
    )
    assert res_sender_temp.retryable is True
    assert res_sender_temp.error_category == "smtp_temporary_failure"
    assert res_sender_temp.smtp_response_code == 452

    res_sender_perm = classify_smtp_exception(
        smtplib.SMTPSenderRefused(550, b"5.1.0 Sender rejected", "reports@example.test")
    )
    assert res_sender_perm.retryable is False
    assert res_sender_perm.error_category == "smtp_permanent_rejection"
    assert res_sender_perm.smtp_response_code == 550

    # 5. SMTPResponseException: 5xx transient infra (521, 5.3.2, 5.4.x) vs 5.7.1 permanent
    for code, msg in [
        (521, b"Service not available, closing transmission channel"),
        (554, b"5.3.2 System not accepting network messages"),
        (550, b"5.4.1 Relay route temporarily congested"),
    ]:
        res_5xx_temp = classify_smtp_exception(smtplib.SMTPResponseException(code, msg))
        assert res_5xx_temp.retryable is True
        assert res_5xx_temp.error_category == "smtp_temporary_failure"
        assert res_5xx_temp.smtp_response_code == code

    res_5xx_perm = classify_smtp_exception(smtplib.SMTPResponseException(550, b"5.7.1 Access denied"))
    assert res_5xx_perm.retryable is False
    assert res_5xx_perm.error_category == "smtp_permanent_rejection"
    assert res_5xx_perm.smtp_response_code == 550

    # 6. Auth, connection, timeout, and unknown SMTPException
    res_auth = classify_smtp_exception(smtplib.SMTPAuthenticationError(535, b"5.7.8 Auth failed"))
    assert res_auth.retryable is False
    assert res_auth.error_category == "smtp_auth_failed"
    assert res_auth.smtp_response_code == 535

    res_conn = classify_smtp_exception(smtplib.SMTPConnectError(421, b"Cannot connect"))
    assert res_conn.retryable is True
    assert res_conn.error_category == "smtp_connection_failure"

    res_timeout = classify_smtp_exception(TimeoutError("Read timed out"))
    assert res_timeout.retryable is True
    assert res_timeout.error_category == "smtp_timeout_ambiguous"
    assert res_timeout.ambiguous_acceptance is True

    res_unknown = classify_smtp_exception(smtplib.SMTPException("Unexpected framing error"))
    assert res_unknown.retryable is True
    assert res_unknown.error_category == "unknown_smtp_error"

    res_direct = classify_smtp_response(450, b"4.7.1 Defer", recipient_stage=False)
    assert res_direct.retryable is True
    assert res_direct.smtp_response_code == 450


@pytest.mark.asyncio
async def test_corrective_send_message_refused_dict_preserves_450_and_logs_code(db_env, monkeypatch):
    _, session_factory, reports_dir, _ = db_env
    org_id, inst_id, enq = await _seed_report_and_job(session_factory)
    cfg = _smtp_config(retry_base_seconds=5.0)
    storage = ReportStorage(root_dir=reports_dir)
    ds = ReportDeliveryService(config=cfg, storage=storage)

    class Refused450SMTP(FakeSuccessSMTP):
        def send_message(self, msg):
            return {"initiator@acme.io": (450, b"4.2.1 Mailbox temporarily busy")}

    monkeypatch.setattr(smtplib, "SMTP", lambda *a, **kw: Refused450SMTP())
    async with session_factory() as db:
        jobs = await ds.claim_next_jobs(db, worker_id="w-450")
        assert len(jobs) == 1
    outcome = await ds.process_claimed_job(jobs[0], session_factory=session_factory, worker_id="w-450")
    assert outcome.job_status == JOB_STATUS_RETRY_SCHEDULED
    assert outcome.delivery_status == DELIVERY_STATUS_RETRY_SCHEDULED
    assert outcome.error_category == "temporary_recipient_failure"

    async with session_factory() as db:
        from sqlalchemy.orm import undefer

        job_row = (await db.execute(select(ReportJob).where(ReportJob.id == jobs[0].job_id))).scalar_one()
        rep_row = (
            await db.execute(select(ExecutionReport).where(ExecutionReport.id == jobs[0].report_id))
        ).scalar_one()
        log_row = (
            await db.execute(
                select(ReportDeliveryLog)
                .options(
                    undefer(ReportDeliveryLog.error_category),
                    undefer(ReportDeliveryLog.smtp_response_code),
                )
                .where(ReportDeliveryLog.report_id == jobs[0].report_id)
            )
        ).scalar_one()
        assert job_row.status == JOB_STATUS_RETRY_SCHEDULED
        assert rep_row.delivery_status == DELIVERY_STATUS_RETRY_SCHEDULED
        assert log_row.attempt_status == "retry_scheduled"
        assert log_row.error_category == "temporary_recipient_failure"
        assert log_row.smtp_response_code == 450


@pytest.mark.asyncio
async def test_corrective_maintenance_sweep_postgres_session_advisory_lock_lifecycle(tmp_path: Path):
    """Verify PostgreSQL maintenance sweep holds pg_try_advisory_lock on lock_db across work_db commits and unlocks in finally."""
    cfg = _smtp_config(stale_render_recovery_interval_seconds=60.0)
    ds = ReportDeliveryService(config=cfg, storage=ReportStorage(root_dir=tmp_path / "reports"))

    events: list[tuple[str, str]] = []
    lock_available = True

    class _FakeScalarResult:
        def __init__(self, val):
            self._val = val

        def scalar(self):
            return self._val

        def scalar_one_or_none(self):
            return self._val

    class _FakeDialect:
        name = "postgresql"

    class _FakeBind:
        dialect = _FakeDialect()

    class _FakeSession:
        def __init__(self, name: str):
            self.name = name
            self.bind = _FakeBind()
            self.committed = False
            self.closed = False

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            self.closed = True
            return False

        def get_bind(self):
            return self.bind

        async def execute(self, stmt, params=None):
            sql = str(stmt)
            events.append((self.name, sql))
            if "pg_try_advisory_lock" in sql:
                return _FakeScalarResult(lock_available)
            return _FakeScalarResult(True)

        async def commit(self):
            self.committed = True
            events.append((self.name, "COMMIT"))

    sessions_created: list[_FakeSession] = []

    def _fake_factory():
        idx = len(sessions_created)
        sess = _FakeSession("lock_db" if idx % 2 == 0 else "work_db")
        sessions_created.append(sess)
        return sess

    async def _fake_render_recover(db, **kwargs):
        await db.commit()
        return 2

    async def _fake_job_recover(db, **kwargs):
        await db.commit()
        return 1

    ds.report_service.recover_stale_rendering_reports = _fake_render_recover  # type: ignore[method-assign]
    ds.recover_stale_delivery_jobs = _fake_job_recover  # type: ignore[method-assign]

    worker = ReportDeliveryWorker(config=cfg, delivery_service=ds, session_factory=_fake_factory)
    r_count, j_count = await worker.run_maintenance_sweep(force=True)
    assert (r_count, j_count) == (2, 1)

    # Lock acquired first on lock_db, work_db commits happened while locked, unlock happened last on lock_db
    assert any(s == "lock_db" and "pg_try_advisory_lock" in op for s, op in events)
    assert any(s == "work_db" and op == "COMMIT" for s, op in events)
    assert not any(s == "lock_db" and op == "COMMIT" for s, op in events)
    assert events[-1][0] == "lock_db" and "pg_advisory_unlock" in events[-1][1]

    # Exception inside recovery must STILL release pg_advisory_unlock in finally
    events.clear()
    sessions_created.clear()

    async def _exploding_render_recover(db, **kwargs):
        raise RuntimeError("boom inside sweep")

    ds.report_service.recover_stale_rendering_reports = _exploding_render_recover  # type: ignore[method-assign]
    r_err, j_err = await worker.run_maintenance_sweep(force=True)
    assert (r_err, j_err) == (0, 0)
    assert any(s == "lock_db" and "pg_try_advisory_lock" in op for s, op in events)
    assert events[-1][0] == "lock_db" and "pg_advisory_unlock" in events[-1][1]

    # Lock contention skips sweep cleanly without opening work_db
    events.clear()
    sessions_created.clear()
    lock_available = False
    r_skip, j_skip = await worker.run_maintenance_sweep(force=True)
    assert (r_skip, j_skip) == (0, 0)
    assert len(sessions_created) == 1  # only lock_db opened


@pytest.mark.asyncio
async def test_corrective_sqlite_concurrent_maintenance_sweep_preserves_active_job(db_env):
    _, session_factory, reports_dir, _ = db_env
    org_id, inst_id, enq = await _seed_report_and_job(session_factory)
    cfg = _smtp_config(job_lease_seconds=30.0)
    ds = ReportDeliveryService(config=cfg, storage=ReportStorage(root_dir=reports_dir))

    async with session_factory() as db:
        claimed = await ds.claim_next_jobs(db, worker_id="w-active")
        assert len(claimed) == 1

    w1 = ReportDeliveryWorker(config=cfg, delivery_service=ds, session_factory=session_factory)
    w2 = ReportDeliveryWorker(config=cfg, delivery_service=ds, session_factory=session_factory)
    res1, res2 = await asyncio.gather(
        w1.run_maintenance_sweep(force=True),
        w2.run_maintenance_sweep(force=True),
    )
    assert res1 == (0, 0) and res2 == (0, 0)

    async with session_factory() as db:
        job_row = (
            await db.execute(
                select(ReportJob).options(*_REPORT_JOB_UNDEFER).where(ReportJob.id == claimed[0].job_id)
            )
        ).scalar_one()
        assert job_row.status == JOB_STATUS_PROCESSING
        assert job_row.owner_token == claimed[0].owner_token


@pytest.mark.asyncio
async def test_corrective_pre_smtp_release_resets_report_status_and_post_smtp_is_fenced(
    db_env, monkeypatch
):
    _, session_factory, reports_dir, _ = db_env
    org_id, inst_id, enq = await _seed_report_and_job(session_factory)
    cfg = _smtp_config(retry_base_seconds=5.0)
    ds = ReportDeliveryService(config=cfg, storage=ReportStorage(root_dir=reports_dir))
    worker = ReportDeliveryWorker(config=cfg, delivery_service=ds, session_factory=session_factory)

    # Cancel during pre-SMTP rendering AFTER Phase A has moved ExecutionReport.delivery_status to 'processing'
    entered_render = asyncio.Event()

    async def _blocking_render(*args, **kwargs):
        entered_render.set()
        await asyncio.sleep(5.0)

    monkeypatch.setattr(ds.report_service, "render_and_store_report", _blocking_render)
    async with session_factory() as db:
        jobs = await ds.claim_next_jobs(db, worker_id=worker.worker_id)
        assert len(jobs) == 1
        job = jobs[0]

    job_task = asyncio.create_task(worker._run_job_guarded(job))
    await asyncio.wait_for(entered_render.wait(), timeout=2.0)

    async with session_factory() as db:
        rep_mid = (
            await db.execute(select(ExecutionReport).where(ExecutionReport.id == job.report_id))
        ).scalar_one()
        assert rep_mid.delivery_status == "processing"

    job_task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await job_task

    # Pre-SMTP cancellation release must reset BOTH job and report back to retry_scheduled
    async with session_factory() as db:
        job_after = (await db.execute(select(ReportJob).where(ReportJob.id == job.job_id))).scalar_one()
        rep_after = (
            await db.execute(select(ExecutionReport).where(ExecutionReport.id == job.report_id))
        ).scalar_one()
        assert job_after.status == JOB_STATUS_RETRY_SCHEDULED
        assert job_after.attempts == 0
        assert rep_after.delivery_status == DELIVERY_STATUS_RETRY_SCHEDULED

    # Re-claim and deliver successfully; a stale release_job_before_smtp must NOT overwrite delivered status
    monkeypatch.undo()
    monkeypatch.setattr(smtplib, "SMTP", lambda *a, **kw: FakeSuccessSMTP())
    async with session_factory() as db:
        await db.execute(
            text("UPDATE report_jobs SET next_run_at = :nr WHERE id = :jid"),
            {
                "nr": (datetime.now(timezone.utc) - timedelta(seconds=1)).replace(tzinfo=None),
                "jid": job.job_id.hex,
            },
        )
        await db.commit()
        jobs2 = await ds.claim_next_jobs(db, worker_id="w-rel-2")
        assert len(jobs2) == 1

    outcome = await ds.process_claimed_job(jobs2[0], session_factory=session_factory, worker_id="w-rel-2")
    assert outcome.job_status == JOB_STATUS_COMPLETED
    assert outcome.delivery_status == DELIVERY_STATUS_DELIVERED

    async with session_factory() as db:
        stale_released = await ds.release_job_before_smtp(db, jobs2[0])
        assert stale_released is False

        job_final = (await db.execute(select(ReportJob).where(ReportJob.id == jobs2[0].job_id))).scalar_one()
        rep_final = (
            await db.execute(select(ExecutionReport).where(ExecutionReport.id == jobs2[0].report_id))
        ).scalar_one()
        assert job_final.status == JOB_STATUS_COMPLETED
        assert rep_final.delivery_status == DELIVERY_STATUS_DELIVERED


@pytest.mark.asyncio
async def test_corrective_artifact_error_categories_and_validated_recipient_logging(
    db_env, monkeypatch
):
    from core.reporting.exceptions import ReportNotFoundError, ReportStorageError

    _, session_factory, reports_dir, _ = db_env
    cfg = _smtp_config()
    ds = ReportDeliveryService(config=cfg, storage=ReportStorage(root_dir=reports_dir))

    # Case A: ReportNotFoundError after recipient validation -> permanent missing_pdf, validated_recipient logged
    await _seed_report_and_job(session_factory, email_addr="valid-a@acme.io")

    async def _raise_not_found(*args, **kwargs):
        raise ReportNotFoundError("Missing PDF reference")

    monkeypatch.setattr(ds.report_service, "render_and_store_report", _raise_not_found)
    async with session_factory() as db:
        jobs_a = await ds.claim_next_jobs(db, worker_id="w-notfound")
        assert len(jobs_a) == 1
    out_a = await ds.process_claimed_job(jobs_a[0], session_factory=session_factory, worker_id="w-notfound")
    assert out_a.job_status == JOB_STATUS_FAILED
    assert out_a.delivery_status == DELIVERY_STATUS_FAILED
    assert out_a.error_category == "missing_pdf"
    async with session_factory() as db:
        log_a = (
            await db.execute(
                select(ReportDeliveryLog).where(ReportDeliveryLog.report_id == jobs_a[0].report_id)
            )
        ).scalar_one()
        assert log_a.recipient == "valid-a@acme.io"
        assert log_a.attempt_status == "failed"

    # Case B: Transient ReportStorageError -> retry_scheduled + transient_storage_or_db_error, validated_recipient logged
    await _seed_report_and_job(session_factory, email_addr="valid-b@acme.io")

    async def _raise_storage(*args, **kwargs):
        raise ReportStorageError("Temporary disk busy")

    monkeypatch.setattr(ds.report_service, "render_and_store_report", _raise_storage)
    async with session_factory() as db:
        jobs_b = await ds.claim_next_jobs(db, worker_id="w-stor")
        assert len(jobs_b) == 1
    out_b = await ds.process_claimed_job(jobs_b[0], session_factory=session_factory, worker_id="w-stor")
    assert out_b.job_status == JOB_STATUS_RETRY_SCHEDULED
    assert out_b.delivery_status == DELIVERY_STATUS_RETRY_SCHEDULED
    assert out_b.error_category == "transient_storage_or_db_error"
    async with session_factory() as db:
        log_b = (
            await db.execute(
                select(ReportDeliveryLog).where(ReportDeliveryLog.report_id == jobs_b[0].report_id)
            )
        ).scalar_one()
        assert log_b.recipient == "valid-b@acme.io"
        assert log_b.attempt_status == "retry_scheduled"

    # Case C: Unvalidated malformed recipient -> NEVER logged
    await _seed_report_and_job(session_factory, email_addr="bad\r\nheader@acme.io")
    async with session_factory() as db:
        jobs_c = await ds.claim_next_jobs(db, worker_id="w-badaddr")
        assert len(jobs_c) == 1
    out_c = await ds.process_claimed_job(jobs_c[0], session_factory=session_factory, worker_id="w-badaddr")
    assert out_c.job_status in (JOB_STATUS_FAILED, JOB_STATUS_SUPPRESSED)
    async with session_factory() as db:
        log_c = (
            await db.execute(
                select(ReportDeliveryLog).where(ReportDeliveryLog.report_id == jobs_c[0].report_id)
            )
        ).scalar_one()
        assert log_c.recipient is None


@pytest.mark.asyncio
async def test_corrective_worker_semaphore_cancellation_never_leaks_and_bounds_concurrency(
    db_env, monkeypatch
):
    _, session_factory, reports_dir, _ = db_env
    cfg = _smtp_config(worker_concurrency=2, worker_batch_size=5, worker_poll_interval_seconds=0.05)
    ds = ReportDeliveryService(config=cfg, storage=ReportStorage(root_dir=reports_dir))
    worker = ReportDeliveryWorker(config=cfg, delivery_service=ds, session_factory=session_factory)

    # 1. Cancel newly created _run_job_guarded tasks BEFORE they ever acquire/enter -> no permit leak!
    for _ in range(4):
        await _seed_report_and_job(session_factory)
    async with session_factory() as db:
        claimed = await ds.claim_next_jobs(db, worker_id=worker.worker_id, batch_size=2)
    t_cancel = asyncio.create_task(worker._run_job_guarded(claimed[0]))
    t_cancel.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t_cancel
    assert worker._semaphore._value == 2

    # Release that test claim cleanly, then verify actual bounded concurrency & graceful drain across 4 jobs
    async with session_factory() as db:
        await ds.release_job_before_smtp(db, claimed[0])

    active_now = 0
    max_seen = 0

    class TrackingSMTP(FakeSuccessSMTP):
        def send_message(self, msg):
            nonlocal active_now, max_seen
            active_now += 1
            max_seen = max(max_seen, active_now)
            import time

            time.sleep(0.08)
            active_now -= 1
            return super().send_message(msg)

    monkeypatch.setattr(smtplib, "SMTP", lambda *a, **kw: TrackingSMTP())
    # Run worker long enough to drain all 4 jobs concurrently, then stop gracefully
    loop_task = asyncio.create_task(worker.run_forever())
    await asyncio.sleep(0.6)
    worker.request_stop()
    await asyncio.wait_for(loop_task, timeout=4.0)

    assert max_seen <= 2
    assert worker._semaphore._value == 2
    assert worker.get_health_status()["running"] is False

