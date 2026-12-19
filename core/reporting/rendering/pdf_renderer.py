"""
core/reporting/rendering/pdf_renderer.py
========================================
Primary PDF execution report renderer backed by ReportLab Platypus.
Provides cross-platform Unicode TTF support, automatic page breaks, repeating
table headers, running headers/footers, Page X of Y numbering, and XML escaping.
"""

from __future__ import annotations

import io
import threading
from pathlib import Path
from typing import Any, Optional
from xml.sax.saxutils import escape as xml_escape

import reportlab
from reportlab.lib import colors
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import (
    HRFlowable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from core.reporting.rendering.base import (
    BaseDocumentRenderer,
    FORMAT_CONTENT_TYPES,
    collect_table_columns,
    format_duration_display,
    format_label,
    format_scalar,
    safe_http_url,
    strip_xml_control_chars,
)
from core.reporting.sanitizer import redact_string
from core.reporting.schemas import (
    NormalizedExecutionReport,
    RenderedReportContent,
    ReportSection,
)

_FONT_LOCK = threading.Lock()
_FONT_CACHE: tuple[str, str, Optional[frozenset[int]]] | None = None

_EXTENDED_GLYPH_FALLBACKS: dict[str, str] = {
    "₹": "INR ",
    "€": "EUR ",
    "£": "GBP ",
    "¥": "JPY ",
    "₩": "KRW ",
    "₦": "NGN ",
    "₱": "PHP ",
    "₿": "BTC ",
    "—": "--",
    "–": "-",
}


def _register_unicode_fonts_with_cmap() -> tuple[str, str, Optional[frozenset[int]]]:
    """
    Thread-safely register a Unicode-capable TrueType regular/bold font pair cross-platform
    (DejaVu, Noto Sans, Segoe UI, Arial, or ReportLab's bundled Vera fonts), recording
    supported code points so missing currency glyphs degrade cleanly.
    """
    global _FONT_CACHE
    if _FONT_CACHE is not None:
        return _FONT_CACHE

    with _FONT_LOCK:
        if _FONT_CACHE is not None:
            return _FONT_CACHE

        rl_fonts_dir = Path(reportlab.__file__).resolve().parent / "fonts"
        candidates: list[tuple[Path, Path]] = [
            (Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"), Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")),
            (Path("/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf"), Path("/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf")),
            (Path("C:/Windows/Fonts/segoeui.ttf"), Path("C:/Windows/Fonts/segoeuib.ttf")),
            (Path("C:/Windows/Fonts/arial.ttf"), Path("C:/Windows/Fonts/arialbd.ttf")),
            (rl_fonts_dir / "Vera.ttf", rl_fonts_dir / "VeraBd.ttf"),
        ]
        for reg_path, bold_path in candidates:
            if reg_path.is_file():
                try:
                    reg_font = TTFont("SMBFlowUnicode", str(reg_path))
                    pdfmetrics.registerFont(reg_font)
                    codepoints: Optional[frozenset[int]] = None
                    char_widths = getattr(getattr(reg_font, "face", None), "charWidths", None)
                    if isinstance(char_widths, dict):
                        codepoints = frozenset(char_widths.keys())

                    if bold_path.is_file():
                        pdfmetrics.registerFont(TTFont("SMBFlowUnicode-Bold", str(bold_path)))
                        _FONT_CACHE = ("SMBFlowUnicode", "SMBFlowUnicode-Bold", codepoints)
                    else:
                        _FONT_CACHE = ("SMBFlowUnicode", "SMBFlowUnicode", codepoints)
                    return _FONT_CACHE
                except Exception:
                    continue

        # Standard Helvetica supports WinAnsi/Latin-1 subset only; substitute extended glyphs.
        latin1 = frozenset(range(32, 256))
        _FONT_CACHE = ("Helvetica", "Helvetica-Bold", latin1)
        return _FONT_CACHE


def _register_unicode_fonts() -> tuple[str, str]:
    font_reg, font_bold, _ = _register_unicode_fonts_with_cmap()
    return font_reg, font_bold


def _apply_glyph_fallbacks(text: str, supported_codepoints: Optional[frozenset[int]]) -> str:
    if not text or supported_codepoints is None:
        return text
    out_chars: list[str] = []
    for ch in text:
        if ord(ch) not in supported_codepoints and ch in _EXTENDED_GLYPH_FALLBACKS:
            out_chars.append(_EXTENDED_GLYPH_FALLBACKS[ch])
        else:
            out_chars.append(ch)
    return "".join(out_chars)


def _xml_safe(
    val: Any,
    *,
    max_len: int = 3500,
    supported_codepoints: Optional[frozenset[int]] = None,
) -> str:
    text = strip_xml_control_chars(format_scalar(val, max_len=max_len))
    text = _apply_glyph_fallbacks(text, supported_codepoints)
    return xml_escape(text).replace("\n", "<br/>")


def _xml_safe_raw(
    text: str,
    *,
    max_len: int = 3500,
    supported_codepoints: Optional[frozenset[int]] = None,
) -> str:
    cleaned = redact_string(strip_xml_control_chars(str(text or "")))[:max_len]
    cleaned = _apply_glyph_fallbacks(cleaned, supported_codepoints)
    return xml_escape(cleaned).replace("\n", "<br/>")


def _split_text_for_kv_rows(text: str, *, chunk_len: int = 900) -> list[str]:
    """Split oversized scalar strings across multiple table rows to prevent ReportLab LayoutError."""
    if len(text) <= chunk_len:
        return [text]
    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(len(text), start + chunk_len)
        if end < len(text):
            split_at = text.rfind(" ", start + chunk_len // 2, end)
            if split_at > start:
                end = split_at + 1
        chunks.append(text[start:end])
        start = end
    return chunks or [""]


class _NumberedReportCanvas(canvas.Canvas):
    """Two-pass ReportLab canvas drawing running headers, footers, and Page X of Y."""

    def __init__(self, *args, header_title: str = "", font_name: str = "Helvetica", **kwargs):
        super().__init__(*args, **kwargs)
        self._saved_page_states: list[dict[str, Any]] = []
        self._header_title = strip_xml_control_chars(header_title)[:90]
        self._font_name = font_name

    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self._draw_chrome(total_pages)
            super().showPage()
        super().save()

    def _draw_chrome(self, total_pages: int) -> None:
        page_w, page_h = self._pagesize
        margin = 0.65 * inch
        self.saveState()
        self.setStrokeColor(colors.HexColor("#CBD5E1"))
        self.setLineWidth(0.5)
        # Running header
        self.setFont(self._font_name, 8)
        self.setFillColor(colors.HexColor("#475569"))
        self.drawString(margin, page_h - 0.45 * inch, "SMBFlow Automated Execution Report")
        if self._header_title:
            self.drawRightString(page_w - margin, page_h - 0.45 * inch, self._header_title)
        self.line(margin, page_h - 0.52 * inch, page_w - margin, page_h - 0.52 * inch)

        # Running footer with Page X of Y
        self.line(margin, 0.52 * inch, page_w - margin, 0.52 * inch)
        self.drawString(margin, 0.36 * inch, "Confidential - Organization Execution Record")
        self.drawRightString(page_w - margin, 0.36 * inch, f"Page {self._pageNumber} of {total_pages}")
        self.restoreState()


class PDFReportRenderer(BaseDocumentRenderer):
    """Generates formatted, multi-page ReportLab PDF reports from normalized report DTOs."""

    format_name = "pdf"
    content_type = FORMAT_CONTENT_TYPES["pdf"]
    file_extension = "pdf"

    def render(
        self,
        report: NormalizedExecutionReport,
        structured: RenderedReportContent,
    ) -> bytes:
        font_reg, font_bold, supported_codepoints = _register_unicode_fonts_with_cmap()
        buf = io.BytesIO()
        margin = 0.65 * inch
        safe_doc_title = _apply_glyph_fallbacks(
            redact_string(strip_xml_control_chars(structured.title))[:120],
            supported_codepoints,
        )
        doc = SimpleDocTemplate(
            buf,
            pagesize=LETTER,
            leftMargin=margin,
            rightMargin=margin,
            topMargin=0.72 * inch,
            bottomMargin=0.72 * inch,
            title=safe_doc_title,
            author="SMBFlow AER",
        )
        usable_w = doc.width

        base_styles = getSampleStyleSheet()
        styles = {
            "title": ParagraphStyle(
                "AERTitle",
                parent=base_styles["Heading1"],
                fontName=font_bold,
                fontSize=16,
                leading=20,
                textColor=colors.HexColor("#0F172A"),
                spaceAfter=4,
            ),
            "subtitle": ParagraphStyle(
                "AERSubtitle",
                parent=base_styles["Normal"],
                fontName=font_reg,
                fontSize=10,
                leading=13,
                textColor=colors.HexColor("#475569"),
                spaceAfter=10,
            ),
            "h2": ParagraphStyle(
                "AERH2",
                parent=base_styles["Heading2"],
                fontName=font_bold,
                fontSize=12,
                leading=15,
                textColor=colors.HexColor("#1E3A8A"),
                spaceBefore=10,
                spaceAfter=4,
            ),
            "body": ParagraphStyle(
                "AERBody",
                parent=base_styles["Normal"],
                fontName=font_reg,
                fontSize=9,
                leading=12.5,
                textColor=colors.HexColor("#1E293B"),
                spaceAfter=4,
            ),
            "muted": ParagraphStyle(
                "AERMuted",
                parent=base_styles["Normal"],
                fontName=font_reg,
                fontSize=8.5,
                leading=11.5,
                textColor=colors.HexColor("#475569"),
                spaceAfter=4,
            ),
            "cell": ParagraphStyle(
                "AERCell",
                parent=base_styles["Normal"],
                fontName=font_reg,
                fontSize=8,
                leading=10.5,
                textColor=colors.HexColor("#0F172A"),
            ),
            "cell_bold": ParagraphStyle(
                "AERCellBold",
                parent=base_styles["Normal"],
                fontName=font_bold,
                fontSize=8,
                leading=10.5,
                textColor=colors.HexColor("#0F172A"),
            ),
        }

        story: list[Any] = []
        meta = report.metadata
        story.append(
            Paragraph(_xml_safe_raw(structured.title, supported_codepoints=supported_codepoints), styles["title"])
        )
        if structured.subtitle:
            story.append(
                Paragraph(
                    _xml_safe_raw(structured.subtitle, supported_codepoints=supported_codepoints),
                    styles["subtitle"],
                )
            )

        initiator_display = (
            meta.initiator.email
            or meta.initiator.user_id
            or f"Autonomous ({meta.initiator.source})"
        )
        duration_display = format_duration_display(meta.total_duration_ms, meta.total_duration_seconds)
        banner_rows = [
            [
                Paragraph("<b>Workflow</b>", styles["cell_bold"]),
                Paragraph(
                    _xml_safe_raw(f"{meta.workflow_name} ({meta.workflow_key})", supported_codepoints=supported_codepoints),
                    styles["cell"],
                ),
                Paragraph("<b>Status</b>", styles["cell_bold"]),
                Paragraph(
                    _xml_safe_raw(f"{meta.execution_status.upper()} ({structured.report_kind})", supported_codepoints=supported_codepoints),
                    styles["cell"],
                ),
            ],
            [
                Paragraph("<b>Instance ID</b>", styles["cell_bold"]),
                Paragraph(_xml_safe_raw(meta.instance_id, supported_codepoints=supported_codepoints), styles["cell"]),
                Paragraph("<b>Template</b>", styles["cell_bold"]),
                Paragraph(_xml_safe_raw(structured.template_id, supported_codepoints=supported_codepoints), styles["cell"]),
            ],
            [
                Paragraph("<b>Initiator</b>", styles["cell_bold"]),
                Paragraph(_xml_safe_raw(initiator_display, supported_codepoints=supported_codepoints), styles["cell"]),
                Paragraph("<b>Duration</b>", styles["cell_bold"]),
                Paragraph(_xml_safe_raw(duration_display, supported_codepoints=supported_codepoints), styles["cell"]),
            ],
        ]
        if report.epi_artifact_path:
            banner_rows.append(
                [
                    Paragraph("<b>EPI Artifact</b>", styles["cell_bold"]),
                    Paragraph(
                        _xml_safe(report.epi_artifact_path, supported_codepoints=supported_codepoints),
                        styles["cell"],
                    ),
                    Paragraph("<b>Report Cycle</b>", styles["cell_bold"]),
                    Paragraph(_xml_safe(meta.report_cycle, supported_codepoints=supported_codepoints), styles["cell"]),
                ]
            )

        banner_table = Table(
            banner_rows,
            colWidths=[1.05 * inch, usable_w * 0.5 - 1.05 * inch, 1.05 * inch, usable_w * 0.5 - 1.05 * inch],
        )
        banner_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8FAFC")),
                    ("BOX", (0, 0), (-1, -1), 0.75, colors.HexColor("#CBD5E1")),
                    ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#E2E8F0")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        story.append(banner_table)
        story.append(Spacer(1, 8))

        for sec in structured.sections:
            story.extend(
                self._build_section_flowables(sec, styles, usable_w, supported_codepoints=supported_codepoints)
            )

        safe_header_title = _apply_glyph_fallbacks(
            redact_string(strip_xml_control_chars(meta.workflow_name)),
            supported_codepoints,
        )
        doc.build(
            story,
            canvasmaker=lambda *args, **kw: _NumberedReportCanvas(
                *args, header_title=safe_header_title, font_name=font_reg, **kw
            ),
        )
        data = buf.getvalue()
        if not data.startswith(b"%PDF-"):
            raise ValueError("ReportLab did not emit a valid PDF header.")
        return data

    def _build_section_flowables(
        self,
        section: ReportSection,
        styles: dict[str, ParagraphStyle],
        usable_w: float,
        *,
        supported_codepoints: Optional[frozenset[int]] = None,
    ) -> list[Any]:
        flowables: list[Any] = [
            Paragraph(_xml_safe_raw(section.title, supported_codepoints=supported_codepoints), styles["h2"]),
            HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#E2E8F0"), spaceAfter=4),
        ]
        if section.summary:
            flowables.append(
                Paragraph(_xml_safe_raw(section.summary, supported_codepoints=supported_codepoints), styles["muted"])
            )

        if section.fields:
            kv_rows: list[list[Any]] = []
            for k, v in section.fields.items():
                if k in ("view_all_url", "view_more_url"):
                    safe_link = safe_http_url(v)
                    if safe_link:
                        escaped_href = xml_escape(safe_link, {'"': "&quot;"})
                        kv_rows.append(
                            [
                                Paragraph(
                                    _xml_safe_raw("More", supported_codepoints=supported_codepoints),
                                    styles["cell_bold"],
                                ),
                                Paragraph(
                                    f'<link href="{escaped_href}" color="#1D4ED8"><u>View All Categorized Mails in Workflow</u></link>',
                                    styles["cell"],
                                ),
                            ]
                        )
                        continue
                scalar_text = strip_xml_control_chars(format_scalar(v, max_len=6000))
                chunks = _split_text_for_kv_rows(scalar_text, chunk_len=900)
                for chunk_idx, chunk in enumerate(chunks):
                    row_label = format_label(k) if chunk_idx == 0 else f"{format_label(k)} (cont.)"
                    kv_rows.append(
                        [
                            Paragraph(
                                _xml_safe_raw(row_label, supported_codepoints=supported_codepoints),
                                styles["cell_bold"] if chunk_idx == 0 else styles["muted"],
                            ),
                            Paragraph(
                                _xml_safe_raw(chunk, max_len=1200, supported_codepoints=supported_codepoints),
                                styles["cell"],
                            ),
                        ]
                    )
            kv_tbl = Table(kv_rows, colWidths=[2.1 * inch, usable_w - 2.1 * inch], repeatRows=0)
            kv_tbl.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F1F5F9")),
                        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                        ("INNERGRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#E2E8F0")),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("LEFTPADDING", (0, 0), (-1, -1), 5),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                        ("TOPPADDING", (0, 0), (-1, -1), 3),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                    ]
                )
            )
            flowables.append(kv_tbl)
            flowables.append(Spacer(1, 5))

        if section.items:
            rendered_table = False
            if section.kind == "table":
                cols = collect_table_columns(section.items, max_columns=6)
                if cols:
                    col_w = usable_w / max(1, len(cols))
                    table_rows: list[list[Any]] = [
                        [
                            Paragraph(
                                _xml_safe_raw(format_label(c), supported_codepoints=supported_codepoints),
                                styles["cell_bold"],
                            )
                            for c in cols
                        ]
                    ]
                    for item in section.items:
                        row_cells = []
                        for c in cols:
                            val = item.get(c) if isinstance(item, dict) else item
                            row_cells.append(
                                Paragraph(
                                    _xml_safe(val, max_len=900, supported_codepoints=supported_codepoints),
                                    styles["cell"],
                                )
                            )
                        table_rows.append(row_cells)

                    tbl = Table(table_rows, colWidths=[col_w] * len(cols), repeatRows=1)
                    tbl.setStyle(
                        TableStyle(
                            [
                                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E2E8F0")),
                                ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                                ("INNERGRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#E2E8F0")),
                                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                                ("TOPPADDING", (0, 0), (-1, -1), 3),
                                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                            ]
                        )
                    )
                    flowables.append(tbl)
                    flowables.append(Spacer(1, 5))
                    rendered_table = True
            if not rendered_table:
                for idx, item in enumerate(section.items, start=1):
                    if isinstance(item, dict):
                        text = "; ".join(f"{format_label(k)}: {format_scalar(v, max_len=600)}" for k, v in item.items())
                    else:
                        text = format_scalar(item, max_len=600)
                    flowables.append(
                        Paragraph(
                            f"{idx}. {_xml_safe_raw(text, supported_codepoints=supported_codepoints)}",
                            styles["body"],
                        )
                    )

        if not section.summary and not section.fields and not section.items:
            flowables.append(Paragraph("No items recorded in this section.", styles["muted"]))

        flowables.append(Spacer(1, 4))
        return flowables
