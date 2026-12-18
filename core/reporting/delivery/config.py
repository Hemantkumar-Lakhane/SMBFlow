"""Configuration and validation helpers for Phase 7 AER asynchronous email delivery."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any


def _env_str(name: str, default: str = "") -> str:
    return (os.getenv(name, default) or "").strip()


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int, *, minimum: int = 1) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return max(minimum, default)
    try:
        return max(minimum, int(raw.strip()))
    except ValueError:
        return max(minimum, default)


def _env_float(name: str, default: float, *, minimum: float = 0.05) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return max(minimum, default)
    try:
        return max(minimum, float(raw.strip()))
    except ValueError:
        return max(minimum, default)


@dataclass(frozen=True)
class AERDeliveryConfig:
    """Validated runtime configuration for the Phase 7 AER delivery worker and SMTP transport."""

    email_enabled: bool = True
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_starttls: bool = True
    smtp_timeout_seconds: float = 15.0

    worker_poll_interval_seconds: float = 5.0
    worker_batch_size: int = 10
    worker_concurrency: int = 3
    job_lease_seconds: float = 120.0
    job_heartbeat_seconds: float = 30.0
    delivery_max_attempts: int = 5
    retry_base_seconds: float = 30.0
    retry_max_seconds: float = 3600.0
    max_attachment_bytes: int = 10 * 1024 * 1024
    stale_render_recovery_interval_seconds: float = 60.0
    stale_render_recovery_batch_size: int = 50
    shutdown_grace_seconds: float = 20.0

    @classmethod
    def from_env(cls) -> "AERDeliveryConfig":
        lease_secs = _env_float("AER_JOB_LEASE_SECONDS", 120.0, minimum=10.0)
        default_hb = min(30.0, max(1.0, lease_secs / 3.0))
        hb_secs = min(
            lease_secs * 0.5,
            _env_float("AER_JOB_HEARTBEAT_SECONDS", default_hb, minimum=0.5),
        )
        base_retry = _env_float("AER_RETRY_BASE_SECONDS", 30.0, minimum=1.0)
        max_retry = max(base_retry, _env_float("AER_RETRY_MAX_SECONDS", 3600.0, minimum=1.0))

        return cls(
            email_enabled=_env_bool("AER_EMAIL_ENABLED", True),
            smtp_host=_env_str("SMTP_HOST"),
            smtp_port=_env_int("SMTP_PORT", 587, minimum=1),
            smtp_user=_env_str("SMTP_USER"),
            smtp_password=os.getenv("SMTP_PASSWORD") or "",
            smtp_from=_env_str("SMTP_FROM"),
            smtp_starttls=_env_str("SMTP_STARTTLS", "true").lower() != "false",
            smtp_timeout_seconds=_env_float("SMTP_TIMEOUT_SECONDS", 15.0, minimum=1.0),
            worker_poll_interval_seconds=_env_float("AER_WORKER_POLL_INTERVAL_SECONDS", 5.0, minimum=0.05),
            worker_batch_size=_env_int("AER_WORKER_BATCH_SIZE", 10, minimum=1),
            worker_concurrency=_env_int("AER_WORKER_CONCURRENCY", 3, minimum=1),
            job_lease_seconds=lease_secs,
            job_heartbeat_seconds=hb_secs,
            delivery_max_attempts=_env_int("AER_DELIVERY_MAX_ATTEMPTS", 5, minimum=1),
            retry_base_seconds=base_retry,
            retry_max_seconds=max_retry,
            max_attachment_bytes=_env_int("AER_MAX_ATTACHMENT_BYTES", 10 * 1024 * 1024, minimum=1024),
            stale_render_recovery_interval_seconds=_env_float(
                "AER_STALE_RENDER_RECOVERY_INTERVAL_SECONDS", 60.0, minimum=1.0
            ),
            stale_render_recovery_batch_size=_env_int("AER_STALE_RENDER_RECOVERY_BATCH_SIZE", 50, minimum=1),
            shutdown_grace_seconds=_env_float("AER_WORKER_SHUTDOWN_GRACE_SECONDS", 20.0, minimum=1.0),
        )

    @property
    def is_smtp_configured(self) -> bool:
        """True only when mandatory SMTP host and sender address are configured."""
        return bool(self.smtp_host.strip() and self.smtp_from.strip())

    def validate(self) -> list[str]:
        """Return non-secret configuration warnings/errors for startup diagnostics."""
        issues: list[str] = []
        if not self.email_enabled:
            return issues
        if not self.smtp_host.strip():
            issues.append("SMTP_HOST is unset")
        if not self.smtp_from.strip():
            issues.append("SMTP_FROM is unset")
        if self.smtp_port <= 0 or self.smtp_port > 65535:
            issues.append("SMTP_PORT is out of valid TCP range (1..65535)")
        if bool(self.smtp_password) and not self.smtp_user.strip():
            issues.append("SMTP_PASSWORD is set without SMTP_USER")
        return issues

    def to_safe_dict(self) -> dict[str, Any]:
        """Return operational configuration without exposing SMTP secrets or passwords."""
        return {
            "email_enabled": self.email_enabled,
            "smtp_configured": self.is_smtp_configured,
            "smtp_host_set": bool(self.smtp_host.strip()),
            "smtp_port": self.smtp_port,
            "smtp_user_set": bool(self.smtp_user.strip()),
            "smtp_password_set": bool(self.smtp_password),
            "smtp_from_domain": self.smtp_from.split("@")[-1].rstrip(">") if "@" in self.smtp_from else None,
            "smtp_starttls": self.smtp_starttls,
            "worker_poll_interval_seconds": self.worker_poll_interval_seconds,
            "worker_batch_size": self.worker_batch_size,
            "worker_concurrency": self.worker_concurrency,
            "job_lease_seconds": self.job_lease_seconds,
            "job_heartbeat_seconds": self.job_heartbeat_seconds,
            "delivery_max_attempts": self.delivery_max_attempts,
            "retry_base_seconds": self.retry_base_seconds,
            "retry_max_seconds": self.retry_max_seconds,
            "max_attachment_bytes": self.max_attachment_bytes,
            "stale_render_recovery_interval_seconds": self.stale_render_recovery_interval_seconds,
        }
