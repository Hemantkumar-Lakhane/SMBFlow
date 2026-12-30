"""SMTP message builder, recipient validator, error classifier, and transport sender for AER Phase 7."""

from __future__ import annotations

import html
import re
import smtplib
import socket
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import parseaddr
from typing import Any, Optional

from api.auth import is_synthetic_email
from core.reporting.delivery.config import AERDeliveryConfig
from core.reporting.rendering.base import (
    format_duration_display,
    format_scalar,
    safe_http_url,
    sanitize_error_message,
    strip_xml_control_chars,
)
from core.reporting.sanitizer import redact_string
from core.reporting.schemas import NormalizedExecutionReport, RenderedReportContent

_EMAIL_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$")
_SAFE_FILENAME_RE = re.compile(r"[^a-zA-Z0-9_-]+")
_ENHANCED_STATUS_RE = re.compile(r"\b([245]\.\d{1,3}\.\d{1,3})\b")

# RFC 3463 enhanced status codes that indicate permanent recipient/address failures.
_PERMANENT_RECIPIENT_ENHANCED_CODES = frozenset({
    "5.1.0",  # Other address status
    "5.1.1",  # Bad destination mailbox address
    "5.1.2",  # Bad destination system address
    "5.1.3",  # Bad destination mailbox address syntax
    "5.1.4",  # Destination mailbox address ambiguous
    "5.1.6",  # Destination mailbox has moved, No forwarding address
    "5.1.10", # Recipient address has null MX
    "5.2.1",  # Mailbox disabled, not accepting messages
    "5.2.2",  # Mailbox full (5xx permanent policy)
})

# RFC 3463 enhanced codes indicating temporary infrastructure/routing/system conditions
# even when wrapped inside an outer 5xx numeric SMTP code (plus explicit 521 server code).
_TRANSIENT_INFRA_ENHANCED_CODES = frozenset({
    "5.3.2",  # System not accepting network messages
    "5.4.0",  # Other or undefined network or routing status
    "5.4.1",  # No answer from host
    "5.4.2",  # Bad connection
    "5.4.3",  # Directory server failure
    "5.4.4",  # Unable to route
    "5.4.5",  # Mail system congestion
})


@dataclass(frozen=True)
class SMTPDeliveryResult:
    """Outcome of a single synchronous SMTP dispatch attempt."""

    accepted: bool
    retryable: bool
    error_category: Optional[str] = None
    error_message: Optional[str] = None
    smtp_response_code: Optional[int] = None
    message_id: Optional[str] = None
    ambiguous_acceptance: bool = False


def validate_recipient_email(
    email: Optional[str],
    *,
    user_id: Optional[str] = None,
) -> tuple[bool, Optional[str], Optional[str]]:
    """
    Strictly validate that a recipient email is single-address RFC-5322 compatible,
    free of header injection characters, and non-synthetic.

    Returns ``(is_valid, cleaned_email, failure_reason)``.
    """
    if not email or not isinstance(email, str):
        return False, None, "missing_recipient"
    if any(bad in email for bad in ("\r", "\n", "\x00", ",", ";")):
        return False, None, "invalid_recipient_characters"
    raw = email.strip()
    display_name, addr = parseaddr(raw)
    if display_name or not addr or addr != raw:
        return False, None, "invalid_recipient_format"
    if not _EMAIL_RE.match(addr) or len(addr) > 254:
        return False, None, "invalid_recipient_syntax"
    if is_synthetic_email(addr, user_id):
        return False, None, "synthetic_or_unverified_recipient"
    return True, addr, None


def build_stable_message_id(
    report_id: str,
    job_type: str,
    *,
    sender_email: str = "",
) -> str:
    """
    Generate a deterministic RFC-5322 Message-ID per logical delivery job so retries
    after ambiguous timeouts or crashes carry the identical Message-ID header.
    """
    domain = "aer.smbflow.local"
    _, parsed_sender = parseaddr(sender_email or "")
    if "@" in parsed_sender:
        candidate_dom = parsed_sender.split("@", 1)[1].strip().lower()
        if re.match(r"^[a-z0-9.-]+\.[a-z]{2,}$", candidate_dom):
            domain = candidate_dom
    safe_rep = re.sub(r"[^a-zA-Z0-9-]", "", str(report_id))
    safe_type = re.sub(r"[^a-zA-Z0-9_-]", "", str(job_type or "deliver"))
    return f"<aer-{safe_rep}.{safe_type}@{domain}>"


def safe_pdf_attachment_filename(workflow_key: str, instance_id: str) -> str:
    """Build a strictly sanitized PDF attachment filename without path segments."""
    clean_key = _SAFE_FILENAME_RE.sub("_", str(workflow_key or "workflow")).strip("_").lower()[:48] or "workflow"
    clean_id = _SAFE_FILENAME_RE.sub("", str(instance_id or ""))[:12] or "report"
    return f"smbflow-report-{clean_key}-{clean_id}.pdf"


def build_report_email_message(
    *,
    sender_email: str,
    recipient_email: str,
    message_id: str,
    report: NormalizedExecutionReport,
    structured: RenderedReportContent,
    pdf_bytes: Optional[bytes] = None,
    text_only: bool = False,
) -> EmailMessage:
    """
    Build a MIME-compliant multipart/alternative + PDF attachment message strictly from
    sanitized DTOs. Escapes all dynamic text in HTML and strips control chars.
    """
    meta = report.metadata
    summary = report.summary
    status_label = str(meta.execution_status or "completed").strip().upper()
    duration_str = format_duration_display(meta.total_duration_ms, meta.total_duration_seconds)
    started_str = format_scalar(meta.started_at)
    completed_str = format_scalar(meta.completed_at)
    short_ref = str(meta.instance_id)[:8]

    safe_wf_name = redact_string(
        strip_xml_control_chars(str(meta.workflow_name or "SMBFlow Workflow").replace("\r", " ").replace("\n", " ").strip())
    )
    is_no_attachment = bool(text_only or pdf_bytes is None or meta.workflow_key == "email_summarizer" or structured.template_id == "email_summarizer")
    subject = f"Your Inbox Summary — {safe_wf_name}" if is_no_attachment else f"[Isolate] Execution Report: {safe_wf_name} ({status_label})"

    concise = redact_string(strip_xml_control_chars(str(summary.concise_summary or "Execution completed.")))
    attachment_name = safe_pdf_attachment_filename(meta.workflow_key, meta.instance_id)

    raw_top_categories = structured.metadata.get("top_categories")
    top_categories: list[dict[str, Any]] = []
    if isinstance(raw_top_categories, list):
        for entry in raw_top_categories[:3]:
            if isinstance(entry, dict) and entry.get("category"):
                top_categories.append(
                    {
                        "category": redact_string(strip_xml_control_chars(str(entry.get("category")))),
                        "count": entry.get("count", 0),
                        "samples": [
                            redact_string(strip_xml_control_chars(str(s)))
                            for s in (entry.get("samples") or [])[:2]
                            if s
                        ],
                    }
                )
    total_categories = int(structured.metadata.get("total_categories") or len(top_categories) or 0)
    view_more_url = safe_http_url(structured.metadata.get("view_more_url"))

    if is_no_attachment:
        text_lines = [
            "Your Inbox Summary — Isolate",
            "=" * 50,
            f"Status : {status_label.title()}",
            f"Time   : {completed_str} ({duration_str})",
            "",
            "Summary",
            "-" * 50,
            concise,
        ]
    else:
        text_lines = [
            "Isolate Execution Report",
            "=" * 50,
            "Report Details",
            f"  Workflow         : {safe_wf_name} ({meta.workflow_key})",
            f"  Status           : {status_label} ({structured.report_kind})",
            f"  Instance ID      : {meta.instance_id}",
            f"  Report Cycle     : {meta.report_cycle}",
            f"  Created At       : {started_str}",
            f"  Completed At     : {completed_str}",
            f"  Duration         : {duration_str}",
            f"  Nodes Executed   : {summary.nodes_executed} (Succeeded: {summary.nodes_succeeded}, Failed: {summary.nodes_failed}, Skipped: {summary.nodes_skipped})",
            "",
            "Executive Summary",
            "-" * 50,
            concise,
        ]
    if top_categories:
        text_lines.extend(["", "Top Email Categories", "-" * 50])
        for cat in top_categories:
            sample_txt = f" | Samples: {'; '.join(cat['samples'])}" if cat["samples"] else ""
            text_lines.append(f"- {cat['category']} ({cat['count']} mail(s)){sample_txt}")
        if total_categories > len(top_categories):
            text_lines.append(f"... +{total_categories - len(top_categories)} more category(ies) (showing top {len(top_categories)} of {total_categories})")
    if view_more_url:
        text_lines.extend(["", f"More (View all categorized mails): {view_more_url}"])
    if pdf_bytes is not None and not is_no_attachment:
        text_lines.extend(["", f"Attachment: {attachment_name} (PDF report attached)."])
    plain_body = "\n".join(text_lines)

    status_colors = {
        "COMPLETED": ("#dcfce7", "#166534"),
        "FAILED": ("#fee2e2", "#991b1b"),
        "STOPPED": ("#fef3c7", "#92400e"),
    }
    bg_col, fg_col = status_colors.get(status_label, ("#e2e8f0", "#1e293b"))

    esc = lambda v: html.escape(str(v or ""), quote=True)
    categories_html = ""
    if top_categories:
        cat_rows = []
        for cat in top_categories:
            samples_html = (
                '<div style="color:#475569;font-size:12px;margin-top:3px;">'
                + esc(" • ".join(cat["samples"]))
                + "</div>"
                if cat["samples"]
                else ""
            )
            cat_rows.append(
                f'<tr>'
                f'<td style="padding:10px 12px;border-bottom:1px solid #e2e8f0;">'
                f'<strong style="color:#0f172a;">{esc(cat["category"])}</strong>{samples_html}'
                f'</td>'
                f'<td style="padding:10px 12px;border-bottom:1px solid #e2e8f0;text-align:right;width:120px;white-space:nowrap;">'
                f'<span style="display:inline-block;padding:3px 10px;border-radius:999px;background:#eff6ff;color:#1d4ed8;font-size:12px;font-weight:700;">{esc(cat["count"])} mail(s)</span>'
                f'</td>'
                f'</tr>'
            )
        extra_note = (
            f'<p style="margin:8px 0 0;color:#475569;font-size:12px;">Showing top {len(top_categories)} of {total_categories} categories.</p>'
            if total_categories > len(top_categories)
            else ""
        )
        categories_html = f"""
      <div style="margin-bottom:20px;">
        <div style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:0.06em;color:#475569;margin-bottom:8px;">Top Email Categories</div>
        <table style="width:100%;border-collapse:collapse;font-size:13px;border:1px solid #e2e8f0;border-radius:8px;background:#ffffff;">
          {"".join(cat_rows)}
        </table>
        {extra_note}
      </div>"""

    more_cta_html = (
        f"""
      <div style="margin:20px 0 6px;">
        <a href="{esc(view_more_url)}" style="display:inline-block;padding:11px 20px;background:#1d4ed8;color:#ffffff;text-decoration:none;border-radius:8px;font-size:13px;font-weight:600;">
          More &rarr; View All Categorized Mails
        </a>
      </div>"""
        if view_more_url
        else ""
    )

    subtitle_html = (
        "Your Daily Inbox Summary &amp; Priority Follow-Ups"
        if is_no_attachment
        else f"Execution Report &middot; {esc(structured.report_kind.title())}"
    )
    footer_html = (
        f'<p style="margin:18px 0 0;color:#64748b;font-size:12px;border-top:1px solid #e2e8f0;padding-top:12px;">'
        f'The full PDF report is attached as <strong>{esc(attachment_name)}</strong>.</p>'
        if (pdf_bytes is not None and not is_no_attachment)
        else '<p style="margin:18px 0 0;color:#64748b;font-size:12px;border-top:1px solid #e2e8f0;padding-top:12px;">Isolate &middot; Open your dashboard to review or approve drafted replies.</p>'
    )

    identification_html = "" if is_no_attachment else f"""
      <div style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:0.06em;color:#475569;margin:0 0 8px;">Workflow Identification</div>
      <table style="width:100%;border-collapse:collapse;margin:0 0 18px;font-size:13px;border:1px solid #e2e8f0;">
        <tr>
          <td style="padding:8px 12px;border-bottom:1px solid #e2e8f0;background:#f8fafc;color:#475569;width:155px;"><strong>Workflow</strong></td>
          <td style="padding:8px 12px;border-bottom:1px solid #e2e8f0;">{esc(safe_wf_name)} ({esc(meta.workflow_key)})</td>
        </tr>
        <tr>
          <td style="padding:8px 12px;border-bottom:1px solid #e2e8f0;background:#f8fafc;color:#475569;"><strong>Instance ID</strong></td>
          <td style="padding:8px 12px;border-bottom:1px solid #e2e8f0;font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:12px;">{esc(meta.instance_id)}</td>
        </tr>
        <tr>
          <td style="padding:8px 12px;border-bottom:1px solid #e2e8f0;background:#f8fafc;color:#475569;"><strong>Created At</strong></td>
          <td style="padding:8px 12px;border-bottom:1px solid #e2e8f0;">{esc(started_str)}</td>
        </tr>
        <tr>
          <td style="padding:8px 12px;border-bottom:1px solid #e2e8f0;background:#f8fafc;color:#475569;"><strong>Completed At</strong></td>
          <td style="padding:8px 12px;border-bottom:1px solid #e2e8f0;">{esc(completed_str)}</td>
        </tr>
        <tr>
          <td style="padding:8px 12px;border-bottom:1px solid #e2e8f0;background:#f8fafc;color:#475569;"><strong>Duration</strong></td>
          <td style="padding:8px 12px;border-bottom:1px solid #e2e8f0;">{esc(duration_str)}</td>
        </tr>
        <tr>
          <td style="padding:8px 12px;background:#f8fafc;color:#475569;"><strong>Nodes Summary</strong></td>
          <td style="padding:8px 12px;">Executed: {esc(summary.nodes_executed)} &middot; Succeeded: {esc(summary.nodes_succeeded)} &middot; Failed: {esc(summary.nodes_failed)} &middot; Skipped: {esc(summary.nodes_skipped)}</td>
        </tr>
      </table>"""

    html_body = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>{esc(subject)}</title>
</head>
<body style="margin:0;padding:28px 16px;background-color:#eef2ff;background:linear-gradient(180deg,#eef2ff 0%,#f8fafc 100%);font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Arial,sans-serif;color:#0f172a;font-size:14px;line-height:1.55;">
  <div style="max-width:680px;margin:0 auto;background:#ffffff;border:1px solid #cbd5e1;border-radius:12px;overflow:hidden;box-shadow:0 4px 18px rgba(15,23,42,0.06);">
    <div style="background-color:#1e3a8a;background:linear-gradient(135deg,#1e3a8a 0%,#1d4ed8 100%);padding:22px 24px;color:#ffffff;">
      <span style="display:inline-block;padding:4px 10px;border-radius:999px;font-size:11px;font-weight:700;background:{bg_col};color:{fg_col};letter-spacing:0.04em;">{esc(status_label)}</span>
      <h1 style="margin:10px 0 4px;font-size:20px;color:#ffffff;font-weight:700;">{"Your Inbox Summary" if is_no_attachment else esc(safe_wf_name)}</h1>
      <p style="margin:0;color:#dbeafe;font-size:13px;">{subtitle_html}</p>
    </div>

    <div style="padding:22px 24px;">
      {identification_html}

      <div style="background:#f8fafc;border:1px solid #e2e8f0;border-left:4px solid #1d4ed8;border-radius:6px;padding:14px 16px;margin-bottom:18px;">
        <div style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:0.06em;color:#475569;margin-bottom:6px;">{"Inbox Summary" if is_no_attachment else "Executive Summary"}</div>
        <p style="margin:0;color:#0f172a;white-space:pre-wrap;">{esc(concise)}</p>
      </div>
      {categories_html}
      {more_cta_html}
      {footer_html}
    </div>
  </div>
</body>
</html>"""

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender_email
    msg["To"] = recipient_email
    msg["Message-ID"] = message_id
    msg.set_content(plain_body)
    msg.add_alternative(html_body, subtype="html")
    if pdf_bytes is not None and not is_no_attachment:
        msg.add_attachment(
            pdf_bytes,
            maintype="application",
            subtype="pdf",
            filename=attachment_name,
        )
    return msg


def _decode_smtp_resp(resp: object) -> str:
    if isinstance(resp, (bytes, bytearray)):
        return bytes(resp).decode("utf-8", errors="replace")
    return str(resp or "")


def extract_enhanced_status_code(resp: object) -> Optional[str]:
    """Extract an RFC 3463 enhanced status code (e.g. '5.1.1', '4.2.1') if present."""
    text = _decode_smtp_resp(resp)
    match = _ENHANCED_STATUS_RE.search(text)
    return match.group(1) if match else None


def classify_smtp_response(
    code: Optional[int],
    resp: object = "",
    *,
    recipient_stage: bool = False,
    sender_stage: bool = False,
    default_message: Optional[str] = None,
) -> SMTPDeliveryResult:
    """
    Classify an individual SMTP numeric status + optional RFC 3463 enhanced status code.

    Policy:
      - Auth exceptions are handled earlier as `smtp_auth_failed` (non-retryable).
      - Numeric 4xx OR enhanced `4.x.y` -> retryable (`temporary_recipient_failure` at
        recipient stage, `smtp_temporary_failure` otherwise), preserving original code.
      - Numeric 5xx:
        - Temporary infra/relay/maintenance evidence (code 521 or enhanced `5.3.2` / `5.4.x`)
          -> retryable (`smtp_temporary_failure`).
        - Recipient-stage rejection OR enhanced `5.1.x`/`5.2.1`/`5.2.2` OR numeric 550/551/553
          at recipient stage -> permanent `invalid_recipient`.
        - Other permanent 5xx (501/502/503/552/554 with `5.5.x`/`5.6.x`/`5.7.x` or no enhanced
          status) -> permanent `smtp_permanent_rejection`.
      - Missing/unrecognized numeric code -> conservative retryable `unknown_smtp_error`.
    """
    resp_text = _decode_smtp_resp(resp).strip()
    enhanced = extract_enhanced_status_code(resp_text)
    msg_source = default_message or resp_text or (f"SMTP response {code}" if code is not None else "Unknown SMTP response")
    safe_msg = sanitize_error_message(msg_source)

    norm_code: Optional[int] = None
    if code is not None:
        try:
            norm_code = int(code)
        except (TypeError, ValueError):
            norm_code = None

    # 1. Explicit 4xx enhanced status (even if wrapped in 554 etc.) or numeric 4xx
    if (enhanced and enhanced.startswith("4.")) or (norm_code is not None and 400 <= norm_code < 500):
        category = "temporary_recipient_failure" if recipient_stage else "smtp_temporary_failure"
        return SMTPDeliveryResult(
            accepted=False,
            retryable=True,
            error_category=category,
            error_message=safe_msg,
            smtp_response_code=norm_code,
        )

    # 2. Numeric 5xx inspection
    if norm_code is not None and 500 <= norm_code < 600:
        if norm_code == 521 or (enhanced in _TRANSIENT_INFRA_ENHANCED_CODES):
            return SMTPDeliveryResult(
                accepted=False,
                retryable=True,
                error_category="smtp_temporary_failure",
                error_message=safe_msg,
                smtp_response_code=norm_code,
            )

        if not sender_stage and (
            enhanced in _PERMANENT_RECIPIENT_ENHANCED_CODES
            if recipient_stage
            else enhanced in (_PERMANENT_RECIPIENT_ENHANCED_CODES - {"5.1.0"})
        ):
            return SMTPDeliveryResult(
                accepted=False,
                retryable=False,
                error_category="invalid_recipient",
                error_message=safe_msg,
                smtp_response_code=norm_code,
            )

        if recipient_stage or (not sender_stage and norm_code in (551, 553)):
            return SMTPDeliveryResult(
                accepted=False,
                retryable=False,
                error_category="invalid_recipient",
                error_message=safe_msg,
                smtp_response_code=norm_code,
            )

        return SMTPDeliveryResult(
            accepted=False,
            retryable=False,
            error_category="smtp_permanent_rejection",
            error_message=safe_msg,
            smtp_response_code=norm_code,
        )

    # 3. Unknown / non-standard numeric response code
    return SMTPDeliveryResult(
        accepted=False,
        retryable=True,
        error_category="unknown_smtp_error",
        error_message=safe_msg,
        smtp_response_code=norm_code,
    )


def classify_recipients_refused_map(
    recipients_map: dict,
    *,
    message_id: Optional[str] = None,
) -> SMTPDeliveryResult:
    """
    Inspect every `(code, resp)` tuple in `SMTPRecipientsRefused.recipients` or
    `SMTP.send_message()` return dictionary without hardcoding 550.
    """
    if not isinstance(recipients_map, dict) or not recipients_map:
        return SMTPDeliveryResult(
            accepted=False,
            retryable=True,
            error_category="unknown_smtp_error",
            error_message="SMTP reported refused recipients without response details.",
            message_id=message_id,
        )

    per_entry: list[tuple[Optional[int], str, SMTPDeliveryResult]] = []
    for addr, raw_detail in recipients_map.items():
        if isinstance(raw_detail, (tuple, list)) and len(raw_detail) >= 2:
            r_code, r_resp = raw_detail[0], raw_detail[1]
        elif isinstance(raw_detail, (tuple, list)) and len(raw_detail) == 1:
            r_code, r_resp = raw_detail[0], ""
        else:
            r_code, r_resp = None, raw_detail

        classified = classify_smtp_response(
            r_code,
            r_resp,
            recipient_stage=True,
            default_message=f"Recipient {addr} refused ({r_code}): {_decode_smtp_resp(r_resp)}",
        )
        per_entry.append((classified.smtp_response_code, _decode_smtp_resp(r_resp), classified))

    permanent_entries = [entry for entry in per_entry if not entry[2].retryable]
    retryable_entries = [entry for entry in per_entry if entry[2].retryable]

    if permanent_entries:
        chosen_code, _, chosen_res = permanent_entries[0]
        summary_msg = "; ".join(entry[2].error_message or "" for entry in per_entry[:3])
        return SMTPDeliveryResult(
            accepted=False,
            retryable=False,
            error_category=chosen_res.error_category,
            error_message=sanitize_error_message(summary_msg),
            smtp_response_code=chosen_code,
            message_id=message_id,
        )

    chosen_code, _, chosen_res = retryable_entries[0]
    summary_msg = "; ".join(entry[2].error_message or "" for entry in per_entry[:3])
    return SMTPDeliveryResult(
        accepted=False,
        retryable=True,
        error_category=chosen_res.error_category,
        error_message=sanitize_error_message(summary_msg),
        smtp_response_code=chosen_code,
        message_id=message_id,
    )


def classify_smtp_exception(exc: Exception) -> SMTPDeliveryResult:
    """
    Classify SMTP/socket exceptions into permanent vs retryable delivery failures
    without exposing passwords, auth transcripts, or raw filesystem paths.
    """
    safe_msg = sanitize_error_message(f"{type(exc).__name__}: {exc}")

    if isinstance(exc, smtplib.SMTPAuthenticationError):
        raw_code = getattr(exc, "smtp_code", 535)
        try:
            auth_code = int(raw_code) if raw_code is not None else 535
        except (TypeError, ValueError):
            auth_code = 535
        return SMTPDeliveryResult(
            accepted=False,
            retryable=False,
            error_category="smtp_auth_failed",
            error_message=safe_msg,
            smtp_response_code=auth_code,
        )

    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return classify_recipients_refused_map(getattr(exc, "recipients", {}) or {})

    if isinstance(exc, smtplib.SMTPSenderRefused):
        return classify_smtp_response(
            getattr(exc, "smtp_code", None),
            getattr(exc, "smtp_error", ""),
            recipient_stage=False,
            sender_stage=True,
            default_message=safe_msg,
        )

    if isinstance(exc, smtplib.SMTPDataError):
        return classify_smtp_response(
            getattr(exc, "smtp_code", None),
            getattr(exc, "smtp_error", ""),
            recipient_stage=False,
            default_message=safe_msg,
        )

    if isinstance(exc, smtplib.SMTPConnectError):
        raw_code = getattr(exc, "smtp_code", None)
        try:
            conn_code = int(raw_code) if raw_code is not None else None
        except (TypeError, ValueError):
            conn_code = None
        return SMTPDeliveryResult(
            accepted=False,
            retryable=True,
            error_category="smtp_connection_failure",
            error_message=safe_msg,
            smtp_response_code=conn_code,
        )

    if isinstance(exc, smtplib.SMTPResponseException):
        return classify_smtp_response(
            getattr(exc, "smtp_code", None),
            getattr(exc, "smtp_error", ""),
            recipient_stage=False,
            default_message=safe_msg,
        )

    if isinstance(exc, (TimeoutError, socket.timeout)):
        return SMTPDeliveryResult(
            accepted=False,
            retryable=True,
            error_category="smtp_timeout_ambiguous",
            error_message=(
                "SMTP send timed out; server acceptance is ambiguous and a retry may result in duplicate delivery."
            ),
            ambiguous_acceptance=True,
        )

    if isinstance(
        exc,
        (
            smtplib.SMTPServerDisconnected,
            smtplib.SMTPHeloError,
        ),
    ):
        return SMTPDeliveryResult(
            accepted=False,
            retryable=True,
            error_category="smtp_connection_failure",
            error_message=safe_msg,
        )

    if isinstance(exc, smtplib.SMTPException):
        return SMTPDeliveryResult(
            accepted=False,
            retryable=True,
            error_category="unknown_smtp_error",
            error_message=safe_msg,
        )

    if isinstance(exc, (ConnectionError, OSError)):
        return SMTPDeliveryResult(
            accepted=False,
            retryable=True,
            error_category="smtp_connection_failure",
            error_message=safe_msg,
        )

    return SMTPDeliveryResult(
        accepted=False,
        retryable=True,
        error_category="unknown_smtp_error",
        error_message=safe_msg,
    )


class AEREmailSender:
    """Isolated synchronous SMTP transport honoring SMBFlow's existing SMTP_* env settings."""

    def __init__(self, config: Optional[AERDeliveryConfig] = None) -> None:
        self.config = config or AERDeliveryConfig.from_env()

    def send_message(self, msg: EmailMessage) -> SMTPDeliveryResult:
        """Send a pre-built EmailMessage over SMTP/STARTTLS or SMTP_SSL."""
        if not self.config.is_smtp_configured:
            return SMTPDeliveryResult(
                accepted=False,
                retryable=False,
                error_category="smtp_not_configured",
                error_message="SMTP delivery is not configured (SMTP_HOST and/or SMTP_FROM unset).",
            )

        issues = self.config.validate()
        if issues:
            return SMTPDeliveryResult(
                accepted=False,
                retryable=False,
                error_category="smtp_not_configured",
                error_message="; ".join(issues),
            )

        host = self.config.smtp_host.strip()
        port = self.config.smtp_port
        user = self.config.smtp_user.strip()
        password = self.config.smtp_password
        timeout = self.config.smtp_timeout_seconds
        msg_id = str(msg.get("Message-ID") or "").strip() or None

        try:
            context = ssl.create_default_context()
            if port == 465:
                with smtplib.SMTP_SSL(host, port, context=context, timeout=timeout) as server:
                    if user:
                        server.login(user, password)
                    refused = server.send_message(msg)
            else:
                with smtplib.SMTP(host, port, timeout=timeout) as server:
                    if self.config.smtp_starttls:
                        server.starttls(context=context)
                    if user:
                        server.login(user, password)
                    refused = server.send_message(msg)

            if refused:
                return classify_recipients_refused_map(refused, message_id=msg_id)

            return SMTPDeliveryResult(
                accepted=True,
                retryable=False,
                smtp_response_code=250,
                message_id=msg_id,
            )
        except Exception as exc:
            outcome = classify_smtp_exception(exc)
            return SMTPDeliveryResult(
                accepted=outcome.accepted,
                retryable=outcome.retryable,
                error_category=outcome.error_category,
                error_message=outcome.error_message,
                smtp_response_code=outcome.smtp_response_code,
                message_id=msg_id,
                ambiguous_acceptance=outcome.ambiguous_acceptance,
            )
