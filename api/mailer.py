"""
api/mailer.py
=============
System (transactional) email integration point.

This is intentionally a thin, honest boundary around the Python standard
library (``smtplib`` + ``email.message``) — NO new third-party dependency and
NO fake delivery. Behavior:

  • If SMTP is configured (SMTP_HOST + SMTP_FROM present), email is really sent.
  • If SMTP is NOT configured, we do NOT pretend to send. We log that delivery
    was skipped (never logging the token/link) and report the real status back
    to the caller, which decides whether the dev-only inspection path applies.

Distinct from ``integrations/connectors.py`` GmailConnector, which sends
*per-tenant workflow* customer emails via the Gmail API. That path is for
tenant business email; this module is for platform/system email (e.g. password
reset) and shares nothing with it by design.

CONSTANT — do not modify for business customization.
"""

from __future__ import annotations

import html
import os
import smtplib
import ssl
from email.message import EmailMessage

import structlog

log = structlog.get_logger()


def _env(name: str, default: str = "") -> str:
    return (os.getenv(name, default) or "").strip()


def is_email_configured() -> bool:
    """True only when the minimum SMTP settings are present."""
    return bool(_env("SMTP_HOST") and _env("SMTP_FROM"))


def app_base_url() -> str:
    """Public base URL of the frontend, used to build reset links."""
    return _env("APP_BASE_URL", "http://localhost:5173").rstrip("/")


def is_production() -> bool:
    return _env("ENVIRONMENT", "development").lower() == "production"


def dev_token_inspection_enabled() -> bool:
    """
    The dev-only reset-link inspection path is allowed ONLY when ALL hold:
      1. ENVIRONMENT is not "production"
      2. ALLOW_DEV_TOKEN_INSPECTION is explicitly "true" (never defaulted on)
      3. real email delivery is NOT configured
    In production this is always False regardless of the other flags.
    """
    if is_production():
        return False
    if _env("ALLOW_DEV_TOKEN_INSPECTION").lower() != "true":
        return False
    return not is_email_configured()


def _send_smtp_message(msg: EmailMessage, event_name: str, recipient_domain: str = "") -> bool:
    """Shared SMTP dispatch helper using configured environment credentials."""
    if not is_email_configured():
        log.info(
            f"{event_name}.email_skipped",
            reason="SMTP not configured (SMTP_HOST/SMTP_FROM unset)",
            recipient_domain=recipient_domain,
        )
        return False

    host = _env("SMTP_HOST")
    port = int(_env("SMTP_PORT", "587") or "587")
    user = _env("SMTP_USER")
    password = _env("SMTP_PASSWORD")
    use_starttls = _env("SMTP_STARTTLS", "true").lower() != "false"
    timeout = int(_env("SMTP_TIMEOUT_SECONDS", "15") or "15")

    try:
        if port == 465:
            context = ssl.create_default_context()
            with smtplib.SMTP_SSL(host, port, context=context, timeout=timeout) as server:
                if user:
                    server.login(user, password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=timeout) as server:
                if use_starttls:
                    server.starttls(context=ssl.create_default_context())
                if user:
                    server.login(user, password)
                server.send_message(msg)
        log.info(
            f"{event_name}.email_sent",
            recipient_domain=recipient_domain,
        )
        return True
    except Exception as e:
        log.error(f"{event_name}.email_failed", error=str(e))
        return False


def send_password_reset_email(to_email: str, reset_url: str) -> bool:
    """
    Attempt to send a password-reset email.

    Returns True if an email was actually handed off to an SMTP server,
    False if delivery was skipped (unconfigured) or failed. The raw reset URL
    is passed to the SMTP server only — it is never logged here.
    """
    sender = _env("SMTP_FROM")
    msg = EmailMessage()
    msg["Subject"] = "Reset your SMBFlow password"
    msg["From"] = sender
    msg["To"] = to_email
    msg.set_content(
        "We received a request to reset your SMBFlow password.\n\n"
        f"Use the link below to choose a new password:\n{reset_url}\n\n"
        "This link expires shortly and can be used only once. If you did not "
        "request a password reset, you can safely ignore this email — your "
        "password will not change."
    )
    domain = to_email.split("@")[-1] if "@" in to_email else ""
    return _send_smtp_message(msg, "password_reset", domain)


def _live_app_url() -> str:
    """Return the public live URL for customer-facing emails (never localhost)."""
    url = app_base_url().rstrip("/")
    if not url or "localhost" in url or "127.0.0.1" in url:
        return "https://smb-flow.vercel.app"
    return url


def send_enquiry_auto_reply(
    to_email: str,
    name: str,
    topic: str = "Request Live Demo",
    message: str = "",
) -> bool:
    """Send a clean, branded HTML + plain-text demo confirmation email."""
    sender = _env("SMTP_FROM")
    live_url = _live_app_url()
    safe_name = html.escape((name or "there").strip())
    safe_topic = html.escape(topic or "Request Live Demo")

    msg = EmailMessage()
    msg["Subject"] = f"[Isolate] Thanks for contacting Isolate — Your Live Demo Access"
    msg["From"] = sender
    msg["To"] = to_email
    msg.set_content(
        f"Hi {name or 'there'},\n\n"
        f"Thanks for contacting Isolate ({topic}).\n"
        f"Open Workspace: {live_url}/auth/signup\n"
        f"WhatsApp: https://wa.me/917276741762 (+91 72767 41762)\n"
    )
    msg.add_alternative(
        f"""<!DOCTYPE html>
<html>
<body style="margin:0;padding:24px;background-color:#F4F5F7;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;color:#0F172A;">
  <div style="max-width:560px;margin:0 auto;background:#FFFFFF;border:1px solid #E5E7EB;border-radius:12px;overflow:hidden;">
    <div style="padding:18px 24px;border-bottom:1px solid #F1F5F9;display:flex;align-items:center;">
      <span style="font-size:16px;font-weight:700;color:#0F172A;">Isolate</span>
      <span style="margin-left:8px;padding:2px 8px;border-radius:999px;background:#EFF6FF;color:#2563EB;font-size:11px;font-weight:600;">INFO</span>
    </div>
    <div style="padding:24px;">
      <h2 style="margin:0 0 18px;font-size:18px;font-weight:700;color:#0F172A;line-height:1.35;">
        Thanks for contacting Isolate — Your Live Demo Access
      </h2>
      <table style="width:100%;border-collapse:collapse;font-size:13px;margin-bottom:18px;border:1px solid #E2E8F0;border-radius:8px;">
        <tr style="border-bottom:1px solid #E2E8F0;">
          <td style="padding:10px 12px;color:#64748B;width:36%;background:#F8FAFC;">Name</td>
          <td style="padding:10px 12px;color:#0F172A;font-weight:500;">{safe_name}</td>
        </tr>
        <tr style="border-bottom:1px solid #E2E8F0;">
          <td style="padding:10px 12px;color:#64748B;background:#F8FAFC;">Request</td>
          <td style="padding:10px 12px;color:#0F172A;">{safe_topic}</td>
        </tr>
        <tr style="border-bottom:1px solid #E2E8F0;">
          <td style="padding:10px 12px;color:#64748B;background:#F8FAFC;">Live Workspace</td>
          <td style="padding:10px 12px;"><a href="{live_url}" style="color:#2563EB;text-decoration:underline;">{live_url}</a></td>
        </tr>
        <tr>
          <td style="padding:10px 12px;color:#64748B;background:#F8FAFC;">WhatsApp</td>
          <td style="padding:10px 12px;"><a href="https://wa.me/917276741762" style="color:#2563EB;text-decoration:none;">+91 72767 41762</a></td>
        </tr>
      </table>
      <div style="padding:12px 14px;background:#FFF7ED;border:1px solid #FED7AA;border-radius:8px;margin-bottom:20px;font-size:13px;line-height:1.5;">
        <div style="font-weight:700;color:#C2410C;margin-bottom:4px;">Recommended Next Step</div>
        <div style="color:#475569;">Open your workspace below to explore live workflows, or reply to this email anytime.</div>
      </div>
      <a href="{live_url}/auth/signup" style="display:inline-block;padding:11px 20px;background:#C84308;color:#FFFFFF;font-size:13px;font-weight:600;text-decoration:none;border-radius:8px;">
        Open Isolate Workspace
      </a>
    </div>
  </div>
</body>
</html>""",
        subtype="html",
    )
    domain = to_email.split("@")[-1] if "@" in to_email else ""
    return _send_smtp_message(msg, "enquiry_auto_reply", domain)


def send_enquiry_notification(
    name: str,
    email: str,
    phone: str = "",
    topic: str = "Request Live Demo",
    message: str = "",
) -> bool:
    """Notify the internal team with a clean HTML + plain-text enquiry card."""
    team_email = _env("SMTP_USER")
    sender = _env("SMTP_FROM")
    if not team_email:
        return False

    live_url = _live_app_url()
    safe_name = html.escape(name or "")
    safe_email = html.escape(email or "")
    safe_phone = html.escape(phone or "Not provided")
    safe_topic = html.escape(topic or "Request Live Demo")
    safe_message = html.escape(message or "No additional message")

    msg = EmailMessage()
    msg["Subject"] = f"[Isolate] New Enquiry: {topic} ({name})"
    msg["From"] = sender
    msg["To"] = team_email
    msg["Reply-To"] = email
    msg.set_content(
        f"New Enquiry: {topic} ({name})\n"
        f"Name: {name}\nEmail: {email}\nPhone: {phone or 'Not provided'}\nMessage: {message or '-'}\n"
    )
    msg.add_alternative(
        f"""<!DOCTYPE html>
<html>
<body style="margin:0;padding:24px;background-color:#F4F5F7;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;color:#0F172A;">
  <div style="max-width:560px;margin:0 auto;background:#FFFFFF;border:1px solid #E5E7EB;border-radius:12px;overflow:hidden;">
    <div style="padding:18px 24px;border-bottom:1px solid #F1F5F9;display:flex;align-items:center;">
      <span style="font-size:16px;font-weight:700;color:#0F172A;">Isolate</span>
      <span style="margin-left:8px;padding:2px 8px;border-radius:999px;background:#EFF6FF;color:#2563EB;font-size:11px;font-weight:600;">INFO</span>
    </div>
    <div style="padding:24px;">
      <h2 style="margin:0 0 18px;font-size:18px;font-weight:700;color:#0F172A;line-height:1.35;">
        New Enquiry: {safe_topic} ({safe_name})
      </h2>
      <table style="width:100%;border-collapse:collapse;font-size:13px;margin-bottom:18px;border:1px solid #E2E8F0;border-radius:8px;">
        <tr style="border-bottom:1px solid #E2E8F0;">
          <td style="padding:10px 12px;color:#64748B;width:36%;background:#F8FAFC;">Name</td>
          <td style="padding:10px 12px;color:#0F172A;font-weight:500;">{safe_name}</td>
        </tr>
        <tr style="border-bottom:1px solid #E2E8F0;">
          <td style="padding:10px 12px;color:#64748B;background:#F8FAFC;">Email</td>
          <td style="padding:10px 12px;"><a href="mailto:{safe_email}" style="color:#2563EB;text-decoration:underline;">{safe_email}</a></td>
        </tr>
        <tr style="border-bottom:1px solid #E2E8F0;">
          <td style="padding:10px 12px;color:#64748B;background:#F8FAFC;">Phone / WhatsApp</td>
          <td style="padding:10px 12px;color:#0F172A;">{safe_phone}</td>
        </tr>
        <tr style="border-bottom:1px solid #E2E8F0;">
          <td style="padding:10px 12px;color:#64748B;background:#F8FAFC;">Topic</td>
          <td style="padding:10px 12px;color:#0F172A;">{safe_topic}</td>
        </tr>
        <tr>
          <td style="padding:10px 12px;color:#64748B;background:#F8FAFC;">Message</td>
          <td style="padding:10px 12px;color:#0F172A;">{safe_message}</td>
        </tr>
      </table>
      <div style="padding:12px 14px;background:#FFF7ED;border:1px solid #FED7AA;border-radius:8px;margin-bottom:20px;font-size:13px;line-height:1.5;">
        <div style="font-weight:700;color:#C2410C;margin-bottom:4px;">Recommended Next Step</div>
        <div style="color:#475569;">Reply directly to <a href="mailto:{safe_email}" style="color:#2563EB;">{safe_email}</a> or reach out on WhatsApp.</div>
      </div>
      <a href="{live_url}" style="display:inline-block;padding:11px 20px;background:#C84308;color:#FFFFFF;font-size:13px;font-weight:600;text-decoration:none;border-radius:8px;">
        Open Isolate Console
      </a>
    </div>
  </div>
</body>
</html>""",
        subtype="html",
    )
    domain = team_email.split("@")[-1] if "@" in team_email else ""
    return _send_smtp_message(msg, "enquiry_notification", domain)


def send_campaign_ready_notification(
    to_email: str,
    product_name: str,
    posts: list[dict],
    campaign_url: str = "",
    attachments: list[dict] | None = None,
) -> bool:
    """Send the completed campaign package through SMTP with copy and media."""
    if not to_email or "@" not in to_email:
        return False
    safe_product = html.escape(product_name or "Product Launch")
    rows = []
    plain_rows = []
    for post in posts or []:
        platform = str(post.get("platform") or "Post")
        caption = str(post.get("caption") or "").strip()
        hashtags = post.get("hashtags") if isinstance(post.get("hashtags"), list) else []
        schedule = post.get("scheduledTime") or post.get("scheduled_at") or "Launch day"
        redirect = post.get("redirect_url") or post.get("redirectUrl") or post.get("website_url") or ""
        compose_url = ""
        compose_label = ""
        platform_key = platform.lower()
        if "linkedin" in platform_key:
            compose_url = "https://www.linkedin.com/feed/"
            compose_label = "Open LinkedIn"
        elif platform_key in {"x", "twitter"}:
            compose_url = "https://x.com/compose/post"
            compose_label = "Open X"
        elif "instagram" in platform_key:
            compose_url = "https://www.instagram.com/"
            compose_label = "Open Instagram"
        elif "youtube" in platform_key:
            compose_url = "https://studio.youtube.com/"
            compose_label = "Open YouTube Studio"
        elif "facebook" in platform_key:
            compose_url = "https://www.facebook.com/"
            compose_label = "Open Facebook"
        elif "newsletter" in platform_key or "email" in platform_key:
            compose_url = "mailto:?subject=" + html.escape(str(product_name or "Product Launch"))
            compose_label = "Draft Email"

        action_link = (
            f"<a href='{html.escape(compose_url)}' style='display:inline-block;margin-top:8px;padding:7px 12px;background:#2459d6;color:#fff;text-decoration:none;border-radius:6px;font-size:12px'>{compose_label}</a>"
            if compose_url else ""
        )
        details = "<br>".join(filter(None, [
            html.escape(" ".join(str(tag) for tag in hashtags)),
            html.escape(f"Scheduled: {schedule}"),
            html.escape(f"Link: {redirect}") if redirect else "",
        ]))
        rows.append(
            f"<tr><td style='padding:10px;border-bottom:1px solid #e2e8f0;font-weight:700'>{html.escape(platform)}</td>"
            f"<td style='padding:10px;border-bottom:1px solid #e2e8f0'>{html.escape(caption[:420])}<br><small>{details}</small>{action_link}</td></tr>"
        )
        plain_rows.append(f"{platform}: {caption[:420]}\nHashtags: {' '.join(str(tag) for tag in hashtags)}\nScheduled: {schedule}\nLink: {redirect}\nCompose: {compose_url}")
    msg = EmailMessage()
    msg["Subject"] = f"[Isolate] {product_name or 'Campaign'} is ready"
    msg["From"] = _env("SMTP_FROM")
    msg["To"] = to_email
    plain = f"Your {product_name or 'product'} campaign is ready to review.\n\n" + "\n\n".join(plain_rows)
    if campaign_url:
        plain += f"\n\nOpen campaign: {campaign_url}"
    msg.set_content(plain)
    link = f"<p><a href='{html.escape(campaign_url)}' style='display:inline-block;padding:10px 16px;background:#2459d6;color:#fff;text-decoration:none;border-radius:6px'>Open campaign workspace</a></p>" if campaign_url else ""
    msg.add_alternative(
        f"<div style='font-family:Arial,sans-serif;color:#172033;max-width:760px;margin:auto'>"
        f"<h1 style='color:#2459d6'>{safe_product} is ready</h1>"
        f"<p>Your completed campaign package is ready for review. {len(attachments or [])} generated asset(s) are attached.</p>"
        f"<table style='width:100%;border-collapse:collapse;border:1px solid #e2e8f0'><tr><th style='text-align:left;padding:10px'>Channel</th><th style='text-align:left;padding:10px'>Caption preview</th></tr>{''.join(rows)}</table>{link}</div>",
        subtype="html",
    )
    for attachment in attachments or []:
        content = attachment.get("content")
        if content:
            content_type = str(attachment.get("content_type") or "application/octet-stream")
            maintype, subtype = (content_type.split("/", 1) + ["octet-stream"])[:2] if "/" in content_type else ("application", "octet-stream")
            msg.add_attachment(
                content,
                maintype=maintype,
                subtype=subtype,
                filename=str(attachment.get("filename") or "campaign-asset"),
            )
    return _send_smtp_message(msg, "campaign_ready_notification", to_email.split("@")[-1])


def _admin_notification_recipient() -> str:
    return _env("ADMIN_NOTIFICATION_EMAIL") or _env("SMTP_USER") or _env("SMTP_FROM")


def send_workflow_access_request_notification(
    requester_email: str,
    requester_name: str,
    organization_name: str,
    workflow_name: str,
    workflow_key: str,
    reason: str,
    request_id: str,
) -> bool:
    """Email platform admins when a user requests workflow access."""
    recipient = _admin_notification_recipient()
    if not recipient:
        return False
    base = _live_app_url()
    review_url = f"{base}/admin/workflow-assignments?request_id={request_id}"
    requester_url = f"{base}/workflows/{workflow_key}"
    msg = EmailMessage()
    msg["Subject"] = f"[Isolate] Workflow access request: {workflow_name}"
    msg["From"] = _env("SMTP_FROM")
    msg["To"] = recipient
    msg.set_content(
        f"Workflow access request\n\nRequester: {requester_name or requester_email} <{requester_email}>\n"
        f"Organization: {organization_name}\nWorkflow: {workflow_name} ({workflow_key})\nReason: {reason}\n\n"
        f"Review and approve/reject: {review_url}\nOpen workflow: {requester_url}"
    )
    msg.add_alternative(
        f"<div style='font-family:Arial,sans-serif;color:#172033;max-width:680px;margin:auto'>"
        f"<h2 style='color:#2459d6'>Workflow access request</h2>"
        f"<table style='width:100%;border-collapse:collapse;border:1px solid #e2e8f0'>"
        f"<tr><td style='padding:10px;background:#f8fafc'>Requester</td><td style='padding:10px'>{html.escape(requester_name or requester_email)} &lt;{html.escape(requester_email)}&gt;</td></tr>"
        f"<tr><td style='padding:10px;background:#f8fafc'>Organization</td><td style='padding:10px'>{html.escape(organization_name)}</td></tr>"
        f"<tr><td style='padding:10px;background:#f8fafc'>Workflow</td><td style='padding:10px'>{html.escape(workflow_name)} ({html.escape(workflow_key)})</td></tr>"
        f"<tr><td style='padding:10px;background:#f8fafc'>Reason</td><td style='padding:10px'>{html.escape(reason)}</td></tr></table>"
        f"<p><a href='{html.escape(review_url)}' style='display:inline-block;padding:11px 18px;background:#2459d6;color:#fff;text-decoration:none;border-radius:6px'>Review request</a></p>"
        f"<p><a href='{html.escape(requester_url)}'>Open requested workflow</a></p></div>",
        subtype="html",
    )
    return _send_smtp_message(msg, "workflow_access_request", recipient.split("@")[-1])


def send_workflow_access_decision_notification(
    requester_email: str,
    workflow_name: str,
    workflow_key: str,
    decision: str,
    decided_by: str,
) -> bool:
    """Tell the requester when an admin approves or rejects access."""
    if not requester_email or "@" not in requester_email:
        return False
    base = _live_app_url()
    workflow_url = f"{base}/workflows/{workflow_key}"
    approved = decision.lower() == "approved"
    msg = EmailMessage()
    msg["Subject"] = f"[Isolate] Workflow access {decision}: {workflow_name}"
    msg["From"] = _env("SMTP_FROM")
    msg["To"] = requester_email
    msg.set_content(
        f"Your request for {workflow_name} was {decision} by {decided_by}.\n\n"
        + (f"Open workflow: {workflow_url}" if approved else "You can contact your administrator if you need access.")
    )
    action = f"<p><a href='{html.escape(workflow_url)}' style='display:inline-block;padding:11px 18px;background:#16a34a;color:#fff;text-decoration:none;border-radius:6px'>Open workflow</a></p>" if approved else ""
    msg.add_alternative(
        f"<div style='font-family:Arial,sans-serif;color:#172033;max-width:680px;margin:auto'>"
        f"<h2 style='color:{'#16a34a' if approved else '#dc2626'}'>Workflow access {html.escape(decision)}</h2>"
        f"<p>Your request for <strong>{html.escape(workflow_name)}</strong> was {html.escape(decision)} by {html.escape(decided_by)}.</p>{action}</div>",
        subtype="html",
    )
    return _send_smtp_message(msg, "workflow_access_decision", requester_email.split("@")[-1])
