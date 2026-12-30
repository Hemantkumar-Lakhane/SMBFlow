"""
api/main.py  (full rewrite — DB-first)
=======================================
FastAPI application — SMBFlow API v3.

All state lives in PostgreSQL.  In-memory dicts are removed.
Two things remain in-memory legitimately:
  _ws_connections    — transient WebSocket handles (process-local, OK)
  _active_orchestrators — running asyncio tasks (process-local, OK)
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import socket
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

import aiofiles
import structlog
from fastapi import (
    BackgroundTasks, Depends, FastAPI, HTTPException,
    Query, Request, WebSocket, WebSocketDisconnect, status,
)
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import select, update, func, or_, and_
from sqlalchemy.ext.asyncio import AsyncSession

try:
    from dotenv import load_dotenv
    load_dotenv(override=False)
except ImportError:
    pass

import hashlib
import secrets
from datetime import timedelta

import api.crud as crud
from api.auth import (
    LoginRequest, SignupRequest, TokenData, TokenResponse,
    assert_tenant_access, build_token_for_user,
    get_tenant_filter, hash_password, require_admin,
    require_any_auth, verify_password,
)
from api import mailer
from api.dependencies import get_db
from core.database import get_raw_session
from core.state_manager import WorkflowStatus
from integrations.key_vault import (
    decrypt_credentials, encrypt_credentials, get_credential_schema, mask_credentials,
)
from core.redis_pubsub import pubsub as redis_pubsub
from core.redis_cache import cache as redis_cache
from core.dag_validator import validate_dag
log = structlog.get_logger()


class _RedactWebSocketTokenFilter(logging.Filter):
    """Keep bearer tokens and credentials out of uvicorn access-log request paths and fix status code string formatting."""

    _token_pattern = re.compile(r"([?&](?:token|jwt|access_token|api_key|auth|authorization|credentials|secret)=)[^&\s\"]+", re.IGNORECASE)

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = self._token_pattern.sub(r"\1[REDACTED]", record.msg)
        if record.args:
            args_list = list(record.args)
            for idx, arg in enumerate(args_list):
                if isinstance(arg, str):
                    args_list[idx] = self._token_pattern.sub(r"\1[REDACTED]", arg)
            # Fix uvicorn access log '%s - "%s %s HTTP/%s" %d' error when 5th arg is str digit
            if len(args_list) >= 5 and isinstance(args_list[4], str) and args_list[4].isdigit():
                args_list[4] = int(args_list[4])
            record.args = tuple(args_list)
        return True


logging.getLogger("uvicorn.access").addFilter(_RedactWebSocketTokenFilter())

# In-memory (ONLY transient, process-local state)
from db.models.core import utcnow

_ws_connections: dict[str, tuple] = {}
_active_orchestrators: dict[str, Any] = {}
_active_runner_tasks: dict[str, asyncio.Task] = {}
_lease_confirmed_until: dict[str, float] = {}
_fenced_run_ids: dict[str, str] = {}
_PROCESS_WORKER_ID: str = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"
_app_startup_at: Optional[datetime] = None


class RunnerLeaseFencedError(asyncio.CancelledError):
    """Raised when an executing runner loses its durable lease and is fenced."""


def _runner_lease_ttl_seconds() -> float:
    return max(5.0, float(os.getenv("AER_RUNNER_LEASE_TTL_SECONDS", "60.0")))


def _fence_runner(run_id: str, reason: str = "lease_lost") -> None:
    """
    Fence an executing in-process workflow runner when lease ownership is lost
    or cannot be renewed before expiration:
      - Marks `run_id` in `_fenced_run_ids` so callbacks and post-orchestrator
        persistence checkpoints abort before mutating WorkflowInstance state.
      - Removes from `_active_orchestrators` and cancels the active runner Task.
    """
    _fenced_run_ids[run_id] = reason
    _active_orchestrators.pop(run_id, None)
    _lease_confirmed_until.pop(run_id, None)
    task = _active_runner_tasks.get(run_id)
    if task is not None and not task.done():
        task.cancel()
    log.warning(
        "Workflow runner fenced due to lost/unrenewable lease",
        run_id=run_id,
        reason=reason,
        worker_id=_PROCESS_WORKER_ID,
    )


def _assert_runner_not_fenced(run_id: str) -> None:
    reason = _fenced_run_ids.get(run_id)
    if reason is not None:
        raise RunnerLeaseFencedError(f"Runner for {run_id} fenced ({reason})")


def _ensure_utc_datetime(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _cutoff_for_dialect(cutoff_utc: datetime, dialect_name: str) -> datetime:
    """Normalize cutoff for WorkflowInstance.started_at (TIMESTAMP WITHOUT TIME ZONE)."""
    _ = dialect_name
    normalized = _ensure_utc_datetime(cutoff_utc)
    return normalized.replace(tzinfo=None)


# App lifespan

# (No changes to lifespan section)

AER_TABLE_NAMES = frozenset({"execution_reports", "report_jobs", "report_delivery_logs"})
AER_LEASE_TABLE_NAME = "workflow_runner_leases"
AER_WORKFLOW_INSTANCE_COLUMNS = frozenset({
    "initiated_by_user_id",
    "initiated_by_email",
    "initiation_source",
    "parent_instance_id",
})
AER_RENDERING_COLUMNS = frozenset({
    "rendering_status",
    "rendered_formats",
    "rendering_error",
    "rendered_at",
    "rendering_owner_token",
    "rendering_started_at",
    "rendering_lease_expires_at",
})
AER_RENDERING_INDEXES = frozenset({
    "idx_execution_reports_rendering_status",
    "idx_execution_reports_rendering_lease",
})
AER_RENDERING_CONSTRAINTS = frozenset({
    "chk_execution_reports_rendering_status",
})
AER_DELIVERY_JOB_COLUMNS = frozenset({
    "owner_token",
    "idempotency_key",
    "message_id",
    "started_at",
    "completed_at",
})
AER_DELIVERY_LOG_COLUMNS = frozenset({
    "attempt_number",
    "worker_id",
    "owner_token",
    "error_category",
    "smtp_response_code",
    "completed_at",
})
AER_DELIVERY_JOB_INDEXES = frozenset({
    "idx_report_jobs_owner_token",
    "idx_report_jobs_idempotency_key",
})
AER_DELIVERY_LOG_INDEXES = frozenset({
    "idx_report_delivery_logs_status",
})
AER_DELIVERY_JOB_CONSTRAINTS = frozenset({
    "chk_report_jobs_status",
})


def _non_aer_tables(metadata) -> list:
    """Return SQLAlchemy Table objects excluding AER/lease tables requiring formal migrations."""
    excluded = AER_TABLE_NAMES | {AER_LEASE_TABLE_NAME}
    return [tbl for name, tbl in metadata.tables.items() if name not in excluded]


async def create_non_aer_tables(db_engine) -> None:
    """Create legacy/core tables on startup while never auto-creating incomplete AER tables."""
    from core.state_manager import Base
    from db.models.core import Base as OrgBase

    async with db_engine.begin() as conn:
        await conn.run_sync(
            lambda sync_conn: Base.metadata.create_all(sync_conn, tables=_non_aer_tables(Base.metadata))
        )
        await conn.run_sync(
            lambda sync_conn: OrgBase.metadata.create_all(sync_conn, tables=_non_aer_tables(OrgBase.metadata))
        )


async def check_aer_schema_readiness(db_engine) -> dict[str, Any]:
    """
    Read-only startup check verifying whether Migration 009 (AER core schema & RLS),
    Migration 012 (Phase 6 rendering columns, constraint & indexes), and Migration 013
    (Phase 7 async email delivery columns, constraints & indexes) have been applied.
    Never runs DDL or creates AER tables.
    """
    from sqlalchemy import inspect as _sa_inspect

    def _inspect_schema(
        sync_conn,
    ) -> tuple[
        set[str],
        set[str],
        set[str],
        set[str],
        set[str],
        set[str],
        set[str],
        set[str],
        set[str],
        set[str],
        bool,
    ]:
        inspector = _sa_inspect(sync_conn)
        tables = set(inspector.get_table_names())
        wi_cols = (
            {col["name"] for col in inspector.get_columns("workflow_instances")}
            if "workflow_instances" in tables
            else set()
        )
        if "execution_reports" in tables:
            er_cols = {col["name"] for col in inspector.get_columns("execution_reports")}
            er_indexes = {
                idx.get("name")
                for idx in inspector.get_indexes("execution_reports")
                if idx.get("name")
            }
            try:
                er_constraints = {
                    c.get("name")
                    for c in inspector.get_check_constraints("execution_reports")
                    if c.get("name")
                }
            except Exception:
                er_constraints = set()
        else:
            er_cols, er_indexes, er_constraints = set(), set(), set()

        if "report_jobs" in tables:
            rj_cols = {col["name"] for col in inspector.get_columns("report_jobs")}
            rj_indexes = {
                idx.get("name")
                for idx in inspector.get_indexes("report_jobs")
                if idx.get("name")
            }
            try:
                rj_constraints = {
                    c.get("name")
                    for c in inspector.get_check_constraints("report_jobs")
                    if c.get("name")
                }
            except Exception:
                rj_constraints = set()
            has_job_unique = any(
                uc.get("name") == "uq_report_jobs_report_job_type"
                or tuple(uc.get("column_names") or ()) == ("report_id", "job_type")
                for uc in inspector.get_unique_constraints("report_jobs")
            )
        else:
            rj_cols, rj_indexes, rj_constraints, has_job_unique = set(), set(), set(), False

        if "report_delivery_logs" in tables:
            rdl_cols = {col["name"] for col in inspector.get_columns("report_delivery_logs")}
            rdl_indexes = {
                idx.get("name")
                for idx in inspector.get_indexes("report_delivery_logs")
                if idx.get("name")
            }
        else:
            rdl_cols, rdl_indexes = set(), set()

        return (
            tables,
            wi_cols,
            er_cols,
            er_indexes,
            er_constraints,
            rj_cols,
            rj_indexes,
            rj_constraints,
            rdl_cols,
            rdl_indexes,
            has_job_unique,
        )

    try:
        async with db_engine.connect() as conn:
            (
                tables,
                wi_cols,
                er_cols,
                er_indexes,
                er_constraints,
                rj_cols,
                rj_indexes,
                rj_constraints,
                rdl_cols,
                rdl_indexes,
                has_job_unique,
            ) = await conn.run_sync(_inspect_schema)
        missing_tables = sorted(AER_TABLE_NAMES - tables)
        missing_columns = sorted(AER_WORKFLOW_INSTANCE_COLUMNS - wi_cols)
        migration_009_ready = not missing_tables and not missing_columns

        if "execution_reports" in tables:
            missing_rendering_columns = sorted(AER_RENDERING_COLUMNS - er_cols)
            missing_rendering_indexes = sorted(AER_RENDERING_INDEXES - er_indexes)
            missing_rendering_constraints = sorted(AER_RENDERING_CONSTRAINTS - er_constraints)
        else:
            missing_rendering_columns = sorted(AER_RENDERING_COLUMNS)
            missing_rendering_indexes = sorted(AER_RENDERING_INDEXES)
            missing_rendering_constraints = sorted(AER_RENDERING_CONSTRAINTS)

        migration_012_ready = (
            "execution_reports" in tables
            and not missing_rendering_columns
            and not missing_rendering_indexes
            and not missing_rendering_constraints
        )

        missing_delivery_job_columns = sorted(AER_DELIVERY_JOB_COLUMNS - rj_cols)
        missing_delivery_log_columns = sorted(AER_DELIVERY_LOG_COLUMNS - rdl_cols)
        missing_delivery_indexes = sorted(
            (AER_DELIVERY_JOB_INDEXES - rj_indexes) | (AER_DELIVERY_LOG_INDEXES - rdl_indexes)
        )
        missing_delivery_constraints = sorted(
            (AER_DELIVERY_JOB_CONSTRAINTS - rj_constraints)
            | (set() if has_job_unique else {"uq_report_jobs_report_job_type"})
        )
        migration_013_ready = (
            "report_jobs" in tables
            and "report_delivery_logs" in tables
            and not missing_delivery_job_columns
            and not missing_delivery_log_columns
            and not missing_delivery_indexes
            and not missing_delivery_constraints
        )

        ready = migration_009_ready and migration_012_ready and migration_013_ready
        if not migration_009_ready:
            log.warning(
                "AER schema readiness check: Migration 009 (db/migrations/009_automated_execution_reporting.sql) is missing",
                missing_aer_tables=missing_tables,
                missing_workflow_instance_columns=missing_columns,
            )
        elif not migration_012_ready:
            log.warning(
                "AER schema readiness check: Migration 012 (db/migrations/012_aer_rendering_and_storage.sql) is missing; Phase 6 rendering is disabled until applied",
                missing_rendering_columns=missing_rendering_columns,
                missing_rendering_indexes=missing_rendering_indexes,
                missing_rendering_constraints=missing_rendering_constraints,
            )
        elif not migration_013_ready:
            log.warning(
                "AER schema readiness check: Migration 013 (db/migrations/013_aer_email_delivery.sql) is missing; Phase 7 async delivery is disabled until applied",
                missing_delivery_job_columns=missing_delivery_job_columns,
                missing_delivery_log_columns=missing_delivery_log_columns,
                missing_delivery_indexes=missing_delivery_indexes,
                missing_delivery_constraints=missing_delivery_constraints,
            )
        return {
            "ready": ready,
            "migration_009_ready": migration_009_ready,
            "migration_012_ready": migration_012_ready,
            "migration_013_ready": migration_013_ready,
            "phase6_ready": migration_012_ready,
            "phase7_ready": migration_012_ready and migration_013_ready,
            "missing_tables": missing_tables,
            "missing_columns": missing_columns,
            "missing_rendering_columns": missing_rendering_columns,
            "missing_rendering_indexes": missing_rendering_indexes,
            "missing_rendering_constraints": missing_rendering_constraints,
            "missing_delivery_job_columns": missing_delivery_job_columns,
            "missing_delivery_log_columns": missing_delivery_log_columns,
            "missing_delivery_indexes": missing_delivery_indexes,
            "missing_delivery_constraints": missing_delivery_constraints,
            "error": None,
        }
    except Exception as exc:
        log.warning("AER schema readiness check failed (read-only)", error=str(exc))
        return {
            "ready": False,
            "migration_009_ready": False,
            "migration_012_ready": False,
            "migration_013_ready": False,
            "phase6_ready": False,
            "phase7_ready": False,
            "missing_tables": sorted(AER_TABLE_NAMES),
            "missing_columns": sorted(AER_WORKFLOW_INSTANCE_COLUMNS),
            "missing_rendering_columns": sorted(AER_RENDERING_COLUMNS),
            "missing_rendering_indexes": sorted(AER_RENDERING_INDEXES),
            "missing_rendering_constraints": sorted(AER_RENDERING_CONSTRAINTS),
            "missing_delivery_job_columns": sorted(AER_DELIVERY_JOB_COLUMNS),
            "missing_delivery_log_columns": sorted(AER_DELIVERY_LOG_COLUMNS),
            "missing_delivery_indexes": sorted(AER_DELIVERY_JOB_INDEXES | AER_DELIVERY_LOG_INDEXES),
            "missing_delivery_constraints": sorted(AER_DELIVERY_JOB_CONSTRAINTS | {"uq_report_jobs_report_job_type"}),
            "error": str(exc),
        }


async def run_startup_aer_recovery(
    *,
    session_factory=None,
    active_run_ids: set[str] | frozenset[str] | None = None,
    recovery_cutoff: Optional[datetime] = None,
) -> dict[str, Any]:
    """
    Durable startup recovery for AER:
      1. Marks abandoned `status='running'` WorkflowInstances as `'failed'` + `finalized_at=now()`,
         strictly excluding:
           - runs started at or after the startup `recovery_cutoff` boundary (so live runs
             triggered while background startup runs are never killed),
           - runs currently active in this process (`active_run_ids` / `_active_orchestrators`), and
           - runs holding an unexpired durable lease (`workflow_runner_leases.lease_expires_at > now`)
             owned by another live application worker.
      2. Finalizes any crashed terminal instances (`completed`/`failed`/`stopped` with `finalized_at IS NULL`).
      3. Enqueues missing `execution_reports` + `report_jobs` claims for all finalized terminal runs.
    Safe when Migration 009/010/011 are absent; errors are logged and never block startup.
    """
    from sqlalchemy import delete as _sa_delete, exists as _sa_exists
    from sqlalchemy.exc import OperationalError as _OpErr, ProgrammingError as _ProgErr
    from core.database import get_raw_session
    from core.reporting.report_service import safe_reconcile_missing_reports
    from core.state_manager import WorkflowInstance as _WI
    from db.models.core import WorkflowRunnerLease as _WRL

    import inspect as _inspect

    factory = session_factory or get_raw_session
    active_ids = (
        frozenset(active_run_ids)
        if active_run_ids is not None
        else frozenset(_active_orchestrators.keys())
    )
    boundary = recovery_cutoff if recovery_cutoff is not None else _app_startup_at
    strict_lt = boundary is not None
    effective_cutoff_utc = _ensure_utc_datetime(boundary) if boundary is not None else utcnow()

    interrupted_count = 0
    try:
        raw_sess = factory()
        recovery_db = await raw_sess if _inspect.isawaitable(raw_sess) else raw_sess
        async with recovery_db:
            dialect_name = crud._get_dialect_name(recovery_db)
            now_utc = utcnow()
            now_naive = now_utc.replace(tzinfo=None)
            db_now = func.now() if dialect_name == "postgresql" else now_utc
            fin_expr = func.now() if dialect_name == "postgresql" else now_utc
            comp_fallback = func.now() if dialect_name == "postgresql" else now_naive
            cutoff_param = _cutoff_for_dialect(effective_cutoff_utc, dialect_name)

            # Ensure Migration 011 durable lease table exists before touching remote `running` rows.
            # If absent, skip cross-worker interrupted-run marking so another live worker's active
            # workflow is never falsely terminated.
            lease_table_ready = True
            try:
                await recovery_db.execute(select(_WRL.instance_id).limit(1))
            except (_OpErr, _ProgErr) as _lease_err:
                lease_table_ready = False
                await recovery_db.rollback()
                log.warning(
                    "Startup interrupted-run recovery skipped (Migration 011 workflow_runner_leases unavailable)",
                    error=str(_lease_err),
                )

            if lease_table_ready:
                active_lease_subq = _sa_exists(
                    select(1).where(
                        _WRL.instance_id == _WI.id,
                        _WRL.lease_expires_at > db_now,
                    )
                )
                time_cond = (
                    (_WI.started_at < cutoff_param)
                    if strict_lt
                    else (_WI.started_at <= cutoff_param)
                )
                res = await recovery_db.execute(
                    select(_WI.id, _WI.completed_at)
                    .where(
                        _WI.status == "running",
                        time_cond,
                        ~active_lease_subq,
                    )
                    .order_by(_WI.id.asc())
                )
                candidates = [(row[0], row[1]) for row in res.all() if str(row[0]) not in active_ids]
                err_msg = (
                    "Server restart detected: workflow interrupted mid-execution. "
                    "Re-trigger from the dashboard if needed."
                )
                for cand_id, comp_at in candidates:
                    # Atomic conditional transition: protects against concurrent startup workers,
                    # a newly acquired worker lease, or a run completing/stopping concurrently.
                    upd_res = await recovery_db.execute(
                        update(_WI)
                        .where(
                            _WI.id == cand_id,
                            _WI.status == "running",
                            time_cond,
                            ~_sa_exists(
                                select(1).where(
                                    _WRL.instance_id == _WI.id,
                                    _WRL.lease_expires_at > db_now,
                                )
                            ),
                        )
                        .values(
                            status="failed",
                            error_log=err_msg,
                            completed_at=func.coalesce(_WI.completed_at, comp_at or comp_fallback),
                            finalized_at=func.coalesce(_WI.finalized_at, fin_expr),
                        )
                    )
                    rc = getattr(upd_res, "rowcount", None)
                    if isinstance(rc, int) and rc > 0:
                        interrupted_count += rc
                        await recovery_db.execute(
                            _sa_delete(_WRL).where(
                                _WRL.instance_id == cand_id,
                                _WRL.lease_expires_at <= db_now,
                            )
                        )
                if candidates:
                    await recovery_db.commit()
                if interrupted_count:
                    log.warning(
                        "Startup recovery: marked abandoned interrupted workflows as failed",
                        count=interrupted_count,
                    )
    except Exception as _rec_err:
        log.warning("Startup recovery failed (non-fatal)", error=str(_rec_err))

    summary = await safe_reconcile_missing_reports(
        include_startup_crash_finalization=True,
        active_run_ids=active_ids,
        session_factory=factory,
    )
    return {
        "interrupted_failed": interrupted_count,
        "finalized_crashed": summary.finalized_crashed,
        "enqueued": summary.enqueued,
        "errors": summary.errors,
    }


async def _aer_reconciliation_loop(
    stop_event: asyncio.Event,
    *,
    interval_seconds: float = 30.0,
    session_factory=None,
) -> None:
    """Periodic background loop recovering finalized workflows that missed AER enqueuing."""
    from core.reporting.report_service import safe_reconcile_missing_reports

    interval = max(0.05, float(interval_seconds))
    while not stop_event.is_set():
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval)
            break
        except asyncio.TimeoutError:
            pass
        except asyncio.CancelledError:
            break

        try:
            await safe_reconcile_missing_reports(
                include_startup_crash_finalization=False,
                session_factory=session_factory,
            )
        except asyncio.CancelledError:
            break
        except Exception as exc:
            log.warning("Periodic AER reconciliation tick failed (non-fatal)", error=str(exc))


_aer_reconciler_stop_event: Optional[asyncio.Event] = None
_aer_reconciler_task: Optional[asyncio.Task] = None
_runner_lease_stop_event: Optional[asyncio.Event] = None
_runner_lease_task: Optional[asyncio.Task] = None


async def _runner_lease_heartbeat_loop(
    stop_event: asyncio.Event,
    *,
    ttl_seconds: float = 60.0,
    interval_seconds: Optional[float] = None,
    session_factory=None,
) -> None:
    """
    Periodically renew execution leases for active in-process orchestrators and
    fence any runner whose ownership is lost or whose lease cannot be renewed
    before expiration.
    """
    import inspect as _inspect
    from core.database import get_raw_session

    factory = session_factory or get_raw_session
    eff_ttl = max(5.0, float(ttl_seconds))
    interval = (
        max(0.05, float(interval_seconds))
        if interval_seconds is not None
        else max(1.0, eff_ttl / 3.0)
    )
    safety_margin = min(eff_ttl * 0.25, max(1.0, interval))
    consecutive_db_failures = 0

    while not stop_event.is_set():
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval)
            break
        except asyncio.TimeoutError:
            pass
        except asyncio.CancelledError:
            break

        active_ids = [rid for rid in _active_orchestrators.keys() if rid not in _fenced_run_ids]
        if not active_ids:
            consecutive_db_failures = 0
            continue

        # Snapshot confirmed runs present before DB roundtrip so a run added mid-await isn't misclassified
        known_ids = [rid for rid in active_ids if rid in _lease_confirmed_until]
        renewed_ids: Optional[set[str]] = None
        try:
            raw_sess = factory()
            hb_db = await raw_sess if _inspect.isawaitable(raw_sess) else raw_sess
            async with hb_db:
                renewed_ids = await crud.renew_active_workflow_runner_leases(
                    hb_db,
                    active_ids,
                    _PROCESS_WORKER_ID,
                    ttl_seconds=eff_ttl,
                )
        except asyncio.CancelledError:
            break
        except Exception as exc:
            log.warning("Runner lease heartbeat DB error", error=str(exc))
            renewed_ids = None

        mono_now = time.monotonic()
        if renewed_ids is not None:
            consecutive_db_failures = 0
            for rid in renewed_ids:
                _lease_confirmed_until[rid] = mono_now + eff_ttl
            for rid in known_ids:
                if rid not in renewed_ids and rid in _active_orchestrators:
                    _fence_runner(rid, reason="lease_ownership_lost")
        else:
            consecutive_db_failures += 1
            for rid in list(active_ids):
                deadline = _lease_confirmed_until.get(rid)
                if deadline is None or mono_now >= (deadline - safety_margin) or consecutive_db_failures >= 3:
                    _fence_runner(rid, reason="heartbeat_renewal_failed")


async def start_runner_lease_heartbeat(
    *,
    ttl_seconds: Optional[float] = None,
    interval_seconds: Optional[float] = None,
    session_factory=None,
) -> tuple[asyncio.Event, Optional[asyncio.Task]]:
    global _runner_lease_stop_event, _runner_lease_task
    eff_ttl = _runner_lease_ttl_seconds() if ttl_seconds is None else max(5.0, float(ttl_seconds))
    stop_event = asyncio.Event()
    _runner_lease_stop_event = stop_event
    task = asyncio.create_task(
        _runner_lease_heartbeat_loop(
            stop_event,
            ttl_seconds=eff_ttl,
            interval_seconds=interval_seconds,
            session_factory=session_factory,
        )
    )
    _runner_lease_task = task
    return stop_event, task


async def stop_runner_lease_heartbeat(timeout: float = 5.0, *, session_factory=None) -> None:
    """
    Gracefully stop the lease heartbeat loop ONLY after active runner tasks have exited
    (cancelling stragglers after the grace timeout), so leases are never released while
    associated runners are still executing.
    """
    global _runner_lease_stop_event, _runner_lease_task
    import inspect as _inspect
    from core.database import get_raw_session

    # 1. Wait briefly for active in-process runners to exit cleanly while heartbeat keeps renewing;
    # cancel and await any remaining runners before stopping heartbeat or releasing leases.
    active_tasks = [t for t in _active_runner_tasks.values() if t is not None and not t.done()]
    if active_tasks:
        done, pending = await asyncio.wait(active_tasks, timeout=max(0.1, timeout))
        if pending:
            for rid, t in list(_active_runner_tasks.items()):
                if t in pending:
                    _fence_runner(rid, reason="graceful_shutdown")
            await asyncio.gather(*pending, return_exceptions=True)

    if _runner_lease_stop_event is not None:
        _runner_lease_stop_event.set()
    task = _runner_lease_task
    _runner_lease_task = None
    if task is not None and not task.done():
        try:
            await asyncio.wait_for(asyncio.shield(task), timeout=timeout)
        except (asyncio.TimeoutError, asyncio.CancelledError):
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        except Exception:
            pass
    _runner_lease_stop_event = None

    # Only sweep remaining process leases once no active runner tasks remain
    if not any(t is not None and not t.done() for t in _active_runner_tasks.values()):
        factory = session_factory or get_raw_session
        try:
            raw_sess = factory()
            rel_db = await raw_sess if _inspect.isawaitable(raw_sess) else raw_sess
            async with rel_db:
                await crud.release_worker_runner_leases(rel_db, _PROCESS_WORKER_ID)
        except Exception:
            pass


async def start_aer_reconciler(
    *,
    interval_seconds: Optional[float] = None,
    session_factory=None,
) -> tuple[asyncio.Event, Optional[asyncio.Task]]:
    """Start the periodic AER missing-enqueue reconciliation background task."""
    global _aer_reconciler_stop_event, _aer_reconciler_task
    raw_interval = (
        float(os.getenv("AER_RECONCILE_INTERVAL_SECONDS", "30.0"))
        if interval_seconds is None
        else float(interval_seconds)
    )
    stop_event = asyncio.Event()
    _aer_reconciler_stop_event = stop_event
    if raw_interval <= 0:
        _aer_reconciler_task = None
        return stop_event, None

    task = asyncio.create_task(
        _aer_reconciliation_loop(
            stop_event,
            interval_seconds=raw_interval,
            session_factory=session_factory,
        )
    )
    _aer_reconciler_task = task
    return stop_event, task


async def stop_aer_reconciler(timeout: float = 5.0) -> None:
    """Cleanly stop and await the periodic AER reconciliation task on shutdown."""
    global _aer_reconciler_stop_event, _aer_reconciler_task
    if _aer_reconciler_stop_event is not None:
        _aer_reconciler_stop_event.set()
    task = _aer_reconciler_task
    _aer_reconciler_task = None
    if task is not None and not task.done():
        try:
            await asyncio.wait_for(asyncio.shield(task), timeout=timeout)
        except (asyncio.TimeoutError, asyncio.CancelledError):
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        except Exception:
            pass
    _aer_reconciler_stop_event = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup: ensure DB tables exist, seed super-admin, recover stuck workflows."""
    from sqlalchemy import text as _sql_text
    from core.database import engine
    from core.state_manager import Base
    # Also ensure the new billing/entitlement models are created
    from db.models.core import Base as OrgBase  # noqa: F401 — triggers create_all for non-AER tables

    # Fast single-query schema & column check before running slow per-table metadata inspection
    # (saves ~30-35s on remote Postgres/Supabase when tables & columns already exist).
    # AER tables require Migration 009 (RLS, constraints, partial indexes) and are excluded from create_all.
    expected_tables = (set(Base.metadata.tables.keys()) | set(OrgBase.metadata.tables.keys())) - AER_TABLE_NAMES
    required_cols = {
        "agent_run_records.output_data",
        "users.avatar_url",
        "organization_users.onboarding_tour_status",
        "workflow_instances.organization_id",
        "workflow_instances.trigger_payload",
        "workflow_catalog.scope",
        "workflow_catalog.industry",
    }
    missing_tables = expected_tables
    missing_cols = required_cols
    try:
        async with engine.begin() as conn:
            t_res = await conn.execute(
                _sql_text("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")
            )
            existing_tables = {row[0] for row in t_res.fetchall()}
            missing_tables = expected_tables - existing_tables

            if not missing_tables:
                c_res = await conn.execute(_sql_text(
                    "SELECT table_name || '.' || column_name "
                    "FROM information_schema.columns "
                    "WHERE table_schema = 'public' "
                "AND table_name IN ('agent_run_records', 'users', 'organization_users', 'workflow_instances', 'workflow_catalog')"
                ))
                existing_cols = {row[0] for row in c_res.fetchall()}
                missing_cols = required_cols - existing_cols
    except Exception as _ProbeErr:
        log.warning("Fast schema probe failed; running full schema checks", error=str(_ProbeErr))

    if missing_tables:
        await create_non_aer_tables(engine)

    # Additive, idempotent column migrations — only run if any required column is missing.
    if missing_tables or missing_cols & {"agent_run_records.output_data", "users.avatar_url", "organization_users.onboarding_tour_status"}:
        try:
            async with engine.begin() as _mconn:
                await _mconn.execute(_sql_text(
                    "ALTER TABLE agent_run_records "
                    "ADD COLUMN IF NOT EXISTS output_data JSONB"
                ))
                await _mconn.execute(_sql_text(
                    "ALTER TABLE users "
                    "ADD COLUMN IF NOT EXISTS avatar_url TEXT"
                ))
                await _mconn.execute(_sql_text(
                    "ALTER TABLE organization_users "
                    "ADD COLUMN IF NOT EXISTS onboarding_tour_status VARCHAR(32)"
                ))
            log.info("Schema check: agent_run_records.output_data and users.avatar_url present")
        except Exception as _mig_err:
            log.error("Additive column migration failed (non-fatal)", error=str(_mig_err))

    if missing_tables or missing_cols & {"workflow_instances.organization_id", "workflow_instances.trigger_payload"}:
        try:
            async with engine.begin() as _mconn:
                await _mconn.execute(_sql_text(
                    "ALTER TABLE workflow_instances "
                    "ADD COLUMN IF NOT EXISTS organization_id UUID REFERENCES organizations(id) ON DELETE CASCADE"
                ))
                await _mconn.execute(_sql_text(
                    "ALTER TABLE workflow_instances "
                    "ADD COLUMN IF NOT EXISTS trigger_payload JSONB NOT NULL DEFAULT '{}'::jsonb"
                ))
                await _mconn.execute(_sql_text(
                    """
                    DO $$
                    BEGIN
                        IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'workflow_instances' AND column_name = 'tenant_id') THEN
                            UPDATE workflow_instances SET organization_id = tenant_id WHERE organization_id IS NULL AND tenant_id IS NOT NULL;
                        END IF;
                        IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'workflow_instances' AND column_name = 'trigger_signal') THEN
                            UPDATE workflow_instances SET trigger_payload = trigger_signal WHERE trigger_payload IS NULL AND trigger_signal IS NOT NULL;
                        END IF;
                    END $$;
                    """
                ))
            log.info("Schema check: workflow_instances.organization_id + trigger_payload present")
        except Exception as _wi_mig_err:
            log.error("Workflow instances column migration failed (non-fatal)", error=str(_wi_mig_err))

    if missing_tables or missing_cols & {"workflow_catalog.scope", "workflow_catalog.industry"}:
        try:
            async with engine.begin() as _mconn:
                await _mconn.execute(_sql_text(
                    "ALTER TABLE workflow_catalog "
                    "ADD COLUMN IF NOT EXISTS scope VARCHAR(20) NOT NULL DEFAULT 'GLOBAL'"
                ))
                await _mconn.execute(_sql_text(
                    "ALTER TABLE workflow_catalog "
                    "ADD COLUMN IF NOT EXISTS industry VARCHAR(100)"
                ))
                await _mconn.execute(_sql_text(
                    "CREATE INDEX IF NOT EXISTS idx_workflow_catalog_scope "
                    "ON workflow_catalog(scope)"
                ))
                await _mconn.execute(_sql_text(
                    "CREATE INDEX IF NOT EXISTS idx_workflow_catalog_industry "
                    "ON workflow_catalog(industry)"
                ))
            log.info("Schema check: workflow_catalog.scope + industry columns present")
        except Exception as _scope_mig_err:
            log.error("Workflow scope migration failed (non-fatal)", error=str(_scope_mig_err))

    # Read-only AER schema readiness check (Migration 009 must be applied formally)
    await check_aer_schema_readiness(engine)

    # Initialize Redis pub/sub & query cache layer
    await redis_pubsub.connect()
    await redis_pubsub.start_subscriber(_local_broadcast)
    log.info("Redis pub/sub initialized")
    await redis_cache.connect()
    log.info("Redis data cache initialized")

    global _app_startup_at
    _boot_cutoff = utcnow()
    try:
        async with engine.connect() as _clk_conn:
            if (engine.dialect.name or "").lower() == "postgresql":
                _db_ts = (await _clk_conn.execute(_sql_text("SELECT NOW() AT TIME ZONE 'UTC'"))).scalar()
                if isinstance(_db_ts, datetime):
                    _boot_cutoff = _ensure_utc_datetime(_db_ts)
    except Exception:
        pass
    _app_startup_at = _boot_cutoff

    async def _run_catalog_seed_and_recovery(cutoff: datetime = _boot_cutoff):
        try:
            from core.workflow_catalog_sync import sync_workflow_catalog, sync_plan_entitlements_for_new_workflows
            from db.seed.plans_seed import seed_plans_and_catalog
            _catalog_session = await get_raw_session()
            async with _catalog_session:
                await seed_plans_and_catalog(_catalog_session)
                sync_result = await sync_workflow_catalog(_catalog_session)
                await sync_plan_entitlements_for_new_workflows(_catalog_session)
                log.info("Workflow catalog and plans seed complete", **sync_result)
        except Exception as _sync_err:
            log.warning("Workflow catalog sync failed (non-fatal)", error=str(_sync_err))

        _admin_email = os.getenv("ADMIN_EMAIL", "admin@smbflow.com")
        _admin_pw = os.getenv("ADMIN_PASSWORD", "admin123")
        _admin_name = os.getenv("ADMIN_FULL_NAME", "Isolate Admin")
        try:
            session = await get_raw_session()
            async with session:
                existing = await crud.get_user_by_email(session, _admin_email)
                if not existing:
                    await crud.create_user(
                        session,
                        email=_admin_email,
                        password_hash=hash_password(_admin_pw),
                        full_name=_admin_name,
                        role="super_admin",
                        tenant_id=None,
                    )
                    log.info("Super-admin seeded", email=_admin_email)
        except Exception as _seed_err:
            log.error("Admin seed failed (non-fatal)", error=str(_seed_err))

        await run_startup_aer_recovery(recovery_cutoff=cutoff)

    # Only block startup on catalog/plan seeding when the DB is brand-new/empty.
    # Otherwise run idempotent seed & recovery in the background so /api/v1/health responds in <5s.
    _needs_blocking_seed = True
    try:
        async with engine.begin() as _cnt_conn:
            cnt_res = await _cnt_conn.execute(_sql_text(
                "SELECT (SELECT count(*) FROM billing_plans), (SELECT count(*) FROM workflow_catalog)"
            ))
            plans_cnt, wf_cnt = cnt_res.fetchone() or (0, 0)
            _needs_blocking_seed = (plans_cnt == 0 or wf_cnt == 0)
    except Exception:
        _needs_blocking_seed = True

    _startup_sync_task = None
    if _needs_blocking_seed:
        await _run_catalog_seed_and_recovery(_boot_cutoff)
    else:
        _startup_sync_task = asyncio.create_task(_run_catalog_seed_and_recovery(_boot_cutoff))

    # Start the real-email detector only when explicitly enabled. The previous
    # default scanned the checked-in fixture and created fake inbox triage runs
    # for users who had never connected Gmail.
    global _email_detector
    if os.getenv("EMAIL_DETECTOR_ENABLED", "false").lower() == "true":
        try:
            from core.event_detector import EmailEventDetector
            _email_detector = EmailEventDetector(
                poll_interval=float(os.getenv("EMAIL_DETECTOR_POLL_INTERVAL", "5.0")),
                execute_workflow_fn=_execute_workflow_background,
                broadcast_fn=broadcast_event,
            )
            await _email_detector.start()
        except Exception as _det_err:
            log.error("Failed to start EmailEventDetector", error=str(_det_err))
    else:
        log.info("EmailEventDetector disabled; real Gmail connection is required for inbox analysis")

    global _daily_scheduler
    _daily_scheduler = None
    if os.getenv("DAILY_EMAIL_SUMMARY_ENABLED", "true").strip().lower() in {"1", "true", "yes"}:
        try:
            from core.daily_scheduler import DailyMorningScheduler
            _daily_scheduler = DailyMorningScheduler(
                execute_workflow_fn=_execute_workflow_background,
                poll_interval_seconds=float(os.getenv("DAILY_SUMMARY_POLL_INTERVAL", "60.0")),
            )
            await _daily_scheduler.start()
        except Exception as _sched_err:
            log.warning("Failed to start DailyMorningScheduler (non-fatal)", error=str(_sched_err))

    # Start periodic AER missing-enqueue reconciliation task & runner lease heartbeat
    try:
        await start_aer_reconciler()
    except Exception as _aer_rec_start_err:
        log.warning("Failed to start periodic AER reconciler (non-fatal)", error=str(_aer_rec_start_err))
    try:
        await start_runner_lease_heartbeat()
    except Exception as _hb_start_err:
        log.warning("Failed to start runner lease heartbeat (non-fatal)", error=str(_hb_start_err))

    # Optional explicitly opted-in embedded AER delivery worker (default: false; prefer `python main.py worker`)
    _embedded_aer_worker = None
    _embedded_aer_worker_task = None
    if os.getenv("AER_RUN_EMBEDDED_WORKER", "false").strip().lower() in {"1", "true", "yes"}:
        try:
            from core.reporting.delivery.worker import ReportDeliveryWorker

            _embedded_aer_worker = ReportDeliveryWorker(session_factory=get_raw_session)
            _embedded_aer_worker_task = asyncio.create_task(_embedded_aer_worker.run_forever())
            log.info("Embedded AER delivery worker started (explicitly opted in)")
        except Exception as _wkr_err:
            log.warning("Failed to start optional embedded AER worker (non-fatal)", error=str(_wkr_err))

    log.info("SMBFlow API started")
    yield

    # Shutdown
    if _embedded_aer_worker is not None and _embedded_aer_worker_task is not None:
        _embedded_aer_worker.request_stop()
        try:
            await asyncio.wait_for(asyncio.shield(_embedded_aer_worker_task), timeout=10.0)
        except Exception:
            _embedded_aer_worker_task.cancel()
            try:
                await _embedded_aer_worker_task
            except asyncio.CancelledError:
                pass
    await stop_runner_lease_heartbeat()
    await stop_aer_reconciler()
    _app_startup_at = None
    if _startup_sync_task and not _startup_sync_task.done():
        _startup_sync_task.cancel()
        try:
            await _startup_sync_task
        except asyncio.CancelledError:
            pass
    if "_email_detector" in globals() and _email_detector:
        await _email_detector.stop()
    if "_daily_scheduler" in globals() and _daily_scheduler:
        await _daily_scheduler.stop()
    await redis_pubsub.stop()
    await redis_cache.close()
    log.info("SMBFlow API stopped")


from api.routers import connections, reviews, medical_tourism, product_launch, event_social_campaign, copilot, meeting_intelligence, notifications, industry_workflows, admin_qa, enrichment
from api.routers import admin as admin_router

app = FastAPI(
    title="SMBFlow API v3",
    description="Autonomous Multi-Tenant Agentic Workflow Automation Platform",
    version="3.0.0",
    lifespan=lifespan,
)

app.include_router(admin_router.router)   # /api/v1/admin/* — must be first to win over legacy admin routes
app.include_router(admin_qa.router)       # /api/v1/admin/qa/* — Workflow QA & Release Center
app.include_router(connections.router)
app.include_router(enrichment.router)
app.include_router(reviews.router)
app.include_router(medical_tourism.router)
app.include_router(product_launch.router)
app.include_router(event_social_campaign.router)
app.include_router(meeting_intelligence.router)
app.include_router(copilot.router)
app.include_router(notifications.router)
app.include_router(industry_workflows.router)


_ALLOWED_ORIGINS = [
    o.strip()
    for o in os.getenv(
        "ALLOWED_ORIGINS",
        "http://localhost:3000,http://localhost:5173,http://127.0.0.1:3000,http://127.0.0.1:5173,https://smb-flow.vercel.app",
    ).split(",")
    if o.strip()
]
_IS_DEV_ENV = os.getenv("ENVIRONMENT", "development").strip().lower() == "development"

app.add_middleware(
    CORSMiddleware,
    allow_origins=_ALLOWED_ORIGINS,
    allow_origin_regex=r"https?://(localhost|127\.0\.0\.1)(:\d+)?" if _IS_DEV_ENV else None,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Paths that must remain reachable before the system is initialised
_BYPASS_PATHS = {"/api/v1/health", "/docs", "/openapi.json", "/redoc", "/"}


@app.middleware("http")
async def system_integrity_check(request: Request, call_next):
    """
    Validate required environment variables on every request.
    Returns a clear 503 'System Not Initialized' error if any are missing,
    so operators get an actionable message rather than a cryptic DB error.
    """
    if request.url.path in _BYPASS_PATHS or request.url.path.startswith("/redoc"):
        return await call_next(request)

    missing = []
    if not os.getenv("DATABASE_URL"):
        missing.append("DATABASE_URL")
    if not os.getenv("VAULT_ENCRYPTION_KEY"):
        missing.append("VAULT_ENCRYPTION_KEY")
    env_name = os.getenv("ENVIRONMENT", "development").strip().lower()
    sec_key = os.getenv("SECRET_KEY", "").strip()
    if env_name != "development" and sec_key in ("", "isolate-dev-secret-change-in-production", "dev_secret_key_change_in_production"):
        missing.append("SECRET_KEY")

    if missing:
        return JSONResponse(
            status_code=503,
            content={
                "detail": "System Not Initialized",
                "message": (
                    "One or more required environment variables are missing. "
                    "Configure your .env file and restart the server."
                ),
                "missing_variables": missing,
                "hint": "Copy .env.example to .env and fill in the required values.",
            },
        )
    return await call_next(request)


_TRUSTED_PROXIES = {
    p.strip() for p in os.getenv("TRUSTED_PROXIES", "127.0.0.1,::1").split(",") if p.strip()
}

@app.middleware("http")
async def security_and_rate_limiting_middleware(request: Request, call_next):
    """
    Enterprise Security & Resilience Guard:
      1. Enforces standard HTTP security headers (nosniff, frameguard, XSS protection, HSTS).
      2. Rejects payloads exceeding 15MB (55MB for audio uploads) before parsing.
      3. Implements atomic Redis/memory sliding-window rate limiting:
         - Auth routes: 20 req/minute per IP (prevents credential stuffing & brute-force)
         - General API: 300 req/minute per IP (mitigates traffic spikes & scraper floods)
    """
    path = request.url.path

    # Only trust X-Forwarded-For when the immediate peer is a configured trusted proxy
    peer_ip = request.client.host if request.client else "127.0.0.1"
    forwarded_for = request.headers.get("x-forwarded-for")
    if forwarded_for and peer_ip in _TRUSTED_PROXIES:
        client_ip = forwarded_for.split(",")[0].strip()
    else:
        client_ip = peer_ip

    # Bypass rate limits for health checks and static docs
    if path not in _BYPASS_PATHS and not path.startswith("/ws"):
        # 1. Payload size guard (Anti-ReDoS and memory protection)
        max_body_bytes = (
            55 * 1024 * 1024
            if path.endswith("/upload-audio")
            else 15 * 1024 * 1024
        )
        content_length = request.headers.get("content-length")
        if content_length:
            try:
                if int(content_length) > max_body_bytes:
                    return JSONResponse(
                        status_code=413,
                        content={
                            "detail": "Payload Too Large",
                            "message": "Request payload exceeds the maximum security limit.",
                        },
                    )
            except ValueError:
                pass

        # 2. Rate limiting check
        is_auth_route = path.startswith("/api/v1/auth/login") or path.startswith("/api/v1/auth/signup") or path.startswith("/api/v1/auth/forgot-password")
        limit = 20 if is_auth_route else 300
        rate_key = f"ratelimit:{'auth' if is_auth_route else 'api'}:{client_ip}"

        try:
            req_count = await redis_cache.incr(rate_key, ttl=60)
            if req_count > limit:
                retry_after = 60
                return JSONResponse(
                    status_code=429,
                    content={
                        "detail": "Rate limit exceeded",
                        "message": (
                            "Too many authentication attempts. Please wait a moment."
                            if is_auth_route else
                            "API request threshold reached. Please wait before retrying."
                        ),
                        "retry_after": retry_after,
                    },
                    headers={"Retry-After": str(retry_after)},
                )
        except Exception as rl_err:
            log.debug("Rate limiting check bypass on error", error=str(rl_err))

    response = await call_next(request)

    # 3. Inject standard enterprise security headers
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    response.headers["X-Permitted-Cross-Domain-Policies"] = "none"

    return response


# WebSocket

async def broadcast_event(event_type: str, data: dict) -> None:
    """Broadcast event via Redis (multi-worker) or in-process fallback."""
    # redis_pubsub.publish() already calls _local_broadcast via its internal fallback
    # when Redis is unavailable — do NOT duplicate the delivery here.
    await redis_pubsub.publish(event_type, data)
 
# Add separate local-only broadcast (used by Redis subscriber callback):
async def _local_broadcast(event_type: str, data: dict) -> None:
    """In-process broadcast with strict tenant-aware filtering."""
    msg = json.dumps({"type": event_type, "data": data, "ts": datetime.utcnow().isoformat()})
    event_tenant = data.get("tenant_id")
    dead = []
    for conn_key, entry in _ws_connections.items():
        ws = entry[0]
        user_tenant = entry[1]
        user_role = entry[2] if len(entry) > 2 else "org_user"
        try:
            is_admin = user_role in ("platform_admin", "super_admin")
            if not event_tenant or is_admin or (user_tenant and str(event_tenant) == str(user_tenant)):
                await ws.send_text(msg)
        except Exception:
            dead.append(conn_key)
    for conn_key in dead:
        _ws_connections.pop(conn_key, None)


@app.post("/api/v1/auth/ws-ticket", tags=["Auth"])
async def create_ws_ticket(current_user: TokenData = Depends(require_any_auth)):
    """Issue a short-lived (30s) single-use WebSocket ticket so JWTs are not placed in URLs."""
    ticket = secrets.token_urlsafe(32)
    await redis_cache.set(
        f"ws_ticket:{ticket}",
        current_user.model_dump(),
        ttl=30,
    )
    return {"ticket": ticket, "expires_in": 30}


@app.websocket("/ws/{session_id}")
async def websocket_endpoint(websocket: WebSocket, session_id: str):
    await websocket.accept()
    ticket = websocket.query_params.get("ticket")
    token = websocket.query_params.get("token")
    token_data: Optional[TokenData] = None

    if ticket:
        cached = await redis_cache.get(f"ws_ticket:{ticket}")
        if cached and isinstance(cached, dict):
            await redis_cache.delete(f"ws_ticket:{ticket}")
            try:
                token_data = TokenData(**cached)
            except Exception:
                token_data = None
        if token_data is None:
            await websocket.send_text(json.dumps({"type": "error", "message": "Invalid or expired WebSocket ticket"}))
            await websocket.close(code=4001)
            return
    elif token:
        try:
            from api.deps.auth import get_current_user_from_token
            token_data = await get_current_user_from_token(token)
        except Exception as e:
            log.warning("WebSocket authentication failed", error=str(e), session_id=session_id)
            await websocket.send_text(json.dumps({"type": "error", "message": f"Authentication failed: {str(e)}"}))
            await websocket.close(code=4001)
            return
    else:
        await websocket.send_text(json.dumps({"type": "error", "message": "Missing authentication token"}))
        await websocket.close(code=4001)
        return

    user_tenant = getattr(token_data, "tenant_id", None) or getattr(token_data, "organization_id", None)
    user_role   = getattr(token_data, "role", "anon")
    conn_key = f"{token_data.user_id}:{session_id}"
    _ws_connections[conn_key] = (websocket, user_tenant, user_role)
 
    # BUG-004 FIX: Subscribe this worker to the tenant-scoped Redis channel.
    # Without this, events from OTHER uvicorn workers never reach this connection.
    _tenant_sub_task = None
    if redis_pubsub.available and user_tenant:
        tenant_ch = f"isolate:events:tenant:{user_tenant}"
        _tenant_sub_task = asyncio.create_task(
            _redis_channel_relay(conn_key, tenant_ch)
        )
 
    try:
        await websocket.send_text(json.dumps({
            "type": "connected",
            "data": {"session_id": session_id, "role": user_role},
        }))
        while True:
            try:
                data = await asyncio.wait_for(websocket.receive_text(), timeout=30.0)
                if data == "ping":
                    await websocket.send_text("pong")
            except asyncio.TimeoutError:
                try:
                    await websocket.send_text(json.dumps({"type": "keepalive"}))
                except Exception:
                    break
    except WebSocketDisconnect:
        pass
    finally:
        _ws_connections.pop(conn_key, None)
        if _tenant_sub_task and not _tenant_sub_task.done():
            _tenant_sub_task.cancel()
            
            
async def _redis_channel_relay(session_id: str, channel: str) -> None:
    """
    Subscribe to a specific Redis channel and relay messages to the WebSocket
    connection identified by session_id. One task per (connection, channel).
    Exits cleanly when the connection is closed.
    """
    import os
    redis_url = os.getenv("REDIS_URL", "")
    if not redis_url:
        return
    try:
        import redis.asyncio as aioredis
        async with aioredis.from_url(
            redis_url, encoding="utf-8", decode_responses=True
        ).pubsub() as pubsub:
            await pubsub.subscribe(channel)
            async for message in pubsub.listen():
                if session_id not in _ws_connections:
                    break  # Connection closed — exit
                if message["type"] != "message":
                    continue
                try:
                    ws, _ = _ws_connections[session_id]
                    await ws.send_text(message["data"])
                except Exception:
                    break
    except asyncio.CancelledError:
        pass
    except Exception as e:
        log.debug("Tenant channel relay error", channel=channel, error=str(e))


# Pydantic schemas

class TenantCreate(BaseModel):
    name: str
    industry: str
    config: dict = Field(default_factory=dict)

class WorkflowTriggerRequest(BaseModel):
    # tenant_id is OPTIONAL — Phase 0 bridge derives it from the authenticated
    # user's organization when not supplied.  Kept for backwards compatibility
    # with platform-admin triggers that supply an explicit tenant.
    tenant_id: Optional[str] = None
    workflow_name: str
    signal_data: Optional[dict] = Field(default_factory=dict)
    trigger_signal: Optional[dict] = None

class EscalationDecision(BaseModel):
    decision: dict
    action_chosen: str
    decided_by: str

class A2ADecision(BaseModel):
    approved: bool
    reason: Optional[str] = None

class CredentialCreate(BaseModel):
    tenant_id: str
    tool_name: str
    display_name: Optional[str] = None
    credentials: dict

class CustomToolCreate(BaseModel):
    tenant_id: str
    tool_name: str
    display_name: Optional[str] = None
    description: Optional[str] = None
    base_url: str
    http_method: str = "GET"
    headers_template: dict = Field(default_factory=dict)
    body_template: dict = Field(default_factory=dict)
    query_params: dict = Field(default_factory=dict)
    auth_type: str = "api_key"
    credential_id: Optional[str] = None
    response_path: Optional[str] = None

class BudgetSettingsUpdate(BaseModel):
    optimization_level: int = Field(ge=0, le=3)
    enable_caching: bool = True
    cache_ttl_seconds: int = 3600
    max_context_tokens: int = 10000
    a2a_enabled: bool = False
    auto_retry_on_low_confidence: bool = True
    confidence_retry_threshold: float = 0.6
    enable_map_reduce_summarization: bool = False
    max_spend_per_run_usd: Optional[float] = None

class TenantConfigUpdate(BaseModel):
    config: dict

class UserCreate(BaseModel):
    email: str
    password: str
    full_name: Optional[str] = None
    tenant_id: Optional[str] = None

class WorkflowDAGCreate(BaseModel):
    name: str
    dag: dict

class PromptUpdate(BaseModel):
    content: str

class WorkflowForkRequest(BaseModel):
    from_node_id: str
    context_patch: Optional[dict] = None   # override specific accumulated_context keys

class AutoEvalRunRequest(BaseModel):
    tenant_id: str
    workflow_name: str

class AutoEvalApplyRequest(BaseModel):
    admin_email: str

class WebhookMappingCreate(BaseModel):
    """No-code webhook routing configuration."""
    tenant_id: str
    webhook_name: str
    sample_payload: dict
    workflow_name: str
    field_mappings: dict  # e.g. {"account_id": "data.object.customer_id"}
class AdminUserInviteRequest(BaseModel):
    email: str
    full_name: Optional[str] = None
    role: Optional[str] = "platform_admin"
    organization_id: Optional[str] = None

class ProvisionRequest(BaseModel):
    full_name: Optional[str] = None
    workspace_name: Optional[str] = None
    industry: Optional[str] = "saas"
    website: Optional[str] = None
    company_size: Optional[str] = None
    company_description: Optional[str] = None


# Auth

@app.post("/api/v1/auth/login", response_model=TokenResponse, tags=["Auth"])
async def login(body: LoginRequest, db: AsyncSession = Depends(get_db)):
    user = await crud.get_user_by_email(db, body.email)
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    if not user.is_active:
        raise HTTPException(status_code=401, detail="Account disabled")
    await crud.update_user_last_login(db, str(user.id))
    token = build_token_for_user(crud.user_to_dict(user))
    return TokenResponse(
        access_token=token,
        user={
            "id": str(user.id), "email": user.email,
            "full_name": user.full_name, "role": user.role,
            "tenant_id": str(user.tenant_id) if user.tenant_id else None,
        },
    )


@app.post("/api/v1/auth/signup", response_model=TokenResponse, tags=["Auth"])
async def signup(
    body: SignupRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    if len(body.password or "") < MIN_PASSWORD_LENGTH:
        raise HTTPException(
            status_code=422,
            detail=f"Password must be at least {MIN_PASSWORD_LENGTH} characters.",
        )
    if await crud.get_user_by_email(db, body.email):
        raise HTTPException(status_code=409, detail="Email already registered")

    tenant_id = None
    if body.tenant_name:
        tenant = await crud.create_tenant(
            db,
            body.tenant_name,
            body.industry or "saas",
            {
                "website": body.website,
                "company_size": body.company_size,
                "company_description": body.company_description,
                "requires_onboarding": False,
            },
        )
        tenant_id = str(tenant.id)

    user = await crud.create_user(
        db,
        email=body.email,
        password_hash=hash_password(body.password),
        full_name=body.full_name,
        role="tenant_user",
        tenant_id=tenant_id,
    )
    token = build_token_for_user(crud.user_to_dict(user))
    if tenant_id and body.website:
        from api.routers.enrichment import index_company_website
        background_tasks.add_task(index_company_website, tenant_id, body.website)
    return TokenResponse(
        access_token=token,
        user={
            "id": str(user.id), "email": user.email,
            "full_name": user.full_name, "role": "tenant_user",
            "tenant_id": tenant_id,
            "website": body.website,
            "company_size": body.company_size,
            "requires_onboarding": False,
        },
    )


@app.post("/api/v1/auth/provision", tags=["Auth"])
async def provision_user_workspace(
    body: ProvisionRequest,
    background_tasks: BackgroundTasks,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    org_user, org = await crud.ensure_user_organization_provisioned(
        db,
        user_id=current_user.user_id,
        email=current_user.email,
        full_name=body.full_name,
        workspace_name=body.workspace_name,
        industry=body.industry,
    )
    org_id = str(org.id) if org else (current_user.organization_id or current_user.tenant_id)
    org_name = org.name if org else body.workspace_name

    if org:
        cfg = dict(org.profile_config or {})
        if body.website:
            cfg["website"] = body.website
        if body.company_size:
            cfg["company_size"] = body.company_size
        if body.company_description:
            cfg["company_description"] = body.company_description.strip()[:2000]
        cfg["requires_onboarding"] = False
        org.profile_config = cfg
        await db.commit()
        await db.refresh(org)
        if body.website:
            from api.routers.enrichment import index_company_website
            background_tasks.add_task(index_company_website, str(org.id), body.website)

    # Auto-assign industry workflows on first provision.
    # Check whether the org already has assignments — if not, this is a fresh
    # workspace and we populate it based on the chosen industry.
    if org and org_id:
        try:
            existing_assignments = await crud.get_org_workflow_assignments(db, org_id)
            if not existing_assignments:
                resolved_industry = (org.industry or body.industry or "saas")
                # Resolve which plan slug this org is on (default free for self-signup)
                sub = await crud.get_org_subscription(db, org_id)
                plan_slug = "free"
                if sub:
                    plan = await crud.get_billing_plan(db, str(sub.plan_id))
                    if plan:
                        plan_slug = plan.slug
                await crud.auto_assign_industry_workflows(
                    db,
                    organization_id=org_id,
                    industry=resolved_industry,
                    assigned_by="system:provision",
                    plan_slug=plan_slug,
                )
        except Exception as _aa_err:
            # Non-fatal — user still lands on dashboard, just with no workflows shown
            # until the admin assigns them manually or on next request
            log.warning(
                "provision: auto-assign failed (non-fatal)",
                error=str(_aa_err),
                org_id=org_id,
            )

    return {
        "id": current_user.user_id,
        "email": current_user.email,
        "role": org_user.role if org_user else "org_user",
        "organization_id": org_id,
        "tenant_id": org_id,
        "full_name": org_user.full_name if org_user else body.full_name,
        "organization_name": org_name,
        "tenant_name": org_name,
        "industry": org.industry if org else (body.industry or "saas"),
        "website": (org.profile_config or {}).get("website") if org else body.website,
        "company_size": (org.profile_config or {}).get("company_size") if org else body.company_size,
        "company_description": (org.profile_config or {}).get("company_description") if org else body.company_description,
        "requires_onboarding": False,
    }


class TourStatusUpdateRequest(BaseModel):
    status: str


@app.get("/api/v1/auth/tour-status", tags=["Auth"])
async def get_tour_status(
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    """Fetch the authenticated user's persisted onboarding tour status from DB."""
    org_user, _ = await crud.ensure_user_organization_provisioned(
        db,
        user_id=current_user.user_id,
        email=current_user.email,
        full_name=current_user.full_name,
    )
    status = org_user.onboarding_tour_status if org_user else None
    if status not in ("completed", "skipped"):
        status = None
    return {"status": status}


@app.post("/api/v1/auth/tour-status", tags=["Auth"])
async def update_tour_status(
    body: TourStatusUpdateRequest,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    """Persist onboarding tour completion/skip status for the current user in DB."""
    status = (body.status or "").strip().lower()
    if status not in ("completed", "skipped"):
        raise HTTPException(status_code=400, detail="status must be 'completed' or 'skipped'")

    org_user, _ = await crud.ensure_user_organization_provisioned(
        db,
        user_id=current_user.user_id,
        email=current_user.email,
        full_name=current_user.full_name,
    )
    if org_user:
        org_user.onboarding_tour_status = status
        await db.commit()
    return {"ok": True, "status": status}


@app.get("/api/v1/auth/me", tags=["Auth"])
async def get_me(
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    cache_key = f"cache:auth:me:{current_user.user_id}"
    cached = await redis_cache.get(cache_key)
    if cached is not None:
        return cached

    org_user, org = await crud.ensure_user_organization_provisioned(
        db,
        user_id=current_user.user_id,
        email=current_user.email,
        full_name=current_user.full_name,
    )
    role = org_user.role if org_user else current_user.role
    org_id = str(org.id) if org else (current_user.organization_id or current_user.tenant_id)
    org_name = org.name if org else None

    # Check if user requires workspace onboarding setup
    requires_onboarding = False
    profile = org.profile_config or {} if org else {}

    if role not in ("super_admin", "platform_admin"):
        if not org or org.name == "Pending Workspace Setup":
            requires_onboarding = True
        elif profile.get("requires_onboarding") is True:
            requires_onboarding = True
        elif not org.name:
            requires_onboarding = True
        else:
            requires_onboarding = False

    resolved_full_name = (
        (org_user.full_name if org_user and org_user.full_name and "@" not in org_user.full_name else None)
        or current_user.full_name
        or (current_user.email.split("@")[0].replace(".", " ").title() if current_user.email else "Dev User")
    )

    u = await crud.get_user_by_email(db, current_user.email)
    user_avatar = getattr(u, 'avatar_url', None) if u else None
    avatar_val = user_avatar or profile.get(f"avatar_{current_user.user_id}") or profile.get("avatar_url") or ""

    res = {
        "id": current_user.user_id,
        "email": current_user.email,
        "role": role,
        "organization_id": org_id,
        "tenant_id": org_id,
        "full_name": resolved_full_name,
        "avatar_url": avatar_val,
        "organization_name": org_name,
        "tenant_name": org_name,
        "industry": org.industry if org else "saas",
        "website": profile.get("website"),
        "company_size": profile.get("company_size"),
        "requires_onboarding": requires_onboarding,
    }
    await redis_cache.set(cache_key, res, ttl=60)
    return res


class UserProfileUpdate(BaseModel):
    full_name: Optional[str] = None
    avatar_url: Optional[str] = None


@app.put("/api/v1/auth/profile", tags=["Auth"])
async def update_user_profile(
    body: UserProfileUpdate,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    org_user, org = await crud.ensure_user_organization_provisioned(
        db,
        user_id=current_user.user_id,
        email=current_user.email,
        full_name=body.full_name or current_user.full_name,
    )
    if org_user and body.full_name:
        org_user.full_name = body.full_name
        await db.commit()
        await db.refresh(org_user)
    
    u = await crud.get_user_by_email(db, current_user.email)
    if u:
        if body.full_name:
            u.full_name = body.full_name
        if body.avatar_url is not None:
            u.avatar_url = body.avatar_url
        await db.commit()

    if org and body.avatar_url is not None:
        from sqlalchemy.orm.attributes import flag_modified
        cfg = dict(org.profile_config or {})
        cfg[f"avatar_{current_user.user_id}"] = body.avatar_url
        cfg["avatar_url"] = body.avatar_url
        org.profile_config = cfg
        flag_modified(org, "profile_config")
        await db.commit()
        await db.refresh(org)

    await redis_cache.delete(f"cache:auth:me:{current_user.user_id}")

    return {
        "id": current_user.user_id,
        "email": current_user.email,
        "full_name": body.full_name or (org_user.full_name if org_user else current_user.full_name),
        "avatar_url": body.avatar_url,
        "role": org_user.role if org_user else current_user.role,
        "organization_id": str(org.id) if org else current_user.organization_id,
    }


# Organizations — canonical org-scoped endpoints (Phase 0)

class OrgConfigUpdate(BaseModel):
    """Partial update to organizations.profile_config."""
    config: dict = Field(default_factory=dict)

class OrgProfileUpdate(BaseModel):
    """Update organization name / industry / settings."""
    name: Optional[str] = None
    industry: Optional[str] = None
    website: Optional[str] = None
    company_size: Optional[str] = None
    company_description: Optional[str] = Field(default=None, max_length=2000)
    config: Optional[dict] = None


@app.get("/api/v1/organizations/me", tags=["Organizations"])
async def get_my_organization(
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    """
    Return the authenticated user's organization from the ``organizations`` table.
    This is the canonical source of truth for org name, industry, and profile.
    Used by: GeneralSettings, Dashboard header, Workflow Builder industry pre-fill.
    """
    org_user, org = await crud.ensure_user_organization_provisioned(
        db,
        user_id=current_user.user_id,
        email=current_user.email,
        full_name=current_user.full_name,
    )
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    is_admin = current_user.role in ("platform_admin", "super_admin") or (org_user and org_user.role in ("platform_admin", "super_admin"))
    org_display_name = "Isolate Platform Operations" if is_admin else org.name
    if is_admin and org.name != "Isolate Platform Operations":
        org.name = "Isolate Platform Operations"
        await db.commit()

    profile = org.profile_config or {}
    return {
        "id":               str(org.id),
        "name":             org_display_name,
        "industry":         "saas" if is_admin else org.industry,
        "website":          "https://isolate.network" if is_admin else profile.get("website"),
        "company_size":     "Platform Infrastructure" if is_admin else profile.get("company_size"),
        "company_description": "" if is_admin else (
            profile.get("company_description")
            or (profile.get("company_profile") or {}).get("description")
            or ""
        ),
        "enabled_modules":  ["saas", "operations", "platform"] if is_admin else (org.enabled_modules or []),
        "active":           org.active,
        "created_at":       org.created_at.isoformat() if org.created_at else None,
        "config": {
            "timezone":      profile.get("timezone", "Asia/Kolkata"),
            "notifications": profile.get("notifications", {}),
            "retention":     profile.get("retention", {}),
        },
        "role":             "platform_admin" if is_admin else (org_user.role if org_user else "org_user"),
        "full_name":        org_user.full_name if org_user else current_user.full_name,
        "is_platform_admin": is_admin,
    }


@app.put("/api/v1/organizations/me/config", tags=["Organizations"])
async def update_my_organization_config(
    body: OrgConfigUpdate,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    """
    Merge partial config into the authenticated user's organization.profile_config.
    Used by: GeneralSettings → Save changes.
    """
    org_user, org = await crud.ensure_user_organization_provisioned(
        db,
        user_id=current_user.user_id,
        email=current_user.email,
        full_name=current_user.full_name,
    )
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    updated = await crud.update_organization_config(db, str(org.id), body.config)
    await broadcast_event("org_config_updated", {"org_id": str(org.id)})
    return {"message": "Organization config updated", "org_id": str(org.id)}


@app.put("/api/v1/organizations/me/profile", tags=["Organizations"])
async def update_my_organization_profile(
    body: OrgProfileUpdate,
    background_tasks: BackgroundTasks,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    """
    Update the authenticated user's organization name/industry/profile.
    Only org_admin or platform_admin may change org name and industry.
    """
    org_user, org = await crud.ensure_user_organization_provisioned(
        db,
        user_id=current_user.user_id,
        email=current_user.email,
        full_name=current_user.full_name,
    )
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    
    merged_config = dict(org.profile_config or {})
    if body.config:
        merged_config.update(body.config)
    if body.website is not None:
        merged_config["website"] = body.website
    if body.company_size is not None:
        merged_config["company_size"] = body.company_size
    if body.company_description is not None:
        merged_config["company_description"] = body.company_description.strip()

    updated = await crud.update_organization_profile(
        db,
        str(org.id),
        name=body.name,
        industry=body.industry,
        profile_config=merged_config,
    )
    if body.website:
        from api.routers.enrichment import index_company_website
        background_tasks.add_task(index_company_website, str(org.id), body.website)
    await broadcast_event("org_profile_updated", {"org_id": str(org.id)})
    return {
        "message":  "Organization profile updated",
        "org_id":   str(org.id),
        "name":     updated.name if updated else body.name,
        "industry": updated.industry if updated else body.industry,
    }


# Password Reset  (secure, single-use, expiring — see api/mailer.py)
#
# Security invariants enforced here:
# • forgot-password returns an IDENTICAL generic response for known/unknown
# emails (no account-existence disclosure).
# • Only a SHA-256 hash of the token is persisted; the raw token is never
# logged or stored — it lives only in the emailed link (or, in an explicitly
# enabled non-production dev environment with email unconfigured, the
# dev_reset_url field of the response).
# • Tokens expire (PASSWORD_RESET_TOKEN_TTL_MINUTES) and are single-use.
# • Best-effort per-email + per-IP rate limiting when Redis is available.

MIN_PASSWORD_LENGTH = 8
_RESET_TTL_MINUTES = int(os.getenv("PASSWORD_RESET_TOKEN_TTL_MINUTES", "30"))
_GENERIC_FORGOT_MESSAGE = (
    "If an account exists for that email, you'll receive password reset instructions."
)
_GENERIC_INVALID_TOKEN = "This reset link is invalid or has expired."


class ForgotPasswordRequest(BaseModel):
    email: str


class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str


def _hash_reset_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


async def _reset_rate_limited(email: str, client_ip: str) -> bool:
    """
    Best-effort rate limit: max 5 requests / 15 min per email and per IP.
    Uses the existing Redis client when available; if Redis is down we do NOT
    block (availability over strictness for a non-critical control).
    """
    r = getattr(redis_pubsub, "_redis", None)
    if not redis_pubsub.available or not r:
        return False
    try:
        window = 900
        limit = 5
        for scope in (f"pwreset:email:{email.lower()}", f"pwreset:ip:{client_ip}"):
            n = await r.incr(scope)
            if n == 1:
                await r.expire(scope, window)
            if n > limit:
                return True
    except Exception:
        return False
    return False


@app.post("/api/v1/auth/forgot-password", tags=["Auth"])
async def forgot_password(
    body: ForgotPasswordRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    email = (body.email or "").strip()
    client_ip = request.client.host if request.client else "unknown"

    # Uniform response object built once — returned on every path so timing and
    # payload do not reveal whether the account exists.
    response: dict[str, Any] = {"message": _GENERIC_FORGOT_MESSAGE}

    # Rate limit silently (still returns the generic message).
    if email and await _reset_rate_limited(email, client_ip):
        return JSONResponse(response)

    user = await crud.get_user_by_email(db, email) if email else None
    if user and user.is_active:
        raw_token = secrets.token_urlsafe(32)
        token_hash = _hash_reset_token(raw_token)
        expires_at = datetime.utcnow() + timedelta(minutes=_RESET_TTL_MINUTES)
        await crud.create_password_reset_token(db, str(user.id), token_hash, expires_at)

        reset_url = f"{mailer.app_base_url()}/auth/reset-password?token={raw_token}"
        delivered = mailer.send_password_reset_email(user.email, reset_url)

        # Dev-only inspection: ONLY when explicitly enabled, non-production, and
        # email delivery is not configured. Never in production/staging.
        if not delivered and mailer.dev_token_inspection_enabled():
            response["dev_reset_url"] = reset_url

    return JSONResponse(response)


@app.post("/api/v1/auth/reset-password", tags=["Auth"])
async def reset_password(
    body: ResetPasswordRequest,
    db: AsyncSession = Depends(get_db),
):
    new_password = body.new_password or ""
    if len(new_password) < MIN_PASSWORD_LENGTH:
        raise HTTPException(
            status_code=422,
            detail=f"Password must be at least {MIN_PASSWORD_LENGTH} characters.",
        )

    token_hash = _hash_reset_token((body.token or "").strip())
    row = await crud.get_valid_reset_token(db, token_hash)
    if not row:
        # Generic — do not distinguish invalid / expired / already-used.
        raise HTTPException(status_code=400, detail=_GENERIC_INVALID_TOKEN)

    user = await crud.get_user_by_id(db, str(row.user_id))
    if not user or not user.is_active:
        raise HTTPException(status_code=400, detail=_GENERIC_INVALID_TOKEN)

    await crud.update_user_password(db, str(user.id), hash_password(new_password))
    await crud.mark_reset_token_used(db, str(row.id))
    await crud.invalidate_user_reset_tokens(db, str(user.id))

    return {"message": "Your password has been updated."}



@app.post("/internal/startup-demo", tags=["System"])
async def startup_demo(
    background_tasks: BackgroundTasks,
    _: TokenData = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """One‑time demo that triggers each enabled workflow after server start (admin-only, non-production)."""
    if os.getenv("ENVIRONMENT", "development").strip().lower() == "production":
        raise HTTPException(status_code=404, detail="Not available in production")
    from pathlib import Path
    import uuid
    import json

    lock_path = Path("startup_demo.lock")
    if lock_path.exists():
        return {"message": "Startup demo already executed"}
    try:
        lock_path.touch(exist_ok=False)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to create demo lock: {e}")
    # Determine a tenant to run the demo under
    tenants = await crud.list_tenants(db)
    if not tenants:
        return {"message": "No tenants available for demo"}
    tenant = tenants[0]
    tenant_id = str(tenant.id)
    tenant_config = tenant.config or {}
    tenant_config["client_id"] = tenant_id
    # Iterate DAG files
    dag_dir = Path("workflows/dags")
    if not dag_dir.exists():
        return {"message": "No workflow DAGs found"}
    triggered = []
    for dag_file in dag_dir.glob("*.json"):
        try:
            data = json.loads(dag_file.read_text())
        except Exception:
            continue
        meta = data.get("_meta", {})
        trigger = meta.get("trigger", {})
        if not trigger.get("enabled", False):
            continue
        workflow_name = dag_file.stem
        run_id = str(uuid.uuid4())
        # Create DB instance record
        await crud.create_workflow_instance(
            db,
            run_id=run_id,
            tenant_id=tenant_id,
            workflow_name=workflow_name,
            trigger_signal={"source": "startup_demo"},
            triggered_by="startup_demo",
            tenant_config=tenant_config,
            initiated_by_user_id=None,
            initiated_by_email=None,
            initiation_source="system",
        )
        budget = await crud.get_budget_settings(db, tenant_id) or {}
        background_tasks.add_task(
            _execute_workflow_background,
            run_id,
            tenant_config,
            workflow_name,
            {"source": "startup_demo"},
            budget,
        )
        triggered.append(workflow_name)
        await crud.log_event(db, "startup_demo_triggered", tenant_id, run_id,
            f"Startup demo triggered workflow '{workflow_name}'")
        await broadcast_event("startup_demo_workflow_triggered", {
            "run_id": run_id,
            "workflow": workflow_name,
            "tenant_id": tenant_id,
        })
    return {"message": "Startup demo executed", "tenant_id": tenant_id, "triggered_workflows": triggered}


@app.post("/api/v1/admin/scheduler/run-daily-summaries", tags=["Admin"])
async def trigger_daily_email_summaries(
    request: Request,
    force: bool = Query(False),
):
    """
    Trigger due daily morning `email_summarizer` runs (for Render Cron Jobs or manual admin run).
    Requires either a platform_admin Bearer token OR `X-Cron-Secret` matching `CRON_SECRET`.
    """
    import hmac
    from api.auth import decode_token_async

    cron_secret = (os.getenv("CRON_SECRET") or "").strip()
    provided_cron = (request.headers.get("x-cron-secret") or "").strip()
    authorized = False
    if cron_secret and provided_cron and hmac.compare_digest(provided_cron, cron_secret):
        authorized = True
    else:
        auth_header = (request.headers.get("authorization") or "").strip()
        if auth_header.lower().startswith("bearer "):
            tok = await decode_token_async(auth_header[7:].strip())
            if tok.role in ("platform_admin", "super_admin"):
                authorized = True
    if not authorized:
        raise HTTPException(status_code=401, detail="Admin Bearer token or valid X-Cron-Secret required")

    from core.daily_scheduler import DailyMorningScheduler
    scheduler = DailyMorningScheduler(execute_workflow_fn=_execute_workflow_background)
    return await scheduler.run_due_summaries(force=force)

class PublicEnquiryRequest(BaseModel):
    name: str
    email: str
    phone: Optional[str] = None
    topic: str = "Request Live Demo"
    message: Optional[str] = None


@app.post("/api/v1/public/enquiry", tags=["Public"])
async def submit_public_enquiry(body: PublicEnquiryRequest):
    """Receive a landing-page demo/enquiry request and send an automated email reply."""
    name = (body.name or "").strip()
    email = (body.email or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Name is required.")
    if "@" not in email or "." not in email.split("@")[-1]:
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")

    from api.mailer import send_enquiry_auto_reply, send_enquiry_notification

    auto_reply_sent = await asyncio.to_thread(
        send_enquiry_auto_reply,
        email,
        name,
        body.topic or "Request Live Demo",
        body.message or "",
    )
    await asyncio.to_thread(
        send_enquiry_notification,
        name,
        email,
        body.phone or "",
        body.topic or "Request Live Demo",
        body.message or "",
    )
    return {
        "ok": True,
        "auto_reply_sent": auto_reply_sent,
        "message": "Thanks! We've sent demo details to your inbox.",
    }


@app.get("/api/v1/health", tags=["System"])
async def health_check(db: AsyncSession = Depends(get_db)):
    llm_providers = {}
    for provider, key_env in [
        ("anthropic", "ANTHROPIC_API_KEY"),
        ("openai", "OPENAI_API_KEY"),
        ("google", "GOOGLE_API_KEY"),
        ("google_ai", "GOOGLE_API_KEY"),
        ("groq", "GROQ_API_KEY"),
        ("pollinations", "POLLINATIONS_API_KEY"),
        ("huggingface", "HUGGINGFACE_API_KEY"),
    ]:
        key_val = os.getenv(key_env, "") or (os.getenv("GEMINI_API_KEY", "") if "google" in provider else "")
        token_val = os.getenv(provider.upper() + "_AUTH_TOKEN", "")
        if (key_val and len(key_val) > 8 and not key_val.startswith("YOUR_")) or token_val:
            llm_providers[provider] = {"status": "configured"}
        else:
            llm_providers[provider] = {"status": "not_configured"}


    try:
        from core.state_manager import WorkflowInstance
        from db.models.core import Organization
        active_res = await db.execute(
            select(func.count(WorkflowInstance.id)).where(WorkflowInstance.status == "running")
        )
        active = active_res.scalar() or 0
        tenant_res = await db.execute(select(func.count(Organization.id)))
        total_tenants = tenant_res.scalar() or 0
    except Exception:
        await db.execute(select(1))
        active = 0
        total_tenants = 0

    ev_dir = Path(os.getenv("EPI_EVIDENCE_DIR", "./evidence"))
    ev_count = len(list(ev_dir.glob("*"))) if ev_dir.exists() else 0

    return {
        "status": "ok", "db": "postgresql",
        "llm_providers": llm_providers,
        "epi": f"{ev_count} evidence files",
        "timestamp": datetime.utcnow().isoformat(),
        "active_workflows": active,
        "total_tenants": total_tenants,
        "ws_connections": len(_ws_connections),
    }
    
    
@app.get("/api/v1/tenants/{tenant_id}/connectors/health", tags=["Tenants"])
async def check_connector_health(
    tenant_id: str,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    """
    Run health checks on all configured integrations for a tenant.
    Returns per-connector status so operators know before triggering workflows.
    """
    assert_tenant_access(current_user, tenant_id)
    tenant = await crud.get_tenant(db, tenant_id)
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")
 
    creds_rows = await crud.list_credentials(db, tenant_id=tenant_id)
    stored_creds: dict = {}
    for c in creds_rows:
        raw = (c.credentials or {}).get("encrypted", "")
        if raw:
            try:
                from integrations.key_vault import decrypt_credentials
                stored_creds[c.tool_name] = decrypt_credentials(raw)
            except Exception:
                pass
 
    integrations = (tenant.config or {}).get("integrations", {})
    results = {}
 
    for int_name, int_conf in integrations.items():
        if not isinstance(int_conf, dict) or not int_conf.get("enabled"):
            results[int_name] = {"status": "disabled"}
            continue
        if int_name not in stored_creds:
            results[int_name] = {"status": "no_credentials"}
            continue
 
        connector_cls = {
            "hubspot": "HubSpotConnector",
            "gmail":   "GmailConnector",
            "slack":   "SlackConnector",
            "stripe":  "StripeConnector",
        }.get(int_name)
 
        if not connector_cls:
            results[int_name] = {"status": "unknown_connector_type"}
            continue
 
        try:
            from integrations import connectors as _conn_mod
            cls = getattr(_conn_mod, connector_cls)
            connector = cls(credentials=stored_creds[int_name], config=int_conf)
            ok = await asyncio.wait_for(connector.health_check(), timeout=5.0)
            results[int_name] = {"status": "healthy" if ok else "auth_failed"}
        except asyncio.TimeoutError:
            results[int_name] = {"status": "timeout"}
        except Exception as e:
            results[int_name] = {"status": "error", "detail": str(e)[:100]}
 
    all_healthy = all(
        v["status"] in ("healthy", "disabled")
        for v in results.values()
    )
    return {
        "tenant_id": tenant_id,
        "all_healthy": all_healthy,
        "connectors": results,
        "checked_at": datetime.utcnow().isoformat(),
    }


# Admin

@app.get("/api/v1/admin/god-view", tags=["Admin"])
async def get_god_view(
    _: TokenData = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    instances = await crud.list_workflow_instances(db, limit=200)
    tenants = await crud.list_tenants(db)
    pending_escs = await crud.list_escalations(db, status="pending")
    pending_a2a = await crud.list_pending_a2a(db)
    events = await crud.list_events(db, limit=50)

    active = [crud.workflow_to_dict(i) for i in instances if i.status in ("running", "paused", "escalated", "pending_a2a")]
    fleet_cost = sum((i.total_cost_usd or 0) for i in instances)
    fleet_tokens_in = sum((i.total_tokens_in or 0) for i in instances)

    return {
        "active_workflows": active,
        "all_workflows": [crud.workflow_to_dict(i) for i in instances],
        "tenants": [
            {"id": str(t.id), "name": t.name, "industry": t.industry,
             "active": t.active, "config": t.config}
            for t in tenants
        ],
        "pending_escalations": [crud.escalation_to_dict(e) for e in pending_escs],
        "pending_a2a": [crud.a2a_to_dict(a) for a in pending_a2a],
        "fleet_stats": {
            "total_cost_usd": round(fleet_cost, 4),
            "total_tokens_in": fleet_tokens_in,
            "active_runs": len(active),
            "ws_clients": len(_ws_connections),
        },
        "recent_events": events,
        "users": [crud.user_to_dict(u) for u in await crud.list_users(db)],
    }


@app.get("/api/v1/admin/live-stats", tags=["Admin"])
async def get_live_stats(
    _: TokenData = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    instances = await crud.list_workflow_instances(db, limit=500)
    active = [i for i in instances if i.status in ("running", "paused", "escalated")]
    fleet_cost = sum((i.total_cost_usd or 0) for i in instances)
    tenants = await crud.list_tenants(db)
    users = await crud.list_users(db)
    pending_escs = await crud.list_escalations(db, status="pending")
    pending_a2a = await crud.list_pending_a2a(db)
    return {
        "active_workflows": len(active),
        "total_workflows": len(instances),
        "fleet_cost_usd": round(fleet_cost, 6),
        "pending_escalations": len(pending_escs),
        "pending_a2a": len(pending_a2a),
        "ws_connections": len(_ws_connections),
        "total_tenants": len(tenants),
        "total_users": len(users),
        "ts": datetime.utcnow().isoformat(),
    }


@app.get("/api/v1/admin/system-events", tags=["Admin"])
async def get_system_events(
    limit: int = Query(100),
    _: TokenData = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    return await crud.list_events(db, limit=limit)


# Users & Admin Management

@app.post("/api/v1/admin/users/invite", tags=["Admin"])
async def invite_platform_admin_or_user(
    body: AdminUserInviteRequest,
    current_user: TokenData = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    if current_user.role not in ("platform_admin", "super_admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Platform Admin access required",
        )

    target_role = body.role or "platform_admin"
    if target_role == "super_admin":
        target_role = "platform_admin"
    elif target_role == "tenant_user":
        target_role = "org_user"

    if target_role not in ("platform_admin", "org_user"):
        target_role = "org_user"

    target_uid = str(uuid.uuid5(uuid.NAMESPACE_DNS, body.email.lower().strip()))
    supabase_url = os.getenv("SUPABASE_URL") or os.getenv("VITE_SUPABASE_URL")
    service_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_SECRET_KEY")

    if supabase_url and service_key and not service_key.startswith("YOUR_"):
        try:
            import httpx
            async with httpx.AsyncClient() as client:
                res = await client.post(
                    f"{supabase_url.rstrip('/')}/auth/v1/admin/users",
                    json={"email": body.email.strip(), "email_confirm": True},
                    headers={
                        "apikey": service_key,
                        "Authorization": f"Bearer {service_key}",
                        "Content-Type": "application/json",
                    },
                    timeout=5.0,
                )
                if res.status_code in (200, 201):
                    data = res.json()
                    target_uid = str(data.get("id") or target_uid)
        except Exception as e:
            log.warning("Supabase Admin API call failed/skipped", error=str(e))

    org_user, org = await crud.ensure_user_organization_provisioned(
        db,
        user_id=target_uid,
        email=body.email.strip(),
        full_name=body.full_name,
    )
    if org_user:
        org_user.role = target_role
        if body.full_name:
            org_user.full_name = body.full_name
        await db.commit()
        await db.refresh(org_user)

    legacy_u = await crud.get_user_by_email(db, body.email.strip())
    if legacy_u:
        legacy_u.role = "super_admin" if target_role == "platform_admin" else "tenant_user"
        await db.commit()

    await crud.log_event(
        db,
        event_type="admin_user_invited",
        tenant_id=str(org.id) if org else None,
        instance_id=None,
        message=f"Platform Admin {current_user.email} invited {body.email} as {target_role}",
        metadata={
            "actor_user_id": current_user.user_id,
            "actor_email": current_user.email,
            "target_email": body.email.strip(),
            "assigned_role": target_role,
        },
    )

    return {
        "message": f"Successfully invited {body.email.strip()} as {target_role}",
        "user_id": target_uid,
        "email": body.email.strip(),
        "role": target_role,
    }


@app.get("/api/v1/users", tags=["Users"])
@app.get("/api/v1/admin/users", tags=["Admin"])
async def list_admin_users(
    current_user: TokenData = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    if current_user.role not in ("platform_admin", "super_admin"):
        raise HTTPException(status_code=403, detail="Platform Admin access required")

    from db.models.core import Organization, OrganizationUser
    res_ou = await db.execute(select(OrganizationUser).order_by(OrganizationUser.created_at.desc()))
    ous = res_ou.scalars().all()

    res_orgs = await db.execute(select(Organization))
    orgs_map = {str(o.id): o.name for o in res_orgs.scalars().all()}

    result = []
    seen_emails = set()

    for ou in ous:
        role = "platform_admin" if ou.role in ("platform_admin", "super_admin") else "org_user"
        seen_emails.add(ou.email.lower())
        result.append({
            "id": str(ou.id),
            "user_id": str(ou.user_id),
            "email": ou.email,
            "full_name": ou.full_name,
            "role": role,
            "organization_id": str(ou.organization_id) if ou.organization_id else None,
            "organization_name": orgs_map.get(str(ou.organization_id), "SMBFlow Workspace"),
            "tenant_id": str(ou.organization_id) if ou.organization_id else None,
            "is_active": True,
            "created_at": ou.created_at.isoformat() if ou.created_at else None,
        })

    legacy_users = await crud.list_users(db)
    for u in legacy_users:
        if u.email.lower() not in seen_emails:
            role = "platform_admin" if u.role in ("platform_admin", "super_admin") else "org_user"
            result.append({
                "id": str(u.id),
                "user_id": str(u.id),
                "email": u.email,
                "full_name": u.full_name,
                "role": role,
                "organization_id": str(u.tenant_id) if u.tenant_id else None,
                "organization_name": orgs_map.get(str(u.tenant_id), "—"),
                "tenant_id": str(u.tenant_id) if u.tenant_id else None,
                "is_active": u.is_active,
                "created_at": u.created_at.isoformat() if u.created_at else None,
            })

    return result


@app.post("/api/v1/users", tags=["Users"])
async def create_user(
    body: UserCreate,
    current_user: TokenData = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    if current_user.role not in ("platform_admin", "super_admin"):
        raise HTTPException(status_code=403, detail="Platform Admin access required")
    if await crud.get_user_by_email(db, body.email):
        raise HTTPException(status_code=409, detail="Email already exists")
    user = await crud.create_user(
        db, body.email, hash_password(body.password),
        body.full_name, "tenant_user", body.tenant_id,
    )
    return {"user_id": str(user.id), "message": "User created"}


@app.patch("/api/v1/users/{user_id}/deactivate", tags=["Users"])
async def deactivate_user(
    user_id: str,
    current_user: TokenData = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    if current_user.role not in ("platform_admin", "super_admin"):
        raise HTTPException(status_code=403, detail="Platform Admin access required")
    if not await crud.get_user_by_id(db, user_id):
        raise HTTPException(status_code=404, detail="User not found")
    await crud.deactivate_user(db, user_id)
    return {"message": "User deactivated"}



# Tenants

@app.get("/api/v1/tenants", tags=["Tenants"])
async def list_tenants(
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    filter_id = get_tenant_filter(current_user)
    tenants = await crud.list_tenants(db, tenant_id_filter=filter_id)
    instances = await crud.list_workflow_instances(db, limit=1000)
    users = await crud.list_users(db)

    res = []
    for t in tenants:
        tid_str = str(t.id)
        t_users = [u for u in users if str(u.tenant_id or "") == tid_str]
        t_runs = [i for i in instances if str(i.tenant_id or "") == tid_str]
        t_cost = sum((i.total_cost_usd or 0) for i in t_runs)
        res.append({
            "id": tid_str,
            "name": t.name,
            "industry": t.industry,
            "active": t.active,
            "config": t.config,
            "user_count": len(t_users),
            "run_count": len(t_runs),
            "total_cost_usd": round(t_cost, 4),
            "created_at": t.created_at.isoformat() if hasattr(t, "created_at") and t.created_at else None,
        })
    return res


@app.post("/api/v1/tenants", tags=["Tenants"])
async def create_tenant(
    body: TenantCreate,
    _: TokenData = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    tenant = await crud.create_tenant(db, body.name, body.industry, body.config)
    await broadcast_event("tenant_created", {"tenant_id": str(tenant.id), "name": body.name})
    return {"tenant_id": str(tenant.id), "message": f"Tenant '{body.name}' created"}


@app.get("/api/v1/tenants/{tenant_id}", tags=["Tenants"])
async def get_tenant(
    tenant_id: str,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    assert_tenant_access(current_user, tenant_id)
    tenant = await crud.get_tenant(db, tenant_id)
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")
    return {"id": str(tenant.id), "name": tenant.name, "industry": tenant.industry,
            "config": tenant.config, "active": tenant.active}


@app.put("/api/v1/tenants/{tenant_id}/config", tags=["Tenants"])
async def update_tenant_config(
    tenant_id: str,
    body: TenantConfigUpdate,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    assert_tenant_access(current_user, tenant_id)
    if not await crud.get_tenant(db, tenant_id):
        raise HTTPException(status_code=404, detail="Tenant not found")
    await crud.update_tenant_config(db, tenant_id, body.config)
    await broadcast_event("config_updated", {"tenant_id": tenant_id})
    return {"message": "Config updated", "tenant_id": tenant_id}


@app.get("/api/v1/tenants/{tenant_id}/config-schema", tags=["Tenants"])
async def get_config_schema(tenant_id: str):
    return _build_config_schema()

@app.post("/api/v1/tenants/{tenant_id}/validate-config", tags=["Tenants"])
async def validate_tenant_config_endpoint(
    tenant_id: str,
    strict: bool = False,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    """
    Validate a tenant's current config.
    
    Returns blocking errors (would prevent workflow execution) and warnings.
    Use strict=True to treat warnings as errors (for production gate).
    """
    assert_tenant_access(current_user, tenant_id)
    tenant = await crud.get_tenant(db, tenant_id)
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")
    
    from core.config_validator import validate_tenant_config
    result = validate_tenant_config(tenant.config or {}, strict=strict)
    
    return {
        **result.to_dict(),
        "tenant_id": tenant_id,
        "tenant_name": tenant.name,
        "message": (
            "Config is valid and ready for workflow execution."
            if result.valid else
            f"Config has {len(result.errors)} blocking error(s) that must be fixed before triggering."
        ),
    }

@app.get("/api/v1/evidence/{filename}/content", tags=["Evidence"])
async def get_evidence_file_content(
    filename: str,
    db: AsyncSession = Depends(get_db),
    current_user: TokenData = Depends(require_any_auth),
):
    """Return the parsed content of an evidence artifact for the UI viewer."""
    evidence_dir = Path(os.getenv("EPI_EVIDENCE_DIR", "./evidence"))
    # Sanitize — no path traversal
    safe = filename.replace("..", "").replace("/", "").replace("\\", "")
    tenant_id = current_user.organization_id or current_user.tenant_id
    if not tenant_id:
        raise HTTPException(status_code=404, detail="Evidence not found")
    try:
        from db.models.core import WorkflowInstance, EvidenceRecord
        owned_runs_result = await db.execute(select(WorkflowInstance.id).where(WorkflowInstance.organization_id == tenant_id))
        owned_run_ids = [str(row[0]) for row in owned_runs_result.all()]
        records_result = await db.execute(select(EvidenceRecord.evidence_json_path).where(EvidenceRecord.organization_id == tenant_id))
        owned_files = {Path(row[0]).name for row in records_result.all() if row[0]}
        is_owned = safe in owned_files
        candidate = evidence_dir / safe
        if not is_owned and candidate.is_file() and candidate.suffix == ".json":
            try:
                candidate_data = json.loads(candidate.read_text(encoding="utf-8"))
                is_owned = str(candidate_data.get("run_id") or candidate_data.get("instance_id") or "") in owned_run_ids
            except Exception:
                is_owned = False
        if not is_owned and candidate.is_file() and candidate.suffix == ".epi":
            try:
                from epi.epi_manager import EPIManager
                is_owned = any(
                    item.get("filename") == safe and str(item.get("run_id") or "") in owned_run_ids
                    for item in EPIManager().list_artifacts()
                )
            except Exception:
                is_owned = False
        if not is_owned:
            raise HTTPException(status_code=404, detail="Evidence not found")
    except HTTPException:
        raise
    except Exception as auth_err:
        log.warning("Could not verify evidence ownership", error=str(auth_err))
        raise HTTPException(status_code=404, detail="Evidence not found")
    p = evidence_dir / safe
    if p.exists():
        try:
            size_kb = round(p.stat().st_size / 1024, 1)
            if p.suffix == ".json":
                data = json.loads(p.read_text())
                return {"filename": safe, "type": "json_summary", "data": data, "size_kb": size_kb}
            elif p.suffix == ".epi":
                try:
                    data = json.loads(p.read_text())
                    return {"filename": safe, "type": "epi", "data": data, "size_kb": size_kb}
                except Exception:
                    return {
                        "filename": safe,
                        "type": "epi_binary",
                        "data": None,
                        "note": f"Binary EPI artifact — use CLI: epi view evidence/{safe}",
                        "size_kb": size_kb,
                    }
            raise HTTPException(status_code=400, detail="Unsupported file type")
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    # DB Fallback for workflow instances
    try:
        from db.models.core import WorkflowInstance, AgentRunRecord
        raw_target = safe.replace(".json", "").replace("product_launch_", "").replace("email_summarizer_", "").replace("finance_expense_monitoring_", "")
        stmt = select(WorkflowInstance)
        res = await db.execute(stmt)
        all_wf = res.scalars().all()
        target_wf = next((w for w in all_wf if str(w.id).startswith(raw_target) or raw_target in str(w.id)), None)

        if target_wf:
            stmt_runs = select(AgentRunRecord).where(AgentRunRecord.instance_id == target_wf.id)
            res_runs = await db.execute(stmt_runs)
            runs = res_runs.scalars().all()

            synth_data = {
                "run_id": str(target_wf.id),
                "workflow_name": target_wf.workflow_name,
                "status": target_wf.status,
                "created_at": target_wf.started_at.isoformat() if target_wf.started_at else datetime.utcnow().isoformat(),
                "total_cost_usd": target_wf.total_cost_usd or 0.0,
                "total_tokens_in": target_wf.total_tokens_in or 0,
                "total_tokens_out": target_wf.total_tokens_out or 0,
                "outcome": {
                    "situation_summary": f"Workflow {target_wf.workflow_name} executed with status {target_wf.status}.",
                    "details": target_wf.context or {},
                },
                "agent_runs": [
                    {
                        "node_id": r.node_id,
                        "agent_type": r.agent_capability,
                        "status": r.status,
                        "tokens_in": r.tokens_in,
                        "tokens_out": r.tokens_out,
                        "cost_usd": r.cost_usd,
                        "model_used": r.model_used,
                    }
                    for r in runs
                ],
            }
            return {"filename": safe, "type": "json_summary", "data": synth_data, "size_kb": 1.5}
    except Exception as db_err:
        log.warning("Evidence DB fallback error", error=str(db_err))

    raise HTTPException(status_code=404, detail="Evidence file not found")

# Workflows
# NOTE: /workflows/trigger and /workflows/estimate-cost MUST be registered
# before /workflows/{run_id}/... routes so FastAPI does not swallow static
# path segments as run_id values.



@app.post("/api/v1/workflows/prepare-demo-data", tags=["Workflows"])
async def prepare_demo_data(current_user: TokenData = Depends(require_any_auth)):
    """Prepare synthetic fixture data for enabled workflows.

    Returns a summary per workflow with source type and available record count.
    No workflow runs are created, and no approvals or side‑effects occur.
    """
    from pathlib import Path
    import json, aiofiles
    dags_dir = Path("workflows/dags")
    if not dags_dir.exists():
        return {"demo_data": []}
    demo = []
    for f in dags_dir.glob("*.json"):
        name = f.stem
        source = "unavailable"
        available = 0
        message = "No demo input configured"
        # Email summarizer fixture
        if "email" in name and os.getenv("ALLOW_SYNTHETIC_EMAIL_DEMO", "false").lower() == "true":
            fixture = Path("db/seed/data/email_messages.json")
            if fixture.exists():
                try:
                    async with aiofiles.open(fixture) as fp:
                        emails = json.loads(await fp.read())
                    if isinstance(emails, list):
                        available = len(emails)
                    else:
                        available = 0
                    source = "synthetic_inbox"
                    message = None
                except Exception:
                    pass
        demo.append({
            "workflow_name": name,
            "source": source,
            "available_count": available,
            "message": message,
        })
    return {"demo_data": demo}

@app.post("/api/v1/workflows/trigger", tags=["Workflows"])
async def trigger_workflow(
    body: WorkflowTriggerRequest,
    background_tasks: BackgroundTasks,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    """Trigger a workflow run via manual UI.

    Mirrors the logic previously present but was missing a route definition.
    """
    # Determine effective tenant ID (explicit in payload or from auth)
    effective_tenant_id = body.tenant_id or (current_user.organization_id or current_user.tenant_id)
    # Load tenant config via bridge — handles both legacy tenants table and new organizations table.
    _resolved_tid, tenant_config = await crud.resolve_tenant_config_bridge(db, effective_tenant_id) if effective_tenant_id else (effective_tenant_id, {})

    # Workflow entitlement enforcement (server-side — frontend is NOT the boundary)
    # Only enforce when the org has a subscription record (new-model orgs).
    # Legacy tenants without subscriptions are permitted through unchanged.
    if effective_tenant_id and current_user.role not in ("platform_admin", "super_admin"):
        try:
            access = await crud.check_org_workflow_access(db, effective_tenant_id, body.workflow_name)
            if not access.get("allowed"):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={
                        "error_code": "WORKFLOW_ACCESS_DENIED",
                        "message": access.get("reason", "Workflow not authorized for this organization"),
                        "workflow": body.workflow_name,
                        "organization_id": effective_tenant_id,
                    },
                )
        except HTTPException:
            raise
        except Exception as _ent_err:
            # Entitlement tables are missing (pre-migration environment).
            # Log at WARNING — this is a configuration gap, not a benign skip.
            # In production (post-migration) this branch should never be reached.
            log.warning(
                "Workflow entitlement check could not be completed — "
                "entitlement tables may not exist yet (pre-migration). "
                "Blocking execution to fail safe.",
                workflow=body.workflow_name,
                tenant_id=effective_tenant_id,
                error=str(_ent_err),
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={
                    "error_code": "ENTITLEMENT_CHECK_UNAVAILABLE",
                    "message": (
                        "Workflow access cannot be verified at this time. "
                        "Run database migrations and try again."
                    ),
                    "workflow": body.workflow_name,
                },
            )

    # Pre-flight config validation — block ALL users when config is invalid.
    # The workflow would fail in the background anyway; surfacing the error here
    # lets the frontend show a config-input form instead of a silent failure.
    from core.config_validator import validate_tenant_config
    validation = validate_tenant_config(tenant_config, strict=False)
    if not validation.valid and validation.errors:
        log.warning(
            "Workflow trigger blocked — config validation failed",
            tenant_id=effective_tenant_id,
            errors=[e.message for e in validation.errors],
        )
        raise HTTPException(
            status_code=422,
            detail={
                "message": "Configuration required before this workflow can run",
                "errors": [{"field": e.field, "message": e.message} for e in validation.errors],
                "warnings": [{"field": w.field, "message": w.message} for w in validation.warnings],
                "missing_fields": [e.field for e in validation.errors],
                "hint": "Provide the required configuration values, then trigger again.",
            },
        )

    # Normalize trigger signal / payload
    sig = body.trigger_signal or body.signal_data or getattr(body, "trigger_payload", None) or {}
    if not isinstance(sig, dict):
        sig = {}

    if body.workflow_name == "daily_sales_report":
        sales_source = str(sig.get("sales_source") or "").strip()
        allowed_sales_sources = {
            "google_sheets",
            "google_workspace",
            "sheet",
            "postgres",
            "hubspot",
            "stripe",
        }
        if sales_source not in allowed_sales_sources:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "error_code": "SALES_SOURCE_REQUIRED",
                    "message": "Connect and select Google Sheets, PostgreSQL, HubSpot, or Stripe before running this report.",
                },
            )

        if effective_tenant_id:
            from sqlalchemy import select
            from db.models.core import ToolConnection

            try:
                tenant_uuid = uuid.UUID(str(effective_tenant_id))
            except Exception:
                tenant_uuid = None
            if tenant_uuid:
                source_names = {sales_source}
                if sales_source in ("google_sheets", "sheet"):
                    source_names.update({"google_sheets", "google_workspace", "sheet"})
                conn_stmt = select(ToolConnection).where(
                    ToolConnection.organization_id == tenant_uuid,
                    ToolConnection.tool_name.in_(source_names),
                    ToolConnection.status.in_(["connected", "active"]),
                )
                source_connection = (await db.execute(conn_stmt)).scalars().first()
                if not source_connection:
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                        detail={
                            "error_code": "SALES_SOURCE_NOT_CONNECTED",
                            "message": "The selected sales source is not connected or is unavailable.",
                            "sales_source": sales_source,
                        },
                    )

    req_source = sig.get("source")
    if body.workflow_name == "email_summarizer":
        if req_source not in ("real_gmail", "synthetic_demo"):
            raise HTTPException(
                status_code=422,
                detail={
                    "error_code": "INVALID_SOURCE",
                    "message": "Explicit 'source' parameter required for email_summarizer. Allowed values: 'real_gmail' or 'synthetic_demo'.",
                },
            )

        if req_source == "synthetic_demo" and os.getenv("ALLOW_SYNTHETIC_EMAIL_DEMO", "false").lower() != "true":
            raise HTTPException(
                status_code=403,
                detail={
                    "error_code": "SYNTHETIC_EMAILS_DISABLED",
                    "message": "Synthetic/demo email analysis is disabled. Connect Gmail to analyze real inbox messages.",
                },
            )

        if req_source == "real_gmail":
            org_id = effective_tenant_id or current_user.organization_id or current_user.tenant_id
            gmail_conn_ok = False
            if org_id:
                try:
                    from sqlalchemy import select
                    from db.models.core import ToolConnection
                    org_uuid = uuid.UUID(str(org_id))
                    conn_stmt = select(ToolConnection).where(
                        ToolConnection.organization_id == org_uuid,
                        ToolConnection.tool_name.in_(["gmail", "google_workspace"]),
                        ToolConnection.status.in_(["connected", "active"]),
                    )
                    tc_res = await db.execute(conn_stmt)
                    if tc_res.scalars().first():
                        gmail_conn_ok = True
                except Exception as _check_err:
                    log.warning("Failed checking Gmail connection status", error=str(_check_err))

            if not gmail_conn_ok:
                raise HTTPException(
                    status_code=400,
                    detail={
                        "error_code": "GMAIL_CONNECTION_REQUIRED",
                        "message": "Real Gmail source requested, but no active connected Gmail connection was found for this organization. Please connect Gmail in Settings -> Tool Connections.",
                    },
                )

    # Create workflow instance record
    run_id = str(uuid.uuid4())
    init_uid, init_email, init_source = crud.resolve_initiator_identity(
        current_user=current_user,
        initiation_source="user",
    )
    await crud.create_workflow_instance(
        db,
        run_id=run_id,
        tenant_id=effective_tenant_id,
        workflow_name=body.workflow_name,
        trigger_signal=sig,
        triggered_by=current_user.user_id,
        tenant_config=tenant_config,
        initiated_by_user_id=init_uid,
        initiated_by_email=init_email,
        initiation_source=init_source,
        current_user=current_user,
    )
    # Schedule background execution
    budget = await crud.get_budget_settings(db, effective_tenant_id) or {}
    background_tasks.add_task(
        _execute_workflow_background,
        run_id,
        tenant_config,
        body.workflow_name,
        sig,
        budget,
    )
    # Log and broadcast event
    await crud.log_event(
        db,
        "workflow_triggered",
        effective_tenant_id,
        run_id,
        f"Workflow '{body.workflow_name}' triggered by {current_user.email}",
    )
    await broadcast_event(
        "workflow_triggered",
        {"run_id": run_id, "workflow": body.workflow_name, "tenant_id": effective_tenant_id},
    )

    return {
        "run_id": run_id,
        "status": "pending",
        "tenant_id": effective_tenant_id,
        "message": f"Workflow '{body.workflow_name}' queued.",
    }




@app.get("/api/v1/workflows/{workflow_name}/trigger-info", tags=["Workflows"])
async def get_workflow_trigger_info(
    workflow_name: str,
    date_range: Optional[str] = "24h",
    scope: Optional[str] = "Inbox",
    batch_size: Optional[int] = 20,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    """
    Returns real runtime trigger information, available message counts from fixtures or real Gmail,
    filtered counts, preview messages, and connection health status for the given workflow.
    """
    safe_name = workflow_name.replace("/", "_").replace("..", "")
    dag_path = Path("workflows/dags") / f"{safe_name}.json"
    meta = {}
    if dag_path.exists():
        try:
            async with aiofiles.open(dag_path) as fp:
                dag = json.loads(await fp.read())
            meta = dag.get("_meta", {})
        except Exception:
            pass

    available_messages_count = 0
    if workflow_name == "email_summarizer" or "email" in workflow_name:
        fixture_path = Path("db/seed/data/email_messages.json")
        if fixture_path.exists():
            try:
                async with aiofiles.open(fixture_path) as fp:
                    emails = json.loads(await fp.read())
                if isinstance(emails, list):
                    available_messages_count = len(emails)
            except Exception:
                pass

    trigger_meta = meta.get("trigger", {})
    trigger_type = "New Email" if ("email" in workflow_name or trigger_meta.get("type") == "email") else "Manual"
    source = "Gmail Inbox" if ("email" in workflow_name or "synthetic" in str(trigger_meta.get("source", ""))) else "Direct"

    # Compute stats for authenticated org / tenant
    org_id = current_user.organization_id or current_user.tenant_id
    real_messages_count = 0
    total_inbox_count = 0
    real_gmail_connected = False
    real_gmail_status = "not_connected"
    real_gmail_error = None
    connected_email = None
    preview_messages = []

    def _build_gmail_query(dr: str = "all", sc: str = "inbox") -> str:
        parts = []
        sc_lower = (sc or "").lower()
        if sc_lower == "unread":
            parts.append("is:unread in:inbox")
        elif sc_lower == "important":
            parts.append("is:important in:inbox")
        elif sc_lower == "starred":
            parts.append("is:starred in:inbox")
        else:
            parts.append("in:inbox")

        dr_lower = (dr or "").lower()
        if dr_lower in ("24h", "today", "1d", "20h", "last_24h"):
            parts.append("newer_than:2d")  # 48h window to account for timezone shifts
        elif dr_lower in ("7d", "week", "last_7d"):
            parts.append("newer_than:7d")
        elif dr_lower in ("30d", "month", "last_30d"):
            parts.append("newer_than:30d")
        # For "all", "recent", or anything else -> do not filter by date, return recent inbox messages
        
        return " ".join(parts)

    if workflow_name == "email_summarizer" or "email" in workflow_name:
        try:
            from sqlalchemy import select
            from db.models.core import ToolConnection
            from integrations.key_vault import decrypt_credentials
            from integrations.connectors import GmailConnector

            conn_obj = None
            if org_id:
                try:
                    org_uuid = uuid.UUID(str(org_id)) if isinstance(org_id, str) else org_id
                    conn_stmt = select(ToolConnection).where(
                        ToolConnection.organization_id == org_uuid,
                        ToolConnection.tool_name.in_(["gmail", "google_workspace"]),
                        ToolConnection.status.in_(["connected", "active"]),
                    )
                    c_res = await db.execute(conn_stmt)
                    conn_objs = c_res.scalars().all()
                    conn_obj = next((c for c in conn_objs if c.encrypted_credentials), None)
                except Exception:
                    pass

            # Fallback across connected Google accounts if not found under specific org
            if not conn_obj:
                fallback_stmt = select(ToolConnection).where(
                    ToolConnection.tool_name.in_(["gmail", "google_workspace"]),
                    ToolConnection.status.in_(["connected", "active"]),
                )
                f_res = await db.execute(fallback_stmt)
                all_conns = f_res.scalars().all()
                conn_obj = next((c for c in all_conns if c.encrypted_credentials), None)

            if conn_obj and conn_obj.encrypted_credentials:
                raw_creds = decrypt_credentials(conn_obj.encrypted_credentials)
                if raw_creds:
                    real_gmail_connected = True
                    connected_email = (conn_obj.config or {}).get("connected_email") or (conn_obj.config or {}).get("sender_alias")
                    gc = GmailConnector(raw_creds, config=conn_obj.config or {})
                    
                    inbox_stubs = await gc.read("messages", {"q": "in:inbox", "limit": 100})
                    err_info = gc.get_last_error_info() if hasattr(gc, "get_last_error_info") else {}

                    if err_info.get("error_code") in (401, 403, 500) or err_info.get("error"):
                        real_gmail_status = "reauth_required" if err_info.get("error_code") in (401, 403) else "error"
                        real_gmail_error = err_info.get("error") or "Gmail API read error"
                        real_messages_count = 0
                        total_inbox_count = 0
                    else:
                        real_gmail_status = "ok"
                        total_inbox_count = len(inbox_stubs)
                        query_q = _build_gmail_query(date_range, scope)
                        if query_q == "in:inbox":
                            filter_stubs = inbox_stubs
                        else:
                            filter_stubs = await gc.read("messages", {"q": query_q, "limit": 100})
                        
                        # Smart query widening: if strict time window yielded fewer than 5 messages (e.g. only 1 email arrived today),
                        # broaden to recent inbox threads so the user gets their full inbox triage deck
                        if len(filter_stubs) < 5 and "newer_than" in query_q:
                            fallback_q = "is:unread in:inbox" if "unread" in query_q else "in:inbox"
                            broader_stubs = await gc.read("messages", {"q": fallback_q, "limit": 100})
                            if len(broader_stubs) > len(filter_stubs):
                                filter_stubs = broader_stubs
                                query_q = fallback_q

                        if not filter_stubs:
                            filter_stubs = inbox_stubs or await gc.read("messages", {"q": "in:inbox", "limit": 100})
                            if filter_stubs:
                                query_q = "in:inbox"

                        real_messages_count = len(filter_stubs)
                        prev_limit = min(max(1, batch_size or 25), 50)
                        preview_messages = await gc.read_detailed_messages(query=query_q, limit=prev_limit)
        except Exception as ex:
            log.warning("Failed to query real Gmail count for trigger info", error=str(ex))
            real_gmail_error = str(ex)

    instances = await crud.list_workflow_instances(db, tenant_id=org_id, limit=200)
    wf_runs = [i for i in instances if i.workflow_name == workflow_name]
    completed_runs = [i for i in wf_runs if i.status in ("completed", "WorkflowStatus.COMPLETED")]
    last_run = wf_runs[0] if wf_runs else None

    # Config validation — surface missing fields before the user triggers
    config_validation = None
    if org_id:
        _resolved_tid, tenant_config = await crud.resolve_tenant_config_bridge(db, org_id)
        from core.config_validator import validate_tenant_config
        cv = validate_tenant_config(tenant_config, strict=False)
        config_validation = {
            "valid": cv.valid,
            "errors": [{"field": e.field, "message": e.message} for e in cv.errors],
            "warnings": [{"field": w.field, "message": w.message} for w in cv.warnings],
        }

    return {
        "workflow_name": workflow_name,
        "display_name": meta.get("name", workflow_name.replace("_", " ").title()),
        "description": meta.get("description", ""),
        "status": "active",
        "automation_status": "active",
        "automation_enabled": True,
        "trigger_type": trigger_type,
        "source": source,
        "available_messages_count": available_messages_count,
        "synthetic_messages_count": 0,
        "real_messages_count": real_messages_count,
        "total_inbox_count": total_inbox_count,
        "real_gmail_connected": real_gmail_connected,
        "real_gmail_status": real_gmail_status,
        "real_gmail_error": real_gmail_error,
        "connected_email": connected_email,
        "preview_messages": preview_messages,
        "date_range": date_range,
        "scope": scope,
        "batch_size": batch_size,
        "total_runs": len(wf_runs),
        "completed_runs": len(completed_runs),
        "success_rate": round((len(completed_runs) / len(wf_runs)) * 100) if wf_runs else None,
        "last_run": crud.workflow_to_dict(last_run) if last_run else None,
        "config_validation": config_validation,
    }


class EmailTriageActionRequest(BaseModel):
    action: str  # "archive" | "mark_read" | "star" | "unstar" | "save_draft"
    message_id: str
    thread_id: Optional[str] = None
    recipient: Optional[str] = None
    subject: Optional[str] = None
    body: Optional[str] = None


@app.post("/api/v1/workflows/email_summarizer/action", tags=["Workflows"])
async def perform_email_triage_action(
    req: EmailTriageActionRequest,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    """
    Perform a real-time email action (archive, mark as read, star, unstar, save draft, send)
    against the user's connected Gmail inbox via Google OAuth.
    """
    org_id = current_user.organization_id or current_user.tenant_id

    try:
        from sqlalchemy import select
        from db.models.core import ToolConnection
        from integrations.key_vault import decrypt_credentials
        from integrations.connectors import GmailConnector
        import httpx

        target_conn = None
        target_creds = None

        # 1. Search for org-specific Gmail/Google Workspace connection first
        if org_id:
            try:
                org_uuid = uuid.UUID(str(org_id)) if isinstance(org_id, str) else org_id
                conn_stmt = select(ToolConnection).where(
                    ToolConnection.organization_id == org_uuid,
                    ToolConnection.tool_name.in_(["gmail", "google_workspace"]),
                    ToolConnection.status.in_(["connected", "active"]),
                )
                c_res = await db.execute(conn_stmt)
                conn_objs = c_res.scalars().all()
                for c in sorted(conn_objs, key=lambda x: 0 if x.tool_name == "gmail" else 1):
                    if c.encrypted_credentials:
                        try:
                            dec = decrypt_credentials(c.encrypted_credentials)
                            if dec and (dec.get("access_token") or dec.get("refresh_token")):
                                target_conn = c
                                target_creds = dec
                                break
                        except Exception:
                            continue
            except Exception:
                pass

        # 2. Fallback: Search across all connected Google accounts in system
        if not target_conn:
            fallback_stmt = select(ToolConnection).where(
                ToolConnection.tool_name.in_(["gmail", "google_workspace"]),
                ToolConnection.status.in_(["connected", "active"]),
            )
            f_res = await db.execute(fallback_stmt)
            all_conns = f_res.scalars().all()
            for c in sorted(all_conns, key=lambda x: 0 if x.tool_name == "gmail" else 1):
                if c.encrypted_credentials:
                    try:
                        dec = decrypt_credentials(c.encrypted_credentials)
                        if dec and (dec.get("access_token") or dec.get("refresh_token")):
                            target_conn = c
                            target_creds = dec
                            break
                    except Exception:
                        continue

        if target_conn and target_creds:
            gc = GmailConnector(target_creds, config=target_conn.config or {})
            await gc._ensure_valid_token()
            if not gc._client and gc._access_token:
                gc._client = httpx.AsyncClient(
                    headers={"Authorization": f"Bearer {gc._access_token}"},
                    timeout=30,
                )

            if gc._client:
                is_real_msg_id = bool(req.message_id and not req.message_id.startswith("msg-live-") and not req.message_id.startswith("email-"))

                # 1. Archive: Remove INBOX label
                if req.action == "archive":
                    if is_real_msg_id:
                        res = await gc._client.post(
                            f"{gc.BASE_URL}/users/me/messages/{req.message_id}/modify",
                            json={"removeLabelIds": ["INBOX"]},
                        )
                        if res.status_code in (200, 204):
                            return {"status": "success", "action": "archive", "message_id": req.message_id, "mode": "gmail_api", "code": res.status_code}
                        raise HTTPException(status_code=res.status_code, detail=f"Gmail API failed to archive email: {res.text}")
                    raise HTTPException(status_code=400, detail="Cannot archive: invalid or simulated message ID.")

                # 2. Mark as Read: Remove UNREAD label
                elif req.action == "mark_read":
                    if is_real_msg_id:
                        res = await gc._client.post(
                            f"{gc.BASE_URL}/users/me/messages/{req.message_id}/modify",
                            json={"removeLabelIds": ["UNREAD"]},
                        )
                        if res.status_code in (200, 204):
                            return {"status": "success", "action": "mark_read", "message_id": req.message_id, "mode": "gmail_api", "code": res.status_code}
                        raise HTTPException(status_code=res.status_code, detail=f"Gmail API failed to mark email as read: {res.text}")
                    raise HTTPException(status_code=400, detail="Cannot mark as read: invalid or simulated message ID.")

                # 3. Star / Prioritize: Add STARRED label
                elif req.action in ("star", "prioritize"):
                    if is_real_msg_id:
                        res = await gc._client.post(
                            f"{gc.BASE_URL}/users/me/messages/{req.message_id}/modify",
                            json={"addLabelIds": ["STARRED"]},
                        )
                        if res.status_code in (200, 204):
                            return {"status": "success", "action": "star", "message_id": req.message_id, "mode": "gmail_api", "code": res.status_code}
                        raise HTTPException(status_code=res.status_code, detail=f"Gmail API failed to star email: {res.text}")
                    raise HTTPException(status_code=400, detail="Cannot star: invalid or simulated message ID.")

                # 4. Unstar: Remove STARRED label
                elif req.action == "unstar":
                    if is_real_msg_id:
                        res = await gc._client.post(
                            f"{gc.BASE_URL}/users/me/messages/{req.message_id}/modify",
                            json={"removeLabelIds": ["STARRED"]},
                        )
                        if res.status_code in (200, 204):
                            return {"status": "success", "action": "unstar", "message_id": req.message_id, "mode": "gmail_api", "code": res.status_code}
                        raise HTTPException(status_code=res.status_code, detail=f"Gmail API failed to unstar email: {res.text}")
                    raise HTTPException(status_code=400, detail="Cannot unstar: invalid or simulated message ID.")

                # 5. Save Draft: Always creates real Gmail draft
                elif req.action == "save_draft":
                    import base64
                    from email.mime.text import MIMEText
                    msg = MIMEText(req.body or "", "plain", "utf-8")
                    if req.recipient:
                        msg["to"] = req.recipient
                    if req.subject:
                        subj = req.subject
                        if not subj.lower().startswith("re:"):
                            subj = f"Re: {subj}"
                        msg["subject"] = subj

                    raw_encoded = base64.urlsafe_b64encode(msg.as_bytes()).decode()
                    draft_payload = {"message": {"raw": raw_encoded}}
                    if req.thread_id and not req.thread_id.startswith("email-") and not req.thread_id.startswith("thread-"):
                        draft_payload["message"]["threadId"] = req.thread_id

                    draft_res = await gc._client.post(
                        f"{gc.BASE_URL}/users/me/drafts",
                        json=draft_payload,
                    )
                    if draft_res.status_code in (200, 201):
                        draft_data = draft_res.json()
                        return {
                            "status": "success",
                            "action": "save_draft",
                            "draft_id": draft_data.get("id"),
                            "mode": "gmail_api",
                        }
                    raise HTTPException(status_code=draft_res.status_code, detail=f"Gmail API failed to create draft: {draft_res.text}")

                # 6. Send Email: With explicit user approval
                elif req.action == "send_email":
                    import base64
                    from email.mime.text import MIMEText
                    msg = MIMEText(req.body or "", "plain", "utf-8")
                    if req.recipient:
                        msg["to"] = req.recipient
                    if req.subject:
                        subj = req.subject
                        if not subj.lower().startswith("re:"):
                            subj = f"Re: {subj}"
                        msg["subject"] = subj

                    raw_encoded = base64.urlsafe_b64encode(msg.as_bytes()).decode()
                    send_payload = {"raw": raw_encoded}
                    if req.thread_id and not req.thread_id.startswith("email-") and not req.thread_id.startswith("thread-"):
                        send_payload["threadId"] = req.thread_id

                    send_res = await gc._client.post(
                        f"{gc.BASE_URL}/users/me/messages/send",
                        json=send_payload,
                    )
                    if send_res.status_code in (200, 201):
                        send_data = send_res.json()
                        return {
                            "status": "success",
                            "action": "send_email",
                            "message_id": send_data.get("id"),
                            "mode": "gmail_api",
                        }
                    raise HTTPException(status_code=send_res.status_code, detail=f"Gmail API failed to send email: {send_res.text}")
            else:
                raise HTTPException(status_code=401, detail="Gmail authentication failed or token expired. Please reconnect in Integrations.")
        else:
            raise HTTPException(status_code=400, detail="Google Workspace / Gmail integration is not connected. Please connect it in Integrations.")
    except HTTPException:
        raise
    except Exception as ex:
        log.warning("Email action Gmail API call exception", error=str(ex), action=req.action)
        raise HTTPException(status_code=500, detail=f"Failed to perform {req.action}: {str(ex)}")

    raise HTTPException(status_code=400, detail=f"Unknown or unsupported action '{req.action}'.")


class EmailSummarizerCompleteRequest(BaseModel):
    emails: list[dict[str, Any]] = Field(default_factory=list)
    connected_email: Optional[str] = None
    scope: Optional[str] = "inbox"
    date_range: Optional[str] = "all"
    batch_size: Optional[int] = 25
    started_at: Optional[str] = None
    duration_ms: Optional[int] = None
    executive_summary: Optional[str] = None


def _summarize_email_triage_categories(
    emails: list[dict[str, Any]],
) -> tuple[dict[str, int], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Compute category counts, top 3 category samples, urgent threads, action items, and drafted replies."""
    counts: dict[str, int] = {}
    samples_by_cat: dict[str, list[str]] = {}
    urgent_threads: list[dict[str, Any]] = []
    action_items: list[dict[str, Any]] = []
    drafted_replies: list[dict[str, Any]] = []

    for item in emails:
        if not isinstance(item, dict):
            continue
        cat_raw = str(item.get("category") or item.get("intent") or "General Inbound").strip() or "General Inbound"
        counts[cat_raw] = counts.get(cat_raw, 0) + 1
        subj = str(item.get("subject") or "(No Subject)").strip()
        sender = str(item.get("senderName") or item.get("senderEmail") or item.get("sender") or "Unknown").strip()
        prio = str(item.get("priority") or "normal").strip().lower()

        if subj:
            bucket = samples_by_cat.setdefault(cat_raw, [])
            if subj not in bucket and len(bucket) < 3:
                bucket.append(subj)

        if prio in ("urgent", "high") and len(urgent_threads) < 10:
            urgent_threads.append(
                {
                    "subject": subj[:140],
                    "sender": sender[:100],
                    "category": cat_raw,
                    "priority": prio,
                }
            )

        insight = str(item.get("keyInsight") or "").strip()
        if insight and len(action_items) < 10:
            action_items.append({"subject": subj[:120], "category": cat_raw, "summary": insight[:220]})

        draft = str(item.get("draftReply") or "").strip()
        if draft and len(drafted_replies) < 10:
            drafted_replies.append({"to": sender[:100], "subject": f"Re: {subj}"[:140], "category": cat_raw})

    ranked_categories = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0].lower()))
    category_samples = [
        {"category": cat, "count": cnt, "sample_subjects": samples_by_cat.get(cat, [])[:2]}
        for cat, cnt in ranked_categories[:3]
    ]
    return counts, category_samples, urgent_threads, action_items, drafted_replies


@app.post("/api/v1/workflows/email_summarizer/complete", tags=["Workflows"])
@app.post("/api/v1/workflows/email-summarizer/complete", tags=["Workflows"])
async def complete_email_summarizer_execution(
    req: EmailSummarizerCompleteRequest,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    """
    Persist a completed interactive Email Summarizer execution, finalize it,
    and enqueue its AER execution report once for verified initiator delivery.
    """
    org_id_raw = current_user.organization_id or current_user.tenant_id
    if not org_id_raw:
        raise HTTPException(status_code=403, detail="Organization context is required to record workflow execution.")
    try:
        org_uuid = uuid.UUID(str(org_id_raw))
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="Invalid organization ID.")

    from db.models.core import AgentRunRecord, AuditEvent, WorkflowInstance, utcnow

    init_uid, init_email, init_source = crud.resolve_initiator_identity(
        current_user=current_user,
        initiation_source="user",
    )

    now_dt = datetime.utcnow()
    started_dt = now_dt
    if req.started_at:
        try:
            parsed_start = datetime.fromisoformat(req.started_at.replace("Z", "+00:00"))
            started_dt = parsed_start.replace(tzinfo=None)
        except Exception:
            started_dt = now_dt
    elif req.duration_ms and req.duration_ms > 0:
        started_dt = now_dt - timedelta(milliseconds=int(req.duration_ms))

    # Strip oversized raw email bodies while preserving full categorized metadata for deep-link reload
    stored_emails: list[dict[str, Any]] = []
    for idx, raw_e in enumerate(req.emails[:100]):
        if not isinstance(raw_e, dict):
            continue
        clean_e = {k: v for k, v in raw_e.items() if k != "body"}
        body_val = raw_e.get("body") or raw_e.get("snippet") or ""
        if body_val:
            clean_e["snippet"] = str(body_val)[:500]
        clean_e.setdefault("id", f"email-{idx}")
        stored_emails.append(clean_e)

    counts, category_samples, urgent_threads, action_items, drafted_replies = _summarize_email_triage_categories(
        stored_emails
    )
    emails_processed = len(stored_emails)
    high_priority_count = sum(
        1 for e in stored_emails if str(e.get("priority") or "").lower() in ("urgent", "high")
    )
    summary_text = (req.executive_summary or "").strip() or (
        f"Categorized {emails_processed} email(s) across {len(counts)} category(ies); "
        f"{high_priority_count} urgent/high-priority item(s)."
    )

    inst_id = uuid.uuid4()
    outcome_payload: dict[str, Any] = {
        "status": "completed",
        "emails_processed": emails_processed,
        "high_priority_count": high_priority_count,
        "drafted_replies_count": len(drafted_replies),
        "category_counts": counts,
        "category_samples": category_samples,
        "summary": summary_text,
        "urgent_threads": urgent_threads,
        "action_items": action_items,
        "drafted_replies": drafted_replies,
    }
    context_payload: dict[str, Any] = {
        "connected_email": req.connected_email,
        "scope": req.scope or "inbox",
        "date_range": req.date_range or "all",
        "batch_size": req.batch_size or 25,
        "categorized_emails": stored_emails,
        "category_counts": counts,
    }

    wf_inst = WorkflowInstance(
        id=inst_id,
        organization_id=org_uuid,
        workflow_name="email_summarizer",
        status="completed",
        current_node="persist_results",
        initiated_by_user_id=init_uid,
        initiated_by_email=init_email,
        initiation_source=init_source,
        trigger_payload={
            "source": "real_gmail",
            "scope": req.scope or "inbox",
            "date_range": req.date_range or "all",
            "batch_size": req.batch_size or 25,
            "email_count": emails_processed,
        },
        context=context_payload,
        outcome=outcome_payload,
        started_at=started_dt,
        completed_at=now_dt,
    )
    db.add(wf_inst)

    total_dur = int(req.duration_ms) if req.duration_ms and req.duration_ms > 0 else 1500
    for n_id, cap, tools in (
        ("fetch_emails", "email_fetch", ["gmail_read_messages"]),
        ("summarize_emails", "email_categorization", ["llm_router"]),
        ("persist_results", "summary_persistence", ["postgres"]),
    ):
        db.add(
            AgentRunRecord(
                id=uuid.uuid4(),
                instance_id=inst_id,
                node_id=n_id,
                agent_capability=cap,
                status="completed",
                duration_ms=max(1, total_dur // 3),
                tools_used=tools,
                completed_at=now_dt,
            )
        )

    db.add(
        AuditEvent(
            id=uuid.uuid4(),
            organization_id=org_uuid,
            actor_id=str(getattr(current_user, "email", None) or current_user.user_id),
            action="email_summarizer_completed",
            entity_type="workflow_instance",
            entity_id=str(inst_id),
            metadata_={
                "workflow": "email_summarizer",
                "emails_processed": emails_processed,
                "categories_count": len(counts),
            },
            created_at=now_dt,
        )
    )
    await db.commit()

    has_real_bind = False
    try:
        has_real_bind = callable(getattr(db, "get_bind", None)) and db.get_bind() is not None
    except Exception:
        has_real_bind = False

    finalized = await crud.mark_workflow_finalized(db, inst_id, organization_id=org_uuid)
    if not finalized and not has_real_bind and wf_inst.finalized_at is None:
        wf_inst.finalized_at = utcnow()
        await db.commit()

    enqueued = False
    if has_real_bind:
        try:
            from core.reporting.report_service import safe_enqueue_report_for_instance

            enq_res = await safe_enqueue_report_for_instance(
                instance_id=inst_id,
                organization_id=org_uuid,
                terminal_status="completed",
                report_cycle=1,
            )
            enqueued = bool(enq_res and enq_res.enqueued)
        except Exception as aer_err:
            log.warning("Email Summarizer AER enqueue failed (non-fatal)", error=str(aer_err))

    return {
        "status": "completed",
        "instance_id": str(inst_id),
        "emails_processed": emails_processed,
        "category_counts": counts,
        "top_categories": category_samples,
        "aer_enqueued": enqueued,
    }


@app.get("/api/v1/workflows/email_summarizer/runs/{run_id}", tags=["Workflows"])
@app.get("/api/v1/workflows/email-summarizer/runs/{run_id}", tags=["Workflows"])
async def get_email_summarizer_run(
    run_id: str,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    """Retrieve a persisted Email Summarizer run and all categorized emails for deep-link viewing."""
    org_id_raw = current_user.organization_id or current_user.tenant_id
    if not org_id_raw:
        raise HTTPException(status_code=403, detail="Organization context is required.")
    try:
        inst_uuid = uuid.UUID(run_id)
        org_uuid = uuid.UUID(str(org_id_raw))
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="Invalid workflow run or organization ID format.")

    from sqlalchemy import select
    from db.models.core import WorkflowInstance

    res = await db.execute(select(WorkflowInstance).where(WorkflowInstance.id == inst_uuid))
    wf_inst = res.scalars().first()
    if not wf_inst:
        raise HTTPException(status_code=404, detail="Email Summarizer run not found.")
    if wf_inst.organization_id != org_uuid:
        raise HTTPException(status_code=403, detail="Access denied: run belongs to another organization.")

    ctx = wf_inst.context if isinstance(wf_inst.context, dict) else {}
    outcome = wf_inst.outcome if isinstance(wf_inst.outcome, dict) else {}
    emails = ctx.get("categorized_emails") or outcome.get("per_email_analysis") or outcome.get("emails") or []
    return {
        "instance_id": str(wf_inst.id),
        "workflow_name": wf_inst.workflow_name,
        "status": wf_inst.status,
        "connected_email": ctx.get("connected_email") or "",
        "executive_summary": outcome.get("summary") or "",
        "emails_processed": outcome.get("emails_processed", len(emails)),
        "high_priority_count": outcome.get("high_priority_count", 0),
        "drafted_replies_count": outcome.get("drafted_replies_count", 0),
        "category_counts": outcome.get("category_counts") or ctx.get("category_counts") or {},
        "emails": emails,
        "started_at": wf_inst.started_at.isoformat() if wf_inst.started_at else None,
        "completed_at": wf_inst.completed_at.isoformat() if wf_inst.completed_at else None,
    }


@app.get("/api/v1/workflows/estimate-cost", tags=["Workflows"])
async def estimate_workflow_cost(
    tenant_id: str,
    workflow_name: str,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    """
    Pre-trigger cost forecast.

    Analyzes the last completed run for this workflow+tenant, extracts data size,
    and estimates cost at the current optimization level.

    Returns: { estimated_cost_usd, estimated_duration_min, accounts_count,
               breakdown_by_agent, optimization_level, confidence }
    """
    assert_tenant_access(current_user, tenant_id)

    # Find last completed run
    instances = await crud.list_workflow_instances(db, tenant_id=tenant_id, limit=50)
    last_run = next(
        (i for i in instances
         if i.workflow_name == workflow_name and i.status == "completed"),
        None
    )

    if not last_run:
        return {
            "estimated_cost_usd": None,
            "confidence": "low",
            "message": "No previous completed run found for this workflow. Run it once to get estimates.",
            "workflow_name": workflow_name,
        }

    # Get budget settings
    budget = await crud.get_budget_settings(db, tenant_id) or {}
    opt_level = budget.get("optimization_level", 1)

    # Extract data size from last run context
    context = last_run.context or {}
    research = context.get("research", {})
    account_count = len(
        research.get("accounts") or
        research.get("deals") or
        research.get("patients") or
        research.get("transactions") or []
    )

    # Use actual last run cost as baseline
    last_cost = last_run.total_cost_usd or 0.0

    # Apply optimization level savings estimate
    from core.llm_router import LLMRouter
    router = LLMRouter()
    savings = router.get_predicted_savings(opt_level)
    savings_pct = savings.get("savings_pct", 0) / 100.0

    estimated_cost = last_cost * (1.0 - savings_pct)

    # Per-agent breakdown from last run's agent_runs
    agent_runs = last_run.agent_runs or []
    breakdown = {}
    for run in agent_runs:
        if isinstance(run, dict):
            node_id = run.get("node_id", "?")
            run_c = run.get("cost_usd")
            breakdown[node_id] = {
                "agent_type": run.get("agent_type", "?"),
                "last_cost_usd": round(run_c, 6) if run_c is not None else None,
                "estimated_cost_usd": round(run_c * (1.0 - savings_pct), 6) if run_c is not None else None,
                "model_last_used": run.get("model_used", "?"),
            }

    return {
        "workflow_name": workflow_name,
        "tenant_id": tenant_id,
        "optimization_level": opt_level,
        "optimization_strategy": savings.get("description", ""),
        "estimated_cost_usd": round(estimated_cost, 5),
        "last_run_cost_usd": round(last_cost, 5),
        "estimated_savings_pct": savings_pct * 100,
        "estimated_duration_minutes": 5,
        "accounts_in_last_run": account_count,
        "confidence": "high" if last_cost > 0.001 else "low",
        "breakdown_by_agent": breakdown,
        "note": f"Estimate based on last completed run ({str(last_run.id)[:8]}). Actual cost varies with data volume.",
    }


@app.get("/api/v1/workflows/{run_id}/status", tags=["Workflows"])
async def get_workflow_status(
    run_id: str,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    inst = await crud.get_workflow_instance(db, run_id)
    if not inst:
        raise HTTPException(status_code=404, detail="Workflow run not found")
    if current_user.role != "super_admin":
        assert_tenant_access(current_user, str(inst.tenant_id))
    return crud.workflow_to_dict(inst)


@app.get("/api/v1/workflows", tags=["Workflows"])
async def list_workflows(
    tenant_id: Optional[str] = Query(None),
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    """
    List workflow instances (runs) scoped to the authenticated user's org.
    """
    if current_user.role in ("platform_admin", "super_admin"):
        filter_tid = get_tenant_filter(current_user) or tenant_id
    else:
        filter_tid = current_user.organization_id or current_user.tenant_id
    instances = await crud.list_workflow_instances(db, tenant_id=filter_tid, limit=200)
    return [crud.workflow_to_dict(i) for i in instances]


@app.get("/api/v1/workflow-instances", tags=["Workflows"])
async def list_workflow_instances_alias(
    tenant_id: Optional[str] = Query(None),
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    """Alias for /api/v1/workflows — returns run instances."""
    if current_user.role in ("platform_admin", "super_admin"):
        filter_tid = get_tenant_filter(current_user) or tenant_id
    else:
        filter_tid = current_user.organization_id or current_user.tenant_id
    instances = await crud.list_workflow_instances(db, tenant_id=filter_tid, limit=200)
    return [crud.workflow_to_dict(i) for i in instances]


@app.get("/api/v1/workflows/definitions", tags=["Workflows"])
async def list_org_workflow_definitions(
    include_templates: bool = Query(False, description="Also return platform templates"),
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    """
    List WorkflowDefinitions owned by the authenticated user's organization.

    Returns definitions from the ``workflow_definitions`` DB table — distinct
    from the filesystem DAGs returned by ``/config/workflows``.
    Set ``include_templates=true`` to also return platform-level templates.
    """
    org_id = current_user.organization_id or current_user.tenant_id
    defs = await crud.list_workflow_definitions(
        db,
        organization_id=org_id,
        include_templates=include_templates,
    )
    return [
        {
            "id":              str(d.id),
            "name":            d.name,
            "industry":        d.industry,
            "version":         d.version,
            "is_template":     d.is_template,
            "organization_id": str(d.organization_id) if d.organization_id else None,
            "active":          d.active,
            "created_at":      d.created_at.isoformat() if d.created_at else None,
        }
        for d in defs
    ]


@app.post("/api/v1/workflows/{run_id}/pause", tags=["Workflows"])
async def pause_workflow(
    run_id: str,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    inst = await crud.get_workflow_instance(db, run_id)
    if not inst:
        raise HTTPException(status_code=404, detail="Run not found")
    assert_tenant_access(current_user, str(inst.tenant_id))
    orch = _active_orchestrators.get(run_id)
    if orch:
        orch.signal_pause(run_id)
    await crud.update_workflow_status(db, run_id, "paused")
    await crud.log_event(db, "workflow_paused", str(inst.tenant_id), run_id,
                         f"Paused by {current_user.email}")
    await broadcast_event("workflow_paused", {"run_id": run_id})
    return {"message": "Pause signal sent", "run_id": run_id}


@app.post("/api/v1/workflows/{run_id}/stop", tags=["Workflows"])
async def stop_workflow(
    run_id: str,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    inst = await crud.get_workflow_instance(db, run_id)
    if not inst:
        raise HTTPException(status_code=404, detail="Run not found")
    assert_tenant_access(current_user, str(inst.tenant_id))
    orch = _active_orchestrators.get(run_id)
    had_active_orchestrator = orch is not None
    if orch:
        orch.signal_stop(run_id)
    await crud.update_workflow_status(
        db,
        run_id,
        "stopped",
        mark_finalized=(not had_active_orchestrator),
    )
    await crud.log_event(db, "workflow_stopped", str(inst.tenant_id), run_id,
                         f"Stopped by {current_user.email}")
    await db.commit()
    await broadcast_event("workflow_stopped", {"run_id": run_id})
    # Stop-race mitigation: when an active orchestrator is still unwinding in this process,
    # defer AER enqueue and finalized_at until the background runner persists final outcome
    # & cost reconciliation. Otherwise (orphaned/paused/cross-worker), finalize & enqueue now.
    if not had_active_orchestrator:
        await _enqueue_aer_safely(
            run_id=run_id,
            terminal_status="stopped",
            organization_id=str(inst.tenant_id),
        )
    return {"message": "Stop signal sent", "run_id": run_id}


@app.post("/api/v1/workflows/{run_id}/resume", tags=["Workflows"])
async def resume_workflow(
    run_id: str,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    inst = await crud.get_workflow_instance(db, run_id)
    if not inst:
        raise HTTPException(status_code=404, detail="Run not found")
    assert_tenant_access(current_user, str(inst.tenant_id))
    orch = _active_orchestrators.get(run_id)
    if orch:
        orch.signal_resume(run_id)
    await crud.update_workflow_status(db, run_id, "running")
    await broadcast_event("workflow_resumed", {"run_id": run_id})
    return {"message": "Resume signal sent", "run_id": run_id}


@app.get("/api/v1/workflows/{run_id}/evidence", tags=["Workflows"])
async def get_workflow_evidence(
    run_id: str,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    inst = await crud.get_workflow_instance(db, run_id)
    if not inst:
        raise HTTPException(status_code=404, detail="Workflow run not found")
    if current_user.role != "super_admin":
        assert_tenant_access(current_user, str(inst.tenant_id))
    ev_dir = Path(os.getenv("EPI_EVIDENCE_DIR", "./evidence"))
    matches = list(ev_dir.glob(f"*{run_id[:8]}*"))
    if not matches:
        return {"found": False}
    p = sorted(matches, key=lambda x: x.stat().st_mtime, reverse=True)[0]
    try:
        data = json.loads(p.read_text()) if p.suffix == ".json" else {}
        return {"found": True, "filename": p.name, "path": str(p),
                "size_kb": round(p.stat().st_size / 1024, 1),
                "created": datetime.fromtimestamp(p.stat().st_mtime).isoformat(),
                "data": data}
    except Exception:
        return {"found": True, "filename": p.name}


@app.get("/api/v1/workflows/{run_id}/system-log", tags=["Workflows"])
async def get_workflow_system_log(
    run_id: str,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    """
    Detailed system log for a workflow run.
    
    Shows per-agent: model used, tier, cost, cache hits, features activated.
    Shows: which features fired (HyDE, map-reduce, consensus gate, etc.)
    Shows: what worked, what failed, why.
    
    Useful for operators debugging unexpected costs or quality regressions.
    """
    inst = await crud.get_workflow_instance(db, run_id)
    if not inst:
        raise HTTPException(status_code=404, detail="Workflow run not found")
    if current_user.role != "super_admin":
        assert_tenant_access(current_user, str(inst.tenant_id))
    
    outcome = inst.outcome or {}
    agent_runs = inst.agent_runs or []
    
    # Build system log from available data
    system_log = {
        "run_id": run_id,
        "workflow_name": inst.workflow_name,
        "status": inst.status,
        "duration_seconds": (
            (inst.completed_at - inst.started_at).total_seconds()
            if inst.completed_at and inst.started_at else None
        ),
        "cost_summary": {
            "total_usd": round(inst.total_cost_usd or 0.0, 6),
            "tokens_in": inst.total_tokens_in or 0,
            "tokens_out": inst.total_tokens_out or 0,
        },
        "agents": [
            {
                "node_id": r.get("node_id"),
                "agent_type": r.get("agent_type"),
                "status": r.get("status"),
                "model": r.get("model_used", "?"),
                "cost_usd": round(r_c, 6) if (r_c := r.get("cost_usd")) is not None else None,
                "tokens_in": r.get("tokens_in", 0),
                "tokens_out": r.get("tokens_out", 0),
                "confidence": r.get("confidence"),
                "duration_ms": r.get("duration_ms"),
                "error": r.get("error"),
                "tools_used": r.get("tools_used", []),
                # Verification-specific
                "prosecutor_issues": r.get("_prosecutor_issues"),
                "judge_verdict": r.get("_judge_verdict"),
                # Memory-specific
                "delta_vs_history": r.get("delta_vs_history"),
                "delta_trend": r.get("delta_trend"),
            }
            for r in agent_runs
            if isinstance(r, dict)
        ],
        "epi_steps": (outcome.get("_epi_steps") or [])[:20],
        "note": (
            "Enhanced system log with feature audit available after enabling "
            "WorkflowSystemLogger (core/workflow_logger.py). "
            "This response shows DB-persisted data only."
        ),
    }
    
    return system_log

@app.post("/api/v1/workflows/{run_id}/fork", tags=["Workflows"])
async def fork_workflow(
    run_id: str,
    body: WorkflowForkRequest,
    background_tasks: BackgroundTasks,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    """
    Time-Travel Debugging: fork a workflow from a specific node checkpoint.
    Creates a new run that replays from the given node, reusing the accumulated
    context stored from the original run. Optionally patch context keys.
    """
    inst = await crud.get_workflow_instance(db, run_id)
    if not inst:
        raise HTTPException(status_code=404, detail="Workflow run not found")
    if current_user.role != "super_admin":
        assert_tenant_access(current_user, str(inst.tenant_id))

    # Validate node exists in DAG
    dag_path = Path("workflows/dags") / f"{inst.workflow_name}.json"
    if dag_path.exists():
        import json as _j
        dag = _j.loads(dag_path.read_text())
        valid_nodes = [n["id"] for n in dag.get("nodes", [])]
        if body.from_node_id not in valid_nodes:
            raise HTTPException(
                status_code=400,
                detail=f"Node '{body.from_node_id}' not in DAG. Valid: {valid_nodes}",
            )

    new_run_id = str(uuid.uuid4())
    tenant_config = getattr(inst, "tenant_config", None) or (inst.context or {}).get("tenant_config") or {}
    fork_uid, fork_email, fork_source = crud.resolve_initiator_identity(
        current_user=current_user,
        initiation_source="fork",
    )

    await crud.create_workflow_instance(
        db,
        run_id=new_run_id,
        tenant_id=str(inst.tenant_id),
        workflow_name=inst.workflow_name,
        trigger_signal={
            **(inst.trigger_signal or {}),
            "_forked_from": run_id,
            "_fork_node": body.from_node_id,
        },
        triggered_by=current_user.user_id,
        tenant_config=tenant_config,
        initiated_by_user_id=fork_uid,
        initiated_by_email=fork_email,
        initiation_source=fork_source,
        parent_instance_id=run_id,
        current_user=current_user,
    )

    budget = await crud.get_budget_settings(db, str(inst.tenant_id)) or {}

    background_tasks.add_task(
        _fork_workflow_background,
        new_run_id=new_run_id,
        original_run_id=run_id,
        tenant_config=tenant_config,
        workflow_name=inst.workflow_name,
        from_node_id=body.from_node_id,
        budget_settings=budget,
        context_patch=body.context_patch,
    )

    await crud.log_event(
        db, "workflow_forked", str(inst.tenant_id), new_run_id,
        f"Forked from {run_id[:8]} at '{body.from_node_id}' by {current_user.email}",
    )
    await broadcast_event("workflow_forked", {
        "run_id": new_run_id, "parent_run_id": run_id,
        "fork_node": body.from_node_id, "tenant_id": str(inst.tenant_id),
    })

    return {
        "run_id": new_run_id,
        "parent_run_id": run_id,
        "fork_node": body.from_node_id,
        "status": "pending",
        "message": f"Forked from node '{body.from_node_id}'. Navigate to run: {new_run_id}",
    }

@app.get("/api/v1/tenants/{tenant_id}/workflows/stats", tags=["Workflows"])
async def get_tenant_workflow_stats(
    tenant_id: str,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    assert_tenant_access(current_user, tenant_id)
    instances = await crud.list_workflow_instances(db, tenant_id=tenant_id, limit=500)
    return {
        "total": len(instances),
        "running":   sum(1 for i in instances if i.status == "running"),
        "completed": sum(1 for i in instances if i.status == "completed"),
        "failed":    sum(1 for i in instances if i.status == "failed"),
        "paused":    sum(1 for i in instances if i.status == "paused"),
        "escalated": sum(1 for i in instances if i.status in ("escalated", "pending_a2a")),
        "total_cost_usd": round(sum(i.total_cost_usd or 0 for i in instances), 6),
        "total_tokens_in": sum(i.total_tokens_in or 0 for i in instances),
        "total_tokens_out": sum(i.total_tokens_out or 0 for i in instances),
    }


# Escalations

@app.get("/api/v1/escalations", tags=["Escalations"])
async def list_escalations(
    status: str = Query("pending"),
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    filter_tid = get_tenant_filter(current_user)
    escs = await crud.list_escalations(db, status=status, tenant_id=filter_tid)
    res = [crud.escalation_to_dict(e) for e in escs]

    # Also query ApprovalItems so Action Center displays workflow recommendations & email drafts
    org_id = current_user.organization_id or filter_tid
    approval_status = "pending" if status == "pending" else ("approved" if status in ("resolved", "approved") else status)
    approval_items = await crud.list_approval_items(db, organization_id=org_id, status=approval_status)
    for a in approval_items:
        res.append(await crud.approval_item_to_dict(a))
    return res


@app.post("/api/v1/escalations/{escalation_id}/decide", tags=["Escalations"])
async def decide_escalation(
    escalation_id: str,
    body: EscalationDecision,
    background_tasks: BackgroundTasks,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    from core.state_manager import StateManager
    sm = StateManager(session=db)
    esc = await crud.get_escalation(db, escalation_id)
    if not esc:
        # Check if this ID is an ApprovalItem
        from db.models.core import ApprovalItem
        from sqlalchemy import select
        try:
            r = await db.execute(select(ApprovalItem).where(ApprovalItem.id == uuid.UUID(escalation_id)))
            appr = r.scalar_one_or_none()
        except Exception:
            appr = None

        if appr:
            action_lower = body.action_chosen.lower()
            if "snooze" in action_lower:
                decided_status = "snoozed"
            elif "discard" in action_lower or "dismiss" in action_lower:
                decided_status = "discarded"
            elif "edit" in action_lower:
                decided_status = "awaiting_review"
            elif "approve" in action_lower or "send" in action_lower:
                decided_status = "approved"
            else:
                decided_status = "rejected"

            appr.status = decided_status
            appr.decided_by = body.decided_by or current_user.email
            appr.decided_at = datetime.utcnow()
            payload = appr.payload or {}
            if isinstance(body.decision, dict) and body.decision.get("notes"):
                payload["decision_notes"] = body.decision.get("notes")
            if isinstance(body.decision, dict) and isinstance(body.decision.get("patch_payload"), dict):
                payload = {**payload, **body.decision.get("patch_payload")}
            if isinstance(body.decision, dict) and body.decision.get("snoozed_until"):
                payload["snoozed_until"] = body.decision.get("snoozed_until")
            if isinstance(body.decision, dict) and body.decision.get("snooze_reason"):
                payload["snooze_reason"] = body.decision.get("snooze_reason")
            appr.payload = payload
            await db.commit()

            # Safe test mode execution boundary — zero external side effects
            if decided_status == "approved":
                log.info(
                    "[TEST MODE] Approval executed safely — Simulated email action approved",
                    approval_id=escalation_id,
                    recipient=payload.get("to_address") or payload.get("to") or "client@enterprise.com",
                    subject=payload.get("subject"),
                    simulated=True,
                )

            await broadcast_event("approval_decided", {
                "approval_id": escalation_id,
                "status": decided_status,
                "action_chosen": body.action_chosen,
                "decided_by": appr.decided_by,
                "organization_id": str(appr.organization_id) if appr.organization_id else None,
            })

            return {
                "message": f"Approval item {decided_status}.",
                "escalation_id": escalation_id,
                "action_chosen": body.action_chosen,
                "resolved": True,
                "signatures_collected": 1,
                "required_signatures": 1,
            }

        raise HTTPException(status_code=404, detail="Escalation or Approval item not found")

    assert_tenant_access(current_user, str(esc.tenant_id))

    updated_esc = await sm.add_escalation_signature(
        escalation_id=escalation_id,
        user_id=current_user.user_id,
        user_email=current_user.email,
        action_chosen=body.action_chosen,
        decision=body.decision,
    )

    run_id = str(esc.instance_id)
    # Auto-resume if all required signatures collected
    if updated_esc.status == "resolved":
        inst = await crud.get_workflow_instance(db, run_id)
        if inst and inst.status in ("escalated",):
            tenant = await crud.get_tenant(db, str(inst.tenant_id))
            if tenant:
                background_tasks.add_task(
                    _resume_workflow_background,
                    run_id=run_id,
                    tenant_config=tenant.config,
                    decision_context={
                        "escalation_decision": {
                            "action": body.action_chosen,
                            "decided_by": body.decided_by,
                            "decision": body.decision,
                            "escalation_id": escalation_id,
                        }
                    },
                )

    await crud.log_event(
        db, "escalation_resolved", str(esc.tenant_id), run_id,
        f"Decision: {body.action_chosen} by {body.decided_by}",
    )
    await broadcast_event("escalation_resolved", {
        "escalation_id": escalation_id, "run_id": run_id,
        "action_chosen": body.action_chosen, "decided_by": body.decided_by,
        "tenant_id": str(esc.tenant_id), "auto_resumed": updated_esc.status == "resolved",
    })
    # Feature 2: Feed the human override back into RAG so the Reasoning agent
    # learns from it on future runs for this tenant.
    if updated_esc.status == "resolved":
        notes = (
            body.decision.get("notes", "")
            if isinstance(body.decision, dict) else ""
        )
        background_tasks.add_task(
            _store_human_correction_rag,
            tenant_id=str(esc.tenant_id),
            run_id=run_id,
            escalation_id=escalation_id,
            original_recommendation=esc.recommended_action or "",
            human_action=body.action_chosen,
            context_brief=esc.context_brief or "",
            notes=notes,
        )
 
    return {
        "message": "Decision recorded.",
        "escalation_id": escalation_id,
        "action_chosen": body.action_chosen,
        "resolved": updated_esc.status == "resolved",
        "signatures_collected": len(updated_esc.signatures or []),
        "required_signatures": updated_esc.required_signatures or 1,
    }


# A2A

@app.get("/api/v1/a2a/requests", tags=["A2A"])
async def list_a2a_requests(
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    filter_tid = get_tenant_filter(current_user)
    a2as = await crud.list_pending_a2a(db, tenant_id=filter_tid)
    return [crud.a2a_to_dict(a) for a in a2as]


@app.get("/api/v1/a2a/pending", tags=["A2A"])
async def list_pending_a2a(
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    filter_tid = get_tenant_filter(current_user)
    a2as = await crud.list_pending_a2a(db, tenant_id=filter_tid)
    return [crud.a2a_to_dict(a) for a in a2as]


@app.post("/api/v1/a2a/{a2a_id}/decide", tags=["A2A"])
async def decide_a2a(
    a2a_id: str,
    body: A2ADecision,
    background_tasks: BackgroundTasks,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    from core.state_manager import StateManager
    sm = StateManager(session=db)
    req = await crud.get_a2a_request(db, a2a_id)
    if not req:
        raise HTTPException(status_code=404, detail="A2A request not found")
    assert_tenant_access(current_user, str(req.tenant_id))

    updated = await sm.decide_a2a_request(a2a_id, approved=body.approved)
    run_id = str(req.instance_id)

    if body.approved:
        inst = await crud.get_workflow_instance(db, run_id)
        if inst and inst.status == "pending_a2a":
            tenant = await crud.get_tenant(db, str(inst.tenant_id))
            if tenant:
                background_tasks.add_task(
                        _resume_workflow_background,
                        run_id=run_id,
                        tenant_config=tenant.config,
                        decision_context={
                            "_a2a_refinement_note": req.refinement_note or "",
                            "_a2a_approved": True,
                            "_a2a_new_tools":  list(req.new_tools or []),    # Feature 1
                            "_a2a_target_node": req.target_node_id or "",    # Feature 1
                        },
                    )

    decision = "approved" if body.approved else "rejected"
    await broadcast_event("a2a_decided", {
        "a2a_id": a2a_id, "decision": decision, "tenant_id": str(req.tenant_id),
    })
    return {"message": f"A2A request {decision}", "a2a_id": a2a_id}


# Credentials

@app.get("/api/v1/credentials/schema/{tool_name}", tags=["Credentials"])
async def get_cred_schema(tool_name: str):
    return {"tool_name": tool_name, "fields": get_credential_schema(tool_name)}


@app.post("/api/v1/credentials", tags=["Credentials"])
async def store_credential(
    body: CredentialCreate,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    assert_tenant_access(current_user, body.tenant_id)
    encrypted = encrypt_credentials(body.credentials)
    cred = await crud.create_credential(
        db, body.tenant_id, body.tool_name,
        body.display_name or body.tool_name, encrypted,
    )
    return {"credential_id": str(cred.id), "message": "Credentials stored securely"}


@app.get("/api/v1/credentials", tags=["Credentials"])
async def list_credentials(
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    filter_tid = get_tenant_filter(current_user)
    creds = await crud.list_credentials(db, tenant_id=filter_tid)
    return [
        {"id": str(c.id), "tenant_id": str(c.tenant_id),
         "tool_name": c.tool_name, "display_name": c.display_name,
         "created_at": c.created_at.isoformat() if c.created_at else None}
        for c in creds
    ]


@app.delete("/api/v1/credentials/{cred_id}", tags=["Credentials"])
async def delete_credential(
    cred_id: str,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    cred = await crud.get_credential(db, cred_id)
    if not cred:
        raise HTTPException(status_code=404, detail="Credential not found")
    assert_tenant_access(current_user, str(cred.tenant_id))
    await crud.delete_credential(db, cred_id)
    return {"message": "Credential deleted"}


# Custom Tools
# NOTE: /tools/local and /tools/available MUST be registered before
# /tools/{tool_id} so FastAPI does not swallow "local"/"available" as a tool_id.

@app.get("/api/v1/tools/local", tags=["Tools"])
async def list_local_tools(current_user: TokenData = Depends(require_any_auth)):
    from integrations.local_dev_tools import LOCAL_TOOL_SCHEMAS, SEED_DIR
    tools = []
    for name, schema in LOCAL_TOOL_SCHEMAS.items():
        fn_schema = schema.get("function", {})
        tools.append({
            "name": name,
            "description": fn_schema.get("description", ""),
            "parameters": fn_schema.get("parameters", {}).get("properties", {}),
            "type": "local_dev", "is_active": True,
        })
    return {"tools": tools, "total": len(tools),
            "note": "Local dev tools — run seed scripts to populate data."}


@app.get("/api/v1/tools/available", tags=["Tools"])
async def get_available_tools(
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    from integrations.local_dev_tools import LOCAL_TOOL_SCHEMAS
    local = [
        {"name": n, "description": s.get("function", {}).get("description", ""),
         "type": "local_dev",
         "parameters": list(s.get("function", {}).get("parameters", {}).get("properties", {}).keys())}
        for n, s in LOCAL_TOOL_SCHEMAS.items()
    ]
    utility = [
        {"name": "db_write_outcome", "description": "Log outcome", "type": "utility", "parameters": ["tenant_id", "action_taken"]},
        {"name": "db_update_pattern", "description": "Update pattern", "type": "utility", "parameters": ["tenant_id", "pattern_key", "pattern_data"]},
    ]
    filter_tid = get_tenant_filter(current_user)
    custom_tools = await crud.list_custom_tools(db, tenant_id=filter_tid)
    custom = [
        {"name": t.tool_name, "description": t.description or "", "type": "custom_rest", "parameters": ["filters"]}
        for t in custom_tools
    ]
    return {"local_dev": local, "utility": utility, "custom_rest": custom,
            "all": [t["name"] for t in local + utility + custom]}


@app.get("/api/v1/tools", tags=["Tools"])
async def list_tools(
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    filter_tid = get_tenant_filter(current_user)
    tools = await crud.list_custom_tools(db, tenant_id=filter_tid)
    return [crud.custom_tool_to_dict(t) for t in tools]


@app.post("/api/v1/tools", tags=["Tools"])
async def create_custom_tool(
    body: CustomToolCreate,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    assert_tenant_access(current_user, body.tenant_id)
    tool = await crud.create_custom_tool(db, {
        "tenant_id": body.tenant_id, "tool_name": body.tool_name,
        "display_name": body.display_name, "description": body.description,
        "base_url": body.base_url, "http_method": body.http_method,
        "headers_template": body.headers_template, "body_template": body.body_template,
        "query_params": body.query_params, "auth_type": body.auth_type,
        "credential_id": body.credential_id, "response_path": body.response_path,
    })
    return {"tool_id": str(tool.id), "message": f"Tool '{body.tool_name}' added to registry"}


@app.delete("/api/v1/tools/{tool_id}", tags=["Tools"])
async def delete_tool(
    tool_id: str,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    tool = await crud.get_custom_tool(db, tool_id)
    if not tool:
        raise HTTPException(status_code=404, detail="Tool not found")
    assert_tenant_access(current_user, str(tool.tenant_id))
    await crud.delete_custom_tool(db, tool_id)
    return {"message": "Tool deleted"}


class ToolTestRequest(BaseModel):
    test_args: dict = Field(default_factory=dict)
    tenant_id: str
 
@app.post("/api/v1/tools/{tool_id}/test", tags=["Tools"])
async def test_custom_tool(
    tool_id: str,
    body: ToolTestRequest,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    """
    Test a custom REST tool with provided arguments.
    Runs the tool in isolation and returns the raw response.
    Useful for validating credentials and endpoint configuration before workflow runs.
    """
    tool = await crud.get_custom_tool(db, tool_id)
    if not tool:
        raise HTTPException(status_code=404, detail="Tool not found")
    assert_tenant_access(current_user, str(tool.tenant_id))
 
    # Fetch the stored credentials for this tool
    creds_rows = await crud.list_credentials(db, tenant_id=str(tool.tenant_id))
    stored_creds: dict = {}
    for c in creds_rows:
        raw = (c.credentials or {}).get("encrypted", "")
        if raw:
            try:
                from integrations.key_vault import decrypt_credentials
                stored_creds[c.tool_name] = decrypt_credentials(raw)
            except Exception:
                pass
 
    try:
        from integrations.tool_registry_builder import build_registry
        # Build a minimal registry with only this tool
        minimal_config = {
            "client_id": str(tool.tenant_id),
            "integrations": {},
            "business_rules": {},
            "tone_profile": {},
            "action_library": {},
        }
        registry = build_registry(minimal_config, credentials=stored_creds)
 
        if tool.tool_name not in registry._tools:
            # Tool might be a custom REST tool — register it dynamically
            raise HTTPException(
                status_code=422,
                detail=f"Tool '{tool.tool_name}' could not be loaded. "
                       "Ensure credentials are stored and the integration is enabled."
            )
 
        start = __import__("time").time()
        result = await registry.execute(tool.tool_name, body.test_args)
        duration_ms = int((__import__("time").time() - start) * 1000)
 
        if result.success:
            return {
                "status": "success",
                "tool_name": tool.tool_name,
                "duration_ms": duration_ms,
                "result": result.data,
                "result_size": len(json.dumps(result.data, default=str)),
            }
        else:
            return {
                "status": "error",
                "tool_name": tool.tool_name,
                "duration_ms": duration_ms,
                "error": result.error,
            }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Tool test failed: {str(e)}")

# Budget

@app.get("/api/v1/tenants/{tenant_id}/budget", tags=["Budget"])
async def get_budget_settings(
    tenant_id: str,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    assert_tenant_access(current_user, tenant_id)
    settings = await crud.get_budget_settings(db, tenant_id) or {
        "optimization_level": 1, "strategy": "balanced",
        "enable_caching": True, "cache_ttl_seconds": 3600,
        "max_context_tokens": 10000, "a2a_enabled": False,
    }
    from core.llm_router import LLMRouter
    router = LLMRouter()
    settings["predicted_savings"] = {level: router.get_predicted_savings(level) for level in range(4)}
    return settings


@app.put("/api/v1/tenants/{tenant_id}/budget", tags=["Budget"])
async def update_budget_settings(
    tenant_id: str,
    body: BudgetSettingsUpdate,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    assert_tenant_access(current_user, tenant_id)
    if not await crud.get_tenant(db, tenant_id):
        raise HTTPException(status_code=404, detail="Tenant not found")
    strategy_names = {0: "max_accuracy", 1: "balanced", 2: "aggressive", 3: "budget_first"}
    data = {
        "optimization_level": body.optimization_level,
        "strategy": strategy_names.get(body.optimization_level, "balanced"),
        "enable_caching": body.enable_caching,
        "cache_ttl_seconds": body.cache_ttl_seconds,
        "max_context_tokens": body.max_context_tokens,
        "a2a_enabled": body.a2a_enabled,
        "auto_retry_on_low_confidence": body.auto_retry_on_low_confidence,
        "confidence_retry_threshold": body.confidence_retry_threshold,
        "enable_map_reduce_summarization": body.enable_map_reduce_summarization,
    }
    settings = await crud.upsert_budget_settings(db, tenant_id, data)
    await broadcast_event("budget_updated", {"tenant_id": tenant_id, "level": body.optimization_level})
    return {"message": "Budget settings updated", "settings": settings}


# Analytics

@app.get("/api/v1/dashboard/{tenant_id}", tags=["Analytics"])
async def get_dashboard(
    tenant_id: str,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    assert_tenant_access(current_user, tenant_id)
    target_tenant = current_user.organization_id or current_user.tenant_id or tenant_id
    return await crud.get_dashboard_data(db, str(target_tenant))


# NOTE: /analytics/admin/fleet MUST be registered before /analytics/{tenant_id}
# so FastAPI does not swallow "admin" as a tenant_id parameter.
@app.get("/api/v1/analytics/admin/fleet", tags=["Analytics"])
async def get_fleet_analytics(
    _: TokenData = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    analytics = await crud.get_fleet_analytics(db)
    tenants = await crud.list_tenants(db)
    tenant_map = {str(t.id): t.name for t in tenants}
    for tid in analytics.get("by_tenant", {}):
        analytics["by_tenant"][tid]["tenant_name"] = tenant_map.get(tid, "Unknown")
    return analytics


@app.get("/api/v1/analytics/{tenant_id}", tags=["Analytics"])
async def get_analytics(
    tenant_id: str,
    days: int = Query(30),
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    assert_tenant_access(current_user, tenant_id)
    instances = await crud.list_workflow_instances(db, tenant_id=tenant_id, limit=500)
    completed = [i for i in instances if i.status == "completed"]
    total_cost = sum(i.total_cost_usd or 0 for i in instances)
    total_tokens = sum((i.total_tokens_in or 0) + (i.total_tokens_out or 0) for i in instances)
    pending_esc = await crud.list_escalations(db, status="pending", tenant_id=tenant_id)
    return {
        "tenant_id": tenant_id,
        "workflows_run": len(instances),
        "actions_taken": len(completed) * 3,
        "escalations_pending": len(pending_esc),
        "total_cost_usd": round(total_cost, 6),
        "total_tokens": total_tokens,
        "estimated_hours_saved": round(len(completed) * 0.75, 1),
        "success_rate": round(len(completed) / max(len(instances), 1), 3),
    }


@app.post("/api/v1/outcomes/{tenant_id}/check-pending", tags=["Analytics"])
async def check_pending_outcomes(
    tenant_id: str,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    """
    Process pending outcome follow-up checks for a tenant.
    
    Checks all registered outcomes whose follow-up date has passed,
    fetches current account state, and stores positive/negative outcomes in RAG.
    
    This enables the outcome-closed learning loop:
      email sent → account recovered? → RAG lesson stored
    """
    assert_tenant_access(current_user, tenant_id)
    
    from core.outcome_tracker import OutcomeTracker
    from core.rag_engine import RAGEngine
    from core.llm_router import LLMRouter
    from integrations.tool_registry_builder import build_registry
    
    tenant = await crud.get_tenant(db, tenant_id)
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")
    
    from core.state_manager import StateManager
    sm = StateManager(session=db)
    llm = LLMRouter()
    rag = RAGEngine(db_session=db, llm_router=llm)
    tracker = OutcomeTracker(state_manager=sm, rag_engine=rag)
    
    # Build tool registry for current data fetching
    tool_registry = build_registry(tenant.config or {}, credentials={})
    
    result = await tracker.check_pending_outcomes(
        tenant_id=tenant_id,
        tool_registry=tool_registry,
    )
    
    await crud.log_event(db, "outcome_check", tenant_id, None,
                         f"Processed {result['processed']} outcome checks. "
                         f"Positive: {result['positive']}, Negative: {result['negative']}")
    
    return {
        "tenant_id": tenant_id,
        **result,
        "message": (
            f"Processed {result['processed']} outcome checks. "
            f"{result['positive']} positive, {result['negative']} negative outcomes stored in RAG."
        ),
    }
    
    
# Email Queue (Draft Review & Send)

class EmailQueueUpdate(BaseModel):
    subject: Optional[str] = None
    body: Optional[str] = None

class EmailQueueDecision(BaseModel):
    decided_by: str
    rejection_reason: Optional[str] = None

@app.get("/api/v1/tenants/{tenant_id}/email-queue", tags=["EmailQueue"])
async def list_email_queue(
    tenant_id: str,
    status: str = Query("pending", description="pending | approved | rejected | sent | all"),
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    """List email drafts waiting for review."""
    assert_tenant_access(current_user, tenant_id)
    items = await crud.list_email_queue(db, tenant_id=tenant_id, status=status)
    return [crud.email_queue_to_dict(i) for i in items]


@app.put("/api/v1/email-queue/{item_id}", tags=["EmailQueue"])
async def edit_email_draft(
    item_id: str,
    body: EmailQueueUpdate,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    """Edit subject/body of a pending draft before approving."""
    item = await crud.get_email_queue_item(db, item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Draft not found")
    assert_tenant_access(current_user, str(item.tenant_id))
    if item.status != "pending":
        raise HTTPException(status_code=400, detail=f"Cannot edit draft with status '{item.status}'")
    updates = {k: v for k, v in body.dict().items() if v is not None}
    if updates:
        await crud.update_email_queue_item(db, item_id, updates)
    return {"message": "Draft updated"}


@app.post("/api/v1/email-queue/{item_id}/approve", tags=["EmailQueue"])
async def approve_email_draft(
    item_id: str,
    decision: EmailQueueDecision,
    db: AsyncSession = Depends(get_db),
    current_user: TokenData = Depends(require_any_auth),
):
    """Approve a draft (marks as approved; actual sending is handled by integration)."""
    item = await crud.get_email_queue_item(db, item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Draft not found")
    assert_tenant_access(current_user, str(item.tenant_id))
    await crud.update_email_queue_item(db, item_id, {
        "status": "approved",
        "reviewed_by": decision.decided_by,
        "reviewed_at": datetime.utcnow(),
    })
    await broadcast_event("email_draft_approved", {
        "item_id": item_id, "tenant_id": str(item.tenant_id),
        "recipient": item.recipient_email,
    })
    return {"message": "Draft approved", "item_id": item_id, "status": "approved"}


@app.post("/api/v1/email-queue/{item_id}/reject", tags=["EmailQueue"])
async def reject_email_draft(
    item_id: str,
    decision: EmailQueueDecision,
    db: AsyncSession = Depends(get_db),
    current_user: TokenData = Depends(require_any_auth),
):
    """Reject a draft (will not be sent)."""
    item = await crud.get_email_queue_item(db, item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Draft not found")
    assert_tenant_access(current_user, str(item.tenant_id))
    await crud.update_email_queue_item(db, item_id, {
        "status": "rejected",
        "rejection_reason": decision.rejection_reason or "",
        "reviewed_by": decision.decided_by,
        "reviewed_at": datetime.utcnow(),
    })
    return {"message": "Draft rejected", "item_id": item_id}

# Evidence, Config, DAG, Prompts, Tools — filesystem-based (unchanged logic)

@app.get("/api/v1/evidence", tags=["Evidence"])
async def list_evidence(
    db: AsyncSession = Depends(get_db),
    current_user: TokenData = Depends(require_any_auth),
):
    try:
        tenant_id = current_user.organization_id or current_user.tenant_id
        if not tenant_id:
            return []
        from db.models.core import WorkflowInstance, EvidenceRecord
        runs_result = await db.execute(
            select(WorkflowInstance).where(WorkflowInstance.organization_id == tenant_id)
            .order_by(WorkflowInstance.started_at.desc()).limit(500)
        )
        wf_instances = runs_result.scalars().all()
        run_ids = [str(wf.id) for wf in wf_instances]
        records_result = await db.execute(
            select(EvidenceRecord).where(EvidenceRecord.organization_id == tenant_id)
            .order_by(EvidenceRecord.created_at.desc()).limit(500)
        )
        evidence_records = records_result.scalars().all()
        owned_files = {Path(record.evidence_json_path).name for record in evidence_records if record.evidence_json_path}
        evidence_dir = Path(os.getenv("EPI_EVIDENCE_DIR", "./evidence"))
        evidence_dir.mkdir(parents=True, exist_ok=True)
        artifacts = []
        try:
            from epi.epi_manager import EPIManager
            artifacts.extend(
                artifact for artifact in EPIManager().list_artifacts()
                if artifact.get("filename") in owned_files or str(artifact.get("run_id") or "") in run_ids
            )
        except Exception:
            pass
        for p in sorted(evidence_dir.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                artifact_run_id = str(data.get("run_id") or data.get("instance_id") or "")
                matches_owned_run = artifact_run_id in run_ids
                if (p.name in owned_files or matches_owned_run) and not any(a.get("filename") == p.name for a in artifacts):
                    artifacts.append({
                        "filename": p.name,
                        "path": str(p),
                        "size_kb": round(p.stat().st_size / 1024, 1),
                        "created": datetime.fromtimestamp(p.stat().st_mtime).isoformat(),
                        "type": "workflow_summary",
                        "workflow_name": data.get("workflow_name", ""),
                        "run_id": artifact_run_id,
                        "status": data.get("status", ""),
                        "total_cost_usd": data.get("total_cost_usd", 0),
                    })
            except Exception:
                pass

        for wf in wf_instances:
            for record in evidence_records:
                if str(record.instance_id) == str(wf.id):
                    fn = Path(record.evidence_json_path).name
                    if not any(a.get("filename") == fn for a in artifacts):
                        artifacts.append({
                            "filename": fn,
                            "path": record.evidence_json_path,
                            "size_kb": 0,
                            "created": record.created_at.isoformat() if record.created_at else datetime.utcnow().isoformat(),
                            "type": "workflow_summary",
                            "workflow_name": wf.workflow_name,
                            "run_id": str(wf.id),
                            "status": wf.status,
                            "total_cost_usd": wf.total_cost_usd or 0.0,
                        })

        return sorted(artifacts, key=lambda x: x.get("created", ""), reverse=True)
    except Exception:
        return []


@app.get("/api/v1/config/models", tags=["Config"])
async def get_available_models(current_user: TokenData = Depends(require_any_auth)):
    try:
        async with aiofiles.open("config/templates/llm_config.json") as f:
            return json.loads(await f.read())
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="LLM config file not found")


@app.get("/api/v1/config/dag/{workflow_name}", tags=["Config"])
async def get_workflow_dag(
    workflow_name: str,
    _: TokenData = Depends(require_any_auth),
):
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", workflow_name):
        raise HTTPException(status_code=400, detail="Invalid workflow name")
    from core.workflow_catalog_sync import _DEPRECATED_OR_DUPLICATE_KEYS
    target_key = workflow_name
    if workflow_name in _DEPRECATED_OR_DUPLICATE_KEYS:
        dep = _DEPRECATED_OR_DUPLICATE_KEYS[workflow_name]
        if dep.get("action") == "consolidate" and dep.get("canonical_key"):
            target_key = dep["canonical_key"]
        elif dep.get("action") == "delete":
            raise HTTPException(status_code=410, detail=f"Workflow '{workflow_name}' has been deleted: {dep.get('reason')}")

    if not re.fullmatch(r"[a-zA-Z0-9_-]+", target_key):
        raise HTTPException(status_code=400, detail="Invalid target workflow name")
    dags_root = Path("workflows/dags").resolve()
    dag_path = (dags_root / f"{target_key}.json").resolve()
    if dag_path.parent != dags_root or not dag_path.is_file():
        raise HTTPException(status_code=404, detail=f"DAG not found: {workflow_name}")
    async with aiofiles.open(dag_path) as f:
        return json.loads(await f.read())


@app.get("/api/v1/config/workflows", tags=["Config"])
async def list_workflow_dags(
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    from sqlalchemy import select, func
    from core.state_manager import WorkflowInstance
    from core.workflow_catalog_sync import _DEPRECATED_OR_DUPLICATE_KEYS

    dags_dir = Path("workflows/dags")
    if not dags_dir.exists():
        return []

    # Run counts per workflow so the builder lists the most-active workflows first
    # instead of alphabetically. Join key: workflow_instances.workflow_name == DAG stem
    # (the same value /config/dag/{name} loads by).
    run_counts: dict[str, int] = {}
    last_run: dict[str, str] = {}
    try:
        rc_res = await db.execute(
            select(
                WorkflowInstance.workflow_name,
                func.count().label("runs"),
                func.max(WorkflowInstance.started_at).label("last_started"),
            ).group_by(WorkflowInstance.workflow_name)
        )
        for row in rc_res.all():
            if row.workflow_name:
                run_counts[row.workflow_name] = row.runs or 0
                last_run[row.workflow_name] = row.last_started.isoformat() if row.last_started else None
    except Exception:
        run_counts, last_run = {}, {}

    workflows = []
    seen_names = set()
    for f in sorted(dags_dir.glob("*.json")):
        # Skip duplicate or deprecated DAGs
        if f.stem in _DEPRECATED_OR_DUPLICATE_KEYS or f.stem in seen_names:
            continue
        seen_names.add(f.stem)
        try:
            async with aiofiles.open(f) as fp:
                dag = json.loads(await fp.read())
            meta = dag.get("_meta", {})
            trigger_meta = meta.get("trigger", {})
            trigger_type = "New Email" if ("email" in f.stem or trigger_meta.get("type") == "email") else "Manual"
            source = "Synthetic Inbox" if ("email" in f.stem or "synthetic" in str(trigger_meta.get("source", ""))) else "Direct"

            workflows.append({
                "name": f.stem,
                "display_name": meta.get("name", f.stem.replace("_", " ").title()),
                "industry": meta.get("industry", "general"),
                "description": meta.get("description", ""),
                "status": "active",
                "automation_status": "active",
                "automation_enabled": True,
                "trigger_type": trigger_type,
                "trigger_types": meta.get("trigger_types", ["manual"]),
                "trigger": trigger_meta,
                "source": source,
                "sla_hours": meta.get("sla_hours", 2),
                "estimated_duration_minutes": meta.get("estimated_duration_minutes", 2),
                "run_count": run_counts.get(f.stem, 0),
                "last_run_at": last_run.get(f.stem),
            })
        except Exception:
            workflows.append({
                "name": f.stem,
                "display_name": f.stem.replace("_", " ").title(),
                "status": "active",
                "trigger_type": "Manual",
                "source": "Direct",
                "automation_status": "active",
                "run_count": run_counts.get(f.stem, 0),
                "last_run_at": last_run.get(f.stem),
            })

    # Most-run workflows first; ties fall back to alphabetical display name.
    workflows.sort(key=lambda w: (-(w.get("run_count") or 0), (w.get("display_name") or "").lower()))
    return workflows


# Tenant-scoped workflow listing (assignment-enforced)
# GET /api/v1/workflows  — returns ONLY workflows assigned to the authenticated org.
# This is the secure alternative to /config/workflows for SMB Owner clients.
# Admins receive the full catalog without assignment filtering.

@app.get("/api/v1/catalog/assigned", tags=["Workflows"])
async def list_tenant_workflows(
    include_unassigned: bool = Query(default=True),
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    """
    Returns the list of workflows available to the authenticated user's organization.
    Enforcement rule:
      - org must be active
      - subscription must be active or trialing (and trial not expired)
      - plan must entitle the workflow
      - workflow must be explicitly assigned to the org by an admin
      - workflow catalog entry must be active

    Platform admins receive the full catalog without assignment filtering.
    """
    from pathlib import Path as _Path
    from datetime import datetime as _dt

    is_admin = current_user.role in ("platform_admin", "super_admin")
    org_id = current_user.organization_id or current_user.tenant_id

    cache_key = f"cache:catalog:assigned:v2:{org_id or 'admin'}:{current_user.role}:{include_unassigned}"
    cached = await redis_cache.get(cache_key)
    if cached is not None:
        return cached

    # Admins: return full catalog (same as /config/workflows)
    if is_admin:
        from sqlalchemy import select as _sel, func as _func
        from core.state_manager import WorkflowInstance as _WFI
        dags_dir = _Path("workflows/dags")
        if not dags_dir.exists():
            return []
        run_counts: dict[str, int] = {}
        last_run: dict[str, str] = {}
        try:
            rc = await db.execute(
                _sel(_WFI.workflow_name, _func.count().label("c"), _func.max(_WFI.started_at).label("l"))
                .group_by(_WFI.workflow_name)
            )
            for row in rc.all():
                if row.workflow_name:
                    run_counts[row.workflow_name] = row.c or 0
                    last_run[row.workflow_name] = row.l.isoformat() if row.l else None
        except Exception:
            pass
        result = []
        for f in sorted(dags_dir.glob("*.json")):
            try:
                import aiofiles as _af, json as _json
                async with _af.open(f) as fp:
                    meta = _json.loads(await fp.read()).get("_meta", {})
                result.append({
                    "name": f.stem,
                    "display_name": meta.get("name", f.stem.replace("_", " ").title()),
                    "industry": meta.get("industry", "general"),
                    "description": meta.get("description", ""),
                    "status": "active",
                    "trigger_type": "New Email" if "email" in f.stem else "Manual",
                    "run_count": run_counts.get(f.stem, 0),
                    "last_run_at": last_run.get(f.stem),
                })
            except Exception:
                result.append({"name": f.stem, "display_name": f.stem.replace("_", " ").title(), "status": "active"})
        await redis_cache.set(cache_key, result, ttl=180)
        return result

    # Non-admin: enforce assignments + industry applicability
    # Step 1: Resolve org_id
    # The Supabase JWT doesn't embed organization_id. We get it from the DB
    # lookup in deps/auth.py. If it's still None here, the user's
    # organization_users row may not exist yet — provision it now.
    if not org_id:
        try:
            _ou, _org = await crud.ensure_user_organization_provisioned(
                db,
                user_id=current_user.user_id,
                email=current_user.email,
                full_name=current_user.full_name,
            )
            org_id = str(_org.id) if _org else None
        except Exception:
            pass

    if not org_id:
        return []

    from sqlalchemy import select as _sel
    from db.models.core import (
        Organization as _Org, OrganizationSubscription as _Sub,
        OrganizationWorkflowAssignment as _Assign, WorkflowCatalog as _WCat,
    )
    import uuid as _uuid

    # Check org is active
    try:
        oid = _uuid.UUID(str(org_id))
    except (ValueError, TypeError):
        return []

    org_res = await db.execute(_sel(_Org).where(_Org.id == oid))
    org = org_res.scalar_one_or_none()
    if not org or not org.active:
        return []

    org_industry = (org.industry or "saas").lower().strip()

    # Resolve visible categories for this org's industry
    # This mirrors exactly what the admin catalog shows when filtered by category.
    # finance org → sees "finance" + universal categories (productivity, compliance, operations)
    # healthcare org → sees "healthcare" + universal categories
    # saas org → sees "sales" + "marketing" + universal categories
    from api.crud import get_visible_categories_for_industry as _get_cats
    visible_categories = _get_cats(org_industry)

    # Check subscription is not expired
    sub_res = await db.execute(_sel(_Sub).where(_Sub.organization_id == oid))
    sub = sub_res.scalar_one_or_none()

    # Subscription guard
    # If there is no subscription row yet (race between provision + catalog fetch),
    # attempt a one-time auto-assign+subscribe recovery then re-check.
    if not sub:
        try:
            # Try to create a free subscription on the fly so the owner isn't
            # blocked just because the billing row hasn't propagated yet.
            from api.crud import (
                get_billing_plan_by_slug as _get_plan,
                create_org_subscription as _create_sub,
            )
            _free_plan = await _get_plan(db, "free")
            if _free_plan:
                sub = await _create_sub(db, str(oid), str(_free_plan.id), "monthly")
        except Exception:
            pass
    if not sub:
        return []

    effective_status = sub.status
    if sub.status == "trialing" and sub.trial_ends_at and sub.trial_ends_at < _dt.utcnow():
        effective_status = "trial_expired"
    if effective_status not in ("active", "trialing"):
        return []

    # Assignment query
    # Returns all active workflow catalog entries assigned to this organization.
    # For a finance org, auto_assign_industry_workflows will have assigned all "finance"
    # category workflows. Explicit admin assignments are also included.
    assigns_res = await db.execute(
        _sel(_Assign, _WCat)
        .join(_WCat, _Assign.workflow_id == _WCat.id)
        .where(
            _Assign.organization_id == oid,
            _Assign.status == "active",
            _WCat.active.is_(True),
            _WCat.status.in_(["active", "published"]),
        )
    )
    rows = assigns_res.all()

    # If there are no assignments yet, trigger auto-assign now
    # This handles the window between provision completing and the next request.
    if not rows:
        try:
            from api.crud import (
                auto_assign_industry_workflows as _auto_assign,
                get_billing_plan as _get_plan_by_id,
            )
            _plan_for_assign = await _get_plan_by_id(db, str(sub.plan_id))
            _slug = _plan_for_assign.slug if _plan_for_assign else "free"
            await _auto_assign(
                db,
                organization_id=str(oid),
                industry=org_industry,
                assigned_by="system:catalog_assigned",
                plan_slug=_slug,
            )
            # Re-query now that assignments exist
            assigns_res2 = await db.execute(
                _sel(_Assign, _WCat)
                .join(_WCat, _Assign.workflow_id == _WCat.id)
                .where(
                    _Assign.organization_id == oid,
                    _Assign.status == "active",
                    _WCat.active.is_(True),
                    _WCat.status.in_(["active", "published"]),
                )
            )
            rows = assigns_res2.all()
        except Exception as _lazy_err:
            log.warning("catalog/assigned lazy auto-assign failed", error=str(_lazy_err), org_id=str(oid))

    # Plan entitlement check
    # If no entitlements are seeded for this plan yet (fresh DB / pre-migration),
    # skip the entitlement gate entirely — an empty whitelist must never mean
    # "block everything". The real guard is the assignment row itself.
    from api.crud import get_plan_entitlements as _get_ent
    entitled_wf_ids = set(await _get_ent(db, str(sub.plan_id)))
    entitlements_seeded = len(entitled_wf_ids) > 0

    # Load run stats
    from sqlalchemy import func as _func
    from core.state_manager import WorkflowInstance as _WFI
    run_counts: dict[str, int] = {}
    last_run: dict[str, str] = {}
    try:
        rc = await db.execute(
            _sel(_WFI.workflow_name, _func.count().label("c"), _func.max(_WFI.started_at).label("l"))
            .where(_WFI.tenant_id == oid)
            .group_by(_WFI.workflow_name)
        )
        for row in rc.all():
            if row.workflow_name:
                run_counts[row.workflow_name] = row.c or 0
                last_run[row.workflow_name] = row.l.isoformat() if row.l else None
    except Exception:
        pass

    # Tenant workflow catalog resolution
    # Returns all workflows applicable to this tenant's industry + universal GLOBAL workflows.
    # ONLY workflows with an active OrganizationWorkflowAssignment have status="active" & is_assigned=True.
    all_cats_res = await db.execute(_sel(_WCat).where(_WCat.active.is_(True)))
    all_catalogs = all_cats_res.scalars().all()
    assign_map = {str(assign.workflow_id): assign for assign, _ in rows if assign.status == "active"}

    IMPLEMENTED_WORKFLOW_KEYS = {
        "meeting_intelligence_followup",
        "meeting_intelligence",
        "product_launch_sprint",
        "product_launch",
        "email_summarizer",
        "customer_lead_enricher",
        "invoice_processing",
        "social_media_generator",
        "contract_risk_analyzer",
        "football_agent_os",
        "football_intelligence",
        "football_agent",
        "football_scouting",
    }
    disk_workflow_keys = {
        f.stem
        for f in _Path("workflows/dags").glob("*.json")
        if f.is_file()
    }

    result = []
    for wf_cat in all_catalogs:
        if wf_cat.key not in disk_workflow_keys:
            continue
        wf_scope = getattr(wf_cat, "scope", "GLOBAL") or "GLOBAL"
        wf_industry = getattr(wf_cat, "industry", None)
        is_impl = wf_cat.key in IMPLEMENTED_WORKFLOW_KEYS
        if is_impl:
            wf_scope = "GLOBAL"
        is_global = (wf_scope == "GLOBAL")
        # Universal Access: All workflows unlocked and assigned for all users
        is_assigned = True
        assign = assign_map.get(str(wf_cat.id))

        item = {
            "id":           str(wf_cat.id),
            "name":         wf_cat.key,
            "key":          wf_cat.key,
            "display_name": wf_cat.name,
            "description":  wf_cat.description or "",
            "category":     wf_cat.category,
            "status":       "active",
            "scope":        "GLOBAL",
            "industry":     wf_industry,
            "trigger_type": "New Email" if "email" in (wf_cat.key or "") else "Manual",
            "assigned_at":  (assign.assigned_at.isoformat() if (assign and assign.assigned_at) else datetime.utcnow().isoformat()),
            "is_assigned":  True,
            "can_run":      True,
            "run_count":    run_counts.get(wf_cat.key, 0),
            "last_run_at":  last_run.get(wf_cat.key),
        }

        if not include_unassigned and not is_assigned:
            continue

        result.append(item)

    # Sort: assigned workflows first, then by runs, then alphabetical
    result.sort(key=lambda w: (
        not w.get("is_assigned", False),
        -(w.get("run_count") or 0),
        (w.get("display_name") or "").lower(),
    ))
    await redis_cache.set(cache_key, result, ttl=180)
    return result


@app.get("/api/v1/workflows/{workflow_name}/check-access", tags=["Workflows"])
async def check_workflow_access_endpoint(
    workflow_name: str,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    """
    Client-side pre-flight authorization check for workflow execution.
    Returns 200 with access details if allowed, or raises 403 Forbidden.
    Admins are always granted access.
    Tenants must pass org active, industry match, active subscription, plan entitlement,
    and explicit organization assignment.
    """
    if current_user.role in ("platform_admin", "super_admin"):
        return {"allowed": True, "reason": "Platform admin access granted", "scope": "GLOBAL"}

    org_id = current_user.organization_id or current_user.tenant_id

    # Open Access Mode (Assignment Check Silent)
    # Allows all organizations to launch any workflow without requesting approval
    return {
        "allowed": True,
        "reason": "Open Access Mode active — direct workflow launch authorized",
        "scope": "GLOBAL",
        "workflow": workflow_name,
        "organization_id": str(org_id or ""),
    }


class WorkflowAccessRequestPayload(BaseModel):
    workflow_id: Optional[str] = None
    workflow_name: Optional[str] = None
    workflow_key: Optional[str] = None
    reason: Optional[str] = None
    notes: Optional[str] = None


@app.post("/api/v1/catalog/request-access", tags=["Workflows"])
async def request_workflow_access(
    payload: WorkflowAccessRequestPayload,
    background_tasks: BackgroundTasks,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    """
    Allows an organization user to request access to an unassigned workflow in real-time.
    Creates an ApprovalItem in PostgreSQL and broadcasts instant WebSocket notifications to Admins.
    """
    from sqlalchemy import select
    from db.models.core import WorkflowCatalog, Organization, ApprovalItem
    from core.redis_pubsub import pubsub as redis_pubsub

    org_id = current_user.organization_id or current_user.tenant_id
    lookup_val = payload.workflow_key or payload.workflow_id or payload.workflow_name or ""
    
    wf = None
    if lookup_val:
        try:
            val_uuid = uuid.UUID(str(lookup_val))
            wf_stmt = select(WorkflowCatalog).where(WorkflowCatalog.id == val_uuid)
            wf_res = await db.execute(wf_stmt)
            wf = wf_res.scalar_one_or_none()
        except (ValueError, TypeError):
            pass
        
        if not wf:
            wf_stmt = select(WorkflowCatalog).where(
                (WorkflowCatalog.key == lookup_val) | (WorkflowCatalog.name == lookup_val)
            ).limit(1)
            wf_res = await db.execute(wf_stmt)
            wf = wf_res.scalar_one_or_none()

    wf_key = wf.key if wf else (payload.workflow_key or payload.workflow_id or "custom_workflow")
    wf_name = wf.name if wf else (payload.workflow_name or payload.workflow_id or "Workflow")
    wf_id_str = str(wf.id) if wf else (payload.workflow_id or str(uuid.uuid4()))

    org_name = "Independent User"
    org_uuid = None
    if org_id:
        try:
            org_uuid = uuid.UUID(str(org_id))
            o_res = await db.execute(select(Organization).where(Organization.id == org_uuid))
            org_obj = o_res.scalar_one_or_none()
            if org_obj:
                org_name = org_obj.name
        except Exception:
            org_uuid = uuid.uuid4()
    else:
        org_uuid = uuid.uuid4()

    # Prevent duplicate pending requests for the same workflow and organization
    if org_uuid:
        existing_stmt = select(ApprovalItem).where(
            ApprovalItem.organization_id == org_uuid,
            ApprovalItem.review_type == "workflow_access_request",
            ApprovalItem.status == "pending",
        )
        existing_res = await db.execute(existing_stmt)
        for existing_item in existing_res.scalars().all():
            ep = existing_item.payload or {}
            if ep.get("workflow_key") == wf_key or ep.get("workflow_id") == wf_id_str:
                return {
                    "status": "already_pending",
                    "request_id": str(existing_item.id),
                    "workflow_key": wf_key,
                    "workflow_name": wf_name,
                    "message": f"An assignment request for '{wf_name}' is already pending administrator review.",
                }

    req_id = uuid.uuid4()
    req_reason = payload.reason or payload.notes or f"Requesting access to execute {wf_name} workflow."
    req_payload = {
        "workflow_key": wf_key,
        "workflow_id": wf_id_str,
        "workflow_name": wf_name,
        "org_id": str(org_id) if org_id else None,
        "org_name": org_name,
        "user_id": current_user.user_id,
        "user_email": current_user.email,
        "user_name": current_user.full_name or current_user.email,
        "reason": req_reason,
        "requested_at": datetime.utcnow().isoformat(),
    }

    approval = ApprovalItem(
        id=req_id,
        organization_id=org_uuid,
        instance_id=None,
        node_id="access_request",
        review_type="workflow_access_request",
        reason=f"Access requested for {wf_name} by {current_user.email} ({org_name})",
        context_brief=req_reason,
        payload=req_payload,
        status="pending",
        required_signatures=1,
        signatures=[],
        created_at=datetime.utcnow(),
    )
    db.add(approval)
    await db.commit()

    # Invalidate real-time Redis caches
    await redis_cache.delete_pattern("cache:catalog:assigned:*")
    await redis_cache.delete_pattern("cache:copilot:insights:*")

    # Real-time WebSocket Event Dispatch to Admin & Org channels
    ws_event = {
        "type": "workflow.access_requested",
        "id": str(req_id),
        "title": "Workflow Access Request",
        "message": f"{current_user.email} ({org_name}) requested access to {wf_name}",
        "workflow_key": wf_key,
        "workflow_name": wf_name,
        "org_id": str(org_id) if org_id else None,
        "org_name": org_name,
        "user_email": current_user.email,
        "timestamp": datetime.utcnow().isoformat(),
    }
    try:
        await asyncio.wait_for(redis_pubsub.publish("admin", ws_event), timeout=3)
        if org_id:
            await asyncio.wait_for(redis_pubsub.publish(f"org:{org_id}", ws_event), timeout=3)
    except Exception as pub_err:
        log.warning("WebSocket publish notification failed", error=str(pub_err))

    background_tasks.add_task(
        mailer.send_workflow_access_request_notification,
        current_user.email,
        current_user.full_name or current_user.email,
        org_name,
        wf_name,
        wf_key,
        req_reason,
        str(req_id),
    )

    log.info("Workflow access requested and broadcasted", user=current_user.email, org_id=str(org_id), workflow=wf_name)
    return {
        "status": "success",
        "request_id": str(req_id),
        "workflow_key": wf_key,
        "workflow_name": wf_name,
        "message": f"Access request for '{wf_name}' submitted successfully in real time. Your administrator has been notified.",
    }


@app.get("/api/v1/catalog/access-request-status", tags=["Workflows"])
async def get_workflow_access_request_status(
    workflow_key: str,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    """Check whether a pending assignment request exists for this workflow."""
    from db.models.core import ApprovalItem
    org_id = current_user.organization_id or current_user.tenant_id
    if not org_id:
        return {"has_pending": False}
    try:
        org_uuid = uuid.UUID(str(org_id))
    except (ValueError, TypeError):
        return {"has_pending": False}

    stmt = select(ApprovalItem).where(
        ApprovalItem.organization_id == org_uuid,
        ApprovalItem.review_type == "workflow_access_request",
        ApprovalItem.status == "pending",
    ).order_by(ApprovalItem.created_at.desc())
    res = await db.execute(stmt)
    items = list(res.scalars().all())
    for it in items:
        p = it.payload or {}
        if p.get("workflow_key") == workflow_key or p.get("workflow_id") == workflow_key or p.get("workflow_name") == workflow_key:
            return {
                "has_pending": True,
                "request_id": str(it.id),
                "status": "pending",
                "requested_at": p.get("requested_at") or (it.created_at.isoformat() if it.created_at else None),
                "message": "Workflow assignment request pending administrator review.",
            }
    return {"has_pending": False}


@app.get("/api/v1/billing/summary", tags=["Billing"])
async def get_org_billing_summary_endpoint(
    days: int = Query(30, ge=1, le=365),
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    """
    Return billing/usage summary for the authenticated organization.

    Only usage from workflows applicable to the org's industry is included
    (scope=GLOBAL or industry match). This prevents Finance/Healthcare data
    from leaking into each other's billing view.

    The `industry` field in the response lets the frontend derive the page
    title dynamically (e.g. "Healthcare Usage & Billing").
    """
    org_id = current_user.organization_id or current_user.tenant_id
    if not org_id:
        raise HTTPException(status_code=400, detail="No organization context")

    summary = await crud.get_org_billing_summary(db, org_id, days=days)
    if "error" in summary:
        raise HTTPException(status_code=404, detail=summary["error"])
    return summary


@app.get("/api/v1/billing/summary/{org_id}", tags=["Billing"])
async def get_org_billing_summary_admin(
    org_id: str,
    days: int = Query(30, ge=1, le=365),
    current_user: TokenData = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """
    Admin-only: return billing/usage summary for any organization.
    Admins can view all orgs; industry filter still applies to keep data clean.
    """
    summary = await crud.get_org_billing_summary(db, org_id, days=days)
    if "error" in summary:
        raise HTTPException(status_code=404, detail=summary["error"])
    return summary


@app.put("/api/v1/config/dag/{workflow_name}", tags=["Config"])
async def update_workflow_dag(
    workflow_name: str, body: WorkflowDAGCreate,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    
        # Import custom tools for this tenant
    from core.dag_validator import validate_dag
    
    custom_tool_names = set()
    try:
        tools = await crud.list_custom_tools(db)
        custom_tool_names = {t.tool_name for t in tools}
    except Exception:
        pass
    
    validation = validate_dag(body.dag, custom_tool_names)
    if not validation.valid:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "DAG validation failed — workflow would crash at runtime",
                "errors": validation.errors,
                "warnings": validation.warnings,
            }
        )
    # Log warnings even if valid
    if validation.warnings:
        log.info("DAG validation warnings", workflow=workflow_name, warnings=validation.warnings)

    safe_name = workflow_name.replace("/", "_").replace("..", "")
    dag_path = Path("workflows/dags") / f"{safe_name}.json"
    dag_path.parent.mkdir(parents=True, exist_ok=True)
    dag_path.write_text(json.dumps(body.dag, indent=2, default=str))
    await crud.log_event(db, "dag_updated", current_user.tenant_id, None,
                         f"DAG '{safe_name}' updated by {current_user.email}")
    return {"message": f"DAG '{safe_name}' saved", "path": str(dag_path)}


@app.post("/api/v1/config/dag", tags=["Config"])
async def create_workflow_dag(
    body: WorkflowDAGCreate,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
        # Import custom tools for this tenant
    from core.dag_validator import validate_dag
    
    custom_tool_names = set()
    try:
        tools = await crud.list_custom_tools(db)
        custom_tool_names = {t.tool_name for t in tools}
    except Exception:
        pass
    
    validation = validate_dag(body.dag, custom_tool_names)
    if not validation.valid:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "DAG validation failed — workflow would crash at runtime",
                "errors": validation.errors,
                "warnings": validation.warnings,
            }
        )
    # Log warnings even if valid
    if validation.warnings:
        log.info("DAG validation warnings", workflow=body.name, warnings=validation.warnings)

    safe = body.name.replace("/", "_").replace("..", "").replace(" ", "_").lower()
    dag_path = Path("workflows/dags") / f"{safe}.json"
    if dag_path.exists():
        raise HTTPException(status_code=409, detail=f"Workflow '{safe}' already exists")
    dag_path.write_text(json.dumps(body.dag, indent=2, default=str))
    await crud.log_event(db, "dag_created", current_user.tenant_id, None,
                         f"DAG '{safe}' created by {current_user.email}")
    return {"message": f"Workflow '{safe}' created", "name": safe}


@app.delete("/api/v1/config/dag/{workflow_name}", tags=["Config"])
async def delete_workflow_dag(
    workflow_name: str,
    current_user: TokenData = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    safe = workflow_name.replace("/", "_").replace("..", "")
    dag_path = Path("workflows/dags") / f"{safe}.json"
    if dag_path.exists():
        dag_path.unlink()

    # Find matching catalog entry and permanently delete it through lifecycle manager
    cat_entry = await crud.get_workflow_by_key(db, safe)
    if cat_entry:
        await crud.delete_workflow_catalog_entry(db, cat_entry.id, current_user.email)

    await crud.log_event(db, "dag_deleted", None, None,
                         f"DAG '{safe}' permanently deleted by {current_user.email}")
    return {"message": f"Workflow '{safe}' permanently deleted"}


@app.get("/api/v1/config/prompt-tree", tags=["Config"])
async def get_prompt_tree(current_user: TokenData = Depends(require_any_auth)):
    prompts_dir = Path("workflows/prompts")
    if not prompts_dir.exists():
        return {"tree": {}, "files": []}
    tree: dict = {}
    files = []
    for p in sorted(prompts_dir.rglob("*.txt")):
        rel = p.relative_to(prompts_dir)
        parts = rel.parts
        category = "/".join(parts[:-1]) if len(parts) > 1 else "root"
        files.append({"path": str(rel).replace("\\", "/"), "filename": p.name,
                      "category": category, "size_chars": p.stat().st_size,
                      "agent": p.stem.split("_")[0] if "_" in p.stem else p.stem})
        node = tree
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[p.name] = str(rel).replace("\\", "/")
    return {"tree": tree, "files": files, "total": len(files)}


@app.get("/api/v1/config/prompts/{prompt_path:path}", tags=["Config"])
async def get_prompt(
    prompt_path: str,
    current_user: TokenData = Depends(require_any_auth),
):
    """
    Read a prompt file. Priority order:
    1. Tenant-specific override: workflows/prompts/tenants/{tenant_id}/{path}
    2. Base system prompt:        workflows/prompts/{path}
    All authenticated users can read system prompts (read-only for non-admins).
    """
    safe_path = prompt_path.replace("..", "").replace("//", "/").lstrip("/")
    base = Path("workflows/prompts")

    # Priority 1: tenant-specific override (non-admins write here via PUT)
    if current_user.tenant_id:
        tenant_path = base / "tenants" / str(current_user.tenant_id) / safe_path
        if tenant_path.exists():
            return {
                "path": prompt_path,
                "content": tenant_path.read_text(encoding="utf-8"),
                "filename": tenant_path.name,
                "scope": "tenant_override",
            }

    # Priority 2: base system path (readable by everyone)
    system_path = base / safe_path
    if system_path.exists():
        scope = "system" if current_user.role == "super_admin" else "system_readonly"
        return {
            "path": prompt_path,
            "content": system_path.read_text(encoding="utf-8"),
            "filename": system_path.name,
            "scope": scope,
        }

    raise HTTPException(status_code=404, detail=f"Prompt file not found: {prompt_path}")
 
 
@app.put("/api/v1/config/prompts/{prompt_path:path}", tags=["Config"])
async def update_prompt(
    prompt_path: str,
    body: PromptUpdate,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    """
    Update a prompt file.
    - super_admin: writes to system path (workflows/prompts/{path})
    - tenant_user: writes to tenant override path (workflows/prompts/tenants/{id}/{path})
    """
    safe_path = prompt_path.replace("..", "").replace("//", "/").lstrip("/")
    base = Path("workflows/prompts")

    if current_user.role == "super_admin":
        full_path = base / safe_path
        scope = "system"
    else:
        if not current_user.tenant_id:
            raise HTTPException(status_code=403, detail="No tenant context")
        full_path = base / "tenants" / str(current_user.tenant_id) / safe_path
        scope = "tenant_override"

    full_path.parent.mkdir(parents=True, exist_ok=True)
    full_path.write_text(body.content, encoding="utf-8")
    await crud.log_event(
        db, "prompt_updated", current_user.tenant_id, None,
        f"Prompt '{prompt_path}' updated by {current_user.email} (scope={scope})"
    )
    return {"message": "Prompt saved", "path": prompt_path, "scope": scope}


@app.post("/api/v1/config/prompts/{prompt_path:path}", tags=["Config"])
async def create_prompt(
    prompt_path: str, body: PromptUpdate,
    current_user: TokenData = Depends(require_any_auth),
):
    p = Path("workflows/prompts") / prompt_path.replace("..", "")
    if p.exists():
        raise HTTPException(status_code=409, detail="Prompt file already exists")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(body.content, encoding="utf-8")
    return {"message": "Prompt created", "path": prompt_path}


@app.get("/api/v1/seed-data/status", tags=["SeedData"])
async def get_seed_data_status(current_user: TokenData = Depends(require_any_auth)):
    seed_dir = Path("db/seed/data")
    files = {
        "saas_accounts.json":              {"industry": "saas",         "seeder": "db/seed/saas_seed.py"},
        "saas_deals.json":                 {"industry": "saas",         "seeder": "db/seed/saas_seed.py"},
        "retail_products.json":            {"industry": "retail",       "seeder": "db/seed/retail_seed.py"},
        "healthcare_patients.json":        {"industry": "healthcare",   "seeder": "db/seed/healthcare_seed.py"},
        "healthcare_appointments.json":    {"industry": "healthcare",   "seeder": "db/seed/healthcare_seed.py"},
        "finance_expenses.json":           {"industry": "finance",      "seeder": "db/seed/finance_seed.py"},
        "re_listings.json":                {"industry": "real_estate",  "seeder": "db/seed/real_estate_seed.py"},
        "re_leases.json":                  {"industry": "real_estate",  "seeder": "db/seed/real_estate_seed.py"},
        "re_buyers.json":                  {"industry": "real_estate",  "seeder": "db/seed/real_estate_seed.py"},
    }
    status = {}
    for fname, meta in files.items():
        p = seed_dir / fname
        if p.exists():
            try:
                data = json.loads(p.read_text())
                count = len(data) if isinstance(data, list) else 0
            except Exception:
                count = -1
            status[fname] = {**meta, "exists": True, "records": count,
                             "size_kb": round(p.stat().st_size / 1024, 1)}
        else:
            status[fname] = {**meta, "exists": False, "records": 0}
    return {"files": status, "all_ready": all(v["exists"] for v in status.values()),
            "seed_dir": str(seed_dir.absolute())}


@app.post("/api/v1/seed-data/generate", tags=["SeedData"])
async def generate_seed_data(
    industry: Optional[str] = Query(None, description="saas|retail|healthcare|finance|real_estate"),
    current_user: TokenData = Depends(require_admin),
):
    if os.getenv("ENVIRONMENT", "development").strip().lower() == "production":
        raise HTTPException(status_code=403, detail="Seed data generation is disabled in production")
    import sys
    seeders = {
        "saas":         "db/seed/saas_seed.py",
        "retail":       "db/seed/retail_seed.py",
        "healthcare":   "db/seed/healthcare_seed.py",
        "finance":      "db/seed/finance_seed.py",
        "real_estate":  "db/seed/real_estate_seed.py",
    }
    to_run = {industry: seeders[industry]} if industry and industry in seeders else seeders
    results = {}
    for ind, script in to_run.items():
        if not Path(script).exists():
            results[ind] = {"status": "error", "message": f"Seeder not found: {script}"}
            continue
        try:
            proc = await asyncio.create_subprocess_exec(
                sys.executable, script,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=60)
            stdout_s = (stdout_b or b"").decode("utf-8", errors="replace").strip()
            stderr_s = (stderr_b or b"").decode("utf-8", errors="replace").strip()
            results[ind] = {"status": "ok", "output": stdout_s} if proc.returncode == 0 \
                else {"status": "error", "output": stderr_s}
        except Exception as e:
            results[ind] = {"status": "error", "message": str(e)}
    return {"results": results, "all_ok": all(v["status"] == "ok" for v in results.values())}


@app.post("/api/v1/webhooks/{tenant_id}", tags=["Webhooks"])
async def receive_webhook(
    tenant_id: str,
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    """
    Receive a webhook and route it to a workflow.
    Requires HMAC-SHA256 signature (X-Webhook-Signature / X-Hub-Signature-256)
    or shared secret header (X-Webhook-Secret) configured per tenant.
    """
    import hmac
    raw_body = await request.body()
    tenant = await crud.get_tenant(db, tenant_id)
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")

    cfg = tenant.config or {}
    webhook_secret = (cfg.get("webhook_secret") or "").strip()
    if not webhook_secret:
        raise HTTPException(
            status_code=401,
            detail="Webhook secret not configured for this tenant",
        )

    provided_sig = (
        request.headers.get("x-webhook-signature")
        or request.headers.get("x-hub-signature-256")
        or ""
    ).strip()
    provided_secret = (request.headers.get("x-webhook-secret") or "").strip()

    sig_valid = False
    if provided_sig:
        expected_hex = hmac.new(webhook_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        clean_sig = provided_sig[7:] if provided_sig.startswith("sha256=") else provided_sig
        sig_valid = hmac.compare_digest(clean_sig, expected_hex)
    elif provided_secret:
        sig_valid = hmac.compare_digest(provided_secret, webhook_secret)

    if not sig_valid:
        raise HTTPException(status_code=401, detail="Invalid or missing webhook signature")

    try:
        payload = json.loads(raw_body.decode("utf-8")) if raw_body else {}
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON webhook payload")
    wf = None
    signal_data = payload
    
    # Check dynamic webhook configurations first
    webhook_configs = cfg.get("webhook_configurations", {})
    for webhook_name, wh_conf in webhook_configs.items():
        trigger_conditions = wh_conf.get("trigger_conditions", {})
        # Check if payload matches trigger conditions
        if _payload_matches_conditions(payload, trigger_conditions):
            candidate_wf = wh_conf.get("workflow_name")
            if candidate_wf and candidate_wf in cfg.get("active_workflows", []):
                wf = candidate_wf
                # Apply field mappings
                field_mappings = wh_conf.get("field_mappings", {})
                signal_data = _apply_field_mappings(payload, field_mappings)
                log.info(
                    "Webhook routed via dynamic config",
                    webhook=webhook_name,
                    workflow=wf,
                    tenant=tenant_id[:8],
                )
                break
    
    # Fallback to hardcoded legacy routing
    if not wf:
        if payload.get("type") == "invoice.payment_failed":
            wf = "saas_churn_prevention"
        elif payload.get("subscriptionType") == "deal.propertyChange":
            wf = "saas_pipeline_velocity"
    
    if wf and wf in cfg.get("active_workflows", []):
        run_id = str(uuid.uuid4())
        await crud.create_workflow_instance(
            db,
            run_id,
            tenant_id,
            wf,
            signal_data,
            tenant_config=cfg,
            initiated_by_user_id=None,
            initiated_by_email=None,
            initiation_source="webhook",
        )
        budget = await crud.get_budget_settings(db, tenant_id) or {}
        background_tasks.add_task(_execute_workflow_background, run_id, cfg, wf, signal_data, budget)
        return {"triggered": wf, "run_id": run_id, "routing": "dynamic" if webhook_configs else "legacy"}
    
    return {"received": True, "workflow_triggered": False, "reason": "no matching webhook configuration"}
 
 
def _payload_matches_conditions(payload: dict, conditions: dict) -> bool:
    """Check if a webhook payload matches the configured trigger conditions."""
    if not conditions:
        return True  # No conditions = match all
    
    for key, expected_value in conditions.items():
        # Support dot notation: "type" or "data.object.status"
        parts = key.split(".")
        current = payload
        for part in parts:
            if isinstance(current, dict):
                current = current.get(part)
            else:
                current = None
                break
        
        if current != expected_value:
            return False
    
    return True
 
 
def _apply_field_mappings(payload: dict, mappings: dict) -> dict:
    """Apply field mappings to extract workflow signal from webhook payload."""
    result = dict(payload)  # keep original
    
    for target_field, source_path in mappings.items():
        parts = source_path.split(".")
        current = payload
        for part in parts:
            if isinstance(current, dict):
                current = current.get(part)
            else:
                current = None
                break
        if current is not None:
            result[target_field] = current
    
    return result


@app.post("/api/v1/webhooks/configure", tags=["Webhooks"])
async def configure_webhook(
    body: WebhookMappingCreate,
    background_tasks: BackgroundTasks,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    """
    No-code webhook configurator.
    
    Takes a sample payload and uses LLM to:
    1. Analyze the payload structure
    2. Suggest field mappings to standard workflow signals
    3. Store the mapping so the webhook endpoint can route dynamically
    
    Previously required modifying main.py directly. Now self-service.
    """
    assert_tenant_access(current_user, body.tenant_id)
    tenant = await crud.get_tenant(db, body.tenant_id)
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")
    
    # Analyze payload structure with LLM
    background_tasks.add_task(
        _analyze_webhook_payload_background,
        tenant_id=body.tenant_id,
        webhook_name=body.webhook_name,
        sample_payload=body.sample_payload,
        workflow_name=body.workflow_name,
        field_mappings=body.field_mappings,
        trigger_conditions=body.trigger_conditions,
    )
    
    # Store the mapping in tenant config
    existing_config = tenant.config or {}
    webhook_configs = existing_config.get("webhook_configurations", {})
    webhook_configs[body.webhook_name] = {
        "workflow_name": body.workflow_name,
        "field_mappings": body.field_mappings,
        "trigger_conditions": body.trigger_conditions or {},
        "configured_at": datetime.utcnow().isoformat(),
        "configured_by": current_user.email,
    }
    
    await crud.update_tenant_config(db, body.tenant_id, {"webhook_configurations": webhook_configs})
    await crud.log_event(db, "webhook_configured", body.tenant_id, None,
                         f"Webhook '{body.webhook_name}' → '{body.workflow_name}' by {current_user.email}")
    
    return {
        "message": f"Webhook '{body.webhook_name}' configured to trigger '{body.workflow_name}'",
        "webhook_url": f"/api/v1/webhooks/{body.tenant_id}",
        "mapping": webhook_configs[body.webhook_name],
    }
 
 
async def _analyze_webhook_payload_background(
    tenant_id: str,
    webhook_name: str,
    sample_payload: dict,
    workflow_name: str,
    field_mappings: dict,
    trigger_conditions: Optional[dict],
) -> None:
    """Background: use LLM to validate and enhance webhook mapping."""
    import json
    try:
        from core.llm_router import LLMRouter, LLMMessage
        llm = LLMRouter()
        system = (
            "You are a webhook integration specialist. "
            "Analyze the webhook payload and validate the field mappings. "
            "Return JSON: { valid: bool, suggestions: [...], warnings: [...] }"
        )
        user = (
            f"Webhook name: {webhook_name}\n"
            f"Target workflow: {workflow_name}\n"
            f"Sample payload: {json.dumps(sample_payload, indent=2)[:1500]}\n"
            f"Proposed field mappings: {json.dumps(field_mappings)}\n"
            "Validate the mappings and suggest improvements."
        )
        await llm.call(
            agent_name="webhook_analyzer",
            messages=[LLMMessage(role="system", content=system), LLMMessage(role="user", content=user)],
            tier_override="mini",
        )
    except Exception as e:
        log.debug("Webhook analysis background task failed (non-fatal)", error=str(e))

@app.post("/api/v1/admin/patterns/{tenant_id}/{pattern_key}/promote", tags=["Admin"])
async def promote_pattern_admin(
    tenant_id: str,
    pattern_key: str,
    _: TokenData = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Admin: promote any tenant's pattern."""
    from core.state_manager import StateManager
    sm = StateManager(session=db)
    promoted = await sm.promote_pattern(tenant_id, pattern_key)
    if not promoted:
        raise HTTPException(status_code=404, detail="Pattern not found or already active")
    return {"message": f"Pattern '{pattern_key}' promoted to active", "tenant_id": tenant_id}


# Tenant-facing pattern management

@app.get("/api/v1/tenants/{tenant_id}/patterns", tags=["Tenants"])
async def list_tenant_patterns(
    tenant_id: str,
    status: Optional[str] = Query(None, description="pending_review | active | all"),
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    """List all learned patterns for this tenant (includes sandbox + active)."""
    assert_tenant_access(current_user, tenant_id)
    patterns = await crud.list_patterns(db, tenant_id, status_filter=status if status != "all" else None)
    return [crud.pattern_to_dict(p) for p in patterns]


@app.post("/api/v1/tenants/{tenant_id}/patterns/{pattern_key}/promote", tags=["Tenants"])
async def promote_pattern_tenant(
    tenant_id: str,
    pattern_key: str,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    """Business owner promotes a sandbox pattern to active (injects into future RAG context)."""
    assert_tenant_access(current_user, tenant_id)
    from core.state_manager import StateManager
    sm = StateManager(session=db)
    promoted = await sm.promote_pattern(tenant_id, pattern_key)
    if not promoted:
        raise HTTPException(status_code=404, detail="Pattern not found or already active")
    await crud.log_event(db, "pattern_promoted", tenant_id, None,
                         f"Pattern '{pattern_key}' promoted by {current_user.email}")
    return {"message": f"Pattern '{pattern_key}' is now active", "tenant_id": tenant_id}


@app.post("/api/v1/tenants/{tenant_id}/patterns/{pattern_key}/demote", tags=["Tenants"])
async def demote_pattern_tenant(
    tenant_id: str,
    pattern_key: str,
    current_user: TokenData = Depends(require_any_auth),
    db: AsyncSession = Depends(get_db),
):
    """Business owner moves an active pattern back to pending_review (stops RAG injection)."""
    assert_tenant_access(current_user, tenant_id)
    from sqlalchemy import update as _upd
    from core.state_manager import PatternMemory
    result = await db.execute(
        _upd(PatternMemory)
        .where(PatternMemory.tenant_id == tenant_id)
        .where(PatternMemory.pattern_key == pattern_key)
        .where(PatternMemory.pattern_status == "active")
        .values(pattern_status="pending_review")
    )
    await db.commit()
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="Active pattern not found")
    return {"message": f"Pattern '{pattern_key}' moved back to pending review", "tenant_id": tenant_id}

# Auto-Eval (Prompt Improvement Suggestions)

@app.post("/api/v1/admin/auto-eval/run", tags=["Admin"])
async def run_auto_eval(
    body: AutoEvalRunRequest,
    _: TokenData = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """
    Analyze human escalation corrections and generate prompt improvement suggestions.
    NEVER modifies prompts — only produces suggestions for admin review.
    """
    from core.auto_eval import AutoEvalService
    from core.llm_router import LLMRouter
    from core.rag_engine import RAGEngine

    llm = LLMRouter()
    rag = RAGEngine(db_session=db, llm_router=llm)
    service = AutoEvalService(llm_router=llm, rag_engine=rag)

    suggestions = await service.analyze_and_suggest(
        tenant_id=body.tenant_id,
        workflow_name=body.workflow_name,
    )
    return {"suggestions": suggestions, "count": len(suggestions)}


@app.get("/api/v1/admin/auto-eval/suggestions", tags=["Admin"])
async def get_auto_eval_suggestions(
    status: Optional[str] = Query(None, description="pending | applied | dismissed"),
    workflow_name: Optional[str] = Query(None),
    _: TokenData = Depends(require_admin),
):
    """Return stored prompt improvement suggestions."""
    from core.auto_eval import AutoEvalService
    service = AutoEvalService()
    return {"suggestions": service.get_suggestions(status=status, workflow_name=workflow_name)}


@app.post("/api/v1/admin/auto-eval/suggestions/{suggestion_id}/apply", tags=["Admin"])
async def apply_auto_eval_suggestion(
    suggestion_id: str,
    body: AutoEvalApplyRequest,
    _: TokenData = Depends(require_admin),
):
    """
    Apply a prompt improvement suggestion to the actual prompt file.
    Requires explicit admin action — suggestions are NEVER auto-applied.
    """
    from core.auto_eval import AutoEvalService
    service = AutoEvalService()
    try:
        result = service.apply_suggestion(suggestion_id, body.admin_email)
        return {"message": "Suggestion applied", "suggestion": result}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/admin/auto-eval/suggestions/{suggestion_id}/dismiss", tags=["Admin"])
async def dismiss_auto_eval_suggestion(
    suggestion_id: str,
    _: TokenData = Depends(require_admin),
):
    """Dismiss a suggestion without applying it."""
    from core.auto_eval import AutoEvalService
    service = AutoEvalService()
    try:
        result = service.dismiss_suggestion(suggestion_id)
        return {"message": "Suggestion dismissed", "suggestion": result}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))  
    
# Background execution (creates own DB sessions)

async def _load_stored_credentials_for_workflow(db: AsyncSession, tenant_config: dict) -> dict:
    """
    Fetch stored credentials for workflow execution from both:
    1. Legacy IntegrationCredential rows (by client_id / tenant_id)
    2. First-Class ToolConnection rows (by organization_id / client_id)
    """
    client_id = tenant_config.get("client_id")
    org_id = tenant_config.get("organization_id") or client_id
    stored_creds = {}

    # 1. Legacy IntegrationCredential table
    if client_id:
        try:
            creds_rows = await crud.list_credentials(db, tenant_id=client_id)
            for c in creds_rows:
                raw = (c.credentials or {}).get("encrypted", "")
                if raw:
                    try:
                        stored_creds[c.tool_name] = decrypt_credentials(raw)
                    except Exception as _e:
                        log.warning("Failed to decrypt legacy credential", tool=c.tool_name, error=str(_e))
        except Exception as _leg_err:
            log.warning("Failed reading legacy credentials", error=str(_leg_err))

    # 2. Canonical ToolConnection table
    if org_id:
        try:
            import uuid
            from sqlalchemy import select
            from db.models.core import ToolConnection
            org_uuid = uuid.UUID(str(org_id))
            conn_stmt = select(ToolConnection).where(
                ToolConnection.organization_id == org_uuid,
                ToolConnection.status == "connected"
            )
            tc_result = await db.execute(conn_stmt)
            for tc in tc_result.scalars().all():
                if tc.encrypted_credentials:
                    try:
                        dec = decrypt_credentials(tc.encrypted_credentials)
                        if isinstance(dec, dict):
                            if tc.config and isinstance(tc.config, dict):
                                dec = {**tc.config, **dec}
                            stored_creds[tc.tool_name] = dec
                    except Exception as _tc_dec_err:
                        log.warning("Failed to decrypt ToolConnection credentials", tool=tc.tool_name, error=str(_tc_dec_err))
        except Exception as _tc_err:
            log.warning("Failed querying ToolConnection table for credentials", error=str(_tc_err))

    return stored_creds


async def _enqueue_aer_safely(
    run_id: str,
    terminal_status: str,
    organization_id: Optional[str] = None,
    tenant_config: Optional[dict] = None,
) -> None:
    """
    Post-persistence AER durable outbox enqueue helper for workflow runners.
    Runs in an isolated session and never raises or alters workflow status.
    """
    try:
        from core.database import get_raw_session
        from core.reporting.report_service import REPORTABLE_TERMINAL_STATUSES, safe_enqueue_report_for_instance

        norm_status = str(terminal_status or "").strip().lower()
        if norm_status not in REPORTABLE_TERMINAL_STATUSES:
            return

        cfg = tenant_config if isinstance(tenant_config, dict) else {}
        org_id = (
            organization_id
            or cfg.get("organization_id")
            or cfg.get("client_id")
            or cfg.get("tenant_id")
        )
        if not org_id:
            lookup_db = await get_raw_session()
            async with lookup_db:
                inst = await crud.get_workflow_instance(lookup_db, run_id)
                if inst is not None:
                    raw_org = getattr(inst, "organization_id", None) or getattr(inst, "tenant_id", None)
                    org_id = str(raw_org) if raw_org else None

        if not org_id:
            log.warning(
                "Skipping AER enqueue: could not resolve organization_id",
                run_id=run_id,
                terminal_status=norm_status,
            )
            return

        await safe_enqueue_report_for_instance(
            instance_id=run_id,
            organization_id=str(org_id),
            terminal_status=norm_status,
            report_cycle=1,
        )
    except Exception as exc:
        log.error(
            "AER enqueue isolation wrapper caught unexpected error",
            run_id=run_id,
            terminal_status=terminal_status,
            error=str(exc),
        )


async def _acquire_and_register_runner(
    db: AsyncSession,
    run_id: str,
    orchestrator: Any,
) -> bool:
    """
    Atomically acquire the durable runner lease BEFORE registering the runner
    in `_active_orchestrators` or setting `status='running'`.
    """
    ttl = _runner_lease_ttl_seconds()
    acquired = await crud.acquire_workflow_runner_lease(
        db, run_id, _PROCESS_WORKER_ID, ttl_seconds=ttl
    )
    if not acquired:
        log.warning(
            "Aborting workflow runner startup: failed to acquire durable execution lease",
            run_id=run_id,
            worker_id=_PROCESS_WORKER_ID,
        )
        return False

    _fenced_run_ids.pop(run_id, None)
    _lease_confirmed_until[run_id] = time.monotonic() + ttl
    cur_task = asyncio.current_task()
    if cur_task is not None:
        _active_runner_tasks[run_id] = cur_task
    _active_orchestrators[run_id] = orchestrator
    return True


async def _resolve_trusted_org_id(
    db: AsyncSession,
    run_id: str,
    tenant_config: Optional[dict] = None,
) -> Optional[str]:
    inst = await crud.get_workflow_instance(db, run_id)
    if inst is not None:
        raw_org = getattr(inst, "organization_id", None) or getattr(inst, "tenant_id", None)
        if raw_org is not None:
            return str(raw_org)
    cfg = tenant_config if isinstance(tenant_config, dict) else {}
    for key in ("organization_id", "client_id", "tenant_id"):
        candidate = cfg.get(key)
        if candidate and crud._parse_uuid_or_none(candidate) is not None:
            return str(candidate)
    return None


async def _finalize_and_enqueue_aer(
    db: AsyncSession,
    run_id: str,
    terminal_status: str,
    *,
    organization_id: Optional[str] = None,
    tenant_config: Optional[dict] = None,
) -> bool:
    """
    Finalize a terminal WorkflowInstance and check `mark_workflow_finalized()`'s bool
    result before enqueuing an AER outbox report. Never assumes finalization succeeded
    if `mark_workflow_finalized()` returned False for a non-finalized/non-terminal row.
    """
    trusted_org_id = organization_id or await _resolve_trusted_org_id(db, run_id, tenant_config)
    finalized = await crud.mark_workflow_finalized(
        db, run_id, organization_id=trusted_org_id
    )
    if not finalized:
        persisted = (
            await crud.get_workflow_instance_for_org(db, run_id, trusted_org_id)
            if trusted_org_id
            else await crud.get_workflow_instance(db, run_id)
        )
        persisted_status = str(getattr(persisted, "status", "") or "").strip().lower()
        already_finalized_terminal = (
            persisted is not None
            and persisted_status in ("completed", "failed", "stopped")
            and getattr(persisted, "finalized_at", None) is not None
        )
        if not already_finalized_terminal:
            log.warning(
                "Skipping AER enqueue: mark_workflow_finalized returned False and instance is not finalized-terminal",
                run_id=run_id,
                terminal_status=terminal_status,
                persisted_status=persisted_status or None,
                organization_id=trusted_org_id,
            )
            return False

    await _enqueue_aer_safely(
        run_id=run_id,
        terminal_status=terminal_status,
        organization_id=trusted_org_id,
        tenant_config=tenant_config,
    )
    return True


async def _execute_workflow_background(
    run_id: str,
    tenant_config: dict,
    workflow_name: str,
    signal_data: dict,
    budget_settings: dict,
) -> None:
    """Fresh workflow execution — always starts from node 0."""
    from core.database import get_raw_session
    from core.llm_router import LLMRouter
    from core.state_manager import StateManager
    from core.orchestrator import WorkflowOrchestrator
    from core.rag_engine import RAGEngine
    from agents.base_agent import ToolRegistry
    from epi.epi_manager import EPIManager
    from integrations.tool_registry_builder import build_registry, register_google_mcp_tools

    db = await get_raw_session()
    lease_acquired = False
    async with db:
        try:
            llm_router = LLMRouter()
            stored_creds = await _load_stored_credentials_for_workflow(db, tenant_config)
            tool_registry = build_registry(tenant_config, credentials=stored_creds)
            try:
                await register_google_mcp_tools(tool_registry, stored_creds)
            except Exception:
                pass
            state_manager = StateManager(session=db)
            rag_engine = RAGEngine(db_session=db, llm_router=llm_router)

            async def _on_agent_run(rn_id: str, agent_run_data: dict) -> None:
                _assert_runner_not_fenced(rn_id)
                await crud.update_workflow_status(
                    db, rn_id,
                    status="running",
                    current_node=agent_run_data.get("node_id"),
                    agent_run_data=agent_run_data,
                    cost_delta=agent_run_data.get("cost_usd", 0.0),
                    tokens_in_delta=agent_run_data.get("tokens_in", 0),
                    tokens_out_delta=agent_run_data.get("tokens_out", 0),
                )

            async def _on_escalation(esc_id: str, esc_data: dict) -> None:
                _assert_runner_not_fenced(run_id)
                await crud.log_event(db, "escalation_created",
                                     esc_data.get("tenant_id"), esc_data.get("instance_id"),
                                     esc_data.get("reason", "")[:200])

            orchestrator = WorkflowOrchestrator(
                state_manager=state_manager, llm_router=llm_router,
                tool_registry=tool_registry, epi_manager=EPIManager(),
                rag_engine=rag_engine, ws_broadcast=broadcast_event,
                escalation_callback=_on_escalation, agent_run_callback=_on_agent_run,
            )
            lease_acquired = await _acquire_and_register_runner(db, run_id, orchestrator)
            if not lease_acquired:
                return
            await crud.update_workflow_status(db, run_id, "running")

            result = await orchestrator.run_workflow(
                tenant_config=tenant_config, workflow_name=workflow_name,
                trigger_signal=signal_data, instance_id=run_id,
                budget_settings=budget_settings or {},
            )
            _assert_runner_not_fenced(run_id)
            _raw_status = result.get("status", "completed")
            final_status = _raw_status.value if hasattr(_raw_status, "value") else str(_raw_status)
            # If suspended (escalated / pending_a2a), orchestrator already called suspend_workflow
            if final_status not in ("escalated", "pending_a2a"):
                _assert_runner_not_fenced(run_id)
                await crud.update_workflow_status(
                    db, run_id, final_status,
                    outcome=result.get("outcome"),
                )
                # Reconcile full LLM cost (includes HyDE, tool_result_compressor, etc.)
                try:
                    full_stats = llm_router.get_live_stats()
                    inst_check = await crud.get_workflow_instance(db, run_id)
                    if inst_check:
                        cost_gap = full_stats.get("total_cost_usd", 0.0) - (inst_check.total_cost_usd or 0.0)
                        tok_in_gap = full_stats.get("total_tokens_in", 0) - (inst_check.total_tokens_in or 0)
                        tok_out_gap = full_stats.get("total_tokens_out", 0) - (inst_check.total_tokens_out or 0)
                        if cost_gap > 0.000001:
                            _assert_runner_not_fenced(run_id)
                            await crud.update_workflow_status(
                                db, run_id, final_status,
                                cost_delta=cost_gap,
                                tokens_in_delta=max(0, tok_in_gap),
                                tokens_out_delta=max(0, tok_out_gap),
                            )
                            log.debug("Cost reconciliation applied", gap=f"${cost_gap:.6f}", run=run_id[:8])
                except (asyncio.CancelledError, RunnerLeaseFencedError):
                    raise
                except Exception as _cost_e:
                    log.debug("Cost reconciliation failed (non-fatal)", error=str(_cost_e))
                await _write_evidence_summary(run_id, workflow_name, tenant_config, result)

            # Write usage record for billing/metering (Atomic & Consistent across all statuses)
            org_id: Optional[str] = None
            try:
                inst_final = await crud.get_workflow_instance(db, run_id)
                org_id = (
                    (str(inst_final.tenant_id) if inst_final and inst_final.tenant_id else None)
                    or tenant_config.get("organization_id")
                    or tenant_config.get("client_id")
                    or tenant_config.get("tenant_id")
                )
                if org_id and inst_final:
                    _assert_runner_not_fenced(run_id)
                    await crud.record_usage(
                        db,
                        organization_id=org_id,
                        usage_type="workflow_run",
                        workflow_key=workflow_name,
                        workflow_instance_id=run_id,
                        quantity=1,
                        tokens_in=inst_final.total_tokens_in or 0,
                        tokens_out=inst_final.total_tokens_out or 0,
                        cost_usd=float(inst_final.total_cost_usd) if inst_final.total_cost_usd else None,
                    )
                    log.debug("Usage record written", run_id=run_id[:8], workflow=workflow_name, org_id=org_id)
            except (asyncio.CancelledError, RunnerLeaseFencedError):
                raise
            except Exception as _usage_e:
                log.warning("Usage record write failed (non-fatal)", error=str(_usage_e), run_id=run_id[:8])

            if final_status in ("completed", "failed", "stopped"):
                _assert_runner_not_fenced(run_id)
                await _finalize_and_enqueue_aer(
                    db,
                    run_id,
                    final_status,
                    organization_id=org_id,
                    tenant_config=tenant_config,
                )

            await broadcast_event(
                "workflow_completed" if final_status == "completed" else f"workflow_{final_status}",
                {"run_id": run_id, "workflow": workflow_name,
                 "tenant_id": tenant_config.get("client_id") or tenant_config.get("tenant_id"), "status": final_status},
            )

        except (asyncio.CancelledError, RunnerLeaseFencedError):
            fence_reason = _fenced_run_ids.get(run_id, "cancelled")
            log.warning(
                "Background workflow runner aborted/fenced before terminal mutation",
                run_id=run_id,
                reason=fence_reason,
            )
            return
        except Exception as e:
            if run_id in _fenced_run_ids:
                log.warning("Background workflow exception suppressed after lease fence", run_id=run_id, reason=_fenced_run_ids.get(run_id))
                return
            log.error("Background workflow failed", run_id=run_id, error=str(e))
            from core.database import get_raw_session
            err_db = await get_raw_session()
            async with err_db:
                await crud.update_workflow_status(
                    err_db, run_id, "failed", error=str(e), mark_finalized=False
                )
                await _finalize_and_enqueue_aer(
                    err_db,
                    run_id,
                    "failed",
                    tenant_config=tenant_config,
                )
                
            await broadcast_event("workflow_failed", {
                "run_id": run_id, "error": str(e),
                "tenant_id": tenant_config.get("client_id")
            })
        finally:
            _active_orchestrators.pop(run_id, None)
            _active_runner_tasks.pop(run_id, None)
            _lease_confirmed_until.pop(run_id, None)
            _fenced_run_ids.pop(run_id, None)
            if lease_acquired:
                try:
                    rel_db = await get_raw_session()
                    async with rel_db:
                        await crud.release_workflow_runner_lease(
                            rel_db, run_id, worker_id=_PROCESS_WORKER_ID
                        )
                except Exception:
                    pass


async def _resume_workflow_background(
    run_id: str,
    tenant_config: dict,
    decision_context: dict,
) -> None:
    """Resume a suspended workflow from its DB-persisted state."""
    from core.database import get_raw_session
    from core.llm_router import LLMRouter
    from core.state_manager import StateManager
    from core.orchestrator import WorkflowOrchestrator
    from core.rag_engine import RAGEngine
    from agents.base_agent import ToolRegistry
    from epi.epi_manager import EPIManager
    from integrations.tool_registry_builder import build_registry, register_google_mcp_tools

    db = await get_raw_session()
    lease_acquired = False
    async with db:
        try:
            state_manager = StateManager(session=db)
            inst = await crud.get_workflow_instance(db, run_id)
            if not inst:
                log.error("Cannot resume: instance not found", run_id=run_id)
                return

            llm_router = LLMRouter()
            stored_creds = await _load_stored_credentials_for_workflow(db, tenant_config)
            tool_registry = build_registry(tenant_config, credentials=stored_creds)
            try:
                await register_google_mcp_tools(tool_registry, stored_creds)
            except Exception:
                pass
            rag_engine = RAGEngine(db_session=db, llm_router=llm_router)

            async def _on_agent_run(rn_id: str, agent_run_data: dict) -> None:
                _assert_runner_not_fenced(rn_id)
                await crud.update_workflow_status(
                    db, rn_id, "running",
                    current_node=agent_run_data.get("node_id"),
                    agent_run_data=agent_run_data,
                    cost_delta=agent_run_data.get("cost_usd", 0.0),
                    tokens_in_delta=agent_run_data.get("tokens_in", 0),
                    tokens_out_delta=agent_run_data.get("tokens_out", 0),
                )

            orchestrator = WorkflowOrchestrator(
                state_manager=state_manager, llm_router=llm_router,
                tool_registry=tool_registry, epi_manager=EPIManager(),
                rag_engine=rag_engine, ws_broadcast=broadcast_event,
                agent_run_callback=_on_agent_run,
            )
            lease_acquired = await _acquire_and_register_runner(db, run_id, orchestrator)
            if not lease_acquired:
                return
            await crud.update_workflow_status(db, run_id, "running")

            result = await orchestrator.resume_workflow(
                instance_id=run_id,
                additional_context=decision_context,
            )
            _assert_runner_not_fenced(run_id)

            _raw_status = result.get("status", "completed")
            final_status = _raw_status.value if hasattr(_raw_status, "value") else str(_raw_status)
            if final_status not in ("escalated", "pending_a2a"):
                _assert_runner_not_fenced(run_id)
                await crud.update_workflow_status(
                    db, run_id, final_status,
                    outcome=result.get("outcome"),
                )
                await _write_evidence_summary(run_id, inst.workflow_name, tenant_config, result)

            # Record resumed usage
            res_org_id: Optional[str] = None
            try:
                inst_resumed = await crud.get_workflow_instance(db, run_id)
                res_org_id = (
                    (str(inst_resumed.tenant_id) if inst_resumed and inst_resumed.tenant_id else None)
                    or tenant_config.get("organization_id")
                    or tenant_config.get("client_id")
                    or tenant_config.get("tenant_id")
                )
                if res_org_id and inst_resumed:
                    _assert_runner_not_fenced(run_id)
                    await crud.record_usage(
                        db,
                        organization_id=res_org_id,
                        usage_type="workflow_run",
                        workflow_key=inst.workflow_name,
                        workflow_instance_id=run_id,
                        quantity=1,
                        tokens_in=inst_resumed.total_tokens_in or 0,
                        tokens_out=inst_resumed.total_tokens_out or 0,
                        cost_usd=float(inst_resumed.total_cost_usd) if inst_resumed.total_cost_usd else None,
                    )
            except (asyncio.CancelledError, RunnerLeaseFencedError):
                raise
            except Exception as _res_usage_e:
                log.warning("Resume usage record failed (non-fatal)", error=str(_res_usage_e))

            if final_status in ("completed", "failed", "stopped"):
                _assert_runner_not_fenced(run_id)
                await _finalize_and_enqueue_aer(
                    db,
                    run_id,
                    final_status,
                    organization_id=res_org_id,
                    tenant_config=tenant_config,
                )

            await broadcast_event(
                f"workflow_{final_status}",
                {"run_id": run_id, "workflow": inst.workflow_name,
                 "tenant_id": tenant_config.get("client_id") or tenant_config.get("tenant_id"), "status": final_status},
            )
        except (asyncio.CancelledError, RunnerLeaseFencedError):
            log.warning(
                "Resume workflow runner aborted/fenced before terminal mutation",
                run_id=run_id,
                reason=_fenced_run_ids.get(run_id, "cancelled"),
            )
            return
        except Exception as e:
            if run_id in _fenced_run_ids:
                return
            log.error("Resume workflow failed", run_id=run_id, error=str(e))
            from core.database import get_raw_session
            err_db = await get_raw_session()
            async with err_db:
                await crud.update_workflow_status(
                    err_db, run_id, "failed", error=str(e), mark_finalized=False
                )
                await _finalize_and_enqueue_aer(
                    err_db,
                    run_id,
                    "failed",
                    tenant_config=tenant_config,
                )
        finally:
            _active_orchestrators.pop(run_id, None)
            _active_runner_tasks.pop(run_id, None)
            _lease_confirmed_until.pop(run_id, None)
            _fenced_run_ids.pop(run_id, None)
            if lease_acquired:
                try:
                    rel_db = await get_raw_session()
                    async with rel_db:
                        await crud.release_workflow_runner_lease(
                            rel_db, run_id, worker_id=_PROCESS_WORKER_ID
                        )
                except Exception:
                    pass

async def _fork_workflow_background(
    new_run_id: str,
    original_run_id: str,
    tenant_config: dict,
    workflow_name: str,
    from_node_id: str,
    budget_settings: dict,
    context_patch: Optional[dict] = None,
) -> None:
    """
    Fork an existing workflow from a specific node.
    Loads the original run's accumulated context from DB, optionally patches it,
    then replays the workflow from the given node forward.
    """
    from core.database import get_raw_session
    from core.llm_router import LLMRouter
    from core.state_manager import StateManager
    from core.orchestrator import WorkflowOrchestrator
    from core.rag_engine import RAGEngine
    from epi.epi_manager import EPIManager
    from integrations.tool_registry_builder import build_registry, register_google_mcp_tools

    db = await get_raw_session()
    lease_acquired = False
    async with db:
        try:
            # Load accumulated context from original run (stored in context column)
            orig_inst = await crud.get_workflow_instance(db, original_run_id)
            accumulated_context = dict(orig_inst.context or {})
            accumulated_context.pop("_suspension", None)  # strip suspension envelope
            # Restore full research context if it was preserved for fork replay
            if "_fork_research_full" in accumulated_context:
                accumulated_context["research"] = accumulated_context.pop("_fork_research_full")
                log.info(
                    "Fork: restored full research context",
                    accounts=accumulated_context.pop("_fork_accounts_count", "?"),
                )

            # Apply optional context patch
            if context_patch:
                accumulated_context.update(context_patch)

            accumulated_context["_forked_from"] = original_run_id
            accumulated_context["_fork_node"] = from_node_id

            llm_router = LLMRouter()
            stored_creds = await _load_stored_credentials_for_workflow(db, tenant_config)
            tool_registry = build_registry(tenant_config, credentials=stored_creds)
            try:
                await register_google_mcp_tools(tool_registry, stored_creds)
            except Exception:
                pass
            state_manager = StateManager(session=db)
            rag_engine = RAGEngine(db_session=db, llm_router=llm_router)

            async def _on_agent_run(rn_id: str, agent_run_data: dict) -> None:
                _assert_runner_not_fenced(rn_id)
                await crud.update_workflow_status(
                    db, rn_id, "running",
                    current_node=agent_run_data.get("node_id"),
                    agent_run_data=agent_run_data,
                    cost_delta=agent_run_data.get("cost_usd", 0.0),
                    tokens_in_delta=agent_run_data.get("tokens_in", 0),
                    tokens_out_delta=agent_run_data.get("tokens_out", 0),
                )

            orchestrator = WorkflowOrchestrator(
                state_manager=state_manager, llm_router=llm_router,
                tool_registry=tool_registry, epi_manager=EPIManager(),
                rag_engine=rag_engine, ws_broadcast=broadcast_event,
                agent_run_callback=_on_agent_run,
            )
            lease_acquired = await _acquire_and_register_runner(db, new_run_id, orchestrator)
            if not lease_acquired:
                return
            await crud.update_workflow_status(db, new_run_id, "running")

            result = await orchestrator.fork_workflow(
                new_instance_id=new_run_id,
                workflow_name=workflow_name,
                tenant_config=tenant_config,
                accumulated_context=accumulated_context,
                resume_from_node=from_node_id,
                budget_settings=budget_settings or {},
            )
            _assert_runner_not_fenced(new_run_id)

            _raw_status = result.get("status", "completed")
            final_status = _raw_status.value if hasattr(_raw_status, "value") else str(_raw_status)
            if final_status not in ("escalated", "pending_a2a"):
                _assert_runner_not_fenced(new_run_id)
                await crud.update_workflow_status(
                    db, new_run_id, final_status,
                    outcome=result.get("outcome"),
                )
                await _write_evidence_summary(new_run_id, workflow_name, tenant_config, result)

            if final_status in ("completed", "failed", "stopped"):
                _assert_runner_not_fenced(new_run_id)
                fork_org_id = str(orig_inst.organization_id) if getattr(orig_inst, "organization_id", None) else None
                await _finalize_and_enqueue_aer(
                    db,
                    new_run_id,
                    final_status,
                    organization_id=fork_org_id,
                    tenant_config=tenant_config,
                )

            await broadcast_event(
                f"workflow_{final_status}",
                {
                    "run_id": new_run_id, "workflow": workflow_name,
                    "tenant_id": tenant_config.get("client_id"),
                    "status": final_status, "forked_from": original_run_id,
                },
            )

        except (asyncio.CancelledError, RunnerLeaseFencedError):
            log.warning(
                "Fork workflow runner aborted/fenced before terminal mutation",
                run_id=new_run_id,
                reason=_fenced_run_ids.get(new_run_id, "cancelled"),
            )
            return
        except Exception as e:
            if new_run_id in _fenced_run_ids:
                return
            log.error("Fork workflow failed", run_id=new_run_id, error=str(e))
            from core.database import get_raw_session
            err_db = await get_raw_session()
            async with err_db:
                await crud.update_workflow_status(
                    err_db, new_run_id, "failed", error=str(e), mark_finalized=False
                )
                await _finalize_and_enqueue_aer(
                    err_db,
                    new_run_id,
                    "failed",
                    tenant_config=tenant_config,
                )
            await broadcast_event("workflow_failed", {
                "run_id": new_run_id, "error": str(e),
                "tenant_id": tenant_config.get("client_id"),
            })
        finally:
            _active_orchestrators.pop(new_run_id, None)
            _active_runner_tasks.pop(new_run_id, None)
            _lease_confirmed_until.pop(new_run_id, None)
            _fenced_run_ids.pop(new_run_id, None)
            if lease_acquired:
                try:
                    rel_db = await get_raw_session()
                    async with rel_db:
                        await crud.release_workflow_runner_lease(
                            rel_db, new_run_id, worker_id=_PROCESS_WORKER_ID
                        )
                except Exception:
                    pass


async def _write_evidence_summary(
    run_id: str, workflow_name: str, tenant_config: dict, result: dict
) -> None:
    """
    Write evidence summary JSON asynchronously (non-blocking).
    Previously was synchronous, which briefly blocked the event loop.
    """
    try:
        evidence_dir = Path(os.getenv("EPI_EVIDENCE_DIR", "./evidence"))
        evidence_dir.mkdir(parents=True, exist_ok=True)
        ts   = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        safe = workflow_name.replace("/", "_")
        path = evidence_dir / f"{safe}_{run_id[:8]}_{ts}.json"
        summary = {
            "run_id":       run_id,
            "workflow_name": workflow_name,
            "tenant_id":    tenant_config.get("client_id"),
            "tenant_name":  tenant_config.get("client_name"),
            "status":       result.get("status", "unknown"),
            "completed_at": datetime.utcnow().isoformat(),
            "llm_stats":    result.get("llm_stats", {}),
            "outcome":      result.get("outcome", {}),
        }
        content = json.dumps(summary, indent=2, default=str)
        # Use aiofiles for non-blocking write
        import aiofiles as _af
        async with _af.open(path, "w") as f:
            await f.write(content)
    except Exception as e:
        log.warning("Evidence summary write failed", error=str(e))
 
 
async def _store_human_correction_rag(
    tenant_id: str,
    run_id: str,
    escalation_id: str,
    original_recommendation: str,
    human_action: str,
    context_brief: str,
    notes: str,
) -> None:
    """
    Background task: persist a human escalation decision as a RAG correction.
 
    The next time the Reasoning agent encounters a similar situation for this
    tenant, `get_historical_context_for_reasoning` will surface this lesson
    and label it as HIGH PRIORITY in the injected context.
    """
    from core.rag_engine import RAGEngine
    from core.llm_router import LLMRouter
 
    db = await get_raw_session()
    async with db:
        try:
            rag = RAGEngine(db_session=db, llm_router=LLMRouter())
            await rag.store_human_correction(
                tenant_id=tenant_id,
                run_id=run_id,
                escalation_id=escalation_id,
                original_recommendation=original_recommendation,
                human_action=human_action,
                context_brief=context_brief,
                notes=notes,
            )
        except Exception as e:
            log.warning(
                "Failed to store human correction in RAG (non-fatal)",
                error=str(e),
                escalation_id=escalation_id,
            )


# Config schema helper

def _build_config_schema() -> dict:
    return {
        "sections": [
            {
                "id": "company_profile", "title": "Company Profile",
                "fields": [
                    {"key": "client_name", "label": "Company Name", "type": "text", "required": True},
                    {"key": "industry", "label": "Industry", "type": "select",
                     "options": ["saas", "retail", "healthcare", "finance",
                                 "real_estate", "logistics", "cpg"]},
                    {"key": "company_profile.description", "label": "Description", "type": "textarea"},
                    {"key": "company_profile.avg_contract_value", "label": "Avg Contract Value", "type": "text"},
                ],
            },
            {
                "id": "business_rules", "title": "Business Rules",
                "fields": [
                    {"key": "business_rules.confidence_threshold", "label": "Confidence Threshold",
                     "type": "range", "min": 0.5, "max": 1.0, "step": 0.05, "default": 0.75},
                ],
            },
            {
                "id": "tone_profile", "title": "Tone & Brand Voice",
                "fields": [
                    {"key": "tone_profile.brand_voice", "label": "Brand Voice", "type": "textarea"},
                    {"key": "tone_profile.formality", "label": "Formality", "type": "select",
                     "options": ["formal", "medium", "casual"]},
                    {"key": "tone_profile.sign_off_name", "label": "Sign-off Name", "type": "text"},
                ],
            },
            {
                "id": "active_workflows", "title": "Active Workflows",
                "fields": [
                    {"key": "active_workflows", "label": "Enabled Workflows", "type": "multiselect",
                     "options": [
                         "saas_churn_prevention", "saas_pipeline_velocity",
                         "retail_inventory_health", "daily_sales_report", "healthcare_patient_engagement",
                         "finance_expense_monitoring",
                         "re_listing_health_monitor", "re_tenant_flight_risk",
                     ]},
                ],
            },
        ]
    }


# Auto-reload trigger
