"""
core/reporting/templates/helpers.py
===================================
Shared extraction and section-assembly helpers for Phase 4 workflow-specific
and vertical report templates. Strictly preserves missing vs zero values and
never fabricates absent execution fields.
"""

from __future__ import annotations

from typing import Any

from core.reporting.schemas import (
    NormalizedExecutionReport,
    RenderedReportContent,
    ReportSection,
)
from core.reporting.templates.base import BaseReportTemplate
from core.reporting.templates.generic import GenericReportTemplate


def collect_domain_sources(report: NormalizedExecutionReport) -> list[dict[str, Any]]:
    """
    Gather redacted structured dictionaries from NormalizedExecutionReport in
    deterministic precedence order: template_extensions -> outcome_summary ->
    node output summaries -> trigger_summary.
    """
    sources: list[dict[str, Any]] = []
    if isinstance(report.template_extensions, dict) and report.template_extensions:
        sources.append(report.template_extensions)

    outcome_summary = report.execution_metadata.get("outcome_summary")
    if isinstance(outcome_summary, dict) and outcome_summary:
        sources.append(outcome_summary)

    for node in report.nodes:
        if isinstance(node.output_summary, dict) and node.output_summary:
            sources.append(node.output_summary)

    trigger_summary = report.execution_metadata.get("trigger_summary")
    if isinstance(trigger_summary, dict) and trigger_summary:
        sources.append(trigger_summary)

    return sources


def extract_first(
    sources: list[dict[str, Any]],
    keys: tuple[str, ...],
    default: Any = None,
) -> Any:
    """
    Return the first non-None, non-empty value for any candidate key across sources.
    Explicitly preserves numeric 0 / 0.0 and boolean False values.
    """
    for src in sources:
        for key in keys:
            if key not in src:
                continue
            val = src[key]
            if val is None:
                continue
            if isinstance(val, str) and not val.strip():
                continue
            if isinstance(val, (list, dict)) and not val:
                continue
            return val
    return default


def extract_list(sources: list[dict[str, Any]], keys: tuple[str, ...]) -> list[Any]:
    """Return the first non-empty list found across candidate keys and sources."""
    for src in sources:
        for key in keys:
            val = src.get(key)
            if isinstance(val, list) and val:
                # Filter out internal truncation marker dicts cleanly when counting real items
                return list(val)
    return []


def extract_dict(sources: list[dict[str, Any]], keys: tuple[str, ...]) -> dict[str, Any]:
    """Return the first non-empty dict found across candidate keys and sources."""
    for src in sources:
        for key in keys:
            val = src.get(key)
            if isinstance(val, dict) and val:
                return dict(val)
    return {}


def coerce_item_dicts(items: list[Any], *, fallback_key: str = "summary") -> list[dict[str, Any]]:
    """Normalize heterogeneous list items (dict or scalar) into structured dicts for ReportSection.items."""
    normalized: list[dict[str, Any]] = []
    for item in items:
        if isinstance(item, dict):
            # Preserve truncation markers transparently
            normalized.append(dict(item))
        elif item is not None:
            normalized.append({fallback_key: str(item)})
    return normalized


def build_specialized_report(
    template: BaseReportTemplate,
    report: NormalizedExecutionReport,
    specific_sections: list[ReportSection],
    *,
    report_label: str | None = None,
    extra_metadata: dict[str, Any] | None = None,
    extra_snapshot: dict[str, Any] | None = None,
    include_trailing_sections: bool = True,
) -> RenderedReportContent:
    """
    Assemble a complete structured report by combining baseline generic sections
    (workflow identification + execution summary + domain sections + optional trailing
    node breakdown / errors / approvals & evidence / initiator metadata).
    """
    generic_rendered = GenericReportTemplate().render(report)
    base_by_id = {sec.id: sec for sec in generic_rendered.sections}

    ordered_sections: list[ReportSection] = []
    for sec_id in ("workflow_identification", "execution_summary"):
        if sec_id in base_by_id:
            ordered_sections.append(base_by_id[sec_id])

    ordered_sections.extend(sec for sec in specific_sections if sec is not None)

    if include_trailing_sections:
        for sec_id in ("node_breakdown", "errors_and_failures", "approvals_and_evidence", "initiator_and_metadata"):
            if sec_id in base_by_id:
                ordered_sections.append(base_by_id[sec_id])

    snapshot = template.build_summary_snapshot(report)
    if report.metadata.report_id:
        snapshot["report_id"] = report.metadata.report_id
    if extra_snapshot:
        snapshot.update(extra_snapshot)
    snapshot["sections"] = [s.model_dump(mode="json") for s in ordered_sections]

    meta_dict: dict[str, Any] = {
        "workflow_key": report.metadata.workflow_key,
        "instance_id": report.metadata.instance_id,
        "organization_id": report.metadata.organization_id,
        "template_id": template.template_id,
    }
    if extra_metadata:
        meta_dict.update(extra_metadata)

    title_prefix = report_label or report.metadata.workflow_name
    return RenderedReportContent(
        template_id=template.template_id,
        report_kind=report.metadata.report_kind,
        title=f"{title_prefix} — Execution Report",
        subtitle=(
            f"Status: {report.metadata.execution_status.upper()} | "
            f"Template: {template.template_id} | Cycle #{report.metadata.report_cycle}"
        ),
        generated_at=generic_rendered.generated_at,
        sections=ordered_sections,
        metadata=meta_dict,
        summary_snapshot=snapshot,
    )
