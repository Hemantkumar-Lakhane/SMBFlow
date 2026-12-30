"""
tests/test_daily_scheduler.py
=============================
Verifies DailyMorningScheduler timezone logic, idempotency, and admin/cron endpoint auth.
"""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from api.auth import create_access_token
from api.main import app
from core.daily_scheduler import DailyMorningScheduler, is_due_for_morning_run


def test_is_due_for_morning_run_timezone_aware():
    # 02:29 UTC == 07:59 Asia/Kolkata (not due for 08:00 IST)
    dt_before = datetime(2026, 12, 30, 2, 29, tzinfo=timezone.utc)
    due_before, date_before = is_due_for_morning_run(dt_before, 8, 0, "Asia/Kolkata")
    assert due_before is False
    assert date_before == "2026-12-30"

    # 02:30 UTC == 08:00 Asia/Kolkata (due for 08:00 IST)
    dt_at = datetime(2026, 12, 30, 2, 30, tzinfo=timezone.utc)
    due_at, date_at = is_due_for_morning_run(dt_at, 8, 0, "Asia/Kolkata")
    assert due_at is True
    assert date_at == "2026-12-30"


@pytest.mark.asyncio
async def test_daily_scheduler_dispatches_once_and_respects_opt_out():
    org_id = uuid.uuid4()
    opt_out_id = uuid.uuid4()
    owner_uid = uuid.uuid4()

    org_active = SimpleNamespace(
        id=org_id,
        name="Acme",
        active=True,
        profile_config={"morning_summary_time": "08:00", "timezone": "UTC"},
    )
    org_opt_out = SimpleNamespace(
        id=opt_out_id,
        name="OptOut",
        active=True,
        profile_config={"daily_email_summary_enabled": False},
    )
    owner = SimpleNamespace(user_id=owner_uid, email="founder@acme.com")
    gmail_conn = SimpleNamespace(id=uuid.uuid4(), tool_name="gmail", status="connected")

    call_idx = {"n": 0}

    async def _fake_execute(stmt, *args, **kwargs):
        sql_str = str(stmt)
        if "FROM organizations" in sql_str:
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [org_active, org_opt_out]))
        if "FROM tool_connections" in sql_str:
            return SimpleNamespace(scalars=lambda: SimpleNamespace(first=lambda: gmail_conn))
        if "FROM workflow_instances" in sql_str:
            return SimpleNamespace(scalar_one_or_none=lambda: None)
        if "FROM organization_users" in sql_str:
            return SimpleNamespace(scalars=lambda: SimpleNamespace(first=lambda: owner))
        call_idx["n"] += 1
        return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [], first=lambda: None))

    fake_db = SimpleNamespace(
        execute=AsyncMock(side_effect=_fake_execute),
        commit=AsyncMock(),
        rollback=AsyncMock(),
        close=AsyncMock(),
    )

    redis_store: dict[str, str] = {}

    async def _fake_get(k):
        return redis_store.get(k)

    async def _fake_set(k, v, ttl=None):
        redis_store[k] = v

    dispatched: list[tuple] = []

    async def _fake_exec(run_id, cfg, wf, sig, budget):
        dispatched.append((run_id, wf, sig))

    scheduler = DailyMorningScheduler(execute_workflow_fn=_fake_exec)
    now_due = datetime(2026, 12, 30, 8, 5, tzinfo=timezone.utc)

    with (
        patch("core.daily_scheduler.get_raw_session", AsyncMock(return_value=fake_db)),
        patch("core.daily_scheduler.redis_cache.get", side_effect=_fake_get),
        patch("core.daily_scheduler.redis_cache.set", side_effect=_fake_set),
        patch("core.daily_scheduler.crud.create_workflow_instance", AsyncMock()) as mock_create,
        patch("core.daily_scheduler.crud.get_budget_settings", AsyncMock(return_value={})),
    ):
        res1 = await scheduler.run_due_summaries(now_utc=now_due)
        assert len(res1["triggered"]) == 1
        assert res1["skipped_count"] == 1
        assert mock_create.call_count == 1
        kwargs = mock_create.call_args.kwargs
        assert kwargs["workflow_name"] == "email_summarizer"
        assert kwargs["triggered_by"] == "scheduler"
        assert kwargs["initiated_by_email"] == "founder@acme.com"
        assert kwargs["trigger_signal"]["include_followups"] is True

        # Second run same day must be deduplicated
        res2 = await scheduler.run_due_summaries(now_utc=now_due)
        assert len(res2["triggered"]) == 0


def test_scheduler_endpoint_auth_and_cron_secret():
    client = TestClient(app)
    assert client.post("/api/v1/admin/scheduler/run-daily-summaries").status_code == 401

    user_tok = create_access_token({"sub": "u1", "email": "u1@example.com", "role": "org_user"})
    assert (
        client.post(
            "/api/v1/admin/scheduler/run-daily-summaries",
            headers={"Authorization": f"Bearer {user_tok}"},
        ).status_code
        == 401
    )

    with (
        patch.dict(os.environ, {"CRON_SECRET": "cron-secret-xyz"}),
        patch("core.daily_scheduler.DailyMorningScheduler.run_due_summaries", AsyncMock(return_value={"triggered": [], "skipped_count": 0})),
    ):
        r_cron = client.post(
            "/api/v1/admin/scheduler/run-daily-summaries",
            headers={"X-Cron-Secret": "cron-secret-xyz"},
        )
        assert r_cron.status_code == 200
        assert r_cron.json() == {"triggered": [], "skipped_count": 0}
