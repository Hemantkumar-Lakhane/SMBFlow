"""
integrations/
=============
All external tool connectors. Every connector implements BaseConnector.
Business-specific configs (credentials, IDs) come from tenant_config.json.

PATTERN:
- Connectors are loaded by the ToolRegistry at workflow start
- They read credentials from the tenant config (stored in DB, injected at runtime)
- All methods are async

CONSTANT — the connector interface is constant.
MODIFY — add new connectors by extending BaseConnector.
"""

from __future__ import annotations

import json
import os
import re
import time
from abc import ABC, abstractmethod
from typing import Any, Optional

import httpx
import structlog

log = structlog.get_logger()


# ─────────────────────────────────────────────────────────────────────────────
# Base Connector Interface
# ─────────────────────────────────────────────────────────────────────────────

class BaseConnector(ABC):
    """
    All connectors implement this interface.
    Standardized: read / write / health_check.
    """

    def __init__(self, credentials: dict, config: dict = None):
        self.credentials = credentials
        self.config = config or {}
        self._client: Optional[httpx.AsyncClient] = None
        self._log = log.bind(connector=self.__class__.__name__)

    @abstractmethod
    async def authenticate(self) -> bool:
        """Establish authenticated session. Return True if successful."""
        ...

    @abstractmethod
    async def read(self, resource: str, filters: dict = None) -> list[dict]:
        """Read records. Returns list of dicts."""
        ...

    @abstractmethod
    async def write(self, resource: str, data: dict) -> dict:
        """Write a record. Returns created/updated record."""
        ...

    @abstractmethod
    async def health_check(self) -> bool:
        """Verify connection is alive."""
        ...

    async def _get(self, url: str, params: dict = None) -> dict:
        """Shared GET helper with error handling."""
        try:
            if not self._client:
                self._client = httpx.AsyncClient(timeout=30)
            resp = await self._client.get(url, params=params)
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            self._log.error("GET request failed", url=url, error=str(e))
            raise

    async def _post(self, url: str, data: dict, params: dict = None) -> dict:
        """Shared POST helper."""
        try:
            if not self._client:
                self._client = httpx.AsyncClient(timeout=30)
            resp = await self._client.post(url, json=data, params=params)
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            self._log.error("POST request failed", url=url, error=str(e))
            raise

    async def close(self) -> None:
        if self._client:
            await self._client.aclose()


# ─────────────────────────────────────────────────────────────────────────────
# HubSpot CRM Connector
# ─────────────────────────────────────────────────────────────────────────────

class HubSpotConnector(BaseConnector):
    """
    HubSpot CRM - contacts, deals, activities, tasks.
    Auth: API Key or OAuth2 access token.
    """

    BASE_URL = "https://api.hubapi.com"

    def __init__(self, credentials: dict, config: dict = None):
        super().__init__(credentials, config)
        self._api_key = credentials.get("api_key") or credentials.get("access_token")
        self._headers = {"Authorization": f"Bearer {self._api_key}"}

    async def authenticate(self) -> bool:
        try:
            result = await self._get(
                f"{self.BASE_URL}/crm/v3/objects/contacts",
                params={"limit": 1}
            )
            return True
        except Exception:
            return False

    async def read(self, resource: str, filters: dict = None) -> list[dict]:
        """Read CRM records. resource: 'contacts' | 'deals' | 'activities'"""
        filters = filters or {}
        endpoint = f"{self.BASE_URL}/crm/v3/objects/{resource}"
        params = {"limit": filters.get("limit", 100)}

        try:
            if not self._client:
                self._client = httpx.AsyncClient(
                    headers=self._headers, timeout=30
                )
            resp = await self._client.get(endpoint, params=params)
            resp.raise_for_status()
            data = resp.json()
            return data.get("results", [])
        except Exception as e:
            self._log.error("HubSpot read failed", resource=resource, error=str(e))
            return []

    async def write(self, resource: str, data: dict) -> dict:
        """Create or update a CRM record."""
        endpoint = f"{self.BASE_URL}/crm/v3/objects/{resource}"
        try:
            if not self._client:
                self._client = httpx.AsyncClient(headers=self._headers, timeout=30)
            resp = await self._client.post(endpoint, json={"properties": data})
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            self._log.error("HubSpot write failed", resource=resource, error=str(e))
            raise

    async def create_task(
        self, owner_id: str, subject: str, body: str, due_date: str = None
    ) -> dict:
        """Create a HubSpot task."""
        task_data = {
            "hs_task_subject": subject,
            "hs_task_body": body,
            "hs_task_status": "NOT_STARTED",
            "hs_task_priority": "HIGH",
            "hubspot_owner_id": owner_id,
        }
        if due_date:
            task_data["hs_timestamp"] = due_date
        return await self.write("tasks", task_data)

    async def update_property(
        self, object_type: str, object_id: str, properties: dict
    ) -> dict:
        """Update a CRM object's properties."""
        endpoint = f"{self.BASE_URL}/crm/v3/objects/{object_type}/{object_id}"
        try:
            if not self._client:
                self._client = httpx.AsyncClient(headers=self._headers, timeout=30)
            resp = await self._client.patch(endpoint, json={"properties": properties})
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            self._log.error("HubSpot property update failed", error=str(e))
            raise

    async def health_check(self) -> bool:
        return await self.authenticate()


# ─────────────────────────────────────────────────────────────────────────────
# Gmail Connector
# ─────────────────────────────────────────────────────────────────────────────

class GmailConnector(BaseConnector):
    """
    Gmail for sending and reading emails.
    Auth: OAuth2 via Google. Requires 'access_token' in credentials.
    Supports auto-refresh via 'refresh_token', 'client_id', and 'client_secret'.
    """

    BASE_URL = "https://gmail.googleapis.com/gmail/v1"

    def __init__(self, credentials: dict, config: dict = None, on_token_refreshed: Optional[Any] = None):
        super().__init__(credentials, config)
        self._access_token = credentials.get("access_token")
        self._refresh_token = credentials.get("refresh_token")
        self._client_id = credentials.get("client_id") or os.getenv("GOOGLE_CLIENT_ID")
        self._client_secret = credentials.get("client_secret") or os.getenv("GOOGLE_CLIENT_SECRET")
        self._expires_at = float(credentials.get("expires_at", 0))
        self._sender_alias = (config or {}).get("sender_alias", "")
        self._sender_name = (config or {}).get("sender_name", "OpsGrid")
        self._queue_for_approval = (config or {}).get("queue_for_approval", True)
        self._on_token_refreshed = on_token_refreshed
        self._last_error = None
        self._last_error_code = None
        self._last_error_reason = None

    def get_last_error_info(self) -> dict:
        return {
            "error_code": self._last_error_code,
            "error": self._last_error,
            "error_reason": self._last_error_reason,
        }

    async def refresh_access_token(self) -> bool:
        """Exchange refresh_token for a new access_token using Google OAuth token endpoint."""
        refresh_token = self._refresh_token or self.credentials.get("refresh_token")
        client_id = self._client_id or os.getenv("GOOGLE_CLIENT_ID")
        client_secret = self._client_secret or os.getenv("GOOGLE_CLIENT_SECRET")

        if not (refresh_token and client_id and client_secret):
            self._log.warning("Token refresh skipped — missing refresh_token, client_id, or client_secret")
            self._last_error_code = 401
            self._last_error = "Missing refresh token or Google OAuth client configuration."
            self._last_error_reason = "missing_credentials"
            return False

        try:
            async with httpx.AsyncClient(timeout=15) as client:
                resp = await client.post(
                    "https://oauth2.googleapis.com/token",
                    data={
                        "client_id": client_id,
                        "client_secret": client_secret,
                        "refresh_token": refresh_token,
                        "grant_type": "refresh_token",
                    }
                )
                if resp.status_code == 200:
                    data = resp.json()
                    new_token = data.get("access_token")
                    expires_in = int(data.get("expires_in", 3600))
                    if new_token:
                        self._access_token = new_token
                        self.credentials["access_token"] = new_token
                        self._expires_at = time.time() + expires_in
                        self.credentials["expires_at"] = self._expires_at

                        if self._client:
                            await self._client.aclose()
                            self._client = None

                        if callable(self._on_token_refreshed):
                            try:
                                res = self._on_token_refreshed(self.credentials)
                                if hasattr(res, "__await__"):
                                    await res
                            except Exception as ex:
                                self._log.error("Token refreshed callback error", error=str(ex))

                        self._log.info("Successfully refreshed Google OAuth access token")
                        return True
                
                err_msg = f"HTTP {resp.status_code} token refresh failed"
                try:
                    err_msg = resp.json().get("error_description") or resp.json().get("error") or err_msg
                except Exception:
                    pass
                self._last_error_code = resp.status_code
                self._last_error = err_msg
                self._last_error_reason = "refresh_failed"
                self._log.error("Google token refresh failed", status=resp.status_code, error=err_msg)
                return False
        except Exception as e:
            self._last_error_code = 500
            self._last_error = str(e)
            self._last_error_reason = "exception"
            self._log.error("Token refresh exception", error=str(e))
            return False

    async def _ensure_valid_token(self) -> bool:
        """Check if access token is valid or expired. Refresh if refresh_token is available."""
        if not self._access_token:
            return await self.refresh_access_token()

        # If token expires in less than 60 seconds
        if self._expires_at > 0 and time.time() >= self._expires_at - 60:
            return await self.refresh_access_token()

        return True

    async def authenticate(self) -> bool:
        try:
            valid_tok = await self._ensure_valid_token()
            if not valid_tok or not self._access_token:
                return False

            if not self._client:
                self._client = httpx.AsyncClient(
                    headers={"Authorization": f"Bearer {self._access_token}"},
                    timeout=30
                )
            resp = await self._client.get(f"{self.BASE_URL}/users/me/profile")

            if resp.status_code == 401:
                # Force refresh once on 401
                if await self.refresh_access_token():
                    self._client = httpx.AsyncClient(
                        headers={"Authorization": f"Bearer {self._access_token}"},
                        timeout=30
                    )
                    resp = await self._client.get(f"{self.BASE_URL}/users/me/profile")

            if resp.status_code != 200:
                err_detail = {}
                try:
                    err_detail = resp.json().get("error", {})
                except Exception:
                    pass
                msg = err_detail.get("message") or f"HTTP {resp.status_code} error from Gmail API profile check"
                self._last_error_code = resp.status_code
                self._last_error = msg
                self._last_error_reason = err_detail.get("errors", [{}])[0].get("reason", "auth_failed")

            return resp.status_code == 200
        except Exception as e:
            self._last_error = str(e)
            self._log.error("Gmail authenticate failed", error=str(e))
            return False

    async def read(self, resource: str, filters: dict = None) -> list[dict]:
        """Read recent emails. resource: 'messages' | 'threads'"""
        filters = filters or {}
        q = filters.get("q", "in:inbox")
        limit = filters.get("limit", 10)
        self._last_error = None
        self._last_error_code = None
        self._last_error_reason = None
        try:
            valid_tok = await self._ensure_valid_token()
            if not valid_tok or not self._access_token:
                if not self._last_error:
                    self._last_error_code = 401
                    self._last_error = "Missing or expired Google OAuth access token"
                    self._last_error_reason = "token_expired"
                return []

            if not self._client:
                self._client = httpx.AsyncClient(
                    headers={"Authorization": f"Bearer {self._access_token}"}, timeout=30
                )
            resp = await self._client.get(
                f"{self.BASE_URL}/users/me/{resource}",
                params={"q": q, "maxResults": limit}
            )

            if resp.status_code == 401:
                if await self.refresh_access_token():
                    self._client = httpx.AsyncClient(
                        headers={"Authorization": f"Bearer {self._access_token}"}, timeout=30
                    )
                    resp = await self._client.get(
                        f"{self.BASE_URL}/users/me/{resource}",
                        params={"q": q, "maxResults": limit}
                    )
                else:
                    if not self._last_error:
                        self._last_error_code = 401
                        self._last_error = "Google OAuth token refresh failed or token revoked"
                        self._last_error_reason = "refresh_failed"
                    return []

            if resp.status_code != 200:
                err_detail = {}
                try:
                    err_detail = resp.json().get("error", {})
                except Exception:
                    pass
                msg = err_detail.get("message") or f"HTTP {resp.status_code} error from Gmail API"
                errors_list = err_detail.get("errors", [])
                reason = errors_list[0].get("reason") if errors_list else ("accessNotConfigured" if "disabled" in msg.lower() else "forbidden")

                self._last_error_code = resp.status_code
                self._last_error = f"HTTP {resp.status_code}: {msg}"
                self._last_error_reason = reason
                self._log.error("Gmail read API error", status=resp.status_code, reason=reason, message=msg[:200])
                return []

            return resp.json().get("messages", [])
        except Exception as e:
            self._last_error = str(e)
            self._last_error_code = 500
            self._log.error("Gmail read failed", error=str(e))
            return []

    async def read_detailed_messages(self, query: str = "in:inbox", limit: int = 40) -> list[dict]:
        """Fetch and normalize detailed Gmail messages with full body decoding."""
        msg_stubs = await self.read("messages", {"q": query, "limit": limit})
        if not msg_stubs:
            return []

        import base64
        import re

        def _extract_body(payload: dict) -> tuple[str, str]:
            text_parts = []
            html_parts = []

            def _walk(part: dict):
                mime = part.get("mimeType", "")
                data = part.get("body", {}).get("data", "")
                if data:
                    try:
                        decoded = base64.urlsafe_b64decode(data.encode("utf-8")).decode("utf-8", errors="ignore")
                        if mime == "text/plain":
                            text_parts.append(decoded)
                        elif mime == "text/html":
                            html_parts.append(decoded)
                    except Exception:
                        pass
                for sub in part.get("parts", []):
                    _walk(sub)

            _walk(payload)

            if not text_parts and not html_parts:
                root_data = payload.get("body", {}).get("data", "")
                if root_data:
                    try:
                        decoded = base64.urlsafe_b64decode(root_data.encode("utf-8")).decode("utf-8", errors="ignore")
                        if payload.get("mimeType") == "text/html":
                            html_parts.append(decoded)
                        else:
                            text_parts.append(decoded)
                    except Exception:
                        pass

            full_text = "\n\n".join(t.strip() for t in text_parts if t.strip())
            full_html = "\n\n".join(h.strip() for h in html_parts if h.strip())

            def _clean_html_to_text(html_str: str) -> str:
                if not html_str:
                    return ""
                clean = re.sub(r'<style[^>]*>[\s\S]*?</style>', '', html_str, flags=re.I)
                clean = re.sub(r'<script[^>]*>[\s\S]*?</script>', '', clean, flags=re.I)
                clean = re.sub(r'<br\s*/?>', '\n', clean, flags=re.I)
                clean = re.sub(r'</p>', '\n\n', clean, flags=re.I)
                clean = re.sub(r'</li>', '\n', clean, flags=re.I)
                clean = re.sub(r'<[^>]+>', ' ', clean)
                clean = re.sub(r'&nbsp;', ' ', clean)
                clean = re.sub(r'&amp;', '&', clean)
                clean = re.sub(r'&lt;', '<', clean)
                clean = re.sub(r'&gt;', '>', clean)
                clean = re.sub(r'&quot;', '"', clean)
                # Strip zero-width and invisible unicode spacers commonly found in email preheaders
                clean = re.sub(r'[\u034f\u00a0\u200b\u200c\u200d\ufeff]+', ' ', clean)
                clean = re.sub(r'[ \t]+', ' ', clean)
                clean = re.sub(r'\n{3,}', '\n\n', clean)
                return clean.strip()

            def _filter_tracking_noise(text: str) -> str:
                if not text:
                    return ""
                # Strip excessive tracking query params from URLs
                text = re.sub(r'https?://[^\s]+', lambda m: m.group(0).split('?')[0] if any(k in m.group(0) for k in ('trkEmail', 'trk=', 'lipi=', 'midToken', 'textfooterglimmer')) else m.group(0), text)
                lines = []
                for line in text.splitlines():
                    line_str = line.strip()
                    if not line_str:
                        lines.append("")
                        continue
                    lower = line_str.lower()
                    if any(bad in lower for bad in ('textfooterglimmer', 'trkemail=', 'to manage your email preferences', 'click here to unsubscribe', 'linkedin corporation', 'reddit, inc.')):
                        continue
                    lines.append(line.rstrip())
                return re.sub(r'\n{3,}', '\n\n', "\n".join(lines)).strip()

            # If plain text is empty or dominated by tracking footer, use cleaned HTML
            if not full_text or 'textfooterglimmer' in full_text or 'trkemail=' in full_text.lower():
                if full_html:
                    html_text = _clean_html_to_text(full_html)
                    if html_text:
                        full_text = html_text

            full_text = _filter_tracking_noise(full_text)

            return full_text, full_html

        detailed = []
        for stub in msg_stubs:
            msg_id = stub.get("id")
            if not msg_id:
                continue
            try:
                resp = await self._client.get(f"{self.BASE_URL}/users/me/messages/{msg_id}?format=full")
                if resp.status_code == 200:
                    data = resp.json()
                    headers = {h.get("name", "").lower(): h.get("value", "") for h in data.get("payload", {}).get("headers", [])}
                    snippet = data.get("snippet", "")
                    full_text, full_html = _extract_body(data.get("payload", {}))
                    body_content = full_text if full_text else snippet
                    is_auto = bool(
                        "list-unsubscribe" in headers
                        or headers.get("auto-submitted") in ("auto-generated", "auto-replied")
                        or "noreply" in headers.get("from", "").lower()
                        or "no-reply" in headers.get("from", "").lower()
                        or headers.get("precedence") in ("bulk", "list")
                    )

                    detailed.append({
                        "email_id": msg_id,
                        "thread_id": data.get("threadId", ""),
                        "from": headers.get("from", "Unknown Sender"),
                        "to": headers.get("to", ""),
                        "subject": headers.get("subject", "(No Subject)"),
                        "body": body_content,
                        "snippet": snippet,
                        "html_body": full_html,
                        "received_at": headers.get("date", ""),
                        "labels": data.get("labelIds", []),
                        "is_automated": is_auto,
                        "list_unsubscribe": headers.get("list-unsubscribe", ""),
                        "data_origin": "real_gmail"
                    })
            except Exception as e:
                self._log.warning("Failed to fetch detailed message", msg_id=msg_id, error=str(e))
        return detailed


    async def write(self, resource: str, data: dict) -> dict:
        """Send an email. data: {to, subject, body}"""
        return await self.send_email(
            to=data["to"],
            subject=data["subject"],
            body=data["body"],
            from_name=data.get("from_name", self._sender_name),
        )

    async def send_email(
        self,
        to: str,
        subject: str,
        body: str,
        from_name: str = None,
        cc: Optional[list[str]] = None,
        attachments: Optional[list[dict]] = None,
        html_body: Optional[str] = None,
    ) -> dict:
        """Send email via Gmail API, optionally with binary attachments.

        Each attachment is ``{"filename", "content", "content_type"}``, where
        content is bytes (or a bytearray). Keeping attachment construction here
        means all Gmail sends use the same authenticated transport.
        """
        if self._queue_for_approval:
            # In approval mode, store as draft rather than sending
            self._log.info("Email queued for approval", to=to, subject=subject)
            return {"queued": True, "to": to, "subject": subject}

        import base64
        from email.mime.text import MIMEText
        from email.mime.multipart import MIMEMultipart
        from email.mime.base import MIMEBase
        from email import encoders

        sender = f"{from_name or self._sender_name} <{self._sender_alias}>"
        if attachments:
            msg = MIMEMultipart("mixed")
            alternative = MIMEMultipart("alternative")
            alternative.attach(MIMEText(body, "plain", "utf-8"))
            if html_body:
                alternative.attach(MIMEText(html_body, "html", "utf-8"))
            msg.attach(alternative)
            for attachment in attachments:
                content = attachment.get("content", b"")
                if isinstance(content, bytearray):
                    content = bytes(content)
                if not isinstance(content, bytes):
                    continue
                content_type = attachment.get("content_type") or "application/octet-stream"
                maintype, subtype = content_type.split("/", 1) if "/" in content_type else ("application", "octet-stream")
                part = MIMEBase(maintype, subtype)
                part.set_payload(content)
                encoders.encode_base64(part)
                part.add_header("Content-Disposition", "attachment", filename=attachment.get("filename", "asset"))
                msg.attach(part)
        else:
            msg = MIMEText(body, "plain", "utf-8")
        msg["to"] = to
        msg["from"] = sender
        msg["subject"] = subject
        if cc:
            msg["cc"] = ", ".join(cc)

        raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()

        try:
            if not self._client:
                self._client = httpx.AsyncClient(
                    headers={"Authorization": f"Bearer {self._access_token}"}, timeout=30
                )
            resp = await self._client.post(
                f"{self.BASE_URL}/users/me/messages/send",
                json={"raw": raw}
            )
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            self._log.error("Gmail send failed", error=str(e))
            raise

    async def health_check(self) -> bool:
        return await self.authenticate()


# ─────────────────────────────────────────────────────────────────────────────
# Google Workspace Connector (Calendar & Drive)
# ─────────────────────────────────────────────────────────────────────────────

class GoogleWorkspaceConnector(BaseConnector):
    """
    Google Workspace for Calendar scheduling and Drive document storage.
    Auth: OAuth2 via Google. Reuses token refresh logic from GmailConnector.
    """

    CALENDAR_BASE_URL = "https://www.googleapis.com/calendar/v3"
    DRIVE_BASE_URL = "https://www.googleapis.com/drive/v3"
    MEET_BASE_URL = "https://meet.googleapis.com/v2"

    def __init__(self, credentials: dict, config: dict = None, on_token_refreshed: Optional[Any] = None):
        super().__init__(credentials, config)
        self._access_token = credentials.get("access_token")
        self._refresh_token = credentials.get("refresh_token")
        self._client_id = credentials.get("client_id") or os.getenv("GOOGLE_CLIENT_ID")
        self._client_secret = credentials.get("client_secret") or os.getenv("GOOGLE_CLIENT_SECRET")
        self._expires_at = float(credentials.get("expires_at", 0))
        self._default_folder_id = (config or {}).get("default_folder_id", "")
        self._on_token_refreshed = on_token_refreshed

    async def refresh_access_token(self) -> bool:
        """Exchange refresh_token for a new access_token using Google OAuth token endpoint."""
        refresh_token = self._refresh_token or self.credentials.get("refresh_token")
        client_id = self._client_id or os.getenv("GOOGLE_CLIENT_ID")
        client_secret = self._client_secret or os.getenv("GOOGLE_CLIENT_SECRET")

        if not (refresh_token and client_id and client_secret):
            self._log.warning("Token refresh skipped — missing credentials")
            return False

        try:
            async with httpx.AsyncClient(timeout=15) as client:
                resp = await client.post(
                    "https://oauth2.googleapis.com/token",
                    data={
                        "client_id": client_id,
                        "client_secret": client_secret,
                        "refresh_token": refresh_token,
                        "grant_type": "refresh_token",
                    }
                )
                if resp.status_code == 200:
                    data = resp.json()
                    new_token = data.get("access_token")
                    expires_in = int(data.get("expires_in", 3600))
                    if new_token:
                        self._access_token = new_token
                        self.credentials["access_token"] = new_token
                        self._expires_at = time.time() + expires_in
                        self.credentials["expires_at"] = self._expires_at

                        if self._client:
                            await self._client.aclose()
                            self._client = None

                        if callable(self._on_token_refreshed):
                            try:
                                res = self._on_token_refreshed(self.credentials)
                                if hasattr(res, "__await__"):
                                    await res
                            except Exception as ex:
                                self._log.error("Token refreshed callback error", error=str(ex))

                        return True
                return False
        except Exception as e:
            self._log.error("Google Workspace token refresh failed", error=str(e))
            return False

    async def _ensure_valid_token(self) -> bool:
        if not self._access_token:
            return await self.refresh_access_token()
        if self._expires_at > 0 and time.time() >= self._expires_at - 60:
            return await self.refresh_access_token()
        return True

    async def authenticate(self) -> bool:
        try:
            await self._ensure_valid_token()
            if not self._access_token:
                return False
            if not self._client:
                self._client = httpx.AsyncClient(
                    headers={"Authorization": f"Bearer {self._access_token}"}, timeout=30
                )
            resp = await self._client.get(f"{self.CALENDAR_BASE_URL}/users/me/calendarList", params={"maxResults": 1})
            return resp.status_code in (200, 403, 404)  # 200 if calendar scope granted, 403 if only drive/email granted
        except Exception as e:
            self._log.error("Google Workspace authenticate failed", error=str(e))
            return False

    async def read(self, resource: str, filters: dict = None) -> list[dict]:
        """Read Calendar events or Drive files. resource: 'events' | 'files'"""
        filters = filters or {}
        try:
            limit = max(1, int(filters.get("limit", 20)))
        except (TypeError, ValueError):
            limit = 20
        token_ready = await self._ensure_valid_token()
        if not self._access_token:
            if filters.get("raise_on_error"):
                raise RuntimeError("Google Workspace OAuth could not provide an access token.")
            return []
        if not token_ready and filters.get("raise_on_error"):
            raise RuntimeError("Google Workspace OAuth token refresh failed.")

        try:
            if not self._client:
                self._client = httpx.AsyncClient(
                    headers={"Authorization": f"Bearer {self._access_token}"}, timeout=30
                )

            if resource == "calendars":
                items = []
                page_token = None
                while len(items) < limit:
                    params = {"maxResults": min(limit - len(items), 250), "showHidden": "false"}
                    if page_token:
                        params["pageToken"] = page_token
                    resp = await self._client.get(f"{self.CALENDAR_BASE_URL}/users/me/calendarList", params=params)
                    if resp.status_code != 200:
                        if filters.get("raise_on_error"):
                            resp.raise_for_status()
                        break
                    payload = resp.json()
                    items.extend(payload.get("items", []))
                    page_token = payload.get("nextPageToken")
                    if not page_token:
                        break
                return items
            elif resource == "events":
                from urllib.parse import quote
                calendar_id = quote(str(filters.get("calendar_id", "primary")), safe="")
                params = {
                    "maxResults": min(limit, 2500),
                    "orderBy": "startTime",
                    "singleEvents": "true",
                }
                if filters.get("time_min"):
                    params["timeMin"] = filters["time_min"]
                if filters.get("time_max"):
                    params["timeMax"] = filters["time_max"]
                items = []
                while len(items) < limit:
                    page_params = {**params, "maxResults": min(limit - len(items), 2500)}
                    if page_token := filters.get("page_token"):
                        page_params["pageToken"] = page_token
                    resp = await self._client.get(f"{self.CALENDAR_BASE_URL}/calendars/{calendar_id}/events", params=page_params)
                    if resp.status_code != 200:
                        if filters.get("raise_on_error"):
                            resp.raise_for_status()
                        break
                    payload = resp.json()
                    items.extend(payload.get("items", []))
                    next_page_token = payload.get("nextPageToken")
                    if not next_page_token:
                        break
                    filters = {**filters, "page_token": next_page_token}
                return items
            elif resource == "files":
                q = filters.get("q", "trashed = false")
                resp = await self._client.get(
                    f"{self.DRIVE_BASE_URL}/files",
                    params={"pageSize": limit, "q": q, "fields": "files(id, name, mimeType, modifiedTime, webViewLink)"}
                )
                if resp.status_code == 200:
                    return resp.json().get("files", [])
            return []
        except Exception as e:
            self._log.error("Google Workspace read failed", resource=resource, error=str(e))
            if filters.get("raise_on_error"):
                raise
            return []

    async def write(self, resource: str, data: dict) -> dict:
        """Write Calendar event or upload metadata."""
        await self._ensure_valid_token()
        if resource == "events":
            return await self.schedule_event(
                summary=data.get("summary", "Appointment"),
                description=data.get("description", ""),
                start_iso=data.get("start_iso", ""),
                end_iso=data.get("end_iso", ""),
                attendees=data.get("attendees", []),
            )
        raise NotImplementedError(f"Resource {resource} write not supported")

    async def schedule_event(
        self,
        summary: str,
        description: str,
        start_iso: str,
        end_iso: str,
        attendees: Optional[list[str]] = None,
        calendar_id: str = "primary",
    ) -> dict:
        """Schedule a meeting in Google Calendar."""
        await self._ensure_valid_token()
        if not self._access_token:
            return {"error": "Authentication token missing"}

        payload: dict[str, Any] = {
            "summary": summary,
            "description": description,
            "start": {"dateTime": start_iso},
            "end": {"dateTime": end_iso},
        }
        if attendees:
            payload["attendees"] = [{"email": a} for a in attendees]

        try:
            if not self._client:
                self._client = httpx.AsyncClient(
                    headers={"Authorization": f"Bearer {self._access_token}"}, timeout=30
                )
            resp = await self._client.post(
                f"{self.CALENDAR_BASE_URL}/calendars/{calendar_id}/events",
                json=payload
            )
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            self._log.error("Google Calendar schedule event failed", error=str(e))
            raise

    async def list_conference_records(self, meeting_code: Optional[str] = None, page_size: int = 10) -> list[dict]:
        """
        List conference records from Google Meet API v2.
        Reference: https://developers.google.com/workspace/meet/api/reference/rest/v2/conferenceRecords/list
        """
        await self._ensure_valid_token()
        if not self._access_token:
            return []

        try:
            if not self._client:
                self._client = httpx.AsyncClient(
                    headers={"Authorization": f"Bearer {self._access_token}"}, timeout=30
                )
            params: dict[str, Any] = {"pageSize": page_size}
            if meeting_code:
                clean_code = meeting_code.strip().lower()
                params["filter"] = f'space.meetingCode="{clean_code}"'

            resp = await self._client.get(f"{self.MEET_BASE_URL}/conferenceRecords", params=params)
            if resp.status_code == 200:
                return resp.json().get("conferenceRecords", [])
            elif resp.status_code == 404:
                return []
            else:
                self._log.warning("list_conference_records response", status=resp.status_code, body=resp.text[:200])
                return []
        except Exception as e:
            self._log.error("Google Meet list_conference_records failed", error=str(e))
            return []

    async def list_transcripts(self, conference_record_name: str) -> list[dict]:
        """
        List transcripts for a conference record.
        Reference: https://developers.google.com/workspace/meet/api/reference/rest/v2/conferenceRecords.transcripts/list
        """
        await self._ensure_valid_token()
        if not self._access_token or not conference_record_name:
            return []

        try:
            if not self._client:
                self._client = httpx.AsyncClient(
                    headers={"Authorization": f"Bearer {self._access_token}"}, timeout=30
                )
            resp = await self._client.get(f"{self.MEET_BASE_URL}/{conference_record_name}/transcripts")
            if resp.status_code == 200:
                return resp.json().get("transcripts", [])
            return []
        except Exception as e:
            self._log.error("Google Meet list_transcripts failed", conf=conference_record_name, error=str(e))
            return []

    async def list_transcript_entries(self, transcript_name: str, max_entries: int = 500) -> list[dict]:
        """
        Retrieve paginated transcript entries for a transcript resource.
        Reference: https://developers.google.com/workspace/meet/api/reference/rest/v2/conferenceRecords.transcripts.entries/list
        """
        await self._ensure_valid_token()
        if not self._access_token or not transcript_name:
            return []

        all_entries: list[dict] = []
        page_token = None

        try:
            if not self._client:
                self._client = httpx.AsyncClient(
                    headers={"Authorization": f"Bearer {self._access_token}"}, timeout=30
                )

            while len(all_entries) < max_entries:
                params: dict[str, Any] = {"pageSize": 100}
                if page_token:
                    params["pageToken"] = page_token

                resp = await self._client.get(f"{self.MEET_BASE_URL}/{transcript_name}/entries", params=params)
                if resp.status_code != 200:
                    break

                data = resp.json()
                entries = data.get("transcriptEntries", [])
                all_entries.extend(entries)

                page_token = data.get("nextPageToken")
                if not page_token:
                    break

            return all_entries
        except Exception as e:
            self._log.error("Google Meet list_transcript_entries failed", transcript=transcript_name, error=str(e))
            return all_entries

    async def read_drive_doc_text(self, document_id: str) -> Optional[str]:
        """
        Retrieve transcript text directly if Google Meet exported it as a Google Doc to Google Drive.
        """
        await self._ensure_valid_token()
        if not self._access_token or not document_id:
            return None

        try:
            if not self._client:
                self._client = httpx.AsyncClient(
                    headers={"Authorization": f"Bearer {self._access_token}"}, timeout=30
                )
            resp = await self._client.get(
                f"{self.DRIVE_BASE_URL}/files/{document_id}/export",
                params={"mimeType": "text/plain"}
            )
            if resp.status_code == 200:
                return resp.text.strip()
            return None
        except Exception as e:
            self._log.warning("Failed to export Drive transcript document", doc_id=document_id, error=str(e))
            return None

    async def resolve_google_meet_transcript(self, meet_url_or_code: str) -> dict:
        """
        Resolves Google Meet session, conference records, and transcripts end-to-end.
        """
        await self._ensure_valid_token()
        if not self._access_token:
            return {
                "status": "auth_required",
                "meeting_code": meet_url_or_code,
                "message": "Google Workspace OAuth connection is not authorized or token has expired."
            }

        clean = meet_url_or_code.strip()
        code_match = re.search(r"([a-z0-9]{3,4}-[a-z0-9]{3,4}-[a-z0-9]{3,4})", clean.lower())
        if code_match:
            meeting_code = code_match.group(1)
        else:
            clean_part = clean.split("/")[-1].split("?")[0]
            meeting_code = re.sub(r"[^a-zA-Z0-9-]", "", clean_part).lower()

        if len(meeting_code) < 3:
            return {
                "status": "error",
                "meeting_code": meeting_code,
                "message": f"Invalid Google Meet identifier '{meet_url_or_code}'."
            }

        conf_records = await self.list_conference_records(meeting_code=meeting_code)
        if not conf_records:
            return {
                "status": "no_conference_records",
                "meeting_code": meeting_code,
                "message": f"No conference record found for Google Meet code '{meeting_code}'. Conference records are only generated once a meeting starts."
            }

        latest_record = conf_records[0]
        rec_name = latest_record.get("name", "")

        transcripts = await self.list_transcripts(conference_record_name=rec_name)
        if not transcripts:
            end_time = latest_record.get("endTime")
            if not end_time:
                return {
                    "status": "in_progress",
                    "meeting_code": meeting_code,
                    "conference_record": rec_name,
                    "message": f"Meeting '{meeting_code}' is currently active or transcript is still finalizing."
                }
            return {
                "status": "no_transcript",
                "meeting_code": meeting_code,
                "conference_record": rec_name,
                "message": f"Conference record '{rec_name}' has concluded, but no transcript artifact was recorded. Ensure host enabled Meet transcription."
            }

        active_tx = transcripts[0]
        tx_name = active_tx.get("name", "")

        entries = await self.list_transcript_entries(transcript_name=tx_name)
        
        doc_id = (active_tx.get("docsDestination") or {}).get("document")
        if not entries and doc_id:
            drive_text = await self.read_drive_doc_text(doc_id)
            if drive_text:
                return {
                    "status": "ready",
                    "meeting_code": meeting_code,
                    "conference_record": rec_name,
                    "transcript_name": tx_name,
                    "turns": [{"timestamp": "00:00:00", "speaker": "Meeting Audio", "text": drive_text}],
                    "participants": ["Meeting Participant"],
                    "full_transcript": drive_text,
                    "message": "Retrieved transcript from linked Google Drive document."
                }

        if not entries:
            return {
                "status": "in_progress",
                "meeting_code": meeting_code,
                "conference_record": rec_name,
                "transcript_name": tx_name,
                "message": "Transcript resource exists, but individual speech entries are still being indexed by Google."
            }

        turns = []
        participants_set = set()
        for idx, entry in enumerate(entries):
            spk = (entry.get("participantDetail") or {}).get("displayName") or entry.get("participant") or f"Speaker {idx+1}"
            raw_text = entry.get("text", "").strip()
            st = entry.get("startTime", "")
            ts = st[-8:-1] if len(st) >= 8 else f"00:{idx:02d}:00"
            if raw_text:
                turns.append({"timestamp": ts, "speaker": spk, "text": raw_text})
                participants_set.add(spk)

        full_tx = "\n".join([f"[{t['timestamp']}] {t['speaker']}: {t['text']}" for t in turns])

        return {
            "status": "ready",
            "meeting_code": meeting_code,
            "conference_record": rec_name,
            "transcript_name": tx_name,
            "turns": turns,
            "participants": list(participants_set),
            "full_transcript": full_tx,
            "message": f"Successfully retrieved {len(turns)} transcript speech turns from Google Meet API v2."
        }

    async def health_check(self) -> bool:
        return await self.authenticate()


# ─────────────────────────────────────────────────────────────────────────────
# Slack Connector
# ─────────────────────────────────────────────────────────────────────────────

class SlackConnector(BaseConnector):
    """
    Slack for posting alerts and messages.
    Auth: Bot token (OAuth2).
    """

    BASE_URL = "https://slack.com/api"

    def __init__(self, credentials: dict, config: dict = None):
        super().__init__(credentials, config)
        self._bot_token = credentials.get("bot_token")
        self._cs_channel = (config or {}).get("cs_alerts_channel", "#general")
        self._sales_channel = (config or {}).get("sales_channel", "#general")

    async def authenticate(self) -> bool:
        try:
            if not self._client:
                self._client = httpx.AsyncClient(
                    headers={"Authorization": f"Bearer {self._bot_token}"}, timeout=30
                )
            resp = await self._client.post(f"{self.BASE_URL}/auth.test")
            return resp.json().get("ok", False)
        except Exception:
            return False

    async def read(self, resource: str, filters: dict = None) -> list[dict]:
        """Read channel messages."""
        channel = (filters or {}).get("channel", self._cs_channel)
        try:
            if not self._client:
                self._client = httpx.AsyncClient(
                    headers={"Authorization": f"Bearer {self._bot_token}"}, timeout=30
                )
            resp = await self._client.get(
                f"{self.BASE_URL}/conversations.history",
                params={"channel": channel, "limit": 10}
            )
            return resp.json().get("messages", [])
        except Exception as e:
            self._log.error("Slack read failed", error=str(e))
            return []

    async def write(self, resource: str, data: dict) -> dict:
        """Post a message. data: {channel, text, blocks}"""
        return await self.post_message(
            channel=data.get("channel", self._cs_channel),
            text=data.get("text", ""),
            blocks=data.get("blocks"),
        )

    async def post_message(
        self,
        channel: str,
        text: str,
        blocks: Optional[list] = None,
        username: str = "OpsGrid",
    ) -> dict:
        """Post a message to a Slack channel."""
        payload: dict[str, Any] = {
            "channel": channel,
            "text": text,
            "username": username,
        }
        if blocks:
            payload["blocks"] = blocks

        try:
            if not self._client:
                self._client = httpx.AsyncClient(
                    headers={"Authorization": f"Bearer {self._bot_token}",
                             "Content-Type": "application/json"},
                    timeout=30
                )
            resp = await self._client.post(f"{self.BASE_URL}/chat.postMessage", json=payload)
            result = resp.json()
            if not result.get("ok"):
                self._log.error("Slack post failed", error=result.get("error"))
            return result
        except Exception as e:
            self._log.error("Slack post exception", error=str(e))
            raise

    async def post_risk_alert(
        self, accounts: list[dict], channel: str = None, workflow: str = ""
    ) -> dict:
        """Post a formatted account risk alert."""
        ch = channel or self._cs_channel
        count = len(accounts)
        names = ", ".join(a.get("company_name", "Unknown") for a in accounts[:3])
        if count > 3:
            names += f" +{count - 3} more"

        text = (
            f"🚨 *OpsGrid Alert* — {workflow}\n"
            f"*{count} account(s) flagged as critical risk*: {names}\n"
            f"CSM outreach queued for review."
        )
        return await self.post_message(ch, text)

    async def health_check(self) -> bool:
        return await self.authenticate()


# ─────────────────────────────────────────────────────────────────────────────
# Stripe Connector
# ─────────────────────────────────────────────────────────────────────────────

class StripeConnector(BaseConnector):
    """
    Stripe for subscription and billing data.
    Auth: Secret API key.
    """

    BASE_URL = "https://api.stripe.com/v1"

    def __init__(self, credentials: dict, config: dict = None):
        super().__init__(credentials, config)
        self._api_key = credentials.get("secret_key")

    async def authenticate(self) -> bool:
        try:
            if not self._client:
                self._client = httpx.AsyncClient(
                    auth=(self._api_key, ""), timeout=30
                )
            resp = await self._client.get(f"{self.BASE_URL}/customers", params={"limit": 1})
            return resp.status_code == 200
        except Exception:
            return False

    async def read(self, resource: str, filters: dict = None) -> list[dict]:
        """Read Stripe data. resource: 'customers' | 'subscriptions' | 'invoices'"""
        filters = filters or {}
        params = {"limit": filters.get("limit", 100)}
        if "status" in filters:
            params["status"] = filters["status"]

        try:
            if not self._client:
                self._client = httpx.AsyncClient(auth=(self._api_key, ""), timeout=30)
            resp = await self._client.get(f"{self.BASE_URL}/{resource}", params=params)
            resp.raise_for_status()
            return resp.json().get("data", [])
        except Exception as e:
            self._log.error("Stripe read failed", resource=resource, error=str(e))
            return []

    async def write(self, resource: str, data: dict) -> dict:
        """Not typically used — Stripe is mostly read-only for us."""
        raise NotImplementedError("Stripe write not supported in this integration")

    async def health_check(self) -> bool:
        return await self.authenticate()


# ─────────────────────────────────────────────────────────────────────────────
# Generic REST Connector (catch-all for custom APIs)
# ─────────────────────────────────────────────────────────────────────────────

class GenericRESTConnector(BaseConnector):
    """
    Configurable REST connector for any API not covered above.
    Configure via the 'integrations.generic_rest' section in client config.

    [MODIFY] Use this for internal APIs, custom tools, or niche integrations.
    """

    def __init__(self, credentials: dict, config: dict = None):
        super().__init__(credentials, config)
        self._base_url = config.get("base_url", "")
        self._api_key = credentials.get("api_key", "")
        self._auth_header = config.get("auth_header", "Authorization")
        self._auth_prefix = config.get("auth_prefix", "Bearer")
        self._endpoints = config.get("endpoints", {})

    async def authenticate(self) -> bool:
        return bool(self._base_url and self._api_key)

    async def read(self, resource: str, filters: dict = None) -> list[dict]:
        endpoint = self._endpoints.get(resource, f"/{resource}")
        url = f"{self._base_url}{endpoint}"
        headers = {self._auth_header: f"{self._auth_prefix} {self._api_key}"}

        try:
            if not self._client:
                self._client = httpx.AsyncClient(headers=headers, timeout=30)
            resp = await self._client.get(url, params=filters or {})
            resp.raise_for_status()
            data = resp.json()
            return data if isinstance(data, list) else [data]
        except Exception as e:
            self._log.error("Generic REST read failed", resource=resource, error=str(e))
            return []

    async def write(self, resource: str, data: dict) -> dict:
        endpoint = self._endpoints.get(resource, f"/{resource}")
        url = f"{self._base_url}{endpoint}"
        headers = {self._auth_header: f"{self._auth_prefix} {self._api_key}"}

        try:
            if not self._client:
                self._client = httpx.AsyncClient(headers=headers, timeout=30)
            resp = await self._client.post(url, json=data)
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            self._log.error("Generic REST write failed", resource=resource, error=str(e))
            raise

    async def health_check(self) -> bool:
        if not (self._base_url and self._api_key):
            return False
        try:
            import ipaddress, socket, urllib.parse
            parsed = urllib.parse.urlparse(self._base_url)
            if parsed.scheme != "https" or not parsed.hostname:
                return False
            for info in socket.getaddrinfo(parsed.hostname, parsed.port or 443, type=socket.SOCK_STREAM):
                ip_obj = ipaddress.ip_address(info[4][0])
                if ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_link_local or ip_obj.is_reserved:
                    return False
            async with httpx.AsyncClient(timeout=8) as client:
                resp = await client.get(
                    self._base_url,
                    headers={self._auth_header: f"{self._auth_prefix} {self._api_key}"},
                )
                return resp.status_code < 500
        except Exception:
            return False


class RecallAIConnector(BaseConnector):
    """
    Recall.ai Meeting Bot Connector.
    Dispatches autonomous meeting bots to Google Meet (and other platforms) to
    record, transcribe, and stream meeting audio into SMBFlow.
    Uses RECALL_API_KEY and RECALL_REGION from environment or credentials dict.
    Official base URL structure: https://{RECALL_REGION}.recall.ai/api/v1
    """

    DEFAULT_REGION = "us-west-2"
    DEFAULT_BASE_URL = "https://us-west-2.recall.ai/api/v1"

    def __init__(self, credentials: dict = None, config: dict = None):
        credentials = credentials or {}
        config = config or {}
        super().__init__(credentials, config)
        self.api_key = (
            credentials.get("api_key")
            or credentials.get("recall_api_key")
            or os.getenv("RECALL_API_KEY", "")
        )
        self.region = (
            config.get("region")
            or credentials.get("region")
            or os.getenv("RECALL_REGION")
            or self.DEFAULT_REGION
        ).strip().lower()

        if config.get("base_url") or os.getenv("RECALL_API_URL"):
            self.base_url = (config.get("base_url") or os.getenv("RECALL_API_URL")).rstrip("/")
        else:
            self.base_url = f"https://{self.region}.recall.ai/api/v1"

        self.bot_name = config.get("bot_name") or "SMBFlow Notetaker"

    async def authenticate(self) -> bool:
        return bool(self.api_key and self.api_key.strip())

    async def _get_client(self) -> httpx.AsyncClient:
        if not self._client:
            self._client = httpx.AsyncClient(timeout=30)
        return self._client

    async def _request(self, method: str, endpoint: str, data: dict = None, params: dict = None) -> dict:
        url = f"{self.base_url}{endpoint}"
        key_val = self.api_key.strip()
        auth_header = key_val if key_val.startswith("Token ") else f"Token {key_val}"
        headers = {
            "Authorization": auth_header,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        client = await self._get_client()
        try:
            if method.upper() == "POST":
                resp = await client.post(url, headers=headers, json=data or {}, params=params)
            elif method.upper() == "GET":
                resp = await client.get(url, headers=headers, params=params)
            else:
                resp = await client.request(method, url, headers=headers, json=data, params=params)
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPStatusError as e:
            err_text = ""
            try:
                err_text = e.response.text
            except Exception:
                err_text = str(e)
            self._log.error("Recall API request error", endpoint=endpoint, status_code=e.response.status_code, error=err_text)
            raise RuntimeError(f"Recall API error ({e.response.status_code}): {err_text}") from e
        except Exception as e:
            self._log.error("Recall API call failed", endpoint=endpoint, error=str(e))
            raise

    async def create_bot(
        self,
        meeting_url: str,
        bot_name: Optional[str] = None,
        transcription_options: Optional[dict] = None,
        metadata: Optional[dict] = None,
    ) -> dict:
        """
        Create and dispatch a Recall.ai meeting bot to join a meeting.
        """
        if not self.api_key:
            raise ValueError("RECALL_API_KEY is not configured.")

        payload = {
            "meeting_url": meeting_url,
            "bot_name": bot_name or self.bot_name,
        }
        if transcription_options:
            payload["transcription_options"] = transcription_options
        if metadata:
            payload["metadata"] = metadata

        return await self._request("POST", "/bot", data=payload)

    async def get_bot(self, bot_id: str) -> dict:
        """Get bot status and details by bot_id from /api/v1/bot/{bot_id}."""
        return await self._request("GET", f"/bot/{bot_id}")

    async def get_transcript(self, transcript_id: str) -> dict:
        """Retrieve transcript metadata and download URL from /api/v1/transcript/{transcript_id}."""
        return await self._request("GET", f"/transcript/{transcript_id}")

    async def download_transcript_json(self, download_url: str) -> list[dict] | dict:
        """Download raw transcript JSON from pre-signed download_url."""
        client = await self._get_client()
        resp = await client.get(download_url)
        resp.raise_for_status()
        return resp.json()

    async def get_bot_transcript(self, bot_id: str) -> list[dict] | dict:
        """
        Fetch transcript for a completed bot session.
        Checks bot recordings for transcript download_url, or queries transcript endpoint.
        """
        try:
            bot = await self.get_bot(bot_id)
            recordings = bot.get("recordings", [])
            for rec in recordings:
                ms = rec.get("media_shortcuts", {})
                t_shortcut = ms.get("transcript", {})
                t_data = t_shortcut.get("data", {}) if isinstance(t_shortcut, dict) else {}
                dl_url = t_data.get("download_url") or t_shortcut.get("download_url")
                if dl_url:
                    return await self.download_transcript_json(dl_url)
                if t_data.get("parts") or t_data.get("words"):
                    return t_data.get("parts") or t_data.get("words")
        except Exception as e:
            self._log.warning("Could not extract transcript from bot recordings shortcut", bot_id=bot_id, error=str(e))

        # Fallback to direct /bot/{bot_id}/transcript
        try:
            res = await self._request("GET", f"/bot/{bot_id}/transcript")
            if isinstance(res, list):
                return res
            return res.get("data", res.get("transcript", []))
        except Exception:
            return []

    async def read(self, resource: str, filters: dict = None) -> list[dict]:
        if resource == "bot":
            res = await self._request("GET", "/bot", params=filters)
            results = res.get("results", res) if isinstance(res, dict) else res
            return results if isinstance(results, list) else [results]
        return []

    async def write(self, resource: str, data: dict) -> dict:
        if resource == "bot":
            return await self.create_bot(
                meeting_url=data.get("meeting_url"),
                bot_name=data.get("bot_name"),
                metadata=data.get("metadata"),
            )
        raise NotImplementedError(f"Resource '{resource}' not supported by RecallAIConnector")

    async def health_check(self) -> bool:
        if not self.api_key:
            return False
        try:
            await self._request("GET", "/bot", params={"limit": 1})
            return True
        except Exception:
            return False

