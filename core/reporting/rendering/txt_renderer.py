"""
core/reporting/rendering/txt_renderer.py
========================================
UTF-8 plain-text execution report renderer.
Independent of PDF and HTML rendering; acts as the lightweight email/fallback format.
"""

from __future__ import annotations

from core.reporting.rendering.base import (
    BaseDocumentRenderer,
    FORMAT_CONTENT_TYPES,
    collect_table_columns,
    format_duration_display,
    format_label,
    format_scalar,
    strip_xml_control_chars,
)
from core.reporting.schemas import (
    NormalizedExecutionReport,
    RenderedReportContent,
    ReportSection,
)


class TXTReportRenderer(BaseDocumentRenderer):
    """Generates a readable, structured UTF-8 plain-text execution report without HTML."""

    format_name = "txt"
    content_type = FORMAT_CONTENT_TYPES["txt"]
    file_extension = "txt"

    def render(
        self,
        report: NormalizedExecutionReport,
        structured: RenderedReportContent,
    ) -> bytes:
        meta = report.metadata
        lines: list[str] = []
        rule = "=" * 78
        sub_rule = "-" * 78

        lines.append(rule)
        lines.append(strip_xml_control_chars(structured.title))
        if structured.subtitle:
            lines.append(strip_xml_control_chars(structured.subtitle))
        lines.append(rule)
        lines.append(f"Workflow          : {meta.workflow_name} ({meta.workflow_key})")
        lines.append(f"Template          : {structured.template_id}")
        lines.append(f"Status            : {meta.execution_status.upper()} ({structured.report_kind})")
        lines.append(f"Instance ID       : {meta.instance_id}")
        if meta.report_id:
            lines.append(f"Report ID         : {meta.report_id}")
        lines.append(f"Report Cycle      : {meta.report_cycle}")
        initiator_display = (
            meta.initiator.email
            or meta.initiator.user_id
            or f"Autonomous ({meta.initiator.source})"
        )
        lines.append(f"Initiator         : {initiator_display}")
        lines.append(
            f"Duration          : {format_duration_display(meta.total_duration_ms, meta.total_duration_seconds)}"
        )
        if report.epi_artifact_path:
            lines.append(f"EPI Artifact      : {format_scalar(report.epi_artifact_path)}")
        lines.append(f"Generated At      : {format_scalar(structured.generated_at)}")
        lines.append("")

        for sec in structured.sections:
            lines.extend(self._render_section(sec, sub_rule))
            lines.append("")

        lines.append(sub_rule)
        lines.append("End of SMBFlow Execution Report")
        return ("\n".join(lines).rstrip() + "\n").encode("utf-8")

    def _render_section(self, section: ReportSection, sub_rule: str) -> list[str]:
        out: list[str] = [
            strip_xml_control_chars(section.title.upper()),
            sub_rule,
        ]
        if section.summary:
            out.append(strip_xml_control_chars(section.summary))

        if section.fields:
            for k, v in section.fields.items():
                out.append(f"  * {format_label(k)}: {format_scalar(v)}")

        if section.items:
            cols = collect_table_columns(section.items) if section.kind == "table" else []
            for idx, item in enumerate(section.items, start=1):
                if isinstance(item, dict):
                    keys = cols or list(item.keys())
                    pairs = [f"{format_label(str(k))}={format_scalar(item.get(k))}" for k in keys]
                    out.append(f"  [{idx}] " + " | ".join(pairs))
                else:
                    out.append(f"  [{idx}] {format_scalar(item)}")

        if not section.summary and not section.fields and not section.items:
            out.append("  (No items recorded in this section.)")
        return out
