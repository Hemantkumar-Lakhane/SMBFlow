"""
tests/test_aer_phase5_final_correctness.py
============================================
Final Phase 5 correctness & concurrency regression tests:
  1. `mark_workflow_finalized()` terminal status guard, tenant scope, timestamp
     preservation, idempotency, and concurrent safety
  2. Startup recovery boundary excluding live runs started after boot boundary,
     in-process `_active_orchestrators`, and other workers' active `WorkflowRunnerLease`s
  3. Recovery when Migration 011 (`workflow_runner_leases`) is unavailable
  4. Multi-batch startup crash finalization draining >= 250 eligible records +
     single-item failure isolation & retry without infinite loops
  5. Meeting Intelligence `execute_full_meeting_intelligence_pipeline()` failure
     handling at Nodes 3, 4, and 5a vs non-reportable intermediate `processed` state
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy import select, text as sa_text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles

from api import crud, main as api_main
from api.auth import TokenData
from api.routers import meeting_intelligence as mi_router
from core.reporting import ReportService
from core.state_manager import Base as StateBase
from db.models.core import (
    AgentRunRecord,
    Base as CoreBase,
    ExecutionReport,
    Organization,
    ReportJob,
    WorkflowInstance as CoreWorkflowInstance,
    WorkflowRunnerLease,
)


@compiles(JSONB, "sqlite")
def _compile_jsonb_sqlite(type_, compiler, **kw):
    return "JSON"


@pytest_asyncio.fixture
async def correctness_db(tmp_path):
    db_file = tmp_path / "phase5_final_correctness.db"
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_file.as_posix()}",
        echo=False,
        connect_args={"timeout": 30},
    )
    async with engine.begin() as conn:
        await conn.run_sync(CoreBase.metadata.create_all)
        await conn.run_sync(lambda c: StateBase.metadata.create_all(c, checkfirst=True))

    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    try:
        yield factory, engine
    finally:
        await engine.dispose()


async def _seed_org(db: AsyncSession, name: str = "Correctness Org") -> Organization:
    org = Organization(
        id=uuid.uuid4(),
        name=name,
        industry="saas",
        active=True,
        profile_config={},
    )
    db.add(org)
    await db.commit()
    await db.refresh(org)
    return org


async def _seed_instance(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    workflow_name: str = "email_summarizer",
    status: str = "completed",
    started_at: datetime | None = None,
    completed_at: datetime | None = None,
    finalized_at: datetime | None = None,
    initiated_by_user_id: uuid.UUID | None = None,
    initiated_by_email: str | None = None,
    initiation_source: str = "user",
    context: dict | None = None,
    trigger_payload: dict | None = None,
) -> CoreWorkflowInstance:
    inst = CoreWorkflowInstance(
        id=uuid.uuid4(),
        organization_id=org_id,
        workflow_name=workflow_name,
        status=status,
        initiated_by_user_id=initiated_by_user_id,
        initiated_by_email=initiated_by_email,
        initiation_source=initiation_source,
        trigger_payload=trigger_payload or {},
        context=context or {},
        started_at=started_at or datetime.utcnow(),
        completed_at=completed_at,
        finalized_at=finalized_at,
    )
    db.add(inst)
    await db.commit()
    await db.refresh(inst)
    return inst


# ── 1. mark_workflow_finalized() status guards, tenant scope & concurrency ────


@pytest.mark.asyncio
async def test_mark_workflow_finalized_guards_non_terminal_and_allows_terminal(correctness_db):
    factory, _ = correctness_db
    async with factory() as db:
        org_a = await _seed_org(db, "Org A")
        org_b = await _seed_org(db, "Org B")

        non_terminal_statuses = ("pending", "running", "paused", "escalated", "pending_a2a", "processed")
        non_terminal = {}
        for st in non_terminal_statuses:
            non_terminal[st] = await _seed_instance(db, org_id=org_a.id, status=st)

        terminal = {
            st: await _seed_instance(db, org_id=org_a.id, status=st)
            for st in ("completed", "failed", "stopped")
        }

        for st, inst in non_terminal.items():
            ok = await crud.mark_workflow_finalized(db, str(inst.id))
            assert ok is False, f"{st} instance must not be finalizable"
            await db.refresh(inst)
            assert inst.finalized_at is None

        # Wrong organization rejected even on terminal status
        wrong_org_ok = await crud.mark_workflow_finalized(
            db, str(terminal["completed"].id), organization_id=str(org_b.id)
        )
        assert wrong_org_ok is False
        await db.refresh(terminal["completed"])
        assert terminal["completed"].finalized_at is None

        # Terminal statuses succeed with matching or omitted organization
        for st, inst in terminal.items():
            ok = await crud.mark_workflow_finalized(db, str(inst.id), organization_id=str(org_a.id))
            assert ok is True, f"{st} instance must be finalizable"
            await db.refresh(inst)
            assert inst.finalized_at is not None


@pytest.mark.asyncio
async def test_mark_workflow_finalized_preserves_timestamp_and_is_concurrent_safe(correctness_db):
    factory, _ = correctness_db
    first_ts = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
    second_ts = datetime(2026, 12, 1, 12, 30, 0, tzinfo=timezone.utc)

    async with factory() as db:
        org = await _seed_org(db)
        inst = await _seed_instance(db, org_id=org.id, status="completed")

        assert await crud.mark_workflow_finalized(db, str(inst.id), finalized_at=first_ts) is True
        assert await crud.mark_workflow_finalized(db, str(inst.id), finalized_at=second_ts) is False
        await db.refresh(inst)
        assert inst.finalized_at == first_ts

        # Concurrent finalization on a fresh terminal row: exactly one winner preserves first timestamp
        inst_conc = await _seed_instance(db, org_id=org.id, status="stopped")

    async def _worker(ts: datetime) -> bool:
        async with factory() as s:
            return await crud.mark_workflow_finalized(s, str(inst_conc.id), finalized_at=ts)

    t1 = datetime(2026, 12, 1, 9, 0, 1, tzinfo=timezone.utc)
    t2 = datetime(2026, 12, 1, 9, 0, 2, tzinfo=timezone.utc)
    t3 = datetime(2026, 12, 1, 9, 0, 3, tzinfo=timezone.utc)
    outcomes = await asyncio.gather(_worker(t1), _worker(t2), _worker(t3))
    assert sum(1 for o in outcomes if o) == 1

    async with factory() as check_db:
        refreshed = await crud.get_workflow_instance(check_db, str(inst_conc.id))
        assert refreshed.finalized_at in (t1, t2, t3)
        # Re-calling after winner never overwrites
        assert await crud.mark_workflow_finalized(
            check_db,
            str(inst_conc.id),
            finalized_at=datetime(2026, 12, 1, 23, 59, 59, tzinfo=timezone.utc),
        ) is False
        await check_db.refresh(refreshed)
        assert refreshed.finalized_at in (t1, t2, t3)


# ── 2. Startup recovery boundary, active orchestrators & multi-worker leases ──


@pytest.mark.asyncio
async def test_startup_recovery_boundary_active_orchestrators_and_worker_leases(correctness_db):
    factory, _ = correctness_db
    boot_ts = datetime.utcnow()
    pre_boot = boot_ts - timedelta(seconds=30)
    post_boot = boot_ts + timedelta(seconds=5)

    async with factory() as db:
        org = await _seed_org(db)

        # 1. Genuinely abandoned pre-boot run (no lease, not active) -> MUST be recovered as failed
        abandoned = await _seed_instance(
            db, org_id=org.id, status="running", started_at=pre_boot
        )
        # 2. Pre-boot run whose worker died & lease expired -> MUST be recovered as failed
        expired_lease_run = await _seed_instance(
            db, org_id=org.id, status="running", started_at=pre_boot
        )
        db.add(
            WorkflowRunnerLease(
                instance_id=expired_lease_run.id,
                worker_id="dead-worker:100:deadbeef",
                acquired_at=pre_boot,
                heartbeat_at=pre_boot,
                lease_expires_at=boot_ts - timedelta(seconds=5),
            )
        )
        # 3. Pre-boot run actively executing on ANOTHER live worker -> MUST stay running
        remote_live = await _seed_instance(
            db, org_id=org.id, status="running", started_at=pre_boot - timedelta(minutes=20)
        )
        db.add(
            WorkflowRunnerLease(
                instance_id=remote_live.id,
                worker_id="live-worker-2:200:cafe1234",
                acquired_at=pre_boot - timedelta(minutes=20),
                heartbeat_at=boot_ts - timedelta(seconds=2),
                lease_expires_at=boot_ts + timedelta(seconds=55),
            )
        )
        # 4. Pre-boot run active in THIS process's _active_orchestrators -> MUST stay running
        local_active = await _seed_instance(
            db, org_id=org.id, status="running", started_at=pre_boot
        )
        # 5. Live workflow triggered concurrently AFTER startup boundary -> MUST stay running
        warm_live = await _seed_instance(
            db, org_id=org.id, status="running", started_at=post_boot
        )
        await db.commit()

    api_main._active_orchestrators[str(local_active.id)] = MagicMock()
    try:
        # Simulate two application instances starting simultaneously
        res_a, res_b = await asyncio.gather(
            api_main.run_startup_aer_recovery(
                session_factory=lambda: factory(),
                recovery_cutoff=boot_ts,
            ),
            api_main.run_startup_aer_recovery(
                session_factory=lambda: factory(),
                recovery_cutoff=boot_ts,
            ),
        )
    finally:
        api_main._active_orchestrators.pop(str(local_active.id), None)

    assert res_a["interrupted_failed"] + res_b["interrupted_failed"] == 2
    assert res_a["enqueued"] + res_b["enqueued"] == 2

    async with factory() as verify_db:
        r_abandoned = await crud.get_workflow_instance(verify_db, str(abandoned.id))
        r_expired = await crud.get_workflow_instance(verify_db, str(expired_lease_run.id))
        r_remote = await crud.get_workflow_instance(verify_db, str(remote_live.id))
        r_local = await crud.get_workflow_instance(verify_db, str(local_active.id))
        r_warm = await crud.get_workflow_instance(verify_db, str(warm_live.id))

        assert r_abandoned.status == "failed" and r_abandoned.finalized_at is not None
        assert r_expired.status == "failed" and r_expired.finalized_at is not None
        assert r_remote.status == "running" and r_remote.finalized_at is None
        assert r_local.status == "running" and r_local.finalized_at is None
        assert r_warm.status == "running" and r_warm.finalized_at is None


@pytest.mark.asyncio
async def test_startup_recovery_skips_remote_running_when_migration_011_missing(tmp_path):
    """If Migration 011 (`workflow_runner_leases`) is unapplied, startup recovery must not kill live runs."""
    db_file = tmp_path / "no_m011.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}", echo=False)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(CoreBase.metadata.create_all)
            await conn.run_sync(lambda c: StateBase.metadata.create_all(c, checkfirst=True))
            # Simulate pre-Migration-011 schema by dropping workflow_runner_leases
            await conn.execute(sa_text("DROP TABLE workflow_runner_leases"))

        factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as db:
            org = await _seed_org(db)
            remote_run = await _seed_instance(
                db, org_id=org.id, status="running", started_at=datetime.utcnow() - timedelta(minutes=5)
            )

        res = await api_main.run_startup_aer_recovery(
            session_factory=lambda: factory(),
            recovery_cutoff=datetime.utcnow(),
        )
        assert res["interrupted_failed"] == 0

        async with factory() as verify_db:
            row = await crud.get_workflow_instance(verify_db, str(remote_run.id))
            assert row.status == "running"
            assert row.finalized_at is None
    finally:
        await engine.dispose()


# ── 3. Multi-batch crash finalization (>250 rows) & error isolation ──────────


@pytest.mark.asyncio
async def test_startup_crash_finalization_drains_260_rows_across_multiple_batches(correctness_db):
    factory, _ = correctness_db
    service = ReportService()

    async with factory() as db:
        org = await _seed_org(db)
        statuses = ["completed", "failed", "stopped"]
        created_ids = []
        now = datetime.utcnow()
        for idx in range(260):
            inst = CoreWorkflowInstance(
                id=uuid.uuid4(),
                organization_id=org.id,
                workflow_name="email_summarizer",
                status=statuses[idx % 3],
                initiation_source="user",
                trigger_payload={},
                context={},
                started_at=now - timedelta(minutes=10),
                completed_at=now - timedelta(minutes=5),
                finalized_at=None,
            )
            db.add(inst)
            created_ids.append(inst.id)

        # Active excluded terminal row + non-terminal paused row must remain unfinalized
        excluded_inst = await _seed_instance(
            db, org_id=org.id, status="stopped", completed_at=now, finalized_at=None
        )
        paused_inst = await _seed_instance(
            db, org_id=org.id, status="paused", completed_at=None, finalized_at=None
        )
        await db.commit()

        count = await service.finalize_crashed_instances_on_startup(
            db,
            active_run_ids={str(excluded_inst.id)},
            batch_size=100,
        )
        assert count == 260

        # Second pass is strict no-op (0 left)
        assert await service.finalize_crashed_instances_on_startup(
            db,
            active_run_ids={str(excluded_inst.id)},
            batch_size=100,
        ) == 0

        # Verify all 260 preserved their terminal status and received finalized_at in DB
        async with factory() as verify_db:
            rows = (
                await verify_db.execute(
                    select(CoreWorkflowInstance).where(CoreWorkflowInstance.id.in_(created_ids))
                )
            ).scalars().all()
            assert len(rows) == 260
            assert all(r.finalized_at is not None for r in rows)

            ex_row = await crud.get_workflow_instance(verify_db, str(excluded_inst.id))
            pz_row = await crud.get_workflow_instance(verify_db, str(paused_inst.id))
            assert ex_row.finalized_at is None
            assert pz_row.finalized_at is None


@pytest.mark.asyncio
async def test_startup_crash_finalization_isolates_item_failure_without_infinite_loop(correctness_db):
    factory, _ = correctness_db
    service = ReportService()

    async with factory() as db:
        org = await _seed_org(db)
        now = datetime.utcnow()
        ids = sorted([uuid.uuid4() for _ in range(4)])
        for uid in ids:
            db.add(
                CoreWorkflowInstance(
                    id=uid,
                    organization_id=org.id,
                    workflow_name="email_summarizer",
                    status="completed",
                    initiation_source="user",
                    trigger_payload={},
                    context={},
                    started_at=now - timedelta(minutes=2),
                    completed_at=now - timedelta(minutes=1),
                    finalized_at=None,
                )
            )
        await db.commit()

        bad_id = ids[1]
        orig_execute = db.execute
        fail_once = {"armed": True}

        async def _fault_injecting_execute(stmt, *args, **kwargs):
            # Trigger a batch-fallback failure on the first batch UPDATE, and fail bad_id once
            if fail_once["armed"] and "UPDATE workflow_instances" in str(stmt):
                compiled = stmt.compile()
                if any(v == bad_id for v in compiled.params.values()):
                    raise RuntimeError("Simulated transient row lock failure")
            return await orig_execute(stmt, *args, **kwargs)

        with patch.object(db, "execute", side_effect=_fault_injecting_execute):
            # Batch size 2 triggers 2 batches cleanly; bad_id fails once without stalling batch 1 or 2
            first_count = await service.finalize_crashed_instances_on_startup(db, batch_size=2)

        # Wait: batch 1 has ids[0], ids[1] -> batch fails once, falls back per-item:
        # ids[0] succeeds, ids[1] (bad_id) fails -> batch 2 has ids[2], ids[3] -> both succeed!
        assert first_count == 3

        # Next sweep retries bad_id and succeeds cleanly
        fail_once["armed"] = False
        second_count = await service.finalize_crashed_instances_on_startup(db, batch_size=2)
        assert second_count == 1

        async with factory() as verify_db:
            final_rows = (
                await verify_db.execute(select(CoreWorkflowInstance).where(CoreWorkflowInstance.id.in_(ids)))
            ).scalars().all()
            assert all(r.finalized_at is not None for r in final_rows)


# ── 4. Meeting Intelligence pipeline failures at Nodes 3, 4, 5a vs Node 2 ────


async def _setup_mi_instance(db: AsyncSession, org: Organization, user_id: uuid.UUID) -> CoreWorkflowInstance:
    inst = await _seed_instance(
        db,
        org_id=org.id,
        workflow_name="meeting_intelligence_followup",
        status="capture_completed",
        initiated_by_user_id=user_id,
        initiated_by_email="rep@mi-org.com",
        initiation_source="user",
        context={
            "conversation_capture": {
                "conversation_title": "Q4 Expansion Call",
                "contact_name": "Jordan Lee",
                "conversation_type": "Online Meeting",
                "conversation_date": "2026-12-10",
                "transcript_text": "Jordan Lee: We will share security questionnaire answers by Friday.",
            },
            "implemented_nodes": ["n1"],
            "pending_nodes": ["n2", "n3", "n4", "n5"],
        },
    )
    return inst


def _make_mi_user(org_id: uuid.UUID, user_id: uuid.UUID) -> TokenData:
    return TokenData(
        user_id=str(user_id),
        email="rep@mi-org.com",
        role="admin",
        organization_id=str(org_id),
        tenant_id=str(org_id),
        email_verified=True,
    )


async def _fake_node2_succeeds(req: mi_router.ProcessConversationRequest, db: AsyncSession, current_user: TokenData):
    res = await db.execute(
        select(CoreWorkflowInstance).where(CoreWorkflowInstance.id == uuid.UUID(req.instance_id))
    )
    wf = res.scalars().first()
    wf.status = "processed"
    wf.current_node = "n2"
    ctx = dict(wf.context or {})
    ctx["node2_process_conversation"] = {
        "status": "completed",
        "transcript_text": "Jordan Lee: We will share security questionnaire answers by Friday.",
        "detected_language": "en",
        "extraction": {"summary": "Q4 call summary", "commitments": [], "suggested_actions": [], "people": []},
    }
    wf.context = ctx
    db.add(
        AgentRunRecord(
            id=uuid.uuid4(),
            instance_id=wf.id,
            node_id="n2",
            agent_capability="conversation_processing",
            status="completed",
            completed_at=datetime.utcnow(),
        )
    )
    await db.commit()
    return MagicMock()


@pytest.mark.asyncio
async def test_meeting_intelligence_node2_processed_remains_non_reportable(correctness_db):
    factory, _ = correctness_db
    service = ReportService()
    async with factory() as db:
        org = await _seed_org(db, "MI Org")
        uid = uuid.uuid4()
        inst = await _setup_mi_instance(db, org, uid)
        user = _make_mi_user(org.id, uid)

        await _fake_node2_succeeds(
            mi_router.ProcessConversationRequest(instance_id=str(inst.id)), db=db, current_user=user
        )

        await db.refresh(inst)
        assert inst.status == "processed"
        assert inst.finalized_at is None

        summary = await service.reconcile_missing_reports(db, batch_size=50)
        assert summary.enqueued == 0
        assert (await db.execute(select(ExecutionReport))).scalars().all() == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fail_target,expected_node_id,expected_capability",
    [
        ("process_central_memory", "n3", "central_memory"),
        ("process_action_generator", "n4", "action_generator"),
        ("process_followup_draft", "n5a", "followup_draft"),
    ],
)
async def test_meeting_intelligence_permanent_failure_nodes_3_4_5a(
    correctness_db, fail_target: str, expected_node_id: str, expected_capability: str
):
    factory, _ = correctness_db
    async with factory() as db:
        org = await _seed_org(db, f"MI Fail {expected_node_id}")
        org_id = org.id
        uid = uuid.uuid4()
        inst = await _setup_mi_instance(db, org, uid)
        inst_id = inst.id
        user = _make_mi_user(org_id, uid)

        n3_mock = AsyncMock(return_value=MagicMock())
        n4_mock = AsyncMock(return_value=MagicMock())
        n5a_mock = AsyncMock(return_value=MagicMock())
        err = HTTPException(status_code=500, detail=f"Permanent {expected_node_id} storage error")

        if fail_target == "process_central_memory":
            n3_mock.side_effect = err
        elif fail_target == "process_action_generator":
            n4_mock.side_effect = err
        else:
            n5a_mock.side_effect = err

        with (
            patch("core.database.get_raw_session", side_effect=lambda: factory()),
            patch.object(mi_router, "process_conversation", side_effect=_fake_node2_succeeds),
            patch.object(mi_router, "process_central_memory", n3_mock),
            patch.object(mi_router, "process_action_generator", n4_mock),
            patch.object(mi_router, "process_followup_draft", n5a_mock),
        ):
            with pytest.raises(HTTPException):
                await mi_router.execute_full_meeting_intelligence_pipeline(
                    instance_id=inst_id,
                    org_uuid=org_id,
                    db=db,
                    current_user=user,
                )

            await db.refresh(inst)
            first_finalized_ts = inst.finalized_at
            assert first_finalized_ts is not None

            # Re-handling the same failure must not overwrite finalized_at or duplicate AgentRunRecord/Report
            await mi_router._record_pipeline_node_failure(
                db,
                instance_id=inst_id,
                org_uuid=org_id,
                failed_node=expected_node_id,
                executed_nodes=["n1", "n2"],
                exc=err,
                current_user=user,
            )

        async with factory() as verify_db:
            refreshed = await crud.get_workflow_instance(verify_db, str(inst_id))
            assert refreshed.status == "failed"
            assert refreshed.finalized_at == first_finalized_ts
            assert refreshed.organization_id == org_id
            assert refreshed.initiated_by_user_id == uid
            assert refreshed.initiated_by_email == "rep@mi-org.com"
            assert isinstance(refreshed.outcome, dict)
            assert refreshed.outcome.get("failed_node") == expected_node_id

            fail_runs = (
                await verify_db.execute(
                    select(AgentRunRecord).where(
                        AgentRunRecord.instance_id == inst_id,
                        AgentRunRecord.node_id == expected_node_id,
                        AgentRunRecord.status == "failed",
                    )
                )
            ).scalars().all()
            assert len(fail_runs) == 1
            assert fail_runs[0].agent_capability == expected_capability

            reps = (
                await verify_db.execute(select(ExecutionReport).where(ExecutionReport.instance_id == inst_id))
            ).scalars().all()
            jobs = (
                await verify_db.execute(select(ReportJob).where(ReportJob.organization_id == org_id))
            ).scalars().all()
            assert len(reps) == 1
            assert len(jobs) == 1
            assert reps[0].terminal_status == "failed"
            assert reps[0].report_kind == "failure"
            assert reps[0].workflow_key == "meeting_intelligence_followup"
            assert reps[0].recipient_email == "rep@mi-org.com"


# ── 5. Atomic Lease Acquisition & Multi-Worker Ownership Tests ────────────────


@pytest.mark.asyncio
async def test_atomic_lease_acquisition_ownership_renewal_expiry_and_concurrency(correctness_db):
    factory, _ = correctness_db
    async with factory() as db:
        org = await _seed_org(db, "Lease Org")
        inst = await _seed_instance(db, org_id=org.id, status="pending")
        inst_conc = await _seed_instance(db, org_id=org.id, status="pending")

        # 1. Worker A acquires an unleased lease
        assert await crud.acquire_workflow_runner_lease(db, inst.id, "worker-A:1:aaa", ttl_seconds=30.0) is True
        lease_row = (
            await db.execute(select(WorkflowRunnerLease).where(WorkflowRunnerLease.instance_id == inst.id))
        ).scalar_one()
        assert lease_row.worker_id == "worker-A:1:aaa"
        assert lease_row.acquired_at.tzinfo == timezone.utc
        assert lease_row.lease_expires_at.tzinfo == timezone.utc
        first_exp = lease_row.lease_expires_at

        # 2. Worker B cannot overwrite Worker A's active lease
        assert await crud.acquire_workflow_runner_lease(db, inst.id, "worker-B:2:bbb", ttl_seconds=30.0) is False
        await db.refresh(lease_row)
        assert lease_row.worker_id == "worker-A:1:aaa"
        assert lease_row.lease_expires_at == first_exp

        # 3. Worker A can renew/reacquire its own lease
        assert await crud.acquire_workflow_runner_lease(db, inst.id, "worker-A:1:aaa", ttl_seconds=90.0) is True
        await db.refresh(lease_row)
        assert lease_row.worker_id == "worker-A:1:aaa"
        assert lease_row.lease_expires_at > first_exp

        # 4. Worker B can acquire after Worker A's lease expires
        lease_row.lease_expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
        await db.commit()
        assert await crud.acquire_workflow_runner_lease(db, inst.id, "worker-B:2:bbb", ttl_seconds=45.0) is True
        await db.refresh(lease_row)
        assert lease_row.worker_id == "worker-B:2:bbb"
        assert lease_row.lease_expires_at > datetime.now(timezone.utc)

        # Worker A cannot release Worker B's lease
        await crud.release_workflow_runner_lease(db, inst.id, worker_id="worker-A:1:aaa")
        still_b = (
            await db.execute(select(WorkflowRunnerLease).where(WorkflowRunnerLease.instance_id == inst.id))
        ).scalar_one_or_none()
        assert still_b is not None and still_b.worker_id == "worker-B:2:bbb"

    # 5. Concurrent workers competing on the same unleased row: only 1 acquires
    async def _compete(wid: str) -> bool:
        async with factory() as s:
            return await crud.acquire_workflow_runner_lease(s, inst_conc.id, wid, ttl_seconds=30.0)

    wins = await asyncio.gather(_compete("worker-1:10:x"), _compete("worker-2:20:y"), _compete("worker-3:30:z"))
    assert sum(1 for w in wins if w) == 1


@pytest.mark.asyncio
async def test_runners_abort_without_lease_and_never_clobber_other_worker(correctness_db):
    factory, _ = correctness_db
    async with factory() as db:
        org = await _seed_org(db, "Runner Gate Org")
        inst_fresh = await _seed_instance(db, org_id=org.id, status="pending")
        inst_resume = await _seed_instance(db, org_id=org.id, status="paused")
        inst_fork = await _seed_instance(db, org_id=org.id, status="pending")

        # Another live worker holds active leases for all three
        for target in (inst_fresh, inst_resume, inst_fork):
            assert await crud.acquire_workflow_runner_lease(
                db, target.id, "other-worker:999:live", ttl_seconds=60.0
            ) is True

    run_called = MagicMock()

    class _NeverRunOrch:
        def __init__(self, **kwargs):
            pass

        async def run_workflow(self, **kwargs):
            run_called("run")
            return {"status": "completed"}

        async def resume_workflow(self, **kwargs):
            run_called("resume")
            return {"status": "completed"}

        async def fork_workflow(self, **kwargs):
            run_called("fork")
            return {"status": "completed"}

    tenant_cfg = {"organization_id": str(org.id), "client_id": str(org.id)}
    with (
        patch("core.database.get_raw_session", side_effect=lambda: factory()),
        patch("core.llm_router.LLMRouter", return_value=MagicMock()),
        patch("integrations.tool_registry_builder.build_registry", return_value=MagicMock()),
        patch("integrations.tool_registry_builder.register_google_mcp_tools", AsyncMock()),
        patch("core.rag_engine.RAGEngine", return_value=MagicMock()),
        patch("epi.epi_manager.EPIManager", return_value=MagicMock()),
        patch("core.orchestrator.WorkflowOrchestrator", side_effect=lambda **kw: _NeverRunOrch(**kw)),
        patch.object(api_main, "broadcast_event", AsyncMock()),
        patch.object(api_main, "_load_stored_credentials_for_workflow", AsyncMock(return_value={})),
    ):
        await api_main._execute_workflow_background(str(inst_fresh.id), tenant_cfg, "email_summarizer", {}, {})
        await api_main._resume_workflow_background(str(inst_resume.id), tenant_cfg, {"decision": "ok"})
        await api_main._fork_workflow_background(
            str(inst_fork.id), str(inst_fresh.id), tenant_cfg, "email_summarizer", "n1", {}
        )

    assert run_called.call_count == 0
    async with factory() as verify_db:
        assert (await crud.get_workflow_instance(verify_db, str(inst_fresh.id))).status == "pending"
        assert (await crud.get_workflow_instance(verify_db, str(inst_resume.id))).status == "paused"
        assert (await crud.get_workflow_instance(verify_db, str(inst_fork.id))).status == "pending"
        assert (await verify_db.execute(select(ExecutionReport))).scalars().all() == []
        # Other worker's leases remain intact
        leases = (await verify_db.execute(select(WorkflowRunnerLease))).scalars().all()
        assert len(leases) == 3
        assert all(l.worker_id == "other-worker:999:live" for l in leases)


@pytest.mark.asyncio
async def test_lease_fencing_on_lost_ownership_and_db_failure_and_graceful_shutdown(correctness_db):
    factory, _ = correctness_db
    async with factory() as db:
        org = await _seed_org(db, "Fence Org")
        inst_stolen = await _seed_instance(db, org_id=org.id, status="pending")
        inst_hb_fail = await _seed_instance(db, org_id=org.id, status="pending")

    entered_run = asyncio.Event()
    proceed_run = asyncio.Event()

    class _SlowOrch:
        def __init__(self, **kwargs):
            pass

        async def run_workflow(self, **kwargs):
            entered_run.set()
            await proceed_run.wait()
            return {"status": "completed", "outcome": {"summary": "late"}}

    tenant_cfg = {"organization_id": str(org.id), "client_id": str(org.id)}
    with (
        patch("core.database.get_raw_session", side_effect=lambda: factory()),
        patch("core.llm_router.LLMRouter", return_value=MagicMock()),
        patch("integrations.tool_registry_builder.build_registry", return_value=MagicMock()),
        patch("integrations.tool_registry_builder.register_google_mcp_tools", AsyncMock()),
        patch("core.rag_engine.RAGEngine", return_value=MagicMock()),
        patch("epi.epi_manager.EPIManager", return_value=MagicMock()),
        patch("core.orchestrator.WorkflowOrchestrator", side_effect=lambda **kw: _SlowOrch(**kw)),
        patch.object(api_main, "broadcast_event", AsyncMock()),
        patch.object(api_main, "_write_evidence_summary", AsyncMock()),
        patch.object(api_main, "_load_stored_credentials_for_workflow", AsyncMock(return_value={})),
        patch.object(crud, "record_usage", AsyncMock()),
    ):
        # Case A: Heartbeat detects lost ownership and fences runner before terminal write
        runner_task = asyncio.create_task(
            api_main._execute_workflow_background(str(inst_stolen.id), tenant_cfg, "email_summarizer", {}, {})
        )
        await asyncio.wait_for(entered_run.wait(), timeout=2.0)

        # Simulate another worker taking over after lease disappearance/expiry
        async with factory() as steal_db:
            lease = (
                await steal_db.execute(
                    select(WorkflowRunnerLease).where(WorkflowRunnerLease.instance_id == inst_stolen.id)
                )
            ).scalar_one()
            lease.worker_id = "new-owner:777:takeover"
            await steal_db.commit()

        await api_main.start_runner_lease_heartbeat(
            ttl_seconds=10.0, interval_seconds=0.05, session_factory=lambda: factory()
        )
        await asyncio.wait_for(runner_task, timeout=2.0)
        await api_main.stop_runner_lease_heartbeat(timeout=1.0, session_factory=lambda: factory())

        async with factory() as verify_db:
            row = await crud.get_workflow_instance(verify_db, str(inst_stolen.id))
            # Fenced runner must NOT mark DB failed or completed over new owner
            assert row.status == "running"
            assert row.finalized_at is None
            assert (await verify_db.execute(select(ExecutionReport))).scalars().all() == []
            owner = (
                await verify_db.execute(
                    select(WorkflowRunnerLease).where(WorkflowRunnerLease.instance_id == inst_stolen.id)
                )
            ).scalar_one()
            assert owner.worker_id == "new-owner:777:takeover"

        # Case B: Repeated heartbeat DB failure approaching expiry fences runner cleanly
        entered_run.clear()
        runner_task_2 = asyncio.create_task(
            api_main._execute_workflow_background(str(inst_hb_fail.id), tenant_cfg, "email_summarizer", {}, {})
        )
        await asyncio.wait_for(entered_run.wait(), timeout=2.0)

        def _failing_session():
            raise RuntimeError("DB unreachable during heartbeat")

        await api_main.start_runner_lease_heartbeat(
            ttl_seconds=5.0, interval_seconds=0.05, session_factory=_failing_session
        )
        await asyncio.wait_for(runner_task_2, timeout=2.0)
        await api_main.stop_runner_lease_heartbeat(timeout=1.0, session_factory=lambda: factory())

        async with factory() as verify_db2:
            row2 = await crud.get_workflow_instance(verify_db2, str(inst_hb_fail.id))
            assert row2.status == "running"
            assert row2.finalized_at is None

        # Case C: Graceful shutdown does not release lease while runner task is still running
        entered_run.clear()
        proceed_run.clear()
    async with factory() as s_db:
        inst_shutdown = await _seed_instance(s_db, org_id=org.id, status="pending")

    saw_lease_while_running = {"val": False}

    class _ShutdownOrch:
        def __init__(self, **kwargs):
            pass

        async def run_workflow(self, **kwargs):
            entered_run.set()
            try:
                await asyncio.sleep(0.15)
                async with factory() as chk_db:
                    row_l = (
                        await chk_db.execute(
                            select(WorkflowRunnerLease).where(WorkflowRunnerLease.instance_id == inst_shutdown.id)
                        )
                    ).scalar_one_or_none()
                    saw_lease_while_running["val"] = row_l is not None
                return {"status": "completed", "outcome": {"ok": True}}
            except asyncio.CancelledError:
                raise

    with (
        patch("core.database.get_raw_session", side_effect=lambda: factory()),
        patch("core.llm_router.LLMRouter", return_value=MagicMock()),
        patch("integrations.tool_registry_builder.build_registry", return_value=MagicMock()),
        patch("integrations.tool_registry_builder.register_google_mcp_tools", AsyncMock()),
        patch("core.rag_engine.RAGEngine", return_value=MagicMock()),
        patch("epi.epi_manager.EPIManager", return_value=MagicMock()),
        patch("core.orchestrator.WorkflowOrchestrator", side_effect=lambda **kw: _ShutdownOrch(**kw)),
        patch.object(api_main, "broadcast_event", AsyncMock()),
        patch.object(api_main, "_write_evidence_summary", AsyncMock()),
        patch.object(api_main, "_load_stored_credentials_for_workflow", AsyncMock(return_value={})),
        patch.object(crud, "record_usage", AsyncMock()),
    ):
        await api_main.start_runner_lease_heartbeat(
            ttl_seconds=10.0, interval_seconds=0.05, session_factory=lambda: factory()
        )
        t_shut = asyncio.create_task(
            api_main._execute_workflow_background(str(inst_shutdown.id), tenant_cfg, "email_summarizer", {}, {})
        )
        await asyncio.wait_for(entered_run.wait(), timeout=2.0)
        # stop_runner_lease_heartbeat waits for active runner task rather than yanking its lease mid-flight
        await api_main.stop_runner_lease_heartbeat(timeout=2.0, session_factory=lambda: factory())
        await t_shut
        assert saw_lease_while_running["val"] is True


@pytest.mark.asyncio
async def test_finalization_caller_checks_bool_and_avoids_unfinalized_enqueue(correctness_db):
    factory, _ = correctness_db
    async with factory() as db:
        org = await _seed_org(db, "Finalize Gate Org")
        inst_non_term = await _seed_instance(db, org_id=org.id, status="running")
        inst_already = await _seed_instance(
            db,
            org_id=org.id,
            status="completed",
            completed_at=datetime.now(timezone.utc).replace(tzinfo=None),
            finalized_at=datetime.now(timezone.utc),
        )

    with patch("core.database.get_raw_session", side_effect=lambda: factory()):
        async with factory() as db:
            # Running instance -> mark_workflow_finalized returns False -> must NOT enqueue
            enq1 = await api_main._finalize_and_enqueue_aer(
                db,
                str(inst_non_term.id),
                "completed",
                organization_id=str(org.id),
            )
            assert enq1 is False

            # Already finalized terminal instance -> mark_workflow_finalized returns False
            # because finalized_at IS NOT NULL, yet helper safely confirms DB state & enqueues idempotently
            enq2 = await api_main._finalize_and_enqueue_aer(
                db,
                str(inst_already.id),
                "completed",
                organization_id=str(org.id),
            )
            assert enq2 is True

    async with factory() as verify_db:
        reps = (await verify_db.execute(select(ExecutionReport))).scalars().all()
        assert len(reps) == 1
        assert reps[0].instance_id == inst_already.id


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "transient_exc",
    [
        HTTPException(status_code=429, detail="Rate limit exceeded"),
        HTTPException(status_code=503, detail="Upstream unavailable"),
        asyncio.TimeoutError("Central memory timeout"),
    ],
)
async def test_meeting_intelligence_transient_errors_preserve_retryability_without_terminal_failure(
    correctness_db, transient_exc: Exception
):
    factory, _ = correctness_db
    async with factory() as db:
        org = await _seed_org(db, "MI Transient Org")
        uid = uuid.uuid4()
        inst = await _setup_mi_instance(db, org, uid)
        inst_id = inst.id
        user = _make_mi_user(org.id, uid)

        n3_mock = AsyncMock(side_effect=transient_exc)
        with (
            patch("core.database.get_raw_session", side_effect=lambda: factory()),
            patch.object(mi_router, "process_conversation", side_effect=_fake_node2_succeeds),
            patch.object(mi_router, "process_central_memory", n3_mock),
            patch.object(mi_router, "process_action_generator", AsyncMock()),
            patch.object(mi_router, "process_followup_draft", AsyncMock()),
        ):
            with pytest.raises(type(transient_exc)):
                await mi_router.execute_full_meeting_intelligence_pipeline(
                    instance_id=inst_id,
                    org_uuid=org.id,
                    db=db,
                    current_user=user,
                )

        # Retryable error must preserve intermediate processed state & NOT enqueue failure report
        async with factory() as verify_db:
            row = await crud.get_workflow_instance(verify_db, str(inst_id))
            assert row.status == "processed"
            assert row.finalized_at is None
            assert (await verify_db.execute(select(ExecutionReport))).scalars().all() == []
            assert (await verify_db.execute(select(ReportJob))).scalars().all() == []

        # Subsequent retry succeeds cleanly and enqueues 1 completed report
        with (
            patch("core.database.get_raw_session", side_effect=lambda: factory()),
            patch.object(mi_router, "process_conversation", side_effect=_fake_node2_succeeds),
            patch.object(mi_router, "process_central_memory", AsyncMock(return_value=MagicMock())),
            patch.object(mi_router, "process_action_generator", AsyncMock(return_value=MagicMock())),
            patch.object(mi_router, "process_followup_draft", AsyncMock(return_value=MagicMock())),
        ):
            res = await mi_router.execute_full_meeting_intelligence_pipeline(
                instance_id=inst_id,
                org_uuid=org.id,
                db=db,
                current_user=user,
            )
            assert res["executed_nodes"] == ["n1", "n2", "n3", "n4", "n5a"]

        async with factory() as verify_db2:
            row2 = await crud.get_workflow_instance(verify_db2, str(inst_id))
            assert row2.status == "completed"
            assert row2.finalized_at is not None
            assert row2.finalized_at.tzinfo == timezone.utc
            reps = (await verify_db2.execute(select(ExecutionReport))).scalars().all()
            assert len(reps) == 1
            assert reps[0].terminal_status == "completed"
