"""
core/reporting/templates/legal_personal_injury.py
=================================================
Dedicated Phase 4 report template for Personal Injury Legal Ops & Settlement Suite
(`legal_personal_injury`). Preserves source values verbatim and strictly distinguishes
missing information (None / unavailable) from explicit zero values (0 / 0.0).
"""

from __future__ import annotations

from typing import Any

from core.reporting.schemas import NormalizedExecutionReport, RenderedReportContent, ReportSection
from core.reporting.templates.base import BaseReportTemplate
from core.reporting.templates.helpers import (
    build_specialized_report,
    coerce_item_dicts,
    collect_domain_sources,
    extract_dict,
    extract_first,
    extract_list,
)


class LegalPersonalInjuryReportTemplate(BaseReportTemplate):
    """Workflow-specific structured report template for Personal Injury Legal Ops."""

    template_id: str = "legal_personal_injury"
    supported_workflow_keys: tuple[str, ...] = ("legal_personal_injury",)

    def render(self, report: NormalizedExecutionReport) -> RenderedReportContent:
        sources = collect_domain_sources(report)

        case_file_id = extract_first(sources, ("case_file_id", "case_id", "matter_id"))
        claimant = extract_first(sources, ("claimantName", "clientName", "claimant_name", "client_name"))
        incident_date = extract_first(sources, ("incidentDate", "incident_date"))
        incident_type = extract_first(sources, ("incidentType", "incident_type"))
        injuries = extract_first(sources, ("injuriesDescription", "injuries_description", "injuries"))
        policy_limits = extract_first(sources, ("policyLimits", "policy_limits"))

        case_fields: dict[str, Any] = {}
        if case_file_id is not None:
            case_fields["case_file_id"] = case_file_id
        if claimant is not None:
            case_fields["claimant"] = claimant
        if incident_date is not None:
            case_fields["incident_date"] = incident_date
        if incident_type is not None:
            case_fields["incident_type"] = incident_type
        if injuries is not None:
            case_fields["injuries_description"] = injuries
        if policy_limits is not None:
            case_fields["policy_limits"] = policy_limits

        overview_section = ReportSection(
            id="case_overview",
            title="Case Overview",
            kind="key_value",
            summary=(
                f"Case overview for {claimant}."
                if claimant
                else "No case overview details persisted."
            ),
            fields=case_fields,
        )

        chronology = coerce_item_dicts(
            extract_list(sources, ("chronology", "treatment_chronology", "treatment_timeline", "events")),
            fallback_key="event",
        )
        chronology_section = ReportSection(
            id="chronology_of_events",
            title="Chronology of Events & Treatment",
            kind="table",
            summary=(
                f"{len(chronology)} chronology event(s) recorded."
                if chronology
                else "No treatment chronology persisted."
            ),
            items=chronology,
        )

        damages_dict = extract_dict(sources, ("damages_summary", "damages"))
        damages_sources = [damages_dict] + sources if damages_dict else sources

        expense_items = coerce_item_dicts(
            extract_list(damages_sources, ("expense_records", "expenseRecords", "special_damages_items", "line_items")),
            fallback_key="expense",
        )
        special_total = extract_first(
            damages_sources,
            ("total_special_damages", "specialDamages", "medicalSpecialExpenses", "special_damages"),
        )
        wage_loss = extract_first(damages_sources, ("wage_loss", "wageLossAmount", "lost_wages"))
        recommended_demand = extract_first(
            damages_sources,
            ("recommended_demand_amount", "recommendedDemand", "recommended_demand", "demand_amount"),
        )

        # Preserve explicit zero values distinct from missing/None
        ledger_fields: dict[str, Any] = {
            "total_special_damages": special_total if special_total is not None else None,
            "total_special_damages_status": "recorded" if special_total is not None else "unavailable",
            "wage_loss": wage_loss if wage_loss is not None else None,
            "wage_loss_status": "recorded" if wage_loss is not None else "unavailable",
            "recommended_demand": recommended_demand if recommended_demand is not None else None,
            "recommended_demand_status": "recorded" if recommended_demand is not None else "unavailable",
            "itemized_count": len(expense_items),
        }
        if damages_dict:
            ledger_fields["damages_breakdown"] = damages_dict

        ledger_section = ReportSection(
            id="itemized_damages_ledger",
            title="Itemized Damages Ledger",
            kind="table",
            summary=(
                f"{len(expense_items)} itemized expense(s); special damages: "
                + (f"{special_total}" if special_total is not None else "unavailable")
                + "."
            ),
            fields=ledger_fields,
            items=expense_items,
        )

        demand_text = extract_first(sources, ("settlement_demand_letter", "brochure", "demand_summary"))
        exhibits = coerce_item_dicts(extract_list(sources, ("exhibits", "exhibit_index")), fallback_key="exhibit")
        demand_fields: dict[str, Any] = {}
        if demand_text is not None:
            demand_fields["demand_summary"] = demand_text
        if recommended_demand is not None:
            demand_fields["recommended_demand"] = recommended_demand
        if report.approvals:
            demand_fields["attorney_approval_statuses"] = [
                {"approval_id": a.approval_id, "review_type": a.review_type, "status": a.status}
                for a in report.approvals
            ]

        demand_section = ReportSection(
            id="demand_summary_and_findings",
            title="Demand Summary & Supporting Findings",
            kind="narrative",
            summary=(
                "Settlement demand summary recorded; subject to attorney verification."
                if demand_text is not None or recommended_demand is not None
                else "No settlement demand package persisted."
            ),
            fields=demand_fields,
            items=exhibits,
        )

        return build_specialized_report(
            self,
            report,
            [overview_section, chronology_section, ledger_section, demand_section],
            extra_snapshot={
                "chronology_count": len(chronology),
                "itemized_expenses_count": len(expense_items),
                "special_damages_recorded": special_total is not None,
                "special_damages_value": special_total,
            },
        )
