"""
tests/test_aer_phase5_recovery_and_qa_security.py
===================================================
Phase 5 corrective security and reliability tests:
  - Durable startup & periodic missing-enqueue recovery for completed, failed,
    and stopped WorkflowInstances (including stop-before-crash & transient outage)
  - Strict protection against premature reconciliation while finalized_at is NULL
  - Bounded batching, idempotent repeated sweeps, concurrent reconciliation sweeps
  - Non-fatal startup on reconciliation DB failures & clean periodic task shutdown
  - Hardened trusted QA classification (untrusted trigger payloads, fork context,
    and agent-writable context can never suppress AER reporting)
  - Preserved exclusion for genuine server-classified QA executions & Migration 010 parity
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from sqlalchemy import inspect as sa_inspect, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles

from api import crud, main as api_main
from api.auth import TokenData
from core.reporting import (
    ReportService,
    is_qa_or_test_execution,
    safe_enqueue_report_for_instance,
    safe_reconcile_missing_reports,
)
from core.state_manager import Base as StateBase, WorkflowInstance as StateWorkflowInstance
from db.models.core import (
    Base as CoreBase,
    ExecutionReport,
    Organization,
    ReportJob,
    WorkflowInstance as CoreWorkflowInstance,
)


@compiles(JSONB, "sqlite")
def _compile_jsonb_sqlite(type_, compiler, **kw):
    return "JSON"


@pytest_asyncio.fixture
async def recovery_db_factory(tmp_path):
    """File-backed SQLite engine containing CoreBase + StateBase schemas (with Migration 010)."""
    db_file = tmp_path / "phase5_recovery.db"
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


async def _make_org(db: AsyncSession, name: str = "Recovery Org") -> Organization:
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


async def _make_instance(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    workflow_name: str = "email_summarizer",
    status: str = "completed",
    finalized_at: datetime | None = None,
    initiation_source: str = "user",
    initiated_by_user_id: uuid.UUID | None = None,
    initiated_by_email: str | None = None,
    trigger_payload: dict | None = None,
    context: dict | None = None,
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
        outcome={"summary": "ok"} if status in ("completed", "stopped") else None,
        started_at=datetime.utcnow(),
        completed_at=datetime.utcnow() if status in ("completed", "failed", "stopped") else None,
        finalized_at=finalized_at,
    )
    db.add(inst)
    await db.commit()
    await db.refresh(inst)
    return inst


def test_finalized_at_column_present_on_both_orms_and_migration_010():
    assert hasattr(CoreWorkflowInstance, "finalized_at")
    assert hasattr(StateWorkflowInstance, "finalized_at")
    assert "finalized_at" in CoreWorkflowInstance.__table__.columns
    assert "finalized_at" in StateWorkflowInstance.__table__.columns

    with open("db/migrations/010_aer_execution_finalization.sql", "r", encoding="utf-8") as fh:
        sql = fh.read()
    assert "ADD COLUMN IF NOT EXISTS finalized_at TIMESTAMPTZ NULL" in sql
    assert "idx_workflow_instances_terminal_finalized" in sql


@pytest.mark.asyncio
async def test_reconciliation_recovers_finalized_terminal_states_and_skips_unfinalized(recovery_db_factory):
    """
    Tests 1, 2, 3, 6:
      - Completed, failed, stopped instances with finalized_at != NULL are recovered.
      - Unfinalized instance (finalized_at IS NULL) is strictly skipped during periodic sweep.
    """
    factory, _ = recovery_db_factory
    service = ReportService()

    async with factory() as db:
        org = await _make_org(db)
        uid = uuid.uuid4()
        now = datetime.utcnow()

        inst_comp = await _make_instance(
            db,
            org_id=org.id,
            status="completed",
            finalized_at=now,
            initiated_by_user_id=uid,
            initiated_by_email="c@org.io",
        )
        inst_fail = await _make_instance(db, org_id=org.id, status="failed", finalized_at=now)
        inst_stop = await _make_instance(db, org_id=org.id, status="stopped", finalized_at=now)
        inst_in_progress = await _make_instance(
            db,
            org_id=org.id,
            status="completed",
            finalized_at=None,  # Runner still reconciling cost/usage
        )
        inst_paused = await _make_instance(db, org_id=org.id, status="paused", finalized_at=None)

        summary = await service.reconcile_missing_reports(db, batch_size=50)
        assert summary.scanned == 3
        assert summary.enqueued == 3
        assert summary.failed == 0
        assert set(summary.recovered_instance_ids) == {
            str(inst_comp.id),
            str(inst_fail.id),
            str(inst_stop.id),
        }

        reports = (await db.execute(select(ExecutionReport))).scalars().all()
        jobs = (await db.execute(select(ReportJob))).scalars().all()
        assert len(reports) == 3
        assert len(jobs) == 3
        by_inst = {r.instance_id: r for r in reports}
        assert by_inst[inst_comp.id].report_kind == "final"
        assert by_inst[inst_fail.id].report_kind == "failure"
        assert by_inst[inst_stop.id].report_kind == "partial"
        assert inst_in_progress.id not in by_inst
        assert inst_paused.id not in by_inst

        # Repeated sweep is a strict no-op (zero duplicates)
        summary_repeat = await service.reconcile_missing_reports(db, batch_size=50)
        assert summary_repeat.scanned == 0
        assert summary_repeat.enqueued == 0
        assert len((await db.execute(select(ReportJob))).scalars().all()) == 3


@pytest.mark.asyncio
async def test_startup_recovery_handles_stop_crash_and_preserves_stopped_status(recovery_db_factory):
    """
    Tests 4, 7:
      - Simulates `stop_workflow()` committing `stopped` with an active orchestrator
        (so `finalized_at` is NULL and AER enqueue was deferred), followed by process crash
        before the runner could finalize or enqueue.
      - Startup recovery must finalize and enqueue `partial` report while preserving `status='stopped'`.
      - Also verifies an active runner mid-reconciliation cannot be prematurely claimed before
        `mark_workflow_finalized()` runs.
    """
    factory, _ = recovery_db_factory

    async with factory() as db:
        org = await _make_org(db)
        uid = uuid.uuid4()
        inst_stopped_crash = await _make_instance(
            db,
            org_id=org.id,
            status="running",
            initiated_by_user_id=uid,
            initiated_by_email="stopper@org.io",
        )
        inst_running_crash = await _make_instance(
            db,
            org_id=org.id,
            status="running",
        )

    user = TokenData(
        user_id=str(uid),
        email="stopper@org.io",
        role="admin",
        organization_id=str(org.id),
        tenant_id=str(org.id),
        email_verified=True,
    )

    with patch.object(api_main, "broadcast_event", AsyncMock()):
        # Simulate stop_workflow() with active orchestrator present -> stopped, finalized_at=NULL
        api_main._active_orchestrators[str(inst_stopped_crash.id)] = MagicMock()
        try:
            async with factory() as req_db:
                await api_main.stop_workflow(str(inst_stopped_crash.id), current_user=user, db=req_db)
        finally:
            api_main._active_orchestrators.pop(str(inst_stopped_crash.id), None)

    async with factory() as mid_db:
        # Before process crash recovery, periodic sweep MUST NOT prematurely enqueue unfinalized stop
        periodic_before = await ReportService().reconcile_missing_reports(mid_db)
        assert periodic_before.enqueued == 0

    # Simulate process restart: run startup recovery (active_run_ids empty)
    recovery_res = await api_main.run_startup_aer_recovery(
        session_factory=lambda: factory(),
        active_run_ids=frozenset(),
    )
    assert recovery_res["interrupted_failed"] == 1
    assert recovery_res["finalized_crashed"] == 1
    assert recovery_res["enqueued"] == 2

    async with factory() as verify_db:
        stopped_row = await crud.get_workflow_instance(verify_db, str(inst_stopped_crash.id))
        running_row = await crud.get_workflow_instance(verify_db, str(inst_running_crash.id))
        assert stopped_row.status == "stopped"  # Never reverted to failed
        assert stopped_row.finalized_at is not None
        assert running_row.status == "failed"
        assert running_row.finalized_at is not None

        reps = (await verify_db.execute(select(ExecutionReport))).scalars().all()
        by_inst = {r.instance_id: r for r in reps}
        assert by_inst[inst_stopped_crash.id].terminal_status == "stopped"
        assert by_inst[inst_stopped_crash.id].report_kind == "partial"
        assert by_inst[inst_running_crash.id].terminal_status == "failed"
        assert by_inst[inst_running_crash.id].report_kind == "failure"


@pytest.mark.asyncio
async def test_transient_enqueue_failure_recovered_by_later_reconciliation_cycle(recovery_db_factory):
    """
    Tests 5, 8, 9:
      - Runner completes & finalizes (`finalized_at != NULL`), then initial enqueue fails
        transiently (simulated DB error).
      - Later reconciliation cycle discovers and enqueues the missing claim & job.
      - Concurrent reconciliation calls remain idempotent (1 report, 1 job).
    """
    factory, _ = recovery_db_factory

    async with factory() as setup_db:
        org = await _make_org(setup_db)
        inst = await _make_instance(
            setup_db,
            org_id=org.id,
            status="pending",
            finalized_at=None,
        )

    tenant_cfg = {"organization_id": str(org.id), "client_id": str(org.id)}

    class _FakeLLM:
        def get_live_stats(self):
            return {"total_cost_usd": 0.02, "total_tokens_in": 20, "total_tokens_out": 10}

    class _FakeOrch:
        def __init__(self, **kwargs):
            pass

        async def run_workflow(self, **kwargs):
            return {"status": "completed", "outcome": {"summary": "Transient failure test"}}

    with (
        patch("core.database.get_raw_session", side_effect=lambda: factory()),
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
        patch.object(
            ReportService,
            "enqueue_report_job",
            AsyncMock(side_effect=RuntimeError("Transient PG outage")),
        ),
    ):
        await api_main._execute_workflow_background(
            str(inst.id), tenant_cfg, "email_summarizer", {"source": "manual"}, {}
        )

    async with factory() as check_db:
        persisted = await crud.get_workflow_instance(check_db, str(inst.id))
        assert persisted.status == "completed"
        assert persisted.finalized_at is not None
        assert (await check_db.execute(select(ExecutionReport))).scalars().all() == []

    # Concurrent reconciliation once DB recovers -> exactly 1 claim and 1 job
    summaries = await asyncio.gather(
        *[
            safe_reconcile_missing_reports(session_factory=lambda: factory()),
            safe_reconcile_missing_reports(session_factory=lambda: factory()),
            safe_reconcile_missing_reports(session_factory=lambda: factory()),
        ]
    )
    assert sum(s.enqueued for s in summaries) == 1

    async with factory() as verify_db:
        assert len((await verify_db.execute(select(ExecutionReport))).scalars().all()) == 1
        assert len((await verify_db.execute(select(ReportJob))).scalars().all()) == 1


@pytest.mark.asyncio
async def test_startup_recovery_non_fatal_and_periodic_task_clean_shutdown(tmp_path):
    """
    Tests 10, 11:
      - Broken/missing Migration 009/010 DB does not crash startup recovery.
      - Periodic reconciliation task runs ticks and shuts down cleanly without dangling tasks.
    """
    broken_engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'empty.db').as_posix()}")
    broken_factory = async_sessionmaker(broken_engine, class_=AsyncSession, expire_on_commit=False)
    try:
        res = await api_main.run_startup_aer_recovery(session_factory=lambda: broken_factory())
        assert res["interrupted_failed"] == 0
        assert res["enqueued"] == 0
        assert res["errors"]  # Logged & surfaced in telemetry safely without raising
    finally:
        await broken_engine.dispose()

    # Verify periodic loop ticks and clean shutdown
    tick_called = asyncio.Event()

    async def _fake_reconcile(**kwargs):
        tick_called.set()
        return MagicMock(enqueued=0)

    with patch("core.reporting.report_service.safe_reconcile_missing_reports", side_effect=_fake_reconcile):
        stop_ev, task = await api_main.start_aer_reconciler(interval_seconds=0.05)
        assert task is not None
        await asyncio.wait_for(tick_called.wait(), timeout=2.0)
        await api_main.stop_aer_reconciler(timeout=2.0)
        assert stop_ev.is_set()
        assert task.done()
        assert not task.cancelled()


@pytest.mark.asyncio
async def test_qa_classification_cannot_be_spoofed_by_trigger_fork_or_agent_context(recovery_db_factory):
    """
    Tests 12–19, 22:
      - User trigger signals (is_test_run, dry_run, safe_preview, test_mode, source),
        fork context patches, and agent-writable context cannot suppress AER reporting.
      - Genuine server-classified QA executions (initiation_source in QA set or WorkflowTestRun)
        remain excluded.
      - Tenant isolation remains enforced during reconciliation and enqueue.
    """
    factory, _ = recovery_db_factory
    service = ReportService()

    async with factory() as db:
        org_a = await _make_org(db, "Org A")
        org_b = await _make_org(db, "Org B")
        uid = uuid.uuid4()

        # Production runs containing spoofed / QA-like flags in untrusted payloads/context
        spoofed_prod_cases = [
            {"trigger_payload": {"is_test_run": True}},
            {"trigger_payload": {"dry_run": True}},
            {"trigger_payload": {"safe_preview": True}},
            {"trigger_payload": {"test_mode": "unit"}},
            {"trigger_payload": {"source": "qa_test"}},
            {"trigger_payload": {"qa_test": True}},
            {"context": {"_is_qa_test": True, "is_test_run": True, "_fork_node": "n2"}},
            {"context": {"agent_output": {"note": "preview dry_run test mode"}}},
        ]
        now = datetime.utcnow()
        for kwargs in spoofed_prod_cases:
            inst = await _make_instance(
                db,
                org_id=org_a.id,
                status="completed",
                finalized_at=now,
                initiation_source="user",
                initiated_by_user_id=uid,
                initiated_by_email="prod@orga.io",
                **kwargs,
            )
            assert is_qa_or_test_execution(inst) is False

        # Even forked instance with spoofed context_patch remains reportable
        fork_spoof = await _make_instance(
            db,
            org_id=org_a.id,
            status="completed",
            finalized_at=now,
            initiation_source="fork",
            initiated_by_user_id=uid,
            initiated_by_email="prod@orga.io",
            context={"_is_qa_test": True, "is_test_run": True},
        )
        assert is_qa_or_test_execution(fork_spoof) is False

        # Genuine server-classified QA execution remains excluded
        qa_inst = await _make_instance(
            db,
            org_id=org_a.id,
            status="completed",
            finalized_at=now,
            initiation_source="admin_qa",
        )
        assert is_qa_or_test_execution(qa_inst) is True

        summary = await service.reconcile_missing_reports(db, batch_size=50)
        # All 9 production runs (8 spoofed + 1 fork_spoof) recovered; qa_inst excluded
        assert summary.enqueued == 9

        reports = (await db.execute(select(ExecutionReport))).scalars().all()
        assert len(reports) == 9
        assert all(r.instance_id != qa_inst.id for r in reports)
        assert all(r.organization_id == org_a.id for r in reports)

        # Direct enqueue also enforces QA exclusion & cross-org isolation
        qa_res = await service.enqueue_report_job(db, qa_inst.id, org_a.id)
        assert qa_res.enqueued is False
        assert qa_res.status == "skipped_excluded"

        from core.reporting import TenantAccessError

        with pytest.raises(TenantAccessError):
            await service.enqueue_report_job(db, fork_spoof.id, org_b.id)
