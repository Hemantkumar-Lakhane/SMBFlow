"""
tests/test_meeting_intelligence_aer_decoupling.py
=================================================
Focused tests verifying that the interactive Meeting Intelligence workflow
finalizes and enqueues its AER execution report immediately upon AI processing
completion (Node 5A), completely decoupled from human follow-up email approval.

Verifies:
1. Intermediate endpoints do not finalize; interactive AI completion finalizes
   WorkflowInstance (`status='completed'`, `completed_at`, `finalized_at`).
2. AER ExecutionReport & ReportJob are enqueued once without clicking Approve & Send,
   and rendered report includes the generated follow-up draft (`awaiting_review`).
3. Follow-up draft stays `awaiting_review` and no follow-up email is sent automatically.
4. Later Approve & Send / Edit / Discard preserves existing behavior without creating
   duplicate AER reports or jobs.
5. Repeated Node 5A completion calls do not call safe_enqueue twice or duplicate jobs.
6. Automatic pipeline (`execute_full_meeting_intelligence_pipeline`) stays intact
   and still enqueues exactly once.
7. QA/test executions remain excluded from automatic AER reporting.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles

from api import crud
from api.auth import TokenData
from api.routers import meeting_intelligence as mi_router
from core.reporting import ReportBuilder, ReportService
from core.reporting.templates import MeetingIntelligenceReportTemplate
from core.state_manager import Base as StateBase
from db.models.core import (
    ApprovalItem,
    AuditEvent,
    Base as CoreBase,
    ExecutionReport,
    Organization,
    RelationshipContact,
    RelationshipConversation,
    ReportJob,
    ToolConnection,
    WorkflowInstance,
)
from integrations.key_vault import encrypt_credentials


@compiles(JSONB, "sqlite")
def _compile_jsonb_sqlite(type_, compiler, **kw):
    return "JSON"


@pytest_asyncio.fixture
async def mi_sqlite_db(tmp_path):
    """File-backed async SQLite session factory for Meeting Intelligence AER tests."""
    db_file = tmp_path / "mi_aer_decoupling.db"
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


def _make_user(org_id: uuid.UUID, user_id: uuid.UUID, email: str = "initiator@acme-ops.com") -> TokenData:
    return TokenData(
        user_id=str(user_id),
        email=email,
        role="admin",
        organization_id=str(org_id),
        tenant_id=str(org_id),
        email_verified=True,
    )


async def _seed_org_and_mi_instance(
    db: AsyncSession,
    *,
    status: str = "capture_completed",
    initiation_source: str = "user",
    with_nodes_2_to_4: bool = False,
    contact_email: str | None = "client.lead@prospect.io",
) -> tuple[Organization, WorkflowInstance, uuid.UUID]:
    org = Organization(
        id=uuid.uuid4(),
        name="Decouple MI Org",
        industry="saas",
        active=True,
        profile_config={},
    )
    db.add(org)
    await db.flush()

    user_id = uuid.uuid4()
    inst_id = uuid.uuid4()
    contact_id = uuid.uuid4()
    conv_id = uuid.uuid4()

    contact = RelationshipContact(
        id=contact_id,
        organization_id=org.id,
        name="Elena Vance",
        normalized_name="elena vance",
        role="VP Product",
        company="Prospect Corp",
        metadata_={"email": contact_email} if contact_email else {},
        created_at=datetime.utcnow(),
    )
    db.add(contact)

    transcript = (
        "Initiator: I will share the security architecture whitepaper by Thursday. "
        "Elena Vance: I will send the signed pilot MSA next Tuesday."
    )
    summary = "Aligned on enterprise pilot rollout and security review milestones."
    conv = RelationshipConversation(
        id=conv_id,
        organization_id=org.id,
        contact_id=contact_id,
        workflow_instance_id=inst_id,
        title="Enterprise Pilot Alignment",
        conversation_type="sales_discovery",
        conversation_date="2026-12-18",
        transcript=transcript,
        summary=summary,
        created_at=datetime.utcnow(),
    )
    db.add(conv)

    ctx: dict = {
        "conversation_capture": {
            "conversation_title": "Enterprise Pilot Alignment",
            "contact_name": "Elena Vance",
            "contact_email": contact_email,
            "conversation_type": "sales_discovery",
            "conversation_date": "2026-12-18",
            "input_mode": "text",
            "transcript_text": transcript,
        },
        "implemented_nodes": ["n1"],
        "pending_nodes": ["n2", "n3", "n4", "n5"],
    }
    if with_nodes_2_to_4:
        ctx["node2_process_conversation"] = {
            "status": "completed",
            "transcript_text": transcript,
            "detected_language": "en",
            "extraction": {
                "summary": summary,
                "commitments": [
                    {"owner": "Initiator", "owner_type": "internal", "commitment": "Share security whitepaper", "due_date": "2026-12-24"},
                    {"owner": "Elena Vance", "owner_type": "contact", "commitment": "Send signed pilot MSA", "due_date": "2026-12-22"},
                ],
                "suggested_actions": [{"action": "Schedule kickoff call", "reason": "Keep rollout on track"}],
                "open_questions": ["Preferred SSO provider?"],
                "people": ["Elena Vance"],
            },
        }
        ctx["node3_central_memory"] = {
            "status": "completed",
            "contact_id": str(contact_id),
            "contact_name": "Elena Vance",
            "conversation_id": str(conv_id),
        }
        ctx["node4_action_generator"] = {
            "status": "completed",
            "our_commitments": [
                {
                    "action_id": str(uuid.uuid4()),
                    "action": "Share security whitepaper",
                    "action_type": "our_commitment",
                    "due_date": "2026-12-24",
                    "due_date_display": "Dec 24, 2026",
                }
            ],
            "contact_commitments": [
                {
                    "action_id": str(uuid.uuid4()),
                    "action": "Send signed pilot MSA",
                    "action_type": "contact_commitment",
                    "due_date": "2026-12-22",
                    "due_date_display": "Dec 22, 2026",
                }
            ],
            "ai_suggestions": [
                {"action": "Schedule kickoff call", "reason": "Keep rollout on track"}
            ],
            "open_questions": ["Preferred SSO provider?"],
        }
        ctx["implemented_nodes"] = ["n1", "n2", "n3", "n4"]
        ctx["pending_nodes"] = ["n5"]

    inst = WorkflowInstance(
        id=inst_id,
        organization_id=org.id,
        workflow_name="meeting_intelligence_followup",
        status=status,
        current_node="n4" if with_nodes_2_to_4 else "n1",
        initiated_by_user_id=user_id,
        initiated_by_email="initiator@acme-ops.com",
        initiation_source=initiation_source,
        trigger_payload={
            "source": "manual_conversation_capture",
            "input_mode": "text",
            "transcript_text": transcript,
            "contact_name": "Elena Vance",
            "conversation_title": "Enterprise Pilot Alignment",
        },
        context=ctx,
        started_at=datetime.utcnow(),
    )
    db.add(inst)
    await db.commit()
    await db.refresh(inst)
    return org, inst, user_id


def _mock_llm_draft_response() -> tuple[str, MagicMock]:
    content = json.dumps(
        {
            "subject": "Follow-up: Enterprise Pilot Alignment",
            "body": "Hi Elena,\n\nThanks for aligning on the pilot today. I will share the security whitepaper by Thursday.\n\nBest,\nOps Team",
        }
    )
    call_rec = MagicMock()
    call_rec.model = "groq/openai/gpt-oss-20b"
    call_rec.cost_usd = 0.0004
    call_rec.tokens_in = 320
    call_rec.tokens_out = 110
    return content, call_rec


@pytest.mark.asyncio
async def test_interactive_mi_finalizes_and_enqueues_aer_without_approval(mi_sqlite_db):
    """
    Requirements 1–4:
    - Completing interactive Node 5A marks WorkflowInstance terminal (`completed`),
      sets `completed_at` and `finalized_at`, and enqueues exactly 1 AER report/job.
    - Follow-up draft remains `awaiting_review` with zero outbound email sent.
    - Rendered Meeting Intelligence report includes the draft and `awaiting_review`.
    """
    factory, _ = mi_sqlite_db
    async with factory() as db:
        org, inst, user_id = await _seed_org_and_mi_instance(
            db, status="processed", with_nodes_2_to_4=True
        )
        user = _make_user(org.id, user_id)

        draft_resp_tuple = _mock_llm_draft_response()

        with (
            patch("core.database.get_raw_session", side_effect=lambda: factory()),
            patch("api.routers.meeting_intelligence.LLMRouter.call", new=AsyncMock(return_value=draft_resp_tuple)),
            patch("integrations.connectors.GmailConnector.send_email", new=AsyncMock()) as mock_gmail_send,
            patch("core.reporting.report_service.safe_enqueue_report_for_instance", wraps=__import__("core.reporting.report_service", fromlist=["safe_enqueue_report_for_instance"]).safe_enqueue_report_for_instance) as spy_enqueue,
        ):
            resp = await mi_router.process_followup_draft(
                mi_router.FollowupDraftRequest(instance_id=str(inst.id)),
                db=db,
                current_user=user,
            )

            assert resp.status == "awaiting_review"
            assert resp.draft.status == "awaiting_review"
            assert spy_enqueue.await_count == 1
            mock_gmail_send.assert_not_awaited()

    async with factory() as verify_db:
        refreshed = await crud.get_workflow_instance(verify_db, str(inst.id))
        assert refreshed.status == "completed"
        assert refreshed.completed_at is not None
        assert refreshed.finalized_at is not None
        assert refreshed.initiated_by_user_id == user_id
        assert refreshed.initiated_by_email == "initiator@acme-ops.com"
        assert refreshed.context.get("implemented_nodes") == ["n1", "n2", "n3", "n4", "n5"]
        assert refreshed.context.get("pending_nodes") == []

        appr = (
            await verify_db.execute(
                select(ApprovalItem).where(
                    ApprovalItem.instance_id == inst.id,
                    ApprovalItem.review_type == "followup_email_draft",
                )
            )
        ).scalar_one()
        assert appr.status == "awaiting_review"

        sent_audits = (
            await verify_db.execute(
                select(AuditEvent).where(
                    AuditEvent.organization_id == org.id,
                    AuditEvent.action == "followup_draft_sent",
                )
            )
        ).scalars().all()
        assert len(sent_audits) == 0

        reports = (
            await verify_db.execute(
                select(ExecutionReport).where(ExecutionReport.instance_id == inst.id)
            )
        ).scalars().all()
        jobs = (
            await verify_db.execute(
                select(ReportJob).where(ReportJob.organization_id == org.id)
            )
        ).scalars().all()
        assert len(reports) == 1
        assert len(jobs) == 1
        assert reports[0].terminal_status == "completed"
        assert reports[0].recipient_email == "initiator@acme-ops.com"
        assert jobs[0].status == "queued"

        # Verify normalized report + MeetingIntelligenceReportTemplate includes only structured
        # summary + commitments/actions/draft (omitting node_breakdown, errors, approvals/audit, metadata)
        normalized = await ReportBuilder().build(verify_db, inst.id, org.id, report_id=reports[0].id)
        rendered = MeetingIntelligenceReportTemplate().render(normalized)
        section_ids = [s.id for s in rendered.sections]
        assert section_ids == [
            "workflow_identification",
            "execution_summary",
            "meeting_summary_and_points",
            "commitments_ours_vs_contact",
            "action_items",
            "followup_draft",
        ]
        sections = {s.id: s for s in rendered.sections}
        assert sections["followup_draft"].fields.get("approval_status") == "awaiting_review"
        assert "Enterprise Pilot Alignment" in str(sections["followup_draft"].fields.get("draft_content", ""))


@pytest.mark.asyncio
async def test_intermediate_steps_do_not_finalize_or_enqueue(mi_sqlite_db):
    """Intermediate interactive steps (Node 2, 3, 4) must remain non-terminal with zero AER jobs."""
    factory, _ = mi_sqlite_db
    async with factory() as db:
        org, inst, user_id = await _seed_org_and_mi_instance(
            db, status="capture_completed", with_nodes_2_to_4=False
        )
        user = _make_user(org.id, user_id)

        fake_extraction = mi_router.StructuredExtraction(
            summary="Aligned on pilot milestones.",
            open_questions=["Preferred SSO?"],
            commitments=[
                mi_router.CommitmentExtraction(
                    owner="Speaker",
                    commitment="Share security whitepaper",
                    due_date="2026-12-24",
                )
            ],
            suggested_actions=[mi_router.SuggestedActionExtraction(action="Schedule kickoff", reason="Follow-up")],
            people=[mi_router.PersonExtraction(name="Elena Vance")],
        )

        with (
            patch("core.database.get_raw_session", side_effect=lambda: factory()),
            patch.object(
                mi_router,
                "extract_structured_intelligence",
                AsyncMock(return_value=(fake_extraction, "groq/openai/gpt-oss-20b", 0.001, 100, 50)),
            ),
        ):
            await mi_router.process_conversation(
                mi_router.ProcessConversationRequest(instance_id=str(inst.id)),
                db=db,
                current_user=user,
            )
            await mi_router.process_central_memory(
                mi_router.CentralMemoryRequest(instance_id=str(inst.id)),
                db=db,
                current_user=user,
            )
            await mi_router.process_action_generator(
                mi_router.ActionGeneratorRequest(instance_id=str(inst.id)),
                db=db,
                current_user=user,
            )

    async with factory() as verify_db:
        mid_inst = await crud.get_workflow_instance(verify_db, str(inst.id))
        assert mid_inst.status == "processed"
        assert mid_inst.completed_at is None
        assert mid_inst.finalized_at is None
        assert (
            await verify_db.execute(select(ExecutionReport).where(ExecutionReport.instance_id == inst.id))
        ).scalars().all() == []
        assert (
            await verify_db.execute(select(ReportJob).where(ReportJob.organization_id == org.id))
        ).scalars().all() == []


@pytest.mark.asyncio
async def test_repeated_completion_and_subsequent_approve_or_discard_create_no_duplicates(mi_sqlite_db):
    """
    Requirements 4–6:
    - Repeated Node 5A calls return idempotent_reused=True and call safe_enqueue once total.
    - Subsequent Approve & Send and Discard calls work normally and never create duplicate AER reports/jobs.
    """
    factory, _ = mi_sqlite_db
    async with factory() as db:
        org, inst, user_id = await _seed_org_and_mi_instance(
            db, status="processed", with_nodes_2_to_4=True
        )
        user = _make_user(org.id, user_id)

        # Configure Gmail ToolConnection for Approve & Send test
        db.add(
            ToolConnection(
                id=uuid.uuid4(),
                organization_id=org.id,
                tool_name="gmail",
                status="connected",
                encrypted_credentials=encrypt_credentials({"access_token": "tok-test", "email": "sender@acme-ops.com"}),
            )
        )
        await db.commit()

        with (
            patch("core.database.get_raw_session", side_effect=lambda: factory()),
            patch("api.routers.meeting_intelligence.LLMRouter.call", new=AsyncMock(return_value=_mock_llm_draft_response())),
            patch(
                "core.reporting.report_service.safe_enqueue_report_for_instance",
                wraps=__import__("core.reporting.report_service", fromlist=["safe_enqueue_report_for_instance"]).safe_enqueue_report_for_instance,
            ) as spy_enqueue,
            patch(
                "integrations.connectors.GmailConnector.send_email",
                new=AsyncMock(return_value={"id": "msg-gmail-123"}),
            ) as mock_gmail_send,
        ):
            # 1. First completion call -> enqueues 1 AER report/job
            resp1 = await mi_router.process_followup_draft(
                mi_router.FollowupDraftRequest(instance_id=str(inst.id)),
                db=db,
                current_user=user,
            )
            assert resp1.idempotent_reused is False
            assert resp1.status == "awaiting_review"
            assert spy_enqueue.await_count == 1
            mock_gmail_send.assert_not_awaited()

            # 2. Repeated completion call -> idempotent, does NOT call safe_enqueue again
            resp2 = await mi_router.process_followup_draft(
                mi_router.FollowupDraftRequest(instance_id=str(inst.id)),
                db=db,
                current_user=user,
            )
            assert resp2.idempotent_reused is True
            assert resp2.draft.approval_id == resp1.draft.approval_id
            assert spy_enqueue.await_count == 1
            mock_gmail_send.assert_not_awaited()

            # 3. Later user clicks Approve & Send -> sends follow-up email, still zero extra AER reports/jobs
            action_resp = await mi_router.action_followup_draft(
                draft_id=resp1.draft.approval_id,
                req=mi_router.FollowupDraftActionRequest(action="approve"),
                db=db,
                current_user=user,
            )
            assert action_resp.sent is True
            assert action_resp.status == "sent"
            assert action_resp.provider_message_id == "msg-gmail-123"
            mock_gmail_send.assert_awaited_once()
            assert spy_enqueue.await_count == 1

    async with factory() as verify_db:
        reports = (
            await verify_db.execute(select(ExecutionReport).where(ExecutionReport.instance_id == inst.id))
        ).scalars().all()
        jobs = (
            await verify_db.execute(select(ReportJob).where(ReportJob.organization_id == org.id))
        ).scalars().all()
        assert len(reports) == 1
        assert len(jobs) == 1

    # Also verify Discard on a separate finalized instance creates no duplicate AER jobs
    async with factory() as db2:
        org2, inst2, uid2 = await _seed_org_and_mi_instance(
            db2, status="processed", with_nodes_2_to_4=True
        )
        user2 = _make_user(org2.id, uid2, email="owner2@acme-ops.com")
        with (
            patch("core.database.get_raw_session", side_effect=lambda: factory()),
            patch("api.routers.meeting_intelligence.LLMRouter.call", new=AsyncMock(return_value=_mock_llm_draft_response())),
        ):
            r_gen = await mi_router.process_followup_draft(
                mi_router.FollowupDraftRequest(instance_id=str(inst2.id)),
                db=db2,
                current_user=user2,
            )
            r_disc = await mi_router.action_followup_draft(
                draft_id=r_gen.draft.approval_id,
                req=mi_router.FollowupDraftActionRequest(action="discard", notes="Not needed"),
                db=db2,
                current_user=user2,
            )
            assert r_disc.status == "discarded"
            assert r_disc.sent is False

    async with factory() as verify_db2:
        assert len(
            (await verify_db2.execute(select(ExecutionReport).where(ExecutionReport.instance_id == inst2.id))).scalars().all()
        ) == 1
        assert len(
            (await verify_db2.execute(select(ReportJob).where(ReportJob.organization_id == org2.id))).scalars().all()
        ) == 1


@pytest.mark.asyncio
async def test_automatic_pipeline_preserved_and_enqueues_once(mi_sqlite_db):
    """
    Requirement 7:
    execute_full_meeting_intelligence_pipeline() continues to complete end-to-end,
    finalize once, call safe_enqueue_report_for_instance() once, and keep draft awaiting_review.
    """
    factory, _ = mi_sqlite_db
    async with factory() as db:
        org, inst, user_id = await _seed_org_and_mi_instance(
            db, status="capture_completed", with_nodes_2_to_4=False
        )
        user = _make_user(org.id, user_id)

        fake_extraction = mi_router.StructuredExtraction(
            summary="Auto pipeline alignment summary.",
            open_questions=[],
            commitments=[],
            suggested_actions=[],
            people=[mi_router.PersonExtraction(name="Elena Vance")],
        )

        with (
            patch("core.database.get_raw_session", side_effect=lambda: factory()),
            patch.object(
                mi_router,
                "extract_structured_intelligence",
                AsyncMock(return_value=(fake_extraction, "groq/openai/gpt-oss-20b", 0.001, 100, 40)),
            ),
            patch("api.routers.meeting_intelligence.LLMRouter.call", new=AsyncMock(return_value=_mock_llm_draft_response())),
            patch(
                "core.reporting.report_service.safe_enqueue_report_for_instance",
                wraps=__import__("core.reporting.report_service", fromlist=["safe_enqueue_report_for_instance"]).safe_enqueue_report_for_instance,
            ) as spy_enqueue,
        ):
            result = await mi_router.execute_full_meeting_intelligence_pipeline(
                instance_id=inst.id,
                org_uuid=org.id,
                db=db,
                current_user=user,
            )

            assert result["executed_nodes"] == ["n1", "n2", "n3", "n4", "n5a"]
            assert result["node5a"].status == "awaiting_review"
            assert spy_enqueue.await_count == 1

    async with factory() as verify_db:
        refreshed = await crud.get_workflow_instance(verify_db, str(inst.id))
        assert refreshed.status == "completed"
        assert refreshed.completed_at is not None
        assert refreshed.finalized_at is not None
        reports = (
            await verify_db.execute(select(ExecutionReport).where(ExecutionReport.instance_id == inst.id))
        ).scalars().all()
        jobs = (
            await verify_db.execute(select(ReportJob).where(ReportJob.organization_id == org.id))
        ).scalars().all()
        assert len(reports) == 1
        assert len(jobs) == 1


@pytest.mark.asyncio
async def test_qa_meeting_intelligence_run_excluded_from_aer(mi_sqlite_db):
    """QA/admin_qa Meeting Intelligence runs must finalize cleanly yet remain excluded from AER reports/jobs."""
    factory, _ = mi_sqlite_db
    async with factory() as db:
        org, inst, user_id = await _seed_org_and_mi_instance(
            db,
            status="processed",
            initiation_source="qa_test",
            with_nodes_2_to_4=True,
        )
        user = _make_user(org.id, user_id)

        with (
            patch("core.database.get_raw_session", side_effect=lambda: factory()),
            patch("api.routers.meeting_intelligence.LLMRouter.call", new=AsyncMock(return_value=_mock_llm_draft_response())),
        ):
            resp = await mi_router.process_followup_draft(
                mi_router.FollowupDraftRequest(instance_id=str(inst.id)),
                db=db,
                current_user=user,
            )
            assert resp.status == "awaiting_review"

    async with factory() as verify_db:
        refreshed = await crud.get_workflow_instance(verify_db, str(inst.id))
        assert refreshed.status == "completed"
        assert refreshed.finalized_at is not None
        assert (
            await verify_db.execute(select(ExecutionReport).where(ExecutionReport.instance_id == inst.id))
        ).scalars().all() == []
        assert (
            await verify_db.execute(select(ReportJob).where(ReportJob.organization_id == org.id))
        ).scalars().all() == []
