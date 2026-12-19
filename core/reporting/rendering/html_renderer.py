"""
core/reporting/rendering/html_renderer.py
=========================================
Standalone, responsive, XSS-safe HTML5 report renderer.
Embeds clean inline CSS only — zero external scripts, remote assets, or tracking.
"""

from __future__ import annotations

import html
from typing import Any

from core.reporting.rendering.base import (
    BaseDocumentRenderer,
    FORMAT_CONTENT_TYPES,
    collect_table_columns,
    format_duration_display,
    format_label,
    format_scalar,
    safe_http_url,
)
from core.reporting.sanitizer import redact_string
from core.reporting.schemas import (
    NormalizedExecutionReport,
    RenderedReportContent,
    ReportSection,
)

_STATUS_BADGE_STYLES: dict[str, str] = {
    "completed": "background:#dcfce7;color:#166534;border:1px solid #86efac;",
    "failed": "background:#fee2e2;color:#991b1b;border:1px solid #fca5a5;",
    "stopped": "background:#fef3c7;color:#92400e;border:1px solid #fcd34d;",
}


def _esc(val: Any) -> str:
    """Strictly HTML-escape all untrusted text."""
    return html.escape(format_scalar(val), quote=True)


def _esc_raw(text: str) -> str:
    return html.escape(redact_string(str(text or "")), quote=True)


class HTMLReportRenderer(BaseDocumentRenderer):
    """Generates a self-contained UTF-8 HTML5 execution report with full XSS escaping."""

    format_name = "html"
    content_type = FORMAT_CONTENT_TYPES["html"]
    file_extension = "html"

    def render(
        self,
        report: NormalizedExecutionReport,
        structured: RenderedReportContent,
    ) -> bytes:
        meta = report.metadata
        status_lower = (meta.execution_status or "").strip().lower()
        badge_style = _STATUS_BADGE_STYLES.get(
            status_lower, "background:#e2e8f0;color:#1e293b;border:1px solid #cbd5e1;"
        )

        sections_html = "\n".join(self._render_section(sec) for sec in structured.sections)
        if not sections_html:
            sections_html = (
                '<section class="card"><h2>Summary</h2>'
                '<p class="muted">No additional structured sections available.</p></section>'
            )

        initiator_display = (
            meta.initiator.email
            or meta.initiator.user_id
            or f"Autonomous ({meta.initiator.source})"
        )
        duration_display = format_duration_display(meta.total_duration_ms, meta.total_duration_seconds)
        epi_html = (
            f'<div><span class="meta-label">EPI Artifact</span>'
            f'<span class="meta-value">{_esc(report.epi_artifact_path)}</span></div>'
            if report.epi_artifact_path
            else ""
        )

        doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>{_esc_raw(structured.title)}</title>
<style>
  :root {{
    --bg: #f8fafc;
    --surface: #ffffff;
    --border: #e2e8f0;
    --text: #0f172a;
    --muted: #475569;
    --accent: #1d4ed8;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    padding: 24px 16px;
    background: var(--bg);
    color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif;
    line-height: 1.5;
    font-size: 14px;
  }}
  .container {{ max-width: 960px; margin: 0 auto; }}
  .header-card {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-top: 4px solid var(--accent);
    border-radius: 8px;
    padding: 20px 24px;
    margin-bottom: 16px;
  }}
  .header-top {{
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: flex-start;
    gap: 12px;
  }}
  h1 {{ margin: 0; font-size: 20px; color: var(--text); }}
  .subtitle {{ margin: 4px 0 0; color: var(--muted); font-size: 13px; }}
  .badge {{
    display: inline-block;
    padding: 4px 10px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.04em;
  }}
  .meta-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
    gap: 12px;
    margin-top: 16px;
    padding-top: 14px;
    border-top: 1px solid var(--border);
  }}
  .meta-label {{ display: block; font-size: 11px; color: var(--muted); text-transform: uppercase; }}
  .meta-value {{ display: block; font-size: 13px; font-weight: 600; overflow-wrap: anywhere; }}
  .card {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 18px 22px;
    margin-bottom: 16px;
  }}
  h2 {{
    margin: 0 0 10px;
    font-size: 15px;
    color: var(--text);
    border-bottom: 1px solid var(--border);
    padding-bottom: 6px;
  }}
  p {{ margin: 0 0 10px; overflow-wrap: anywhere; }}
  .muted {{ color: var(--muted); font-size: 13px; }}
  .kv-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
    gap: 10px 16px;
  }}
  .kv-item {{ background: #f8fafc; padding: 8px 10px; border-radius: 6px; border: 1px solid var(--border); }}
  .kv-key {{ font-size: 11px; color: var(--muted); text-transform: uppercase; }}
  .kv-val {{ font-size: 13px; font-weight: 500; overflow-wrap: anywhere; margin-top: 2px; }}
  .table-wrap {{ overflow-x: auto; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 8px; font-size: 12.5px; }}
  th, td {{
    border: 1px solid var(--border);
    padding: 7px 9px;
    text-align: left;
    vertical-align: top;
    overflow-wrap: anywhere;
  }}
  th {{ background: #f1f5f9; font-weight: 600; }}
  ul.report-list {{ margin: 8px 0 0; padding-left: 18px; }}
  ul.report-list li {{ margin-bottom: 6px; overflow-wrap: anywhere; }}
  .footer {{
    text-align: center;
    color: var(--muted);
    font-size: 11.5px;
    margin-top: 18px;
    padding-top: 12px;
    border-top: 1px solid var(--border);
  }}
</style>
</head>
<body>
  <div class="container">
    <header class="header-card">
      <div class="header-top">
        <div>
          <h1>{_esc_raw(structured.title)}</h1>
          {f'<p class="subtitle">{_esc_raw(structured.subtitle)}</p>' if structured.subtitle else ''}
        </div>
        <span class="badge" style="{badge_style}">{_esc_raw(status_lower or "unknown")}</span>
      </div>
      <div class="meta-grid">
        <div><span class="meta-label">Workflow</span><span class="meta-value">{_esc_raw(meta.workflow_name)} ({_esc_raw(meta.workflow_key)})</span></div>
        <div><span class="meta-label">Template</span><span class="meta-value">{_esc_raw(structured.template_id)}</span></div>
        <div><span class="meta-label">Instance ID</span><span class="meta-value">{_esc_raw(meta.instance_id)}</span></div>
        <div><span class="meta-label">Report Cycle</span><span class="meta-value">{_esc(meta.report_cycle)}</span></div>
        <div><span class="meta-label">Initiator</span><span class="meta-value">{_esc_raw(initiator_display)}</span></div>
        <div><span class="meta-label">Duration</span><span class="meta-value">{_esc_raw(duration_display)}</span></div>
        {epi_html}
      </div>
    </header>
    {sections_html}
    <footer class="footer">
      Generated by SMBFlow Automated Execution Reporting &middot; Report Kind: {_esc_raw(structured.report_kind)} &middot; Generated At: {_esc(structured.generated_at)}
    </footer>
  </div>
</body>
</html>
"""
        return doc.encode("utf-8")

    def _render_section(self, section: ReportSection) -> str:
        title_html = f"<h2>{_esc_raw(section.title)}</h2>"
        summary_html = (
            f'<p class="muted">{_esc_raw(section.summary)}</p>'
            if section.summary
            else ""
        )

        fields_html = ""
        if section.fields:
            kv_parts: list[str] = []
            for k, v in section.fields.items():
                if k in ("view_all_url", "view_more_url"):
                    safe_link = safe_http_url(v)
                    if safe_link:
                        val_html = (
                            f'<a href="{html.escape(safe_link, quote=True)}" '
                            f'style="color:#1d4ed8;font-weight:600;text-decoration:none;">'
                            f'More &rarr; View All Categorized Mails</a>'
                        )
                    else:
                        val_html = _esc(v)
                else:
                    val_html = _esc(v)
                kv_parts.append(
                    f'<div class="kv-item"><div class="kv-key">{_esc_raw(format_label(k))}</div>'
                    f'<div class="kv-val">{val_html}</div></div>'
                )
            fields_html = f'<div class="kv-grid">{"".join(kv_parts)}</div>'

        items_html = ""
        if section.items:
            if section.kind == "table":
                cols = collect_table_columns(section.items)
                if cols:
                    headers = "".join(f"<th>{_esc_raw(format_label(c))}</th>" for c in cols)
                    rows = []
                    for item in section.items:
                        cells = "".join(
                            f"<td>{_esc(item.get(c) if isinstance(item, dict) else item)}</td>"
                            for c in cols
                        )
                        rows.append(f"<tr>{cells}</tr>")
                    items_html = (
                        f'<div class="table-wrap"><table><thead><tr>{headers}</tr></thead>'
                        f'<tbody>{"".join(rows)}</tbody></table></div>'
                    )
            if not items_html:
                lis = []
                for item in section.items:
                    if isinstance(item, dict):
                        text = "; ".join(f"{format_label(k)}: {format_scalar(v)}" for k, v in item.items())
                    else:
                        text = format_scalar(item)
                    lis.append(f"<li>{_esc_raw(text)}</li>")
                items_html = f'<ul class="report-list">{"".join(lis)}</ul>'

        if not summary_html and not fields_html and not items_html:
            summary_html = '<p class="muted">No items recorded in this section.</p>'

        return f'<section class="card">{title_html}{summary_html}{fields_html}{items_html}</section>'
