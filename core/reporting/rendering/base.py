"""
core/reporting/rendering/base.py
================================
Base renderer contracts, validated output/artifact schemas, and shared sanitized
formatting helpers used uniformly across PDF, HTML, TXT, and DOCX renderers.
"""

from __future__ import annotations

import hashlib
import re
from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any, Literal, Optional
from urllib.parse import urlparse

from pydantic import BaseModel, Field

from core.reporting.sanitizer import redact_secrets, sanitize_text
from core.reporting.schemas import NormalizedExecutionReport, RenderedReportContent

RenderedFormat = Literal["pdf", "html", "txt", "docx"]
RenderingStatus = Literal["pending", "rendering", "completed", "partial", "failed"]

SUPPORTED_RENDER_FORMATS: tuple[str, ...] = ("pdf", "html", "txt", "docx")
DEFAULT_RENDER_FORMATS: tuple[str, ...] = ("pdf", "html", "txt")

FORMAT_CONTENT_TYPES: dict[str, str] = {
    "pdf": "application/pdf",
    "html": "text/html; charset=utf-8",
    "txt": "text/plain; charset=utf-8",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}

_XML_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_WINDOWS_PATH_RE = re.compile(r"[A-Za-z]:[/\\][^\s'\"]+")
_UNIX_PATH_RE = re.compile(
    r"(?<!\w)/(?:var|etc|tmp|home|Users|app|srv|opt|usr|root|data|mnt|workspace)/[^\s'\"]+"
)


_EXTRA_ERROR_SECRET_RE = re.compile(
    r"(\b(?:token|bearer_token|auth_token|api_token|private_key|key)\b\s*[:=]\s*['\"]?)([^\s'\",;}{]+)",
    re.IGNORECASE,
)


def strip_xml_control_chars(text: str) -> str:
    """Strip control characters disallowed in XML/PDF/DOCX while keeping newlines and Unicode."""
    return _XML_CONTROL_RE.sub("", text)


def sanitize_error_message(message: Any, *, max_len: int = 400) -> str:
    """Redact secrets and strip internal filesystem paths from rendered/persisted error strings."""
    cleaned = _EXTRA_ERROR_SECRET_RE.sub(r"\1***REDACTED***", str(message or "Unknown rendering error"))
    cleaned = sanitize_text(cleaned, max_len=max_len) or "Unknown rendering error"
    cleaned = _WINDOWS_PATH_RE.sub("[PATH_REDACTED]", cleaned)
    cleaned = _UNIX_PATH_RE.sub("[PATH_REDACTED]", cleaned)
    return cleaned


def format_label(key: str) -> str:
    """Format snake_case identifiers into readable labels cleanly."""
    clean = str(key or "").strip().replace("_", " ")
    if not clean:
        return "Item"
    return clean[0].upper() + clean[1:]


def format_scalar(value: Any, *, max_len: int = 2000) -> str:
    """
    Format scalar/collection field values deterministically after defensive sanitization,
    strictly preserving zero values (`0`, `0.0`) and `False` as distinct from missing (`None`).
    """
    if value is None:
        return "Unavailable"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value == 0.0:
            return "0"
        return f"{value:.6f}".rstrip("0").rstrip(".")
    if isinstance(value, datetime):
        return value.isoformat()

    safe_val = redact_secrets(value)
    if isinstance(safe_val, dict):
        parts = [f"{k}: {format_scalar(v, max_len=min(max_len, 400))}" for k, v in safe_val.items()]
        joined = "; ".join(parts) if parts else "None"
        return joined[: max_len - 1].rstrip() + "…" if len(joined) > max_len else joined
    if isinstance(safe_val, (list, tuple)):
        parts = [format_scalar(item, max_len=min(max_len, 400)) for item in safe_val]
        joined = ", ".join(parts) if parts else "None"
        return joined[: max_len - 1].rstrip() + "…" if len(joined) > max_len else joined
    text = strip_xml_control_chars(str(safe_val))
    if len(text) > max_len:
        text = text[: max_len - 1].rstrip() + "…"
    return text if text != "" else "Unavailable"


def collect_table_columns(items: list[dict[str, Any]], *, max_columns: int = 8) -> list[str]:
    """Derive deterministic column order across heterogeneous table row dictionaries."""
    cols: list[str] = []
    seen: set[str] = set()
    for row in items:
        if not isinstance(row, dict):
            continue
        for key in row.keys():
            ks = str(key)
            if ks not in seen:
                seen.add(ks)
                cols.append(ks)
                if len(cols) >= max_columns:
                    return cols
    return cols


def format_duration_display(ms: Optional[int], seconds: Optional[float]) -> str:
    if ms is None and seconds is None:
        return "Unavailable"
    sec = float(seconds) if seconds is not None else (float(ms) / 1000.0 if ms is not None else 0.0)
    if sec < 60.0:
        return f"{sec:.2f}s"
    mins, rem = divmod(sec, 60.0)
    return f"{int(mins)}m {rem:.1f}s"


def safe_http_url(raw_url: Any) -> Optional[str]:
    """Validate an http/https URL strictly before embedding in HTML/PDF/email links."""
    candidate = strip_xml_control_chars(str(raw_url or "")).strip()
    if not candidate:
        return None
    try:
        parsed = urlparse(candidate)
    except Exception:
        return None
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        return None
    return candidate


class FormatRenderOutput(BaseModel):
    """In-memory rendered artifact payload and integrity metadata for one format."""

    format: RenderedFormat
    content_bytes: bytes
    content_type: str
    file_extension: str
    filename: str
    sha256: str
    size_bytes: int

    @classmethod
    def from_bytes(cls, fmt: RenderedFormat, content: bytes) -> "FormatRenderOutput":
        if not isinstance(content, (bytes, bytearray)) or len(content) == 0:
            raise ValueError(f"Rendered {fmt} output cannot be empty.")
        raw = bytes(content)
        digest = hashlib.sha256(raw).hexdigest()
        return cls(
            format=fmt,
            content_bytes=raw,
            content_type=FORMAT_CONTENT_TYPES[fmt],
            file_extension=fmt,
            filename=f"report.{fmt}",
            sha256=digest,
            size_bytes=len(raw),
        )


class StoredArtifactMeta(BaseModel):
    """
    Database-safe artifact reference stored in ExecutionReport.artifacts.
    Uses a strictly relative `storage_ref` (never exposes absolute filesystem paths).
    """

    format: RenderedFormat
    storage_ref: str
    filename: str
    content_type: str
    size_bytes: int
    sha256: str
    created_at: datetime
    status: str = "completed"


class IntegrityVerificationResult(BaseModel):
    """
    Result of verifying a stored report file's SHA-256 checksum against metadata.
    Note: Verifies stored-file integrity relative to the persisted checksum only;
    it does not independently prove cryptographic origin or external provenance.
    """

    verified: bool
    status: Literal["verified", "mismatch", "missing", "invalid"]
    format: str
    organization_id: str
    instance_id: str
    report_id: str
    storage_ref: Optional[str] = None
    expected_sha256: Optional[str] = None
    actual_sha256: Optional[str] = None
    size_bytes: Optional[int] = None
    message: str


class RenderExecutionResult(BaseModel):
    """Outcome of rendering and optionally storing a workflow execution report."""

    status: RenderingStatus
    report_id: Optional[str] = None
    instance_id: str
    organization_id: str
    workflow_key: str
    template_id: str
    requested_formats: list[str] = Field(default_factory=list)
    rendered_formats: list[str] = Field(default_factory=list)
    outputs: dict[str, FormatRenderOutput] = Field(default_factory=dict)
    artifacts: dict[str, StoredArtifactMeta] = Field(default_factory=dict)
    errors: dict[str, str] = Field(default_factory=dict)
    sanitized_error: Optional[str] = None
    rendered_at: Optional[datetime] = None


class BaseDocumentRenderer(ABC):
    """Abstract interface implemented by PDF, HTML, TXT, and DOCX document renderers."""

    format_name: RenderedFormat
    content_type: str
    file_extension: str

    @abstractmethod
    def render(
        self,
        report: NormalizedExecutionReport,
        structured: RenderedReportContent,
    ) -> bytes:
        """Transform normalized & structured report DTOs into serialized document bytes."""
