"""
core/daily_scheduler.py
=======================
Autonomous Daily Morning Scheduler for SMBFlow.

Runs server-side in the background (even when no user has the web app open)
and triggers `email_summarizer` once per day per active organization at their
configured local morning time (default 08:00, configurable via
`DAILY_SUMMARY_HOUR`, `DAILY_SUMMARY_MINUTE`, `DAILY_SUMMARY_TZ`, or per-org
`profile_config.morning_summary_time` / `profile_config.timezone`).

Idempotency:
  Uses both Redis (`daily_email_summary:{org_id}:{local_date}`) and a DB check
  on `workflow_instances` so an organization never receives duplicate morning
  summaries on the same day across worker restarts.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Optional
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import select

import api.crud as crud
from core.database import get_raw_session
from core.redis_cache import cache as redis_cache
from core.state_manager import WorkflowInstance
from db.models.core import Organization, OrganizationUser, ToolConnection

log = structlog.get_logger()


def _default_hour() -> int:
    try:
        return max(0, min(23, int(os.getenv("DAILY_SUMMARY_HOUR", "8"))))
    except ValueError:
        return 8


def _default_minute() -> int:
    try:
        return max(0, min(59, int(os.getenv("DAILY_SUMMARY_MINUTE", "0"))))
    except ValueError:
        return 0


def _default_tz() -> str:
    return (os.getenv("DAILY_SUMMARY_TZ", "Asia/Kolkata") or "UTC").strip()


def _parse_org_schedule(profile_config: dict) -> tuple[int, int, str]:
    """Extract (hour, minute, timezone) from org profile_config with safe defaults."""
    hour = _default_hour()
    minute = _default_minute()
    tz_name = str(profile_config.get("timezone") or _default_tz()).strip()

    raw_time = str(profile_config.get("morning_summary_time") or "").strip()
    if raw_time and ":" in raw_time:
        parts = raw_time.split(":", 1)
        try:
            h = int(parts[0])
            m = int(parts[1])
            if 0 <= h <= 23 and 0 <= m <= 59:
                hour, minute = h, m
        except ValueError:
            pass

    return hour, minute, tz_name


def is_due_for_morning_run(now_utc: datetime, hour: int, minute: int, tz_name: str) -> tuple[bool, str]:
    """
    Return (is_due, local_date_str) checking if `now_utc` in `tz_name`
    has reached or passed `hour:minute` on that local calendar day.
    """
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = timezone.utc

    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)
    local_now = now_utc.astimezone(tz)
    local_date = local_now.date().isoformat()
    due = (local_now.hour, local_now.minute) >= (hour, minute)
    return due, local_date


class DailyMorningScheduler:
    """
    Background scheduler that runs `email_summarizer` once every morning for
    each eligible organization, independent of whether any browser tab is open.
    """

    def __init__(
        self,
        execute_workflow_fn: Callable,
        poll_interval_seconds: float = 60.0,
    ):
        self.execute_workflow_fn = execute_workflow_fn
        self.poll_interval_seconds = max(15.0, float(poll_interval_seconds))
        self._running = False
        self._task: Optional[asyncio.Task] = None

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._loop(), name="daily_morning_scheduler")
        log.info(
            "DailyMorningScheduler started",
            default_time=f"{_default_hour():02d}:{_default_minute():02d}",
            default_tz=_default_tz(),
            poll_interval=self.poll_interval_seconds,
        )

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        log.info("DailyMorningScheduler stopped")

    async def _loop(self) -> None:
        while self._running:
            try:
                await self.run_due_summaries()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                log.error("DailyMorningScheduler cycle failed", error=str(exc))

            try:
                await asyncio.sleep(self.poll_interval_seconds)
            except asyncio.CancelledError:
                break

    async def run_due_summaries(self, force: bool = False, now_utc: Optional[datetime] = None) -> dict[str, Any]:
        """
        Check all active organizations and dispatch `email_summarizer` for any org
        whose morning summary is due and has not yet run today.
        """
        now = now_utc or datetime.now(timezone.utc)
        triggered: list[dict[str, str]] = []
        skipped: list[str] = []

        db = await get_raw_session()
        try:
            orgs_res = await db.execute(select(Organization).where(Organization.active == True))
            orgs = list(orgs_res.scalars().all())

            for org in orgs:
                org_id = str(org.id)
                profile_cfg = org.profile_config if isinstance(org.profile_config, dict) else {}

                if profile_cfg.get("daily_email_summary_enabled") is False:
                    skipped.append(org_id)
                    continue

                hour, minute, tz_name = _parse_org_schedule(profile_cfg)
                due, local_date = is_due_for_morning_run(now, hour, minute, tz_name)
                if not force and not due:
                    continue

                # Check if org has Gmail connected OR email_summarizer active
                gmail_res = await db.execute(
                    select(ToolConnection).where(
                        ToolConnection.organization_id == org.id,
                        ToolConnection.tool_name == "gmail",
                        ToolConnection.status == "connected",
                    )
                )
                has_gmail = gmail_res.scalars().first() is not None
                active_wfs = profile_cfg.get("active_workflows") or []
                if not has_gmail and "email_summarizer" not in active_wfs:
                    skipped.append(org_id)
                    continue

                # Redis idempotency guard (one run per org per local calendar day)
                dedupe_key = f"daily_email_summary:{org_id}:{local_date}"
                try:
                    already = await redis_cache.get(dedupe_key)
                    if already and not force:
                        continue
                except Exception:
                    pass

                # DB idempotency guard in case Redis restarted
                day_start_utc = datetime(now.year, now.month, now.day, 0, 0, 0)
                existing_res = await db.execute(
                    select(WorkflowInstance.id).where(
                        WorkflowInstance.organization_id == org.id,
                        WorkflowInstance.workflow_name == "email_summarizer",
                        WorkflowInstance.initiation_source == "scheduled",
                        WorkflowInstance.started_at >= day_start_utc,
                    ).limit(1)
                )
                if existing_res.scalar_one_or_none() is not None and not force:
                    try:
                        await redis_cache.set(dedupe_key, "1", ttl=90000)
                    except Exception:
                        pass
                    continue

                # Resolve primary org admin/owner email for AER/summary delivery
                user_res = await db.execute(
                    select(OrganizationUser)
                    .where(OrganizationUser.organization_id == org.id)
                    .order_by(OrganizationUser.created_at.asc())
                    .limit(1)
                )
                owner = user_res.scalars().first()
                owner_email = owner.email if owner and owner.email else None
                owner_uid = str(owner.user_id) if owner and owner.user_id else None

                # Mark dedupe key before dispatch
                try:
                    await redis_cache.set(dedupe_key, "1", ttl=90000)
                except Exception:
                    pass

                run_id = str(uuid.uuid4())
                signal_data = {
                    "type": "scheduled",
                    "source": "daily_scheduler",
                    "schedule_time": f"{hour:02d}:{minute:02d}",
                    "timezone": tz_name,
                    "local_date": local_date,
                    "include_followups": True,
                }
                tenant_config = dict(profile_cfg)
                tenant_config["client_id"] = org_id
                tenant_config.setdefault("client_name", org.name)

                await crud.create_workflow_instance(
                    db,
                    run_id=run_id,
                    tenant_id=org_id,
                    workflow_name="email_summarizer",
                    trigger_signal=signal_data,
                    triggered_by="scheduler",
                    tenant_config=tenant_config,
                    initiated_by_user_id=owner_uid,
                    initiated_by_email=owner_email,
                    initiation_source="scheduled",
                )
                budget = await crud.get_budget_settings(db, org_id) or {}
                await db.commit()

                asyncio.create_task(
                    self.execute_workflow_fn(
                        run_id,
                        tenant_config,
                        "email_summarizer",
                        signal_data,
                        budget,
                    ),
                    name=f"daily_email_summary_{run_id[:8]}",
                )
                triggered.append({"org_id": org_id, "run_id": run_id, "local_date": local_date})
                log.info(
                    "Dispatched daily morning email_summarizer",
                    org_id=org_id,
                    run_id=run_id,
                    local_date=local_date,
                    recipient=owner_email,
                )
        except Exception:
            await db.rollback()
            raise
        finally:
            await db.close()

        return {"triggered": triggered, "skipped_count": len(skipped)}
