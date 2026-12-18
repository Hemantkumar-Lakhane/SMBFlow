"""
core/reporting/rendering/docx_renderer.py
=========================================
Optional Word (.docx) document renderer built on `python-docx`.
Never a prerequisite for PDF/HTML/TXT report completion.
"""

from __future__ import annotations

import io
from docx import Document
from docx.shared import Pt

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


def _docx_safe(text: str) -> str:
    return strip_xml_control_chars(str(text or ""))


class DOCXReportRenderer(BaseDocumentRenderer):
    """Generates a structured .docx execution report matching the PDF/HTML section hierarchy."""

    format_name = "docx"
    content_type = FORMAT_CONTENT_TYPES["docx"]
    file_extension = "docx"

    def render(
        self,
        report: NormalizedExecutionReport,
        structured: RenderedReportContent,
    ) -> bytes:
        doc = Document()
        normal_style = doc.styles["Normal"]
        normal_style.font.name = "Calibri"
        normal_style.font.size = Pt(10)

        meta = report.metadata
        doc.add_heading(_docx_safe(structured.title), level=0)
        if structured.subtitle:
            doc.add_paragraph(_docx_safe(structured.subtitle))

        initiator_display = (
            meta.initiator.email
            or meta.initiator.user_id
            or f"Autonomous ({meta.initiator.source})"
        )
        duration_display = format_duration_display(meta.total_duration_ms, meta.total_duration_seconds)

        meta_pairs = [
            ("Workflow", f"{meta.workflow_name} ({meta.workflow_key})"),
            ("Status", f"{meta.execution_status.upper()} ({structured.report_kind})"),
            ("Template", structured.template_id),
            ("Instance ID", meta.instance_id),
            ("Report Cycle", str(meta.report_cycle)),
            ("Initiator", initiator_display),
            ("Duration", duration_display),
            ("Generated At", format_scalar(structured.generated_at)),
        ]
        if report.epi_artifact_path:
            meta_pairs.append(("EPI Artifact", format_scalar(report.epi_artifact_path)))

        meta_table = doc.add_table(rows=len(meta_pairs), cols=2)
        meta_table.style = "Table Grid"
        for idx, (k, v) in enumerate(meta_pairs):
            row = meta_table.rows[idx]
            row.cells[0].text = _docx_safe(k)
            row.cells[1].text = _docx_safe(v)

        for sec in structured.sections:
            self._append_section(doc, sec)

        buf = io.BytesIO()
        doc.save(buf)
        return buf.getvalue()

    def _append_section(self, doc: Document, section: ReportSection) -> None:
        doc.add_heading(_docx_safe(section.title), level=1)
        if section.summary:
            doc.add_paragraph(_docx_safe(section.summary))

        if section.fields:
            tbl = doc.add_table(rows=len(section.fields), cols=2)
            tbl.style = "Table Grid"
            for idx, (k, v) in enumerate(section.fields.items()):
                row = tbl.rows[idx]
                row.cells[0].text = _docx_safe(format_label(k))
                row.cells[1].text = _docx_safe(format_scalar(v))

        if section.items:
            if section.kind == "table":
                cols = collect_table_columns(section.items, max_columns=6)
                if cols:
                    tbl = doc.add_table(rows=len(section.items) + 1, cols=len(cols))
                    tbl.style = "Table Grid"
                    for c_idx, col_name in enumerate(cols):
                        tbl.rows[0].cells[c_idx].text = _docx_safe(format_label(col_name))
                    for r_idx, item in enumerate(section.items, start=1):
                        for c_idx, col_name in enumerate(cols):
                            val = item.get(col_name) if isinstance(item, dict) else item
                            tbl.rows[r_idx].cells[c_idx].text = _docx_safe(format_scalar(val, max_len=900))
            else:
                for item in section.items:
                    if isinstance(item, dict):
                        text = "; ".join(f"{format_label(k)}: {format_scalar(v)}" for k, v in item.items())
                    else:
                        text = format_scalar(item)
                    doc.add_paragraph(_docx_safe(text), style="List Bullet")

        if not section.summary and not section.fields and not section.items:
            doc.add_paragraph("No items recorded in this section.")
