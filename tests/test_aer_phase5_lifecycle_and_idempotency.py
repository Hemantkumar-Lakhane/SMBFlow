"""
tests/test_aer_phase5_lifecycle_and_idempotency.py
===================================================
Phase 5 tests covering workflow lifecycle integration, stop-workflow race
mitigation, idempotent PostgreSQL/SQLite ON CONFLICT outbox claiming,
Meeting Intelligence / Product Launch integration boundaries, QA exclusion,
and strict failure isolation.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles

from api import crud, main as api_main
from api.auth import TokenData
from api.routers import meeting_intelligence as mi_router
from api.routers import product_launch as pl_router
from core.reporting import (
    REPORTABLE_TERMINAL_STATUSES,
    ReportService,
    TenantAccessError,
    is_qa_or_test_execution,
    safe_enqueue_report_for_instance,
)
from core.state_manager import Base as StateBase
from db.models.core import (
    AgentRunRecord,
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
async def async_session_factory(tmp_path):
    """File-backed SQLite async engine supporting isolated concurrent sessions."""
    db_file = tmp_path / "phase5_aer.db"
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


async def _seed_org(
    db: AsyncSession,
    *,
    name: str = "Phase 5 Org",
) -> Organization:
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
    initiation_source: str = "user",
    initiated_by_user_id: uuid.UUID | None = None,
    initiated_by_email: str | None = None,
    trigger_payload: dict | None = None,
    context: dict | None = None,
    outcome: dict | None = None,
    parent_instance_id: uuid.UUID | None = None,
) -> WorkflowInstance:
    inst = WorkflowInstance(
        id=uuid.uuid4(),
        organization_id=org_id,
        workflow_name=workflow_name,
        status=status,
        initiated_by_user_id=initiated_by_user_id,
        initiated_by_email=initiated_by_email,
        initiation_source=initiation_source,
        trigger_payload=trigger_payload or {},
        context=context or {},
        outcome=outcome or {},
        parent_instance_id=parent_instance_id,
        started_at=datetime.utcnow(),
        completed_at=datetime.utcnow() if status in REPORTABLE_TERMINAL_STATUSES else None,
    )
    db.add(inst)
    await db.commit()
    await db.refresh(inst)
    return inst


@pytest.mark.asyncio
async def test_enqueue_report_job_states_metadata_and_tenant_scoping(async_session_factory):
    factory, _ = async_session_factory
    service = ReportService()

    async with factory() as db:
        org_a = await _seed_org(db, name="Org Alpha")
        org_b = await _seed_org(db, name="Org Beta")
        uid = uuid.uuid4()

        inst_done = await _seed_instance(
            db,
            org_id=org_a.id,
            workflow_name="Meeting Intelligence & Follow-up",
            status="completed",
            initiation_source="user",
            initiated_by_user_id=uid,
            initiated_by_email="owner@alpha.io",
            outcome={"summary": "Agreed Q4 deliverables", "epi_path": "evidence/run1.epi"},
        )
        res_done = await service.enqueue_report_job(db, inst_done.id, org_a.id)
        assert res_done.enqueued is True
        assert res_done.status == "enqueued"
        assert res_done.workflow_key == "meeting_intelligence_followup"
        assert res_done.report_kind == "final"
        assert res_done.terminal_status == "completed"

        rep_done = (
            await db.execute(select(ExecutionReport).where(ExecutionReport.id == uuid.UUID(res_done.report_id)))
        ).scalar_one()
        job_done = (
            await db.execute(select(ReportJob).where(ReportJob.id == uuid.UUID(res_done.job_id)))
        ).scalar_one()
        assert rep_done.template_id == "meeting_intelligence"
        assert rep_done.recipient_email == "owner@alpha.io"
        assert rep_done.generation_status == "pending"
        assert rep_done.delivery_status == "pending"
        assert rep_done.epi_artifact_path == "evidence/run1.epi"
        assert job_done.status == "queued"
        assert job_done.job_type == "generate_and_deliver"
        assert job_done.report_id == rep_done.id

        # Failed & stopped map to failure / partial
        inst_fail = await _seed_instance(db, org_id=org_a.id, workflow_name="email_summarizer", status="failed")
        res_fail = await service.enqueue_report_job(db, inst_fail.id, org_a.id)
        assert res_fail.enqueued is True
        assert res_fail.report_kind == "failure"

        inst_stop = await _seed_instance(db, org_id=org_a.id, workflow_name="email_summarizer", status="stopped")
        res_stop = await service.enqueue_report_job(db, inst_stop.id, org_a.id)
        assert res_stop.enqueued is True
        assert res_stop.report_kind == "partial"

        # Intermediate & suspended states never enqueue
        for non_term in ("paused", "escalated", "pending_a2a", "running", "pending", "capture_completed", "processed"):
            inst_mid = await _seed_instance(db, org_id=org_a.id, workflow_name="email_summarizer", status=non_term)
            res_mid = await service.enqueue_report_job(db, inst_mid.id, org_a.id)
            assert res_mid.enqueued is False
            assert res_mid.status == "skipped_non_terminal"

        # Cross-tenant isolation strictly enforced
        with pytest.raises(TenantAccessError):
            await service.enqueue_report_job(db, inst_done.id, org_b.id)
        with pytest.raises(TenantAccessError):
            await service.enqueue_report_job(db, inst_done.id, None)


@pytest.mark.asyncio
async def test_idempotent_concurrent_enqueue_creates_at_most_one_claim_and_job(async_session_factory):
    factory, _ = async_session_factory
    service = ReportService()

    async with factory() as db:
        org = await _seed_org(db)
        inst = await _seed_instance(db, org_id=org.id, workflow_name="email_summarizer", status="completed")

    async def _worker_enqueue():
        async with factory() as sess:
            return await service.enqueue_report_job(sess, inst.id, org.id, terminal_status="completed")

    results = await asyncio.gather(*[_worker_enqueue() for _ in range(5)])
    enqueued_count = sum(1 for r in results if r.enqueued)
    already_count = sum(1 for r in results if r.status == "already_claimed")
    assert enqueued_count == 1
    assert already_count == 4

    async with factory() as verify_db:
        reports = (
            await verify_db.execute(select(ExecutionReport).where(ExecutionReport.instance_id == inst.id))
        ).scalars().all()
        jobs = (
            await verify_db.execute(select(ReportJob).where(ReportJob.organization_id == org.id))
        ).scalars().all()
        assert len(reports) == 1
        assert len(jobs) == 1

        # Explicit new report_cycle creates a distinct claim & job
        res_c2 = await service.enqueue_report_job(verify_db, inst.id, org.id, report_cycle=2)
        assert res_c2.enqueued is True
        assert res_c2.report_cycle == 2
        reports_after = (
            await verify_db.execute(select(ExecutionReport).where(ExecutionReport.instance_id == inst.id))
        ).scalars().all()
        assert len(reports_after) == 2


@pytest.mark.asyncio
async def test_qa_and_test_executions_are_excluded(async_session_factory):
    factory, _ = async_session_factory
    service = ReportService()

    async with factory() as db:
        org = await _seed_org(db)
        assert is_qa_or_test_execution(SimpleNamespace(triggered_by="admin_qa")) is True
        qa_variants = [
            {"initiation_source": "qa", "trigger_payload": {}},
            {"initiation_source": "qa_test", "trigger_payload": {}},
            {"initiation_source": "admin_qa", "trigger_payload": {}},
            {"initiation_source": "workflow_test", "trigger_payload": {}},
            {"initiation_source": "test_run", "trigger_payload": {}},
        ]
        for idx, kwargs in enumerate(qa_variants):
            inst = await _seed_instance(db, org_id=org.id, status="completed", **kwargs)
            assert is_qa_or_test_execution(inst) is True
            res = await service.enqueue_report_job(db, inst.id, org.id)
            assert res.enqueued is False
            assert res.status == "skipped_excluded", f"Variant {idx} unexpectedly enqueued"

        reports = (await db.execute(select(ExecutionReport))).scalars().all()
        jobs = (await db.execute(select(ReportJob))).scalars().all()
        assert reports == []
        assert jobs == []


@pytest.mark.asyncio
async def test_standard_dag_runners_enqueue_on_terminal_and_skip_suspensions(async_session_factory):
    factory, _ = async_session_factory

    async with factory() as setup_db:
        org = await _seed_org(setup_db)
        uid = uuid.uuid4()
        inst_complete = await _seed_instance(
            setup_db,
            org_id=org.id,
            workflow_name="email_summarizer",
            status="pending",
            initiation_source="user",
            initiated_by_user_id=uid,
            initiated_by_email="alice@company.com",
        )
        inst_escalated = await _seed_instance(
            setup_db,
            org_id=org.id,
            workflow_name="email_summarizer",
            status="pending",
        )
        inst_parent = await _seed_instance(
            setup_db,
            org_id=org.id,
            workflow_name="email_summarizer",
            status="escalated",
            context={"step1": {"ok": True}},
        )
        inst_fork = await _seed_instance(
            setup_db,
            org_id=org.id,
            workflow_name="email_summarizer",
            status="pending",
            initiation_source="fork",
            initiated_by_user_id=uid,
            initiated_by_email="forker@company.com",
            parent_instance_id=inst_parent.id,
        )

    tenant_cfg = {"organization_id": str(org.id), "client_id": str(org.id)}

    class _FakeLLM:
        def get_live_stats(self):
            return {"total_cost_usd": 0.0, "total_tokens_in": 10, "total_tokens_out": 5}

    class _FakeOrch:
        def __init__(self, **kwargs):
            self.cb = kwargs.get("agent_run_callback")

        async def run_workflow(self, **kwargs):
            if kwargs["instance_id"] == str(inst_complete.id):
                # Node-level callback should never enqueue AER reports
                await self.cb(
                    kwargs["instance_id"],
                    {"node_id": "n1", "status": "success", "cost_usd": 0.01, "tokens_in": 5, "tokens_out": 5},
                )
                return {"status": "completed", "outcome": {"summary": "Inbox triaged"}}
            return {"status": "escalated", "outcome": {}}

        async def resume_workflow(self, **kwargs):
            return {"status": "completed", "outcome": {"summary": "Resumed and finished"}}

        async def fork_workflow(self, **kwargs):
            return {"status": "completed", "outcome": {"summary": "Fork completed"}}

    async def _get_raw_session_for_test():
        return factory()

    with (
        patch("core.database.get_raw_session", side_effect=_get_raw_session_for_test),
        patch("core.llm_router.LLMRouter", return_value=_FakeLLM()),
        patch("integrations.tool_registry_builder.build_registry", return_value=MagicMock()),
        patch("integrations.tool_registry_builder.register_google_mcp_tools", AsyncMock()),
        patch("core.rag_engine.RAGEngine", return_value=MagicMock()),
        patch("epi.epi_manager.EPIManager", return_value=MagicMock()),
        patch("core.orchestrator.WorkflowOrchestrator", side_effect=lambda **kw: _FakeOrch(**kw)),
        patch.object(api_main, "broadcast_event", AsyncMock()),
        patch.object(api_main, "_write_evidence_summary", AsyncMock()),
        patch.object(api_main, "_load_stored_credentials_for_workflow", AsyncMock(return_value={})),
        patch.object(crud, "record_usage", AsyncMock()),
    ):
        # 1. Completed standard run -> enqueues 1 report job
        await api_main._execute_workflow_background(
            str(inst_complete.id), tenant_cfg, "email_summarizer", {"source": "manual"}, {}
        )
        # 2. Suspended/escalated run -> persists escalated via simulate, skips AER enqueue
        async with factory() as esc_db:
            await crud.update_workflow_status(esc_db, str(inst_escalated.id), "escalated")
        await api_main._execute_workflow_background(
            str(inst_escalated.id), tenant_cfg, "email_summarizer", {"source": "manual"}, {}
        )
        # 3. Resumed run -> enqueues 1 comprehensive report on completion
        await api_main._resume_workflow_background(
            str(inst_parent.id), tenant_cfg, {"escalation_decision": {"action": "approve"}}
        )
        # 4. Forked run -> enqueues separate report ONLY for new_run_id (inst_fork), not parent duplicate
        await api_main._fork_workflow_background(
            str(inst_fork.id), str(inst_parent.id), tenant_cfg, "email_summarizer", "n2", {}
        )

    async with factory() as check_db:
        reports = (await check_db.execute(select(ExecutionReport))).scalars().all()
        by_inst = {r.instance_id: r for r in reports}

        assert inst_complete.id in by_inst
        assert by_inst[inst_complete.id].terminal_status == "completed"
        assert inst_escalated.id not in by_inst
        assert inst_parent.id in by_inst
        assert inst_fork.id in by_inst
        assert by_inst[inst_fork.id].initiated_by_email == "forker@company.com"

        jobs = (await check_db.execute(select(ReportJob))).scalars().all()
        assert len(jobs) == 3  # inst_complete, inst_parent (resumed), inst_fork


@pytest.mark.asyncio
async def test_stop_workflow_race_prevents_duplicate_report_jobs(async_session_factory):
    factory, _ = async_session_factory

    async with factory() as db:
        org = await _seed_org(db)
        inst_active = await _seed_instance(db, org_id=org.id, workflow_name="email_summarizer", status="running")
        inst_paused = await _seed_instance(db, org_id=org.id, workflow_name="email_summarizer", status="paused")

    user = TokenData(
        user_id=str(uuid.uuid4()),
        email="ops@company.com",
        role="admin",
        organization_id=str(org.id),
        tenant_id=str(org.id),
        email_verified=True,
    )
    fake_orch = MagicMock()

    async def _get_raw_session_for_test():
        return factory()

    with (
        patch("core.database.get_raw_session", side_effect=_get_raw_session_for_test),
        patch.object(api_main, "broadcast_event", AsyncMock()),
    ):
        # Case A: Active orchestrator in _active_orchestrators -> stop_workflow defers AER enqueue to runner
        api_main._active_orchestrators[str(inst_active.id)] = fake_orch
        try:
            async with factory() as req_db:
                await api_main.stop_workflow(str(inst_active.id), current_user=user, db=req_db)
        finally:
            api_main._active_orchestrators.pop(str(inst_active.id), None)

        async with factory() as check_db:
            assert (
                await check_db.execute(select(ReportJob).where(ExecutionReport.instance_id == inst_active.id).join(ExecutionReport))
            ).scalars().all() == []

        # Runner finishes unwinding and calls AER enqueue -> creates exactly 1 partial job
        await api_main._enqueue_aer_safely(
            run_id=str(inst_active.id),
            terminal_status="stopped",
            organization_id=str(org.id),
        )
        # Cross-worker duplicate enqueue attempt -> zero duplicate jobs
        await api_main._enqueue_aer_safely(
            run_id=str(inst_active.id),
            terminal_status="stopped",
            organization_id=str(org.id),
        )

        # Case B: No active orchestrator (paused/orphaned) -> stop_workflow immediately enqueues 1 job
        async with factory() as req_db2:
            await api_main.stop_workflow(str(inst_paused.id), current_user=user, db=req_db2)

    async with factory() as verify_db:
        rep_a = (
            await verify_db.execute(select(ExecutionReport).where(ExecutionReport.instance_id == inst_active.id))
        ).scalars().all()
        rep_b = (
            await verify_db.execute(select(ExecutionReport).where(ExecutionReport.instance_id == inst_paused.id))
        ).scalars().all()
        jobs_all = (await verify_db.execute(select(ReportJob))).scalars().all()
        assert len(rep_a) == 1 and rep_a[0].report_kind == "partial"
        assert len(rep_b) == 1 and rep_b[0].report_kind == "partial"
        assert len(jobs_all) == 2


@pytest.mark.asyncio
async def test_failure_isolation_never_rolls_back_workflow_completion(async_session_factory):
    factory, _ = async_session_factory

    async with factory() as setup_db:
        org = await _seed_org(setup_db)
        inst = await _seed_instance(setup_db, org_id=org.id, workflow_name="email_summarizer", status="pending")

    tenant_cfg = {"organization_id": str(org.id), "client_id": str(org.id)}

    class _FakeLLM:
        def get_live_stats(self):
            return {"total_cost_usd": 0.0, "total_tokens_in": 0, "total_tokens_out": 0}

    class _FakeOrch:
        def __init__(self, **kwargs):
            pass

        async def run_workflow(self, **kwargs):
            return {"status": "completed", "outcome": {"ok": True}}

    async def _get_raw_session_for_test():
        return factory()

    broadcast_mock = AsyncMock()
    with (
        patch("core.database.get_raw_session", side_effect=_get_raw_session_for_test),
        patch("core.llm_router.LLMRouter", return_value=_FakeLLM()),
        patch("integrations.tool_registry_builder.build_registry", return_value=MagicMock()),
        patch("integrations.tool_registry_builder.register_google_mcp_tools", AsyncMock()),
        patch("core.rag_engine.RAGEngine", return_value=MagicMock()),
        patch("epi.epi_manager.EPIManager", return_value=MagicMock()),
        patch("core.orchestrator.WorkflowOrchestrator", side_effect=lambda **kw: _FakeOrch(**kw)),
        patch.object(api_main, "broadcast_event", broadcast_mock),
        patch.object(api_main, "_write_evidence_summary", AsyncMock()),
        patch.object(api_main, "_load_stored_credentials_for_workflow", AsyncMock(return_value={})),
        patch.object(crud, "record_usage", AsyncMock()),
        patch.object(ReportService, "enqueue_report_job", AsyncMock(side_effect=RuntimeError("Migration 009 missing"))),
    ):
        await api_main._execute_workflow_background(
            str(inst.id), tenant_cfg, "email_summarizer", {"source": "manual"}, {}
        )

    async with factory() as verify_db:
        persisted = await crud.get_workflow_instance(verify_db, str(inst.id))
        assert persisted.status == "completed"
    broadcast_mock.assert_awaited()

    # Direct safe_enqueue_report_for_instance also isolates exceptions cleanly
    with patch.object(ReportService, "enqueue_report_job", AsyncMock(side_effect=RuntimeError("Outbox DB unavailable"))):
        res = await safe_enqueue_report_for_instance(
            inst.id,
            org.id,
            terminal_status="completed",
            session_factory=lambda: factory(),
        )
        assert res is None


@pytest.mark.asyncio
async def test_meeting_intelligence_and_product_launch_boundaries(async_session_factory):
    factory, _ = async_session_factory

    async with factory() as db:
        org = await _seed_org(db)
        user_id = uuid.uuid4()
        user = TokenData(
            user_id=str(user_id),
            email="founder@org.io",
            full_name="Founder",
            role="admin",
            organization_id=str(org.id),
            tenant_id=str(org.id),
            email_verified=True,
        )

    async def _get_raw_session_for_test():
        return factory()

    fake_extract = SimpleNamespace(
        status="ok",
        meeting_code="abc-defg-hij",
        meeting_url="https://meet.google.com/abc-defg-hij",
        meeting_title="Q4 Launch Alignment",
        duration_formatted="30m",
        participants=["founder@org.io", "client@acme.com"],
        turns=[{"speaker": "Founder", "text": "We will send the SOW Friday."}],
        full_transcript="Founder: We will send the SOW Friday.",
        summary_preview="Q4 alignment",
    )
    fake_intel = SimpleNamespace(
        summary="Aligned on Q4 launch dates.",
        open_questions=["Confirm sandbox credentials"],
        commitments=[SimpleNamespace(owner="Us", commitment="Send SOW", due_date="Friday")],
        suggested_actions=[SimpleNamespace(action="Send SOW by Friday")],
    )

    fake_llm = MagicMock()
    fake_llm.call = AsyncMock(side_effect=RuntimeError("Offline test"))

    with (
        patch("core.database.get_raw_session", side_effect=_get_raw_session_for_test),
        patch.object(pl_router, "LLMRouter", return_value=fake_llm),
        patch.object(mi_router, "extract_google_meet_transcript", AsyncMock(return_value=fake_extract)),
        patch.object(mi_router, "extract_structured_intelligence", AsyncMock(return_value=(fake_intel, "gpt-4o", 0.01, 100, 50))),
    ):
        async with factory() as db:
            # 1. Intermediate capture_completed -> zero AER jobs
            cap_req = mi_router.ConversationCaptureRequest(
                input_mode="paste_transcript",
                contact_name="Alex Client",
                conversation_title="Intro Sync",
                conversation_type="Online Meeting",
                conversation_date="2026-12-18",
                transcript="Alex: Let's meet next week.",
            )
            await mi_router.capture_conversation(cap_req, db=db, current_user=user)
            assert (await db.execute(select(ReportJob))).scalars().all() == []

            # 2. Product Launch pending draft & escalated campaign -> zero AER jobs
            await pl_router.save_product_launch_draft(
                pl_router.SaveDraftRequest(brief_data={"productName": "SMBFlow", "shortDescription": "AI Ops"}),
                current_user=user,
                db=db,
            )
            await pl_router.create_product_launch_campaign(
                pl_router.CreateCampaignRequest(
                    brief_data={"productName": "SMBFlow", "shortDescription": "AI Ops", "platforms": ["LinkedIn"]}
                ),
                current_user=user,
                db=db,
            )
            assert (await db.execute(select(ReportJob))).scalars().all() == []

            # 3. End-to-end Meeting Intelligence run -> normalizes key & enqueues 1 job
            meet_req = mi_router.GoogleMeetExtractRequest(
                meet_url="https://meet.google.com/abc-defg-hij",
                raw_transcript="Founder: We will send the SOW Friday.",
            )
            resp = await mi_router.run_meeting_intelligence_from_meet(meet_req, db=db, current_user=user)
            assert resp["workflow_key"] == "meeting_intelligence_followup"
            mi_inst_id = uuid.UUID(resp["instance_id"])

        async with factory() as verify_db:
            rep = (
                await verify_db.execute(select(ExecutionReport).where(ExecutionReport.instance_id == mi_inst_id))
            ).scalar_one()
            jobs = (
                await verify_db.execute(select(ReportJob).where(ReportJob.report_id == rep.id))
            ).scalars().all()
            assert rep.workflow_key == "meeting_intelligence_followup"
            assert rep.template_id == "meeting_intelligence"
            assert rep.recipient_email == "founder@org.io"
            assert rep.report_kind == "final"
            assert len(jobs) == 1


@pytest.mark.asyncio
async def test_background_exception_and_mi_node2_failure_enqueue_failure_reports(async_session_factory):
    factory, _ = async_session_factory

    async with factory() as db:
        org = await _seed_org(db)
        user = TokenData(
            user_id=str(uuid.uuid4()),
            email="ops@org.io",
            full_name="Ops",
            role="admin",
            organization_id=str(org.id),
            tenant_id=str(org.id),
            email_verified=True,
        )
        inst_crash = await _seed_instance(
            db,
            org_id=org.id,
            workflow_name="email_summarizer",
            status="pending",
            initiated_by_user_id=uuid.UUID(user.user_id),
            initiated_by_email="ops@org.io",
        )
        inst_mi_ok = await _seed_instance(
            db,
            org_id=org.id,
            workflow_name="meeting_intelligence_followup",
            status="capture_completed",
            trigger_payload={"input_mode": "text", "transcript_text": "Alice: Ship by Friday."},
        )
        inst_mi_fail = await _seed_instance(
            db,
            org_id=org.id,
            workflow_name="meeting_intelligence_followup",
            status="capture_completed",
            trigger_payload={"input_mode": "audio", "recording_info": {}},
        )

    tenant_cfg = {"organization_id": str(org.id), "client_id": str(org.id)}

    async def _get_raw_session_for_test():
        return factory()

    class _CrashingOrch:
        def __init__(self, **kwargs):
            pass

        async def run_workflow(self, **kwargs):
            raise RuntimeError("Boom during DAG node")

    fake_extraction = mi_router.StructuredExtraction(
        summary="Ship by Friday",
        open_questions=[],
        commitments=[],
        suggested_actions=[],
        people=[],
    )

    with (
        patch("core.database.get_raw_session", side_effect=_get_raw_session_for_test),
        patch("core.llm_router.LLMRouter", return_value=MagicMock()),
        patch("integrations.tool_registry_builder.build_registry", return_value=MagicMock()),
        patch("integrations.tool_registry_builder.register_google_mcp_tools", AsyncMock()),
        patch("core.rag_engine.RAGEngine", return_value=MagicMock()),
        patch("epi.epi_manager.EPIManager", return_value=MagicMock()),
        patch("core.orchestrator.WorkflowOrchestrator", side_effect=lambda **kw: _CrashingOrch(**kw)),
        patch.object(api_main, "broadcast_event", AsyncMock()),
        patch.object(api_main, "_load_stored_credentials_for_workflow", AsyncMock(return_value={})),
        patch.object(mi_router, "extract_structured_intelligence", AsyncMock(return_value=(fake_extraction, "gpt-4o", 0.01, 50, 20))),
    ):
        # 1. Background crash -> failed + 1 failure report job
        await api_main._execute_workflow_background(
            str(inst_crash.id), tenant_cfg, "email_summarizer", {"source": "manual"}, {}
        )

        # 2. MI Node 2 success ('processed' on WorkflowInstance) -> NOT terminal -> 0 report jobs
        async with factory() as db:
            ok_resp = await mi_router.process_conversation(
                mi_router.ProcessConversationRequest(instance_id=str(inst_mi_ok.id)),
                db=db,
                current_user=user,
            )
            assert ok_resp.status == "completed"

        # 3. MI Node 2 permanent failure (missing audio) -> failed + 1 failure report job
        async with factory() as db:
            with pytest.raises(Exception):
                await mi_router.process_conversation(
                    mi_router.ProcessConversationRequest(instance_id=str(inst_mi_fail.id)),
                    db=db,
                    current_user=user,
                )

    async with factory() as verify_db:
        rep_crash = (
            await verify_db.execute(select(ExecutionReport).where(ExecutionReport.instance_id == inst_crash.id))
        ).scalar_one()
        rep_mi_ok = (
            await verify_db.execute(select(ExecutionReport).where(ExecutionReport.instance_id == inst_mi_ok.id))
        ).scalar_one_or_none()
        inst_mi_ok_db = await crud.get_workflow_instance(verify_db, str(inst_mi_ok.id))
        rep_mi_fail = (
            await verify_db.execute(select(ExecutionReport).where(ExecutionReport.instance_id == inst_mi_fail.id))
        ).scalar_one()
        jobs = (await verify_db.execute(select(ReportJob))).scalars().all()

        assert rep_crash.report_kind == "failure"
        assert rep_crash.terminal_status == "failed"
        assert inst_mi_ok_db.status == "processed"
        assert rep_mi_ok is None
        assert rep_mi_fail.report_kind == "failure"
        assert rep_mi_fail.workflow_key == "meeting_intelligence_followup"
        assert len(jobs) == 2
