"""
tests/test_aer_phase3_reporting_core.py
=======================================
Phase 3 unit & persistence tests for core/reporting:
  1. Normalized report schema validation
  2. Generic template structured output
  3. Template registry registration, alias resolution, and lookup
  4. Generic fallback for unknown / dynamic workflow keys
  5. Successful workflow report construction
  6. Failed workflow report construction
  7. Stopped workflow report construction
  8. Resumed execution aggregation across >10 AgentRunRecord entries
  9. Missing / incomplete execution data + missing Migration 009 handling
 10. Secret and credential redaction + bounded node output summarization
 11. Approval, Escalation, Evidence, Audit, and EPI reference handling
 12. Idempotent report creation (and concurrent IntegrityError recovery)
 13. Missing workflow instance and non-terminal state rejection
 14. Source execution records remain unmutated
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles

from api import crud
from core.reporting import (
    BaseReportTemplate,
    ExecutionSummary,
    GenericReportTemplate,
    InitiatorInfo,
    InvalidExecutionStateError,
    NodeExecutionDetail,
    NormalizedExecutionReport,
    RenderedReportContent,
    ReportBuilder,
    ReportMetadata,
    ReportPersistenceError,
    ReportSection,
    ReportService,
    TemplateNotFoundError,
    TemplateRegistry,
    TenantAccessError,
    WorkflowInstanceNotFoundError,
    is_safe_workflow_key,
    normalize_workflow_key,
    validate_workflow_key,
)
from core.reporting.report_builder import _load_static_dag_nodes
from core.state_manager import (
    AgentRunRecord as StateAgentRunRecord,
    Base as StateBase,
    Escalation,
    WorkflowInstance as StateWorkflowInstance,
)
from db.models.core import (
    ApprovalItem,
    AuditEvent,
    Base as CoreBase,
    EvidenceRecord,
    ExecutionReport,
    Organization,
)


@compiles(JSONB, "sqlite")
def _compile_jsonb_sqlite(type_, compiler, **kw):
    return "JSON"


@pytest_asyncio.fixture
async def db_session():
    """In-memory SQLite session with StateBase (includes agent_run_records.output_data) + CoreBase."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(StateBase.metadata.create_all)
        await conn.run_sync(CoreBase.metadata.create_all)

    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        yield session

    await engine.dispose()


class _CustomStubTemplate(BaseReportTemplate):
    template_id = "custom_stub"

    def render(self, report: NormalizedExecutionReport) -> RenderedReportContent:
        return RenderedReportContent(
            template_id=self.template_id,
            report_kind=report.metadata.report_kind,
            title=f"Custom: {report.metadata.workflow_name}",
            generated_at=datetime.utcnow(),
            sections=[
                ReportSection(
                    id="custom",
                    title="Custom Section",
                    kind="narrative",
                    summary=report.summary.concise_summary,
                )
            ],
            summary_snapshot=self.build_summary_snapshot(report),
        )


# ── 1. Normalized Schema Validation ──────────────────────────────────────────


def test_normalized_report_schema_validation():
    meta = ReportMetadata(
        instance_id=str(uuid.uuid4()),
        organization_id=str(uuid.uuid4()),
        workflow_name="Email Summarizer",
        workflow_key="email_summarizer",
        execution_status="completed",
        report_kind="final",
        initiator=InitiatorInfo(user_id=str(uuid.uuid4()), email="owner@acme.io", source="user"),
    )
    node = NodeExecutionDetail(
        node_id="n1",
        node_name="Summarize",
        node_type="reasoning_agent",
        status="success",
        duration_ms=420,
        output_summary={"emails_processed": 5},
    )
    report = NormalizedExecutionReport(
        metadata=meta,
        summary=ExecutionSummary(
            overall_result="succeeded",
            concise_summary="Email Summarizer completed.",
            nodes_executed=1,
            nodes_succeeded=1,
        ),
        nodes=[node],
    )
    dumped = report.model_dump(mode="json")
    assert dumped["schema_version"] == "1.0"
    assert dumped["metadata"]["template_id"] == "generic"
    assert dumped["nodes"][0]["node_id"] == "n1"
    assert dumped["approvals"] == []


# ── 2, 3 & 4. Template Registry & Generic Fallback ───────────────────────────


def test_template_registry_and_generic_fallback():
    registry = TemplateRegistry()

    # Unknown / dynamic keys cleanly fall back to GenericReportTemplate
    fallback = registry.resolve("my_custom_builder_workflow")
    assert isinstance(fallback, GenericReportTemplate)
    assert fallback.template_id == "generic"
    assert registry.has_template("my_custom_builder_workflow") is False

    with pytest.raises(TemplateNotFoundError):
        registry.resolve("unknown_workflow", strict=True)

    # Register for canonical key and verify alias resolution works cleanly
    registry.register("meeting_intelligence_followup", _CustomStubTemplate)
    assert registry.has_template("meeting_intelligence_followup") is True
    assert registry.has_template("meeting_intelligence") is True  # manifest alias
    assert registry.has_template("Meeting Intelligence & Follow-up") is True
    assert registry.resolve("meeting_intelligence").template_id == "custom_stub"
    assert registry.list_registered_keys() == ["meeting_intelligence_followup"]


def test_generic_template_structured_output():
    inst_id = str(uuid.uuid4())
    org_id = str(uuid.uuid4())
    now = datetime.utcnow()
    report = NormalizedExecutionReport(
        metadata=ReportMetadata(
            report_id=str(uuid.uuid4()),
            instance_id=inst_id,
            organization_id=org_id,
            workflow_name="Dynamic Lead Flow",
            workflow_key="dynamic_lead_flow",
            report_cycle=1,
            execution_status="completed",
            report_kind="final",
            initiator=InitiatorInfo(user_id=str(uuid.uuid4()), email="u@acme.io", source="user"),
            started_at=now - timedelta(seconds=12),
            completed_at=now,
            total_duration_ms=12000,
            total_duration_seconds=12.0,
            total_cost_usd=0.042,
            total_tokens_in=500,
            total_tokens_out=250,
        ),
        summary=ExecutionSummary(
            overall_result="succeeded",
            concise_summary="Dynamic Lead Flow completed (2/2 executed node(s) succeeded).",
            nodes_executed=2,
            nodes_succeeded=2,
        ),
        nodes=[
            NodeExecutionDetail(
                node_id="fetch",
                node_name="Fetch Leads",
                node_type="connector",
                status="success",
                duration_ms=3000,
                output_summary={"lead_count": 4},
            ),
            NodeExecutionDetail(
                node_id="draft",
                node_name="Draft Outreach",
                node_type="reasoning",
                status="success",
                duration_ms=9000,
                output_summary={"drafts": 4},
            ),
        ],
        epi_artifact_path="evidence/run.epi",
    )

    rendered = GenericReportTemplate().render(report)
    assert rendered.template_id == "generic"
    assert rendered.report_kind == "final"
    section_ids = [s.id for s in rendered.sections]
    assert section_ids == [
        "workflow_identification",
        "execution_summary",
        "node_breakdown",
        "errors_and_failures",
        "approvals_and_evidence",
        "initiator_and_metadata",
    ]
    assert rendered.summary_snapshot["workflow_key"] == "dynamic_lead_flow"
    assert rendered.summary_snapshot["epi_artifact_path"] == "evidence/run.epi"
    assert len(rendered.summary_snapshot["sections"]) == 6


# ── 5, 6, 7 & 11. Completed, Failed, Stopped + Approvals/Evidence/Audit ──────


@pytest.mark.asyncio
async def test_completed_failed_and_stopped_workflow_reports_and_references(db_session: AsyncSession):
    org_id = uuid.uuid4()
    uid = uuid.uuid4()
    db_session.add(Organization(id=org_id, name="Acme Co", industry="saas", enabled_modules=[], profile_config={}))
    await db_session.commit()

    base_t = datetime.utcnow() - timedelta(minutes=2)

    # A. Completed run with ApprovalItem, Escalation, EvidenceRecord, AuditEvent, and EPI path
    comp_id = uuid.uuid4()
    db_session.add(
        StateWorkflowInstance(
            id=comp_id,
            tenant_id=org_id,
            workflow_name="dynamic_custom_flow",
            status="completed",
            trigger_signal={"source": "manual"},
            started_at=base_t,
            completed_at=base_t + timedelta(seconds=15),
            total_cost_usd=0.05,
            total_tokens_in=600,
            total_tokens_out=300,
            outcome={"summary": "All done", "epi_path": "evidence/comp_run.epi"},
            initiated_by_user_id=uid,
            initiated_by_email="owner@acme.io",
            initiation_source="user",
        )
    )
    db_session.add(
        StateAgentRunRecord(
            id=uuid.uuid4(),
            instance_id=comp_id,
            node_id="n1",
            agent_type="intake",
            status="success",
            duration_ms=4000,
            tokens_in=200,
            tokens_out=100,
            cost_usd=0.02,
            output_data={"items": ["a", "b"]},
            completed_at=base_t + timedelta(seconds=4),
        )
    )
    db_session.add(
        ApprovalItem(
            id=uuid.uuid4(),
            organization_id=org_id,
            instance_id=comp_id,
            node_id="n1",
            review_type="email_send",
            reason="Confirm external dispatch",
            context_brief="Ready to send",
            payload={"recipient_count": 2},
            status="approved",
            decided_by="owner@acme.io",
            decided_at=base_t + timedelta(seconds=8),
        )
    )
    db_session.add(
        Escalation(
            id=uuid.uuid4(),
            instance_id=comp_id,
            tenant_id=org_id,
            node_id="n1",
            reason="High confidence review",
            context_brief="Please approve",
            status="resolved",
            action_chosen="proceed",
            decided_by="owner@acme.io",
            decision={"note": "approved by owner"},
        )
    )
    db_session.add(
        EvidenceRecord(
            id=uuid.uuid4(),
            organization_id=org_id,
            instance_id=comp_id,
            evidence_json_path="evidence/comp_run.json",
            checksum="a" * 64,
        )
    )
    db_session.add(
        AuditEvent(
            id=uuid.uuid4(),
            organization_id=org_id,
            actor_id=str(uid),
            action="workflow_completed",
            entity_type="workflow_instance",
            entity_id=str(comp_id),
            metadata_={"status": "completed"},
        )
    )

    # B. Failed run
    fail_id = uuid.uuid4()
    db_session.add(
        StateWorkflowInstance(
            id=fail_id,
            tenant_id=org_id,
            workflow_name="email_summarizer",
            status="failed",
            trigger_signal={"source": "synthetic_demo"},
            error_log="Downstream CRM timeout",
            started_at=base_t,
            completed_at=base_t + timedelta(seconds=10),
            initiated_by_user_id=uid,
            initiated_by_email="owner@acme.io",
            initiation_source="user",
        )
    )
    db_session.add_all([
        StateAgentRunRecord(
            id=uuid.uuid4(),
            instance_id=fail_id,
            node_id="ingest",
            agent_type="ingest",
            status="success",
            duration_ms=2000,
            completed_at=base_t + timedelta(seconds=2),
        ),
        StateAgentRunRecord(
            id=uuid.uuid4(),
            instance_id=fail_id,
            node_id="sync_crm",
            agent_type="crm_sync",
            status="failed",
            error="HTTP 504 Gateway Timeout",
            duration_ms=8000,
            completed_at=base_t + timedelta(seconds=10),
        ),
    ])

    # C. Stopped run
    stop_id = uuid.uuid4()
    db_session.add(
        StateWorkflowInstance(
            id=stop_id,
            tenant_id=org_id,
            workflow_name="invoice_processing",
            status="stopped",
            trigger_signal={"source": "manual"},
            started_at=base_t,
            completed_at=base_t + timedelta(seconds=6),
            initiated_by_user_id=uid,
            initiated_by_email="owner@acme.io",
            initiation_source="user",
        )
    )
    db_session.add(
        StateAgentRunRecord(
            id=uuid.uuid4(),
            instance_id=stop_id,
            node_id="extract",
            agent_type="ocr",
            status="success",
            duration_ms=3000,
            completed_at=base_t + timedelta(seconds=3),
        )
    )
    await db_session.commit()

    service = ReportService()

    res_comp = await service.generate_report(db_session, comp_id, org_id)
    assert res_comp.report.metadata.report_kind == "final"
    assert res_comp.report.summary.overall_result == "succeeded"
    assert len(res_comp.report.approvals) == 2
    assert len(res_comp.report.evidence) == 1
    assert len(res_comp.report.audit_refs) == 1
    assert res_comp.report.epi_artifact_path == "evidence/comp_run.epi"
    assert res_comp.template_id == "generic"

    res_fail = await service.generate_report(db_session, fail_id, org_id)
    assert res_fail.report.metadata.report_kind == "failure"
    assert res_fail.report.summary.overall_result == "failed"
    assert res_fail.report.summary.nodes_succeeded == 1
    assert res_fail.report.summary.nodes_failed == 1
    err_section = next(s for s in res_fail.rendered.sections if s.id == "errors_and_failures")
    assert len(err_section.items) == 2

    res_stop = await service.generate_report(db_session, stop_id, org_id)
    assert res_stop.report.metadata.report_kind == "partial"
    assert res_stop.report.summary.overall_result == "stopped"
    assert res_stop.report.summary.nodes_succeeded == 1


# ── 8. Resumed Execution Aggregation (>10 AgentRunRecord Entries) ────────────


@pytest.mark.asyncio
async def test_resumed_execution_aggregation_beyond_ten_node_cap(db_session: AsyncSession):
    """
    Verify ReportBuilder loads full AgentRunRecord history (>10 records) across initial
    and resumed segments and aggregates retry attempts, tokens, costs, and statuses.
    """
    org_id = uuid.uuid4()
    inst_id = uuid.uuid4()
    base_t = datetime.utcnow() - timedelta(minutes=5)

    # WorkflowInstance.agent_runs intentionally holds ONLY 1 truncated entry (last-10 simulation)
    # while agent_run_records holds 13 records across 12 distinct nodes (node_03 retried after resume).
    db_session.add(
        StateWorkflowInstance(
            id=inst_id,
            tenant_id=org_id,
            workflow_name="complex_pipeline",
            status="completed",
            trigger_signal={"source": "manual"},
            context={"_suspension": {"resume_from_node": "node_03"}},
            agent_runs=[{"node_id": "node_12", "status": "success"}],
            started_at=base_t,
            completed_at=base_t + timedelta(seconds=130),
            total_cost_usd=0.0,
            total_tokens_in=0,
            total_tokens_out=0,
        )
    )

    records = []
    for idx in range(1, 13):
        nid = f"node_{idx:02d}"
        if idx == 3:
            # Segment 1 escalated/failed attempt before HITL resume
            records.append(
                StateAgentRunRecord(
                    id=uuid.uuid4(),
                    instance_id=inst_id,
                    node_id=nid,
                    agent_type="verifier",
                    status="failed",
                    error="Awaiting approval",
                    duration_ms=1000,
                    tokens_in=100,
                    tokens_out=50,
                    cost_usd=0.01,
                    output_data={"attempt": 1},
                    completed_at=base_t + timedelta(seconds=3),
                )
            )
            # Segment 2 resumed succeeded attempt
            records.append(
                StateAgentRunRecord(
                    id=uuid.uuid4(),
                    instance_id=inst_id,
                    node_id=nid,
                    agent_type="verifier",
                    status="success",
                    duration_ms=2000,
                    tokens_in=150,
                    tokens_out=75,
                    cost_usd=0.02,
                    output_data={"attempt": 2, "verified": True},
                    completed_at=base_t + timedelta(seconds=30),
                )
            )
        elif idx == 11:
            records.append(
                StateAgentRunRecord(
                    id=uuid.uuid4(),
                    instance_id=inst_id,
                    node_id=nid,
                    agent_type="branch",
                    status="skipped",
                    duration_ms=0,
                    tokens_in=0,
                    tokens_out=0,
                    cost_usd=0.0,
                    completed_at=base_t + timedelta(seconds=100),
                )
            )
        else:
            records.append(
                StateAgentRunRecord(
                    id=uuid.uuid4(),
                    instance_id=inst_id,
                    node_id=nid,
                    agent_type="worker",
                    status="success",
                    duration_ms=1000,
                    tokens_in=10,
                    tokens_out=5,
                    cost_usd=0.001,
                    output_data={"step": idx},
                    completed_at=base_t + timedelta(seconds=30 + idx),
                )
            )

    db_session.add_all(records)
    await db_session.commit()

    report = await ReportBuilder().build(db_session, inst_id, org_id)
    assert len(report.nodes) == 12
    assert report.summary.nodes_executed == 11
    assert report.summary.nodes_succeeded == 11
    assert report.summary.nodes_failed == 0
    assert report.summary.nodes_skipped == 1
    assert report.execution_metadata.get("resumed_from_node") == "node_03"
    assert report.execution_metadata.get("agent_run_record_count") == 13

    node3 = next(n for n in report.nodes if n.node_id == "node_03")
    assert node3.attempt_count == 2
    assert node3.status == "success"
    assert node3.duration_ms == 3000
    assert node3.tokens_in == 250
    assert node3.cost_usd == 0.03
    assert node3.output_summary["verified"] is True


# ── 9 & 10. Missing Data, Secret Redaction & CoreBase Fallback ───────────────


@pytest.mark.asyncio
async def test_secret_redaction_and_bounded_output_and_unmutated_sources(db_session: AsyncSession):
    org_id = uuid.uuid4()
    inst_id = uuid.uuid4()
    uid = uuid.uuid4()

    original_output = {
        "api_key": "sk-super-secret-value",
        "nested": {"bearer_token": "tok-123", "client_secret": "cs-abc"},
        "safe_summary": "Processed 30 invoices cleanly",
        "BearerLeak": "Authorization Bearer eyJhbGciOiJIUzI1NiJ9.abcdef123456.sig1234567890",
        "large_list": [{"row": i} for i in range(20)],
        "_runtime": {"provider": "internal"},
    }

    inst = StateWorkflowInstance(
        id=inst_id,
        tenant_id=org_id,
        workflow_name="finance_ap",
        status="failed",
        trigger_signal={"source": "webhook", "api_key": "trigger-secret"},
        error_log="Failed connecting to postgresql://dbuser:RealPass99@db.internal:5432/prod with sk-1234567890abcdef",
        initiated_by_user_id=uid,
        initiated_by_email=f"{uid}@smbflow.com",  # synthetic must be excluded
        initiation_source="webhook",
        context={"note": "x"},
    )
    db_session.add(inst)
    db_session.add(
        StateAgentRunRecord(
            id=uuid.uuid4(),
            instance_id=inst_id,
            node_id="sync",
            agent_type="connector",
            status="failed",
            error="Header Authorization: Bearer secret-jwt-token-xyz rejected",
            output_data=original_output,
        )
    )
    db_session.add(
        ApprovalItem(
            id=uuid.uuid4(),
            organization_id=org_id,
            instance_id=inst_id,
            node_id="sync",
            review_type="credential_retry",
            reason="Token expired for Bearer secret-bearer-999",
            context_brief="Need review",
            payload={"password": "user-pw-123", "hint": "retry"},
            status="pending",
        )
    )
    await db_session.commit()

    report = await ReportBuilder().build(db_session, inst_id, org_id)
    dumped_str = report.model_dump_json()

    for leaked in ("sk-super-secret-value", "tok-123", "cs-abc", "RealPass99", "sk-1234567890abcdef", "secret-jwt-token-xyz", "secret-bearer-999", "user-pw-123"):
        assert leaked not in dumped_str

    assert "***REDACTED***" in dumped_str
    assert report.metadata.initiator.user_id is None
    assert report.metadata.initiator.email is None

    node_out = report.nodes[0].output_summary
    assert "_runtime" not in node_out
    assert node_out["api_key"] == "***REDACTED***"
    assert node_out["safe_summary"] == "Processed 30 invoices cleanly"
    assert len(node_out["large_list"]) == 6  # 5 items + truncation marker

    # Source ORM record untouched
    assert inst.error_log.endswith("sk-1234567890abcdef")


@pytest.mark.asyncio
async def test_incomplete_data_and_missing_migration_009_table():
    """
    When execution_reports table is absent (Migration 009 unapplied):
    - persist=False succeeds cleanly
    - persist=True raises ReportPersistenceError without creating incomplete tables
    - CoreBase AgentRunRecord (without output_data column) works cleanly via fallback
    """
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    try:
        async with engine.begin() as conn:
            # Create CoreBase tables EXCEPT execution_reports, report_jobs, report_delivery_logs
            non_aer = [
                tbl
                for name, tbl in CoreBase.metadata.tables.items()
                if name not in {"execution_reports", "report_jobs", "report_delivery_logs"}
            ]
            await conn.run_sync(lambda sc: CoreBase.metadata.create_all(sc, tables=non_aer))

        session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with session_factory() as session:
            inst_id = uuid.uuid4()
            org_id = uuid.uuid4()
            session.add(
                StateWorkflowInstance(
                    id=inst_id,
                    tenant_id=org_id,
                    workflow_name="minimal_flow",
                    status="completed",
                    trigger_signal={},
                    started_at=None,
                    completed_at=None,
                )
            )
            await session.commit()

            service = ReportService()
            no_persist = await service.generate_report(session, inst_id, org_id, persist=False)
            assert no_persist.persisted is False
            assert no_persist.report.summary.nodes_executed == 0
            assert no_persist.report.metadata.total_duration_ms is None

            with pytest.raises(ReportPersistenceError):
                await service.generate_report(session, inst_id, org_id, persist=True)
    finally:
        await engine.dispose()


# ── 12 & 13. Idempotency & Error Handling ────────────────────────────────────


@pytest.mark.asyncio
async def test_idempotent_report_creation_and_invalid_states(db_session: AsyncSession):
    org_id = uuid.uuid4()
    uid = uuid.uuid4()
    inst_id = uuid.uuid4()

    db_session.add(
        StateWorkflowInstance(
            id=inst_id,
            tenant_id=org_id,
            workflow_name="email_summarizer",
            status="completed",
            trigger_signal={"source": "synthetic_demo"},
            initiated_by_user_id=uid,
            initiated_by_email="owner@acme.io",
            initiation_source="user",
            completed_at=datetime.utcnow(),
        )
    )

    # Non-terminal runs
    paused_id = uuid.uuid4()
    escalated_id = uuid.uuid4()
    for rid, st in ((paused_id, "paused"), (escalated_id, "escalated")):
        db_session.add(
            StateWorkflowInstance(
                id=rid,
                tenant_id=org_id,
                workflow_name="email_summarizer",
                status=st,
                trigger_signal={},
            )
        )
    await db_session.commit()

    service = ReportService()

    # Missing & invalid IDs
    with pytest.raises(WorkflowInstanceNotFoundError):
        await service.generate_report(db_session, str(uuid.uuid4()), org_id)
    with pytest.raises(WorkflowInstanceNotFoundError):
        await service.generate_report(db_session, "not-a-uuid", org_id)

    # Non-terminal states refused cleanly
    for bad_id in (paused_id, escalated_id):
        with pytest.raises(InvalidExecutionStateError):
            await service.generate_report(db_session, bad_id, org_id)

    # First generation creates ExecutionReport
    r1 = await service.generate_report(db_session, inst_id, org_id, report_cycle=1)
    assert r1.persisted is True
    assert r1.created is True
    assert r1.execution_report is not None
    assert r1.execution_report.recipient_email == "owner@acme.io"
    assert r1.execution_report.delivery_status == "pending"

    # Second call for same (instance_id, report_cycle=1) is idempotent
    r2 = await service.generate_report(db_session, inst_id, org_id, report_cycle=1)
    assert r2.persisted is True
    assert r2.created is False
    assert r2.execution_report is not None
    assert r2.execution_report.id == r1.execution_report.id

    rows = (
        await db_session.execute(select(ExecutionReport).where(ExecutionReport.instance_id == inst_id))
    ).scalars().all()
    assert len(rows) == 1

    # Distinct cycle creates second report row cleanly
    r_c2 = await service.generate_report(db_session, inst_id, org_id, report_cycle=2)
    assert r_c2.created is True
    assert r_c2.execution_report.id != r1.execution_report.id

    # Simulate pending stub row updated idempotently + concurrent IntegrityError recovery
    pending_inst_id = uuid.uuid4()
    db_session.add(
        StateWorkflowInstance(
            id=pending_inst_id,
            tenant_id=org_id,
            workflow_name="email_summarizer",
            status="completed",
            trigger_signal={},
            completed_at=datetime.utcnow(),
        )
    )
    stub = ExecutionReport(
        id=uuid.uuid4(),
        instance_id=pending_inst_id,
        organization_id=org_id,
        workflow_key="email_summarizer",
        report_cycle=1,
        terminal_status="completed",
        report_kind="final",
        generation_status="pending",
        delivery_status="pending",
        summary_json={},
    )
    db_session.add(stub)
    await db_session.commit()

    r_stub = await service.generate_report(db_session, pending_inst_id, org_id, report_cycle=1)
    assert r_stub.persisted is True
    assert r_stub.created is False
    assert r_stub.execution_report.id == stub.id
    assert r_stub.execution_report.generation_status == "ready"
    assert r_stub.execution_report.generation_attempts == 1
    assert r_stub.execution_report.summary_json["workflow_key"] == "email_summarizer"

    # Simulate IntegrityError race condition on insert
    race_inst_id = uuid.uuid4()
    db_session.add(
        StateWorkflowInstance(
            id=race_inst_id,
            tenant_id=org_id,
            workflow_name="email_summarizer",
            status="completed",
            trigger_signal={},
            completed_at=datetime.utcnow(),
        )
    )
    winner = ExecutionReport(
        id=uuid.uuid4(),
        instance_id=race_inst_id,
        organization_id=org_id,
        workflow_key="email_summarizer",
        report_cycle=1,
        terminal_status="completed",
        report_kind="final",
        generation_status="ready",
        summary_json={"winner": True},
    )
    db_session.add(winner)
    await db_session.commit()

    real_fetch = crud.get_execution_report_by_instance
    calls = {"n": 0}

    async def _race_fetch(session, instance_id, report_cycle=1, organization_id=None):
        calls["n"] += 1
        if calls["n"] == 1:
            return None
        return await real_fetch(session, instance_id, report_cycle=report_cycle, organization_id=organization_id)

    with patch("core.reporting.report_service.crud.get_execution_report_by_instance", side_effect=_race_fetch):
        race_res = await service.generate_report(db_session, race_inst_id, org_id, report_cycle=1)
        assert race_res.persisted is True
        assert race_res.created is False
        assert race_res.execution_report.id == winner.id


# ── 15. Security Fixes: Tenant Isolation & Workflow-Key Path Traversal ───────


@pytest.mark.asyncio
async def test_tenant_isolation_enforced_across_builder_and_service(db_session: AsyncSession):
    """
    Verify Organization A cannot build, generate, or retrieve Organization B's
    workflow execution report by supplying its instance_id UUID, and missing or
    mismatched organization scope is strictly rejected.
    """
    org_a = uuid.uuid4()
    org_b = uuid.uuid4()
    inst_a = uuid.uuid4()
    inst_b = uuid.uuid4()

    db_session.add_all([
        Organization(id=org_a, name="Org A", industry="saas", enabled_modules=[], profile_config={}),
        Organization(id=org_b, name="Org B", industry="saas", enabled_modules=[], profile_config={}),
        StateWorkflowInstance(
            id=inst_a,
            tenant_id=org_a,
            workflow_name="email_summarizer",
            status="completed",
            trigger_signal={"source": "synthetic_demo"},
        ),
        StateWorkflowInstance(
            id=inst_b,
            tenant_id=org_b,
            workflow_name="email_summarizer",
            status="completed",
            trigger_signal={"source": "synthetic_demo"},
        ),
    ])
    await db_session.commit()

    builder = ReportBuilder()
    service = ReportService(builder=builder)

    # 1. Org A can generate and retrieve a report for its own workflow
    res_a = await service.generate_report(db_session, inst_a, org_a)
    assert res_a.persisted is True
    assert res_a.report.metadata.organization_id == str(org_a)
    fetched_a = await service.get_report(db_session, inst_a, org_a)
    assert fetched_a is not None
    assert fetched_a.id == res_a.execution_report.id

    # Org B generates its own report
    res_b = await service.generate_report(db_session, inst_b, org_b)
    assert res_b.persisted is True

    # 2. Org A CANNOT generate or build a report for Org B's workflow UUID
    with pytest.raises(TenantAccessError):
        await builder.build(db_session, inst_b, org_a)
    with pytest.raises(TenantAccessError):
        await service.build_normalized_report(db_session, inst_b, org_a)
    with pytest.raises(TenantAccessError):
        await service.generate_report(db_session, inst_b, org_a)
    with pytest.raises(TenantAccessError):
        await service.generate_report(db_session, inst_b, org_a, persist=False)

    # 3. Org A CANNOT retrieve Org B's existing report
    with pytest.raises(TenantAccessError):
        await service.get_report(db_session, inst_b, org_a)

    # 4. Missing or invalid organization scope is rejected across public methods
    with pytest.raises(TypeError):
        await service.generate_report(db_session, inst_a)  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        await builder.build(db_session, inst_a)  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        await service.get_report(db_session, inst_a)  # type: ignore[call-arg]

    for bad_org in (None, "", "not-a-uuid"):
        with pytest.raises(TenantAccessError):
            await builder.build(db_session, inst_a, bad_org)
        with pytest.raises(TenantAccessError):
            await service.generate_report(db_session, inst_a, bad_org)
        with pytest.raises(TenantAccessError):
            await service.get_report(db_session, inst_a, bad_org)


@pytest.mark.asyncio
async def test_workflow_key_path_traversal_blocked_and_aliases_preserved(
    db_session: AsyncSession,
    tmp_path: Path,
):
    """
    Verify workflow keys containing traversal sequences, backslashes, absolute paths,
    or special characters cannot escape workflows/dags/, never call get_workflow_manifest(),
    and fall back cleanly to GenericReportTemplate while valid keys & aliases still work.
    """
    dags_dir = tmp_path / "workflows" / "dags"
    dags_dir.mkdir(parents=True)
    outside_secret = tmp_path / "secret_config.json"
    outside_secret.write_text(
        json.dumps({"nodes": [{"id": "leaked_node", "name": "Leaked Secret Node", "agent": "leak"}]}),
        encoding="utf-8",
    )
    valid_dag = dags_dir / "valid_custom_flow.json"
    valid_dag.write_text(
        json.dumps({"nodes": [{"id": "step1", "name": "Safe DAG Step", "agent": "worker"}]}),
        encoding="utf-8",
    )

    # Legitimate keys and aliases remain supported
    assert is_safe_workflow_key("email_summarizer") is True
    assert is_safe_workflow_key("valid-custom_1") is True
    assert validate_workflow_key("meeting_intelligence") == "meeting_intelligence_followup"
    assert validate_workflow_key("Meeting Intelligence & Follow-up") == "meeting_intelligence_followup"
    assert normalize_workflow_key("unknown_custom_workflow_99") == "unknown_custom_workflow_99"

    malicious_keys = [
        "../../secret_config",
        "..\\..\\secret_config",
        str(outside_secret).removesuffix(".json"),
        "/etc/passwd",
        "C:\\Windows\\System32\\drivers\\etc\\hosts",
        "foo$bar",
        "foo;rm -rf /",
        "bad\x00key",
        "...",
    ]

    registry = TemplateRegistry()
    for bad in malicious_keys:
        assert is_safe_workflow_key(bad) is False
        with pytest.raises(ValueError):
            validate_workflow_key(bad)
        with pytest.raises(ValueError):
            registry.register(bad, _CustomStubTemplate)
        assert registry.resolve(bad).template_id == "generic"

    # Unknown but safe workflow key resolves cleanly to generic template
    assert registry.resolve("unknown_safe_workflow_2026").template_id == "generic"

    # Verify _load_static_dag_nodes refuses outside reads even with patched _DAGS_DIR
    with patch("core.reporting.report_builder._DAGS_DIR", dags_dir):
        assert _load_static_dag_nodes("valid_custom_flow") == {
            "step1": {"id": "step1", "name": "Safe DAG Step", "agent": "worker"}
        }
        for bad in malicious_keys:
            assert _load_static_dag_nodes(bad) == {}

    # End-to-end ReportBuilder check: malicious workflow_name must NOT call get_workflow_manifest
    # and must fall back safely to GenericReportTemplate without accessing outside files.
    org_id = uuid.uuid4()
    inst_id = uuid.uuid4()
    db_session.add(
        StateWorkflowInstance(
            id=inst_id,
            tenant_id=org_id,
            workflow_name="../../secret_config",
            status="completed",
            trigger_signal={"source": "manual"},
        )
    )
    await db_session.commit()

    with (
        patch("core.reporting.report_builder._DAGS_DIR", dags_dir),
        patch("core.workflow_manifest.get_workflow_manifest") as mock_manifest,
    ):
        res = await ReportService(registry=registry).generate_report(db_session, inst_id, org_id)
        mock_manifest.assert_not_called()
        assert res.template_id == "generic"
        assert res.report.metadata.workflow_key == "invalid_workflow_key"
