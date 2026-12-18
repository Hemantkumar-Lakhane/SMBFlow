"""
core/reporting/templates/vertical_templates.py
==============================================
Structured Phase 4 vertical templates for SMBFlow industry workflow families:
  - SaaS
  - Finance
  - Healthcare / MedTourism
  - Real Estate
  - Retail

Avoids assuming every workflow in a vertical emits identical fields: absent
fields are omitted cleanly and never fabricated.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from core.reporting.schemas import NormalizedExecutionReport, RenderedReportContent, ReportSection
from core.reporting.templates.base import BaseReportTemplate
from core.reporting.templates.helpers import (
    build_specialized_report,
    coerce_item_dicts,
    collect_domain_sources,
    extract_first,
    extract_list,
)


@dataclass(frozen=True)
class _VerticalSectionSpec:
    section_id: str
    title: str
    kind: str
    field_specs: tuple[tuple[str, tuple[str, ...]], ...]
    list_keys: tuple[str, ...]
    item_fallback_key: str = "detail"
    notice: str | None = None


class BaseVerticalReportTemplate(BaseReportTemplate):
    """Data-driven vertical template assembling sections strictly from available workflow outputs."""

    vertical_label: str = "Vertical"
    section_specs: tuple[_VerticalSectionSpec, ...] = ()

    def render(self, report: NormalizedExecutionReport) -> RenderedReportContent:
        sources = collect_domain_sources(report)
        sections: list[ReportSection] = []

        for spec in self.section_specs:
            fields: dict[str, Any] = {}
            for label, candidate_keys in spec.field_specs:
                val = extract_first(sources, candidate_keys)
                if val is not None:
                    fields[label] = val

            items = coerce_item_dicts(
                extract_list(sources, spec.list_keys),
                fallback_key=spec.item_fallback_key,
            )

            if not fields and not items and spec.notice is None:
                # Omit sections with no persisted domain data instead of inventing values
                continue

            summary_parts: list[str] = []
            if fields:
                summary_parts.append(f"{len(fields)} metric/attribute(s)")
            if items:
                summary_parts.append(f"{len(items)} record(s)")
            section_summary = (
                f"{', '.join(summary_parts)} recorded."
                if summary_parts
                else (spec.notice or "No vertical-specific details persisted.")
            )
            if spec.notice:
                fields.setdefault("compliance_notice", spec.notice)

            sections.append(
                ReportSection(
                    id=spec.section_id,
                    title=spec.title,
                    kind=spec.kind,
                    summary=section_summary,
                    fields=fields,
                    items=items,
                )
            )

        return build_specialized_report(
            self,
            report,
            sections,
            extra_metadata={"vertical": self.vertical_label},
            extra_snapshot={
                "vertical": self.vertical_label,
                "vertical_sections_count": len(sections),
            },
        )


class SaaSVerticalReportTemplate(BaseVerticalReportTemplate):
    template_id = "vertical_saas"
    vertical_label = "saas"
    supported_workflow_keys = (
        "saas_churn_prevention",
        "saas_pipeline_velocity",
        "customer_lead_enricher",
        "customer_onboarding",
        "inbound_lead_to_demo",
        "lead_qualifier",
        "lead_qualification_and_routing",
        "account_signal_expansion",
        "account_based_campaign_coordinator",
        "ai_account_manager",
        "weekly_founder_growth_brief",
        "demo_booker",
    )
    section_specs = (
        _VerticalSectionSpec(
            section_id="saas_account_and_pipeline",
            title="SaaS Account & Pipeline Intelligence",
            kind="key_value",
            field_specs=(
                ("account_or_company", ("company_name", "account_name", "customer_name", "lead_name")),
                ("health_or_risk_score", ("health_score", "churn_risk_score", "lead_score", "qualification_score")),
                ("pipeline_stage", ("pipeline_stage", "lifecycle_stage", "deal_stage", "routing_tier")),
                ("summary", ("summary", "executive_summary", "growth_brief", "account_summary")),
            ),
            list_keys=("signals", "risk_signals", "expansion_signals", "enriched_leads", "qualified_leads"),
            item_fallback_key="signal",
        ),
        _VerticalSectionSpec(
            section_id="saas_recommended_actions",
            title="Recommended Actions & Playbooks",
            kind="list",
            field_specs=(("next_step", ("recommended_action", "next_step", "playbook")),),
            list_keys=("recommended_actions", "action_items", "playbooks", "outreach_tasks"),
            item_fallback_key="action",
        ),
    )


class FinanceVerticalReportTemplate(BaseVerticalReportTemplate):
    template_id = "vertical_finance"
    vertical_label = "finance"
    supported_workflow_keys = (
        "invoice_processing",
        "invoice_approval",
        "billing_agent",
        "finance_expense_monitoring",
        "finance_operations_pack",
        "fpa_copilot",
        "quote_normalization_comparison",
    )
    section_specs = (
        _VerticalSectionSpec(
            section_id="finance_summary_metrics",
            title="Financial Metrics & Document Summary",
            kind="metrics",
            field_specs=(
                ("document_or_invoice_ref", ("document_reference", "invoice_id", "invoice_number", "vendor_name")),
                ("total_amount", ("total_amount", "amount_usd", "invoice_total", "total_spend")),
                ("variance_amount", ("variance_amount", "budget_variance", "discrepancy_amount")),
                ("currency", ("currency",)),
                ("summary", ("summary", "financial_summary", "executive_summary")),
            ),
            list_keys=("line_items", "invoices", "expenses", "anomalies", "vendor_quotes"),
            item_fallback_key="entry",
        ),
        _VerticalSectionSpec(
            section_id="finance_controls_and_approvals",
            title="Financial Controls & Audit Findings",
            kind="list",
            field_specs=(("approval_required", ("requires_approval", "policy_status")),),
            list_keys=("findings", "policy_flags", "exceptions", "recommendations"),
            item_fallback_key="finding",
        ),
    )


class HealthcareVerticalReportTemplate(BaseVerticalReportTemplate):
    template_id = "vertical_healthcare"
    vertical_label = "healthcare"
    supported_workflow_keys = (
        "healthcare_patient_engagement",
        "patient_intake_triage",
        "patient_clinic_booking_reminder",
        "case_brief_summarization",
        "provider_evidence_verification",
    )
    section_specs = (
        _VerticalSectionSpec(
            section_id="healthcare_intake_and_triage",
            title="Patient Intake & Triage Overview",
            kind="key_value",
            field_specs=(
                ("case_or_patient_ref", ("patient_ref", "case_id", "intake_id", "appointment_id")),
                ("triage_priority", ("triage_level", "urgency", "priority", "acuity")),
                ("care_pathway", ("specialty", "procedure_category", "department", "clinic_name")),
                ("summary", ("summary", "case_brief", "triage_summary")),
            ),
            list_keys=("intake_findings", "checklist_items", "missing_documents", "verification_results"),
            item_fallback_key="item",
            notice="Automated workflow summary only; not a substitute for licensed clinical judgment.",
        ),
        _VerticalSectionSpec(
            section_id="healthcare_care_coordination",
            title="Scheduling & Care Coordination",
            kind="list",
            field_specs=(("appointment_status", ("booking_status", "appointment_time", "reminder_status")),),
            list_keys=("followups", "reminders", "coordination_steps", "recommendations"),
            item_fallback_key="step",
        ),
    )


class RealEstateVerticalReportTemplate(BaseVerticalReportTemplate):
    template_id = "vertical_real_estate"
    vertical_label = "real_estate"
    supported_workflow_keys = (
        "re_listing_health_monitor",
        "re_tenant_flight_risk",
    )
    section_specs = (
        _VerticalSectionSpec(
            section_id="real_estate_portfolio_overview",
            title="Property, Listing & Tenant Overview",
            kind="key_value",
            field_specs=(
                ("property_or_listing", ("property_id", "listing_id", "property_name", "address")),
                ("health_or_flight_risk", ("listing_health_score", "flight_risk_score", "risk_level", "health_status")),
                ("summary", ("summary", "portfolio_summary", "risk_summary")),
            ),
            list_keys=("listings", "tenants_at_risk", "market_signals", "risk_factors"),
            item_fallback_key="record",
        ),
        _VerticalSectionSpec(
            section_id="real_estate_interventions",
            title="Recommended Portfolio Interventions",
            kind="list",
            field_specs=(("recommended_action", ("recommended_action", "retention_strategy")),),
            list_keys=("recommendations", "interventions", "action_items"),
            item_fallback_key="intervention",
        ),
    )


class RetailVerticalReportTemplate(BaseVerticalReportTemplate):
    template_id = "vertical_retail"
    vertical_label = "retail"
    supported_workflow_keys = ("retail_inventory_health",)
    section_specs = (
        _VerticalSectionSpec(
            section_id="retail_inventory_summary",
            title="Inventory & SKU Health Summary",
            kind="metrics",
            field_specs=(
                ("store_or_warehouse", ("store_id", "warehouse_id", "location")),
                ("skus_analyzed", ("skus_analyzed", "total_skus", "items_checked")),
                ("low_stock_count", ("low_stock_count", "stockout_risk_count", "alerts_count")),
                ("summary", ("summary", "inventory_summary")),
            ),
            list_keys=("low_stock_items", "stock_alerts", "anomalies", "sku_health"),
            item_fallback_key="sku",
        ),
        _VerticalSectionSpec(
            section_id="retail_replenishment_actions",
            title="Replenishment & Merchandising Recommendations",
            kind="list",
            field_specs=(("reorder_priority", ("reorder_urgency", "recommended_action")),),
            list_keys=("replenishment_orders", "recommendations", "action_items"),
            item_fallback_key="recommendation",
        ),
    )


ALL_VERTICAL_TEMPLATES: tuple[type[BaseVerticalReportTemplate], ...] = (
    SaaSVerticalReportTemplate,
    FinanceVerticalReportTemplate,
    HealthcareVerticalReportTemplate,
    RealEstateVerticalReportTemplate,
    RetailVerticalReportTemplate,
)
