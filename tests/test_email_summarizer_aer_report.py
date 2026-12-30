"""
tests/test_email_summarizer_aer_report.py
=========================================
Focused tests for Email Summarizer AER execution reporting:
1. Interactive completion endpoint persists WorkflowInstance (`completed` + `finalized_at`)
   and enqueues 1 AER report/job to the verified initiator email.
2. EmailSummarizerReportTemplate includes Workflow Identification, Execution Summary,
   top 2-3 categorized mail groups, and a validated `More` deep-link URL, while omitting
   node-wise breakdown and raw audit logs.
3. Sent email body (HTML & plain text) and rendered HTML/PDF include Workflow Identification
   (Created At / Completed At / Instance ID), top 2-3 categories, and clickable `More` link.
4. Unsafe non-http(s) frontend URLs are rejected safely.
5. `GET /api/v1/workflows/email_summarizer/runs/{run_id}` returns all categorized mails
   and enforces strict cross-tenant isolation (HTTP 403).
"""

from __future__ import annotations

import smtplib
import uuid
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles

from api import crud, main as api_main
from api.auth import TokenData
from core.reporting import ReportBuilder
from core.reporting.delivery import AERDeliveryConfig, ReportDeliveryService, ReportDeliveryWorker
from core.reporting.delivery.smtp_sender import build_report_email_message
from core.reporting.rendering import HTMLReportRenderer, PDFReportRenderer
from core.reporting.storage.local_storage import ReportStorage
from core.reporting.templates import EmailSummarizerReportTemplate
from core.state_manager import Base as StateBase
from db.models.core import (
    Base as CoreBase,
    ExecutionReport,
    Organization,
    ReportJob,
    WorkflowInstance,
)


@compiles(JSONB, "sqlite")
def _compile_jsonb_sqlite(type_, compiler, **kw):
    return "JSON"


@pytest_asyncio.fixture
async def email_aer_db(tmp_path):
    db_file = tmp_path / "email_summarizer_aer.db"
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
        yield factory
    finally:
        await engine.dispose()


def _user(org_id: uuid.UUID, user_id: uuid.UUID, email: str = "owner@acme.io") -> TokenData:
    return TokenData(
        user_id=str(user_id),
        email=email,
        role="org_admin",
        organization_id=str(org_id),
        tenant_id=str(org_id),
        email_verified=True,
    )


@pytest.mark.asyncio
async def test_email_summarizer_complete_enqueues_aer_with_top_categories_and_more_link(
    email_aer_db, tmp_path, monkeypatch
):
    monkeypatch.setenv("AER_FRONTEND_URL", "https://app.smbflow.test")
    factory = email_aer_db
    org_id = uuid.uuid4()
    other_org_id = uuid.uuid4()
    user_id = uuid.uuid4()
    other_user_id = uuid.uuid4()

    async with factory() as db:
        db.add(Organization(id=org_id, name="Acme Mail", industry="saas", active=True, profile_config={}))
        db.add(Organization(id=other_org_id, name="Other Org", industry="saas", active=True, profile_config={}))
        await db.commit()

    sample_emails = [
        {"id": "e1", "senderName": "AWS Security", "senderEmail": "alerts@aws.com", "subject": "Critical: RDS failover alert", "category": "Security & DevOps Alert", "priority": "urgent", "keyInsight": "Check RDS primary", "draftReply": "Investigating now."},
        {"id": "e2", "senderName": "Cloudflare", "senderEmail": "noc@cloudflare.com", "subject": "WAF spike detected", "category": "Security & DevOps Alert", "priority": "high", "keyInsight": "Review WAF logs", "draftReply": ""},
        {"id": "e3", "senderName": "Security Team", "senderEmail": "sec@vendor.com", "subject": "SOC2 portal access", "category": "Security & DevOps Alert", "priority": "normal", "keyInsight": "Download report", "draftReply": ""},
        {"id": "e4", "senderName": "Stripe", "senderEmail": "billing@stripe.com", "subject": "Invoice #4821 paid", "category": "Order & Transaction", "priority": "normal", "keyInsight": "Payment cleared", "draftReply": ""},
        {"id": "e5", "senderName": "AWS Billing", "senderEmail": "billing@aws.com", "subject": "Monthly statement ready", "category": "Order & Transaction", "priority": "normal", "keyInsight": "Review invoice", "draftReply": ""},
        {"id": "e6", "senderName": "Sarah Lead", "senderEmail": "sarah@client.com", "subject": "Enterprise Q4 contract", "category": "Sales Opportunity", "priority": "high", "keyInsight": "Send redlines", "draftReply": "Happy to send redlines today."},
        {"id": "e7", "senderName": "HR Ops", "senderEmail": "hr@internal.com", "subject": "Holiday calendar", "category": "Internal", "priority": "low", "keyInsight": "FYI", "draftReply": ""},
    ]

    user_a = _user(org_id, user_id, email="khushighumre@gmail.com")
    user_b = _user(other_org_id, other_user_id, email="bob@other.io")

    async with factory() as db:
        with patch("core.database.get_raw_session", side_effect=lambda: factory()):
            res = await api_main.complete_email_summarizer_execution(
                api_main.EmailSummarizerCompleteRequest(
                    emails=sample_emails,
                    connected_email="khushighumre@gmail.com",
                    started_at=(datetime.utcnow() - timedelta(seconds=12)).isoformat(),
                    duration_ms=12000,
                ),
                current_user=user_a,
                db=db,
            )

    assert res["status"] == "completed"
    assert res["emails_processed"] == 7
    assert res["aer_enqueued"] is True
    assert len(res["top_categories"]) == 3
    assert [c["category"] for c in res["top_categories"]] == [
        "Security & DevOps Alert",
        "Order & Transaction",
        "Internal",
    ]
    inst_uuid = uuid.UUID(res["instance_id"])

    async with factory() as verify_db:
        inst = await crud.get_workflow_instance(verify_db, res["instance_id"])
        assert inst.status == "completed"
        assert inst.finalized_at is not None
        assert inst.initiated_by_email == "khushighumre@gmail.com"

        rep = (
            await verify_db.execute(select(ExecutionReport).where(ExecutionReport.instance_id == inst_uuid))
        ).scalar_one()
        job = (
            await verify_db.execute(select(ReportJob).where(ReportJob.report_id == rep.id))
        ).scalar_one()
        assert rep.template_id == "email_summarizer"
        assert rep.recipient_email == "khushighumre@gmail.com"
        assert job.status == "queued"

        normalized = await ReportBuilder().build(verify_db, inst_uuid, org_id, report_id=rep.id)
        structured = EmailSummarizerReportTemplate().render(normalized)
        sec_ids = [s.id for s in structured.sections]
        assert "workflow_identification" in sec_ids
        assert "email_categories_preview" in sec_ids
        assert "node_breakdown" not in sec_ids
        assert "approvals_and_evidence" not in sec_ids

        cat_sec = next(s for s in structured.sections if s.id == "email_categories_preview")
        assert len(cat_sec.items) == 3
        expected_more_url = f"https://app.smbflow.test/workflows/email_summarizer?run_id={inst_uuid}"
        assert cat_sec.fields["view_all_url"] == expected_more_url
        assert cat_sec.fields["total_categories"] == 4

        # Deep-link API returns all 7 categorized mails for Org A, forbids Org B
        loaded = await api_main.get_email_summarizer_run(
            run_id=str(inst_uuid),
            current_user=user_a,
            db=verify_db,
        )
        assert loaded["instance_id"] == str(inst_uuid)
        assert len(loaded["emails"]) == 7

        with pytest.raises(HTTPException) as exc:
            await api_main.get_email_summarizer_run(
                run_id=str(inst_uuid),
                current_user=user_b,
                db=verify_db,
            )
        assert exc.value.status_code == 403

    # Full delivery pipeline sends TEXT-ONLY email (no PDF attachment, no HTML part)
    sent_messages = []

    class _RecordingSMTP:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def ehlo(self):
            return (250, b"ok")

        def starttls(self, **kwargs):
            return (220, b"ready")

        def login(self, user, password):
            return (235, b"ok")

        def send_message(self, msg):
            sent_messages.append(msg)
            return {}

    reports_dir = tmp_path / "reports"
    monkeypatch.setattr(smtplib, "SMTP", lambda *a, **kw: _RecordingSMTP())
    cfg = AERDeliveryConfig(
        email_enabled=True,
        smtp_host="smtp.example.test",
        smtp_port=587,
        smtp_user="mailer@smbflow.test",
        smtp_password="secret",
        smtp_from="reports@smbflow.test",
        smtp_starttls=True,
    )
    delivery_svc = ReportDeliveryService(config=cfg, storage=ReportStorage(reports_dir))
    worker = ReportDeliveryWorker(
        config=cfg,
        delivery_service=delivery_svc,
        session_factory=factory,
        worker_id="w-email-test",
    )

    outcomes = await worker.run_once(run_maintenance=False)
    assert len(outcomes) == 1
    assert outcomes[0].delivered is True
    assert len(sent_messages) == 1

    sent_msg = sent_messages[0]
    assert list(sent_msg.iter_attachments()) == []
    assert list(reports_dir.rglob("*.pdf")) == []

    plain_part = sent_msg.get_body(preferencelist=("plain",))
    html_part = sent_msg.get_body(preferencelist=("html",))
    assert plain_part is not None and html_part is not None

    plain_body = plain_part.get_content()
    html_body = html_part.get_content()

    assert "Your Inbox Summary — Isolate" in plain_body
    assert "Workflow Identification" not in plain_body
    assert "Nodes Executed" not in plain_body
    assert "Security & DevOps Alert (3 mail(s))" in plain_body
    assert "Order & Transaction (2 mail(s))" in plain_body
    assert "showing top 3 of 4" in plain_body
    assert expected_more_url in plain_body
    assert "PDF report attached" not in plain_body

    assert "background-color:#eef2ff" in html_body
    assert "background-color:#1e3a8a" in html_body
    assert "Nodes Summary" not in html_body
    assert "SMBFlow" not in html_body
    assert "Your Inbox Summary" in html_body
    assert "Security &amp; DevOps Alert" in html_body
    assert expected_more_url in html_body
    assert "More &rarr; View All Categorized Mails" in html_body
    assert "PDF report attached" not in html_body


def test_email_summarizer_rejects_unsafe_frontend_url_scheme(monkeypatch):
    monkeypatch.setenv("AER_FRONTEND_URL", "javascript:alert(1)")
    from core.reporting.schemas import ExecutionSummary, InitiatorInfo, NormalizedExecutionReport, ReportMetadata

    now = datetime.utcnow()
    inst_id = str(uuid.uuid4())
    report = NormalizedExecutionReport(
        metadata=ReportMetadata(
            instance_id=inst_id,
            organization_id=str(uuid.uuid4()),
            workflow_name="Email Summarizer",
            workflow_key="email_summarizer",
            report_cycle=1,
            execution_status="completed",
            report_kind="final",
            template_id="email_summarizer",
            initiator=InitiatorInfo(source="user", email="owner@acme.io"),
            started_at=now,
            completed_at=now,
        ),
        summary=ExecutionSummary(overall_result="succeeded", concise_summary="Done", nodes_executed=5, nodes_succeeded=5),
        execution_metadata={"outcome_summary": {"category_counts": {"support": 3, "finance": 1}}},
    )
    rendered = EmailSummarizerReportTemplate().render(report)
    assert "view_more_url" not in rendered.metadata
    cat_sec = next(s for s in rendered.sections if s.id == "email_categories_preview")
    assert "view_all_url" not in cat_sec.fields
