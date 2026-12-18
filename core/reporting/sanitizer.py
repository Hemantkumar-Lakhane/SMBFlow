"""
core/reporting/sanitizer.py
===========================
Secret redaction and bounded output summarization for Automated Execution Reporting.

Never leaks connector credentials, API keys, passwords, tokens, private keys, or
unrestricted raw node outputs into normalized report schemas or persisted JSON summaries.
"""

from __future__ import annotations

import re
from typing import Any

REDACTED_MARKER = "***REDACTED***"
REDACTED_KEY_MARKER = "***REDACTED_PRIVATE_KEY***"

# Case-insensitive key-name markers matching orchestrator + sensitive AER fields.
SECRET_KEY_MARKERS: tuple[str, ...] = (
    "api_key",
    "apikey",
    "secret",
    "password",
    "passwd",
    "token",
    "authorization",
    "auth_header",
    "bearer",
    "private_key",
    "client_secret",
    "credential",
    "access_key",
    "session_key",
    "encryption_key",
    "cookie",
    "set-cookie",
    "jwt",
    "ssn",
    "tax_id",
    "oauth",
    "encrypted_credentials",
    "connection_string",
    "dsn",
)

# Value-level patterns to catch secrets embedded in error strings or free-form text.
_VALUE_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----",
            re.IGNORECASE,
        ),
        REDACTED_KEY_MARKER,
    ),
    (re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE), rf"\1{REDACTED_MARKER}"),
    (re.compile(r"(Basic\s+)[A-Za-z0-9+/=]+", re.IGNORECASE), rf"\1{REDACTED_MARKER}"),
    (re.compile(r"([a-z][a-z0-9+.\-]*://[^:\s/@]+:)[^@\s/]+(@)", re.IGNORECASE), rf"\1{REDACTED_MARKER}\2"),
    (re.compile(r"\b(sk-[A-Za-z0-9_-]{12,}|xox[baprs]-[A-Za-z0-9\-]{10,}|ghp_[A-Za-z0-9]{20,}|AIza[0-9A-Za-z\-_]{20,})\b"), REDACTED_MARKER),
    (re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b"), REDACTED_MARKER),
    (
        re.compile(
            r"(\b(?:api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|password|secret)\b\s*[:=]\s*['\"]?)([^\s'\",;}{]+)",
            re.IGNORECASE,
        ),
        rf"\1{REDACTED_MARKER}",
    ),
)

# Runtime-internal keys excluded when summarizing node outputs into reports.
_INTERNAL_OUTPUT_KEYS = frozenset({"_runtime", "raw_response", "raw_payload", "raw_html"})


def _is_secret_key(key: Any) -> bool:
    key_l = str(key).lower()
    return any(marker in key_l for marker in SECRET_KEY_MARKERS)


def redact_string(text: str) -> str:
    """Apply value-level secret scrubbing to a string."""
    cleaned = text
    for pattern, replacement in _VALUE_SECRET_PATTERNS:
        cleaned = pattern.sub(replacement, cleaned)
    return cleaned


def redact_secrets(value: Any) -> Any:
    """Recursively replace secret keys and secret-looking string patterns."""
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            if _is_secret_key(k):
                out[str(k)] = REDACTED_MARKER
            else:
                out[str(k)] = redact_secrets(v)
        return out
    if isinstance(value, list):
        return [redact_secrets(item) for item in value]
    if isinstance(value, tuple):
        return [redact_secrets(item) for item in value]
    if isinstance(value, str):
        return redact_string(value)
    return value


def sanitize_text(value: Any, max_len: int = 500) -> str | None:
    """Redact and length-bound a scalar error or descriptive string."""
    if value is None:
        return None
    text = redact_string(str(value)).strip()
    if not text:
        return None
    if len(text) > max_len:
        return text[: max_len - 1].rstrip() + "…"
    return text


def _bound_value(
    value: Any,
    *,
    depth: int,
    max_depth: int,
    max_keys: int,
    max_list_items: int,
    max_str_len: int,
) -> Any:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        cleaned = redact_string(value)
        if len(cleaned) > max_str_len:
            return cleaned[: max_str_len - 1].rstrip() + "…"
        return cleaned
    if depth >= max_depth:
        if isinstance(value, dict):
            return {"_omitted_keys": len(value)}
        if isinstance(value, list):
            return {"_total_items": len(value)}
        return redact_string(str(value))[:max_str_len]
    if isinstance(value, dict):
        bounded: dict[str, Any] = {}
        keys = [k for k in value.keys() if str(k) not in _INTERNAL_OUTPUT_KEYS]
        for idx, k in enumerate(keys):
            if idx >= max_keys:
                bounded["_truncated_keys"] = len(keys) - max_keys
                break
            ks = str(k)
            if _is_secret_key(ks):
                bounded[ks] = REDACTED_MARKER
            else:
                bounded[ks] = _bound_value(
                    value[k],
                    depth=depth + 1,
                    max_depth=max_depth,
                    max_keys=max_keys,
                    max_list_items=max_list_items,
                    max_str_len=max_str_len,
                )
        return bounded
    if isinstance(value, (list, tuple)):
        items = [
            _bound_value(
                item,
                depth=depth + 1,
                max_depth=max_depth,
                max_keys=max_keys,
                max_list_items=max_list_items,
                max_str_len=max_str_len,
            )
            for item in value[:max_list_items]
        ]
        if len(value) > max_list_items:
            items.append({"_truncated_items": len(value) - max_list_items, "_total_items": len(value)})
        return items
    return sanitize_text(value, max_len=max_str_len)


def summarize_node_output(
    output_data: Any,
    *,
    max_keys: int = 10,
    max_list_items: int = 5,
    max_str_len: int = 350,
    max_depth: int = 3,
) -> dict[str, Any]:
    """
    Produce a bounded, secret-redacted output summary for a single workflow node.
    Never copies unrestricted raw node payloads into report structures.
    """
    if output_data is None:
        return {}
    if not isinstance(output_data, dict):
        return {
            "value": _bound_value(
                output_data,
                depth=0,
                max_depth=max_depth,
                max_keys=max_keys,
                max_list_items=max_list_items,
                max_str_len=max_str_len,
            )
        }
    return _bound_value(
        output_data,
        depth=0,
        max_depth=max_depth,
        max_keys=max_keys,
        max_list_items=max_list_items,
        max_str_len=max_str_len,
    )
