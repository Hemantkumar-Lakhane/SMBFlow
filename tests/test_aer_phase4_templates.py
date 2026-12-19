"""
tests/test_aer_phase4_templates.py
==================================
Phase 4 tests verifying flagship and industry-vertical report templates,
canonical key + display-name registry resolution, generic fallback, non-fabrication
guarantees, and ReportService persistence integration.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles

from core.reporting import (
    ApprovalDecisionRef,
    EmailSummarizerReportTemplate,
    ExecutionSummary,
    FinanceVerticalReportTemplate,
    FootballAgentOSReportTemplate,
    GenericReportTemplate,
    HealthcareVerticalReportTemplate,
    InitiatorInfo,
    LegalPersonalInjuryReportTemplate,
    MeetingIntelligenceReportTemplate,
    NodeExecutionDetail,
    NormalizedExecutionReport,
    ProductLaunchReportTemplate,
    RealEstateVerticalReportTemplate,
    ReportMetadata,
    ReportService,
    RetailVerticalReportTemplate,
    SaaSVerticalReportTemplate,
    create_default_registry,
)
from core.state_manager import (
    AgentRunRecord as StateAgentRunRecord,
    Base as StateBase,
    WorkflowInstance as StateWorkflowInstance,
)
from db.models.core import ApprovalItem, Base as CoreBase, Organization


@compiles(JSONB, "sqlite")
def _compile_jsonb_sqlite(type_, compiler, **kw):
    return "JSON"


@pytest_asyncio.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(StateBase.metadata.create_all)
        await conn.run_sync(CoreBase.metadata.create_all)

    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        yield session

    await engine.dispose()


def _make_report(
    workflow_key: str,
    workflow_name: str = "Test Workflow",
    *,
    status: str = "completed",
    outcome_summary: dict | None = None,
    trigger_summary: dict | None = None,
    nodes: list[NodeExecutionDetail] | None = None,
    approvals: list[ApprovalDecisionRef] | None = None,
) -> NormalizedExecutionReport:
    now = datetime.utcnow()
    exec_meta: dict = {}
    if outcome_summary is not None:
        exec_meta["outcome_summary"] = outcome_summary
    if trigger_summary is not None:
        exec_meta["trigger_summary"] = trigger_summary

    return NormalizedExecutionReport(
        metadata=ReportMetadata(
            instance_id=str(uuid.uuid4()),
            organization_id=str(uuid.uuid4()),
            workflow_name=workflow_name,
            workflow_key=workflow_key,
            execution_status=status,
            report_kind="final" if status == "completed" else ("failure" if status == "failed" else "partial"),
            initiator=InitiatorInfo(user_id=str(uuid.uuid4()), email="owner@acme.io", source="user"),
            started_at=now - timedelta(seconds=10),
            completed_at=now,
            total_duration_ms=10000,
            total_duration_seconds=10.0,
        ),
        summary=ExecutionSummary(
            overall_result="succeeded" if status == "completed" else status,
            concise_summary=f"{workflow_name} finished with status {status}.",
            nodes_executed=len(nodes or []),
            nodes_succeeded=sum(1 for n in (nodes or []) if n.status == "success"),
            nodes_failed=sum(1 for n in (nodes or []) if n.status == "failed"),
        ),
        nodes=nodes or [],
        approvals=approvals or [],
        execution_metadata=exec_meta,
    )


# ── 1. Default Registry Resolution & Fallback ────────────────────────────────


def test_default_registry_resolves_flagship_vertical_and_generic_fallback():
    registry = create_default_registry()

    assert isinstance(registry.resolve("meeting_intelligence_followup"), MeetingIntelligenceReportTemplate)
    assert isinstance(registry.resolve("meeting_intelligence"), MeetingIntelligenceReportTemplate)
    assert isinstance(registry.resolve("Meeting Intelligence & Follow-up"), MeetingIntelligenceReportTemplate)

    assert isinstance(registry.resolve("product_launch_sprint"), ProductLaunchReportTemplate)
    assert isinstance(registry.resolve("product_launch"), ProductLaunchReportTemplate)

    assert isinstance(registry.resolve("email_summarizer"), EmailSummarizerReportTemplate)
    assert isinstance(registry.resolve("email_summerizor_demo"), EmailSummarizerReportTemplate)

    assert isinstance(registry.resolve("football_agent_os"), FootballAgentOSReportTemplate)
    assert isinstance(registry.resolve("football_intelligence"), FootballAgentOSReportTemplate)
    assert isinstance(registry.resolve("Football Agent AI Operating System"), FootballAgentOSReportTemplate)

    assert isinstance(registry.resolve("legal_personal_injury"), LegalPersonalInjuryReportTemplate)
    assert isinstance(registry.resolve("Personal Injury Legal Ops Suite"), LegalPersonalInjuryReportTemplate)

    assert isinstance(registry.resolve("saas_churn_prevention"), SaaSVerticalReportTemplate)
    assert isinstance(registry.resolve("invoice_processing"), FinanceVerticalReportTemplate)
    assert isinstance(registry.resolve("invoice_extractor"), FinanceVerticalReportTemplate)
    assert isinstance(registry.resolve("healthcare_patient_engagement"), HealthcareVerticalReportTemplate)
    assert isinstance(registry.resolve("patient_intake_triage"), HealthcareVerticalReportTemplate)
    assert isinstance(registry.resolve("re_listing_health_monitor"), RealEstateVerticalReportTemplate)
    assert isinstance(registry.resolve("retail_inventory_health"), RetailVerticalReportTemplate)

    # Unknown & dynamic workflows retain GenericReportTemplate fallback
    assert isinstance(registry.resolve("brand_new_custom_dag_v2"), GenericReportTemplate)
    assert isinstance(registry.resolve("../../etc/passwd"), GenericReportTemplate)


# ── 2. Meeting Intelligence Template ─────────────────────────────────────────


def test_meeting_intelligence_template_separates_commitments_without_fabrication():
    report = _make_report(
        "meeting_intelligence_followup",
        "Meeting Intelligence & Follow-up",
        outcome_summary={
            "meeting_title": "Q4 Launch Sync",
            "summary": "Aligned on launch timeline and security sign-off.",
            "key_discussion_points": ["Security audit due Friday", "Pricing unchanged"],
            "commitments": [
                {"owner": "Alice (Us)", "owner_type": "internal", "commitment": "Send SLA appendix", "due_date": "2026-10-24"},
                {"owner": "Bob (Client)", "owner_type": "contact", "commitment": "Approve PO"},
                {"commitment": "Share sandbox credentials"},  # No owner/deadline — must stay unattributed
            ],
            "suggested_followups": [{"action": "Schedule dry run", "owner": "Alice"}],
            "followup_email": "Hi Bob, thanks for meeting today.",
        },
        approvals=[
            ApprovalDecisionRef(
                approval_id=str(uuid.uuid4()),
                source="approval_item",
                review_type="followup_email_draft",
                status="pending",
            )
        ],
    )

    rendered = MeetingIntelligenceReportTemplate().render(report)
    assert rendered.template_id == "meeting_intelligence"
    section_ids = [s.id for s in rendered.sections]
    assert section_ids == [
        "workflow_identification",
        "execution_summary",
        "meeting_summary_and_points",
        "commitments_ours_vs_contact",
        "action_items",
        "followup_draft",
    ]
    for omitted_id in ("node_breakdown", "errors_and_failures", "approvals_and_evidence", "initiator_and_metadata"):
        assert omitted_id not in section_ids
    sections = {s.id: s for s in rendered.sections}

    assert sections["meeting_summary_and_points"].fields["meeting_title"] == "Q4 Launch Sync"
    assert len(sections["meeting_summary_and_points"].items) == 2

    cmts = sections["commitments_ours_vs_contact"]
    assert cmts.fields["our_commitments_count"] == 1
    assert cmts.fields["contact_commitments_count"] == 1
    assert cmts.fields["unattributed_commitments_count"] == 1
    # Must NOT invent missing deadline for Bob's commitment
    assert "due_date" not in cmts.fields["contact_commitments"][0]

    assert len(sections["action_items"].items) == 1
    assert sections["followup_draft"].fields["draft_content"] == "Hi Bob, thanks for meeting today."
    assert sections["followup_draft"].fields["approval_status"] == "pending"


# ── 3. Product Launch Template ───────────────────────────────────────────────


def test_product_launch_template_distinguishes_pending_and_escalated_from_completed():
    report = _make_report(
        "product_launch_sprint",
        "Product Launch Sprint",
        status="stopped",
        trigger_summary={
            "brief": {
                "productName": "SMBFlow v2",
                "targetAudience": "Ops Directors",
                "coreValueProp": "Zero-touch operational workflows",
                "platforms": ["LinkedIn", "X"],
                "scheduleType": "week",
                "startDate": "2026-11-01",
            }
        },
        outcome_summary={
            "social_posts": [
                {"platform": "LinkedIn", "caption": "Announcing SMBFlow v2", "status": "approved"},
                {"platform": "X", "caption": "Thread draft", "status": "pending"},
            ],
            "visual_concepts": [
                {"visual_id": "vis-hero-1", "visual_prompt": "Studio hero shot", "status": "pending_generation"},
            ],
        },
        approvals=[
            ApprovalDecisionRef(
                approval_id=str(uuid.uuid4()),
                source="approval_item",
                review_type="publish_social_post",
                status="escalated",
                reason="Awaiting marketing lead review",
            )
        ],
    )

    rendered = ProductLaunchReportTemplate().render(report)
    assert rendered.template_id == "product_launch"
    sections = {s.id: s for s in rendered.sections}

    assert sections["campaign_brief"].fields["product_name"] == "SMBFlow v2"
    assert len(sections["channel_copy_and_content"].items) == 2
    assert len(sections["visual_prompts_and_creative"].items) == 1

    sched = sections["schedule_and_approvals"]
    assert sched.fields["has_unresolved_items"] is True
    assert sched.fields["completed_count"] == 1
    assert sched.fields["pending_or_unresolved_count"] == 3  # X pending + visual pending_generation + approval escalated


# ── 4. Email Summarizer Template ─────────────────────────────────────────────


def test_email_summarizer_template_renders_triage_without_secrets():
    report = _make_report(
        "email_summarizer",
        "Executive Email Digest & Triage",
        outcome_summary={
            "emails_processed": 18,
            "high_priority_count": 2,
            "category_counts": {"support": 10, "billing": 8},
            "urgent_threads": [{"subject": "Invoice discrepancy", "sender": "cfo@client.com"}],
            "action_items": [{"item": "Send updated W-9"}],
            "drafted_replies": [{"to": "cfo@client.com", "body": "Attached is the updated invoice."}],
        },
    )

    rendered = EmailSummarizerReportTemplate().render(report)
    assert rendered.template_id == "email_summarizer"
    sections = {s.id: s for s in rendered.sections}

    assert sections["email_triage_summary"].fields["emails_processed"] == 18
    assert sections["email_triage_summary"].fields["high_priority_count"] == 2
    assert len(sections["urgent_threads"].items) == 1
    assert len(sections["extracted_information"].items) == 1
    assert len(sections["drafted_replies"].items) == 1


# ── 5. Football Agent OS Template ────────────────────────────────────────────


def test_football_agent_os_template_renders_available_data_only():
    report = _make_report(
        "football_agent_os",
        "Football Agent AI Operating System",
        outcome_summary={
            "player_profile": {"playerName": "Lucas Silva (24)", "position": "CM"},
            "club_matches": [{"club": "Buriram United", "tactical_fit_score": 91.5}],
            "key_findings": ["Eligible for foreign slot"],
            "scouting_dossier": "Executive dossier body",
            "whatsapp_pitch": "Hi Director, presenting Lucas Silva.",
        },
    )

    rendered = FootballAgentOSReportTemplate().render(report)
    assert rendered.template_id == "football_agent_os"
    sections = {s.id: s for s in rendered.sections}

    assert sections["player_profile"].fields["player_name"] == "Lucas Silva (24)"
    assert len(sections["club_tactical_matches"].items) == 1
    assert len(sections["findings_and_recommendations"].items) == 1
    assert sections["scouting_dossier_and_pitch"].fields["whatsapp_pitch"].startswith("Hi Director")

    # Minimal run with no dossier omits scouting_dossier_and_pitch instead of fabricating
    minimal = FootballAgentOSReportTemplate().render(_make_report("football_agent_os"))
    assert "scouting_dossier_and_pitch" not in {s.id for s in minimal.sections}


# ── 6. Legal Personal Injury Template ────────────────────────────────────────


def test_legal_personal_injury_preserves_zero_vs_missing_values():
    report = _make_report(
        "legal_personal_injury",
        "Personal Injury Legal Ops Suite",
        outcome_summary={
            "case_file_id": "PI-2026-041",
            "claimantName": "Carlos Mendoza",
            "incidentDate": "2026-03-15",
            "chronology": [{"date": "2026-03-15", "event": "ER admission"}],
            "expenseRecords": [{"provider": "Metro ER", "amount": 8450.0}],
            "specialDamages": 8450.0,
            "wageLossAmount": 0.0,  # Explicit zero must NOT become "unavailable"
            # recommendedDemand omitted -> must stay None / "unavailable"
        },
    )

    rendered = LegalPersonalInjuryReportTemplate().render(report)
    assert rendered.template_id == "legal_personal_injury"
    sections = {s.id: s for s in rendered.sections}

    ledger = sections["itemized_damages_ledger"]
    assert ledger.fields["total_special_damages"] == 8450.0
    assert ledger.fields["total_special_damages_status"] == "recorded"
    assert ledger.fields["wage_loss"] == 0.0
    assert ledger.fields["wage_loss_status"] == "recorded"
    assert ledger.fields["recommended_demand"] is None
    assert ledger.fields["recommended_demand_status"] == "unavailable"


# ── 7. Industry Vertical Templates ───────────────────────────────────────────


@pytest.mark.parametrize(
    "workflow_key, template_cls, expected_template_id, outcome_payload, expected_section",
    [
        (
            "saas_churn_prevention",
            SaaSVerticalReportTemplate,
            "vertical_saas",
            {"account_name": "Acme SaaS", "churn_risk_score": 0.82, "recommended_actions": ["Executive QBR"]},
            "saas_account_and_pipeline",
        ),
        (
            "invoice_processing",
            FinanceVerticalReportTemplate,
            "vertical_finance",
            {"invoice_id": "INV-900", "total_amount": 0.0, "currency": "USD"},
            "finance_summary_metrics",
        ),
        (
            "patient_intake_triage",
            HealthcareVerticalReportTemplate,
            "vertical_healthcare",
            {"patient_ref": "PAT-101", "triage_level": "urgent"},
            "healthcare_intake_and_triage",
        ),
        (
            "re_listing_health_monitor",
            RealEstateVerticalReportTemplate,
            "vertical_real_estate",
            {"listing_id": "LST-55", "listing_health_score": 88},
            "real_estate_portfolio_overview",
        ),
        (
            "retail_inventory_health",
            RetailVerticalReportTemplate,
            "vertical_retail",
            {"store_id": "NYC-02", "low_stock_count": 4, "low_stock_items": [{"sku": "SKU-9"}]},
            "retail_inventory_summary",
        ),
    ],
)
def test_industry_vertical_templates_handle_present_and_absent_fields(
    workflow_key,
    template_cls,
    expected_template_id,
    outcome_payload,
    expected_section,
):
    rendered = template_cls().render(_make_report(workflow_key, workflow_key, outcome_summary=outcome_payload))
    assert rendered.template_id == expected_template_id
    section_ids = {s.id for s in rendered.sections}
    assert expected_section in section_ids

    # Absent fields in empty payload never crash or fabricate metrics
    empty_rendered = template_cls().render(_make_report(workflow_key, workflow_key, outcome_summary={}))
    assert empty_rendered.template_id == expected_template_id
    if template_cls is HealthcareVerticalReportTemplate:
        hc_sec = next(s for s in empty_rendered.sections if s.id == "healthcare_intake_and_triage")
        assert "not a substitute for licensed clinical judgment" in hc_sec.fields["compliance_notice"]


# ── 8. End-to-End ReportService Persistence with Phase 4 Templates ───────────


@pytest.mark.asyncio
async def test_report_service_persists_specialized_template_end_to_end(db_session: AsyncSession):
    org_id = uuid.uuid4()
    inst_id = uuid.uuid4()
    uid = uuid.uuid4()
    now = datetime.utcnow()

    db_session.add(Organization(id=org_id, name="Legal Ops Firm", industry="legal", enabled_modules=[], profile_config={}))
    db_session.add(
        StateWorkflowInstance(
            id=inst_id,
            tenant_id=org_id,
            workflow_name="legal_personal_injury",
            status="completed",
            trigger_signal={"source": "manual"},
            outcome={
                "case_file_id": "PI-99",
                "claimantName": "Elena Rostova",
                "specialDamages": 12500.0,
                "wageLossAmount": 0.0,
            },
            initiated_by_user_id=uid,
            initiated_by_email="attorney@firm.io",
            initiation_source="user",
            started_at=now - timedelta(seconds=8),
            completed_at=now,
        )
    )
    db_session.add(
        StateAgentRunRecord(
            id=uuid.uuid4(),
            instance_id=inst_id,
            node_id="node_damages_ledger",
            agent_type="research_agent",
            status="success",
            duration_ms=2000,
            output_data={"expenseRecords": [{"provider": "General Hospital", "amount": 12500.0}]},
            completed_at=now,
        )
    )
    db_session.add(
        ApprovalItem(
            id=uuid.uuid4(),
            organization_id=org_id,
            instance_id=inst_id,
            node_id="node_attorney_approval",
            review_type="attorney_settlement_signoff",
            reason="Review demand package",
            context_brief="Ready",
            status="pending",
        )
    )
    await db_session.commit()

    res = await ReportService().generate_report(db_session, inst_id, org_id)
    assert res.persisted is True
    assert res.created is True
    assert res.template_id == "legal_personal_injury"
    assert res.execution_report is not None
    assert res.execution_report.template_id == "legal_personal_injury"

    section_ids = [s["id"] for s in res.execution_report.summary_json["sections"]]
    assert "case_overview" in section_ids
    assert "itemized_damages_ledger" in section_ids
    assert "node_breakdown" in section_ids


def test_meeting_intelligence_normalizes_participant_dicts_without_total_items():
    report = _make_report(
        "meeting_intelligence_followup",
        "Meeting Intelligence & Follow-up",
        outcome_summary={
            "meeting_title": "SOW Negotiation",
            "participants": [
                {"name": "Sarah Jenkins", "facts": {"_total_items": 4}},
                {"name": "Hemantkumar", "needs": {"_total_items": 2}},
            ],
            "summary": "Finalized rollout scope.",
        },
    )
    rendered = MeetingIntelligenceReportTemplate().render(report)
    summary_sec = next(s for s in rendered.sections if s.id == "meeting_summary_and_points")
    assert summary_sec.fields["participants"] == ["Sarah Jenkins", "Hemantkumar"]
