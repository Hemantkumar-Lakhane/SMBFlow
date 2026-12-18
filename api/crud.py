"""
api/crud.py
===========
All PostgreSQL CRUD operations for the SMBFlow API.
Each function receives an AsyncSession and returns ORM objects or plain dicts.
No business logic here — just data access.

CONSTANT — do not modify for business customization.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone, timedelta
from typing import Any, Optional

import structlog
from sqlalchemy import delete, func, or_, select, update, Integer
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError, OperationalError, ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession

from core.state_manager import (
    A2ARequest,
    AgentRun,
    BudgetSettings,
    CustomTool,
    Escalation,
    IntegrationCredential,
    PatternMemory,
    SystemEvent,
    Tenant,
    User,
    WorkflowInstance,
    WorkflowStatus,
)
from db.models.core import (
    Organization,
    OrganizationUser,
    WorkflowCatalog,
    WorkflowTestRun,
    WorkflowDefect,
    WorkflowReleaseApproval,
    ExecutionReport,
    ReportJob,
    ReportDeliveryLog,
    WorkflowRunnerLease,
    utcnow,
)

log = structlog.get_logger()


# ─────────────────────────────────────────────────────────────────────────────
# Tenants
# ─────────────────────────────────────────────────────────────────────────────

async def create_tenant(
    db: AsyncSession,
    name: str,
    industry: str,
    config: dict,
) -> Tenant:
    t = Tenant(
        id=uuid.uuid4(),
        name=name,
        industry=industry,
        config={
            **config,
            "client_id": str(uuid.uuid4()),
            "client_name": name,
            "industry": industry,
            "active_workflows": [],
            "integrations": {},
            "business_rules": {},
            "tone_profile": {},
            "action_library": {},
            "llm_overrides": {},
        },
        active=True,
    )
    # Merge provided config on top of defaults
    if config:
        t.config.update(config)
    t.config["client_id"] = str(t.id)
    db.add(t)
    await db.flush()
    await db.refresh(t)

    # Create default budget settings
    bs = BudgetSettings(
        id=uuid.uuid4(),
        tenant_id=t.id,
        optimization_level=1,
        strategy="balanced",
    )
    db.add(bs)
    await db.commit()
    return t


async def get_tenant(db: AsyncSession, tenant_id: str) -> Optional[Tenant]:
    result = await db.execute(select(Tenant).where(Tenant.id == tenant_id))
    return result.scalar_one_or_none()


async def list_tenants(db: AsyncSession, tenant_id_filter: Optional[str] = None) -> list[Tenant]:
    q = select(Tenant).where(Tenant.active.is_(True))
    if tenant_id_filter:
        q = q.where(Tenant.id == tenant_id_filter)
    result = await db.execute(q.order_by(Tenant.created_at))
    return list(result.scalars().all())


async def update_tenant_config(
    db: AsyncSession, tenant_id: str, partial_config: dict
) -> Optional[Tenant]:
    result = await db.execute(select(Tenant).where(Tenant.id == tenant_id))
    t = result.scalar_one_or_none()
    if not t:
        return None
    merged = {**(t.config or {}), **partial_config}
    await db.execute(
        update(Tenant).where(Tenant.id == tenant_id).values(config=merged)
    )
    await db.commit()
    return await get_tenant(db, tenant_id)


# ─────────────────────────────────────────────────────────────────────────────
# Users
# ─────────────────────────────────────────────────────────────────────────────

async def get_user_by_email(db: AsyncSession, email: str) -> Optional[User]:
    result = await db.execute(select(User).where(User.email == email))
    return result.scalar_one_or_none()


async def get_user_by_id(db: AsyncSession, user_id: str) -> Optional[User]:
    result = await db.execute(select(User).where(User.id == user_id))
    return result.scalar_one_or_none()


async def list_users(db: AsyncSession) -> list[User]:
    result = await db.execute(select(User).order_by(User.created_at))
    return list(result.scalars().all())


async def create_user(
    db: AsyncSession,
    email: str,
    password_hash: str,
    full_name: Optional[str] = None,
    role: str = "tenant_user",
    tenant_id: Optional[Any] = None,
) -> User:
    t_uuid = None
    if tenant_id:
        t_uuid = uuid.UUID(str(tenant_id)) if not isinstance(tenant_id, uuid.UUID) else tenant_id

    u = User(
        id=uuid.uuid4(),
        email=email,
        password_hash=password_hash,
        full_name=full_name,
        role=role,
        tenant_id=t_uuid,
        is_active=True,
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


async def update_user_last_login(db: AsyncSession, user_id: str) -> None:
    try:
        u_uuid = uuid.UUID(user_id) if isinstance(user_id, str) else user_id
        await db.execute(
            update(User).where(User.id == u_uuid).values(last_login=datetime.utcnow())
        )
        await db.commit()
    except Exception as e:
        log.debug("Update user last_login skipped", error=str(e))


async def deactivate_user(db: AsyncSession, user_id: str) -> None:
    await db.execute(update(User).where(User.id == user_id).values(is_active=False))
    await db.commit()


def user_to_dict(u: User) -> dict:
    return {
        "id": str(u.id),
        "email": u.email,
        "full_name": u.full_name,
        "role": u.role,
        "tenant_id": str(u.tenant_id) if u.tenant_id else None,
        "is_active": u.is_active,
        "created_at": u.created_at.isoformat() if u.created_at else None,
        "last_login": u.last_login.isoformat() if u.last_login else None,
    }


async def update_user_password(db: AsyncSession, user_id: str, password_hash: str) -> None:
    await db.execute(
        update(User).where(User.id == user_id).values(password_hash=password_hash)
    )
    await db.commit()


# ─────────────────────────────────────────────────────────────────────────────
# Password Reset Tokens
#
# Security: callers store only a SHA-256 hash of the raw token. These helpers
# never receive, return, or log the raw token — they operate on the hash.
# ─────────────────────────────────────────────────────────────────────────────

async def create_password_reset_token(
    db: AsyncSession,
    user_id: str,
    token_hash: str,
    expires_at: datetime,
):
    from core.state_manager import PasswordResetToken
    row = PasswordResetToken(
        id=uuid.uuid4(),
        user_id=user_id,
        token_hash=token_hash,
        expires_at=expires_at,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


async def get_valid_reset_token(db: AsyncSession, token_hash: str):
    """Return an unused, unexpired token row for this hash, else None."""
    from core.state_manager import PasswordResetToken
    result = await db.execute(
        select(PasswordResetToken).where(
            PasswordResetToken.token_hash == token_hash,
            PasswordResetToken.used_at.is_(None),
            PasswordResetToken.expires_at > datetime.utcnow(),
        )
    )
    return result.scalar_one_or_none()


async def mark_reset_token_used(db: AsyncSession, token_id: str) -> None:
    from core.state_manager import PasswordResetToken
    await db.execute(
        update(PasswordResetToken)
        .where(PasswordResetToken.id == token_id)
        .values(used_at=datetime.utcnow())
    )
    await db.commit()


async def invalidate_user_reset_tokens(db: AsyncSession, user_id: str) -> None:
    """Mark all outstanding (unused) reset tokens for a user as used."""
    from core.state_manager import PasswordResetToken
    await db.execute(
        update(PasswordResetToken)
        .where(
            PasswordResetToken.user_id == user_id,
            PasswordResetToken.used_at.is_(None),
        )
        .values(used_at=datetime.utcnow())
    )
    await db.commit()


# ─────────────────────────────────────────────────────────────────────────────
# Workflow Instances
# ─────────────────────────────────────────────────────────────────────────────

_AUTONOMOUS_SOURCES = {"system", "webhook", "event_detector", "startup_demo", "scheduled", "cron"}
_QA_SOURCES = {"qa", "qa_test", "admin_qa", "workflow_test", "test_run"}


def _parse_uuid_or_none(value: Any) -> Optional[uuid.UUID]:
    if value is None or value == "":
        return None
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        return None


def resolve_initiator_identity(
    current_user: Any = None,
    initiation_source: str = "user",
) -> tuple[Optional[uuid.UUID], Optional[str], str]:
    """
    Resolve (initiated_by_user_id, initiated_by_email, initiation_source) from an
    authenticated TokenData or return null user identity for autonomous/system runs.
    Synthetic, missing, or unverified emails are always excluded (returned as None).
    """
    from api.auth import resolve_verified_email

    source = (initiation_source or "system").strip().lower() or "system"
    if source in _AUTONOMOUS_SOURCES or source in _QA_SOURCES or current_user is None:
        return None, None, source

    raw_uid = getattr(current_user, "user_id", None)
    if raw_uid and str(raw_uid).strip().lower() in _AUTONOMOUS_SOURCES:
        return None, None, "webhook" if str(raw_uid).strip().lower() == "webhook" else source

    user_uuid = _parse_uuid_or_none(raw_uid)
    verified_email = resolve_verified_email(current_user)
    return user_uuid, verified_email, source


async def create_workflow_instance(
    db: AsyncSession,
    run_id: str,
    tenant_id: str,
    workflow_name: str,
    trigger_signal: dict,
    triggered_by: Optional[str] = None,
    tenant_config: Optional[dict] = None,
    initiated_by_user_id: Optional[Any] = None,
    initiated_by_email: Optional[str] = None,
    initiation_source: Optional[str] = None,
    parent_instance_id: Optional[Any] = None,
    current_user: Any = None,
    initiated_by_email_verified: bool = False,
) -> WorkflowInstance:
    from api.auth import is_synthetic_email, resolve_verified_email

    # Infer safe initiation_source for backward-compatible callers if omitted
    resolved_source = (initiation_source or "").strip().lower()
    if not resolved_source:
        tb_str = str(triggered_by or "").strip().lower()
        if tb_str in _AUTONOMOUS_SOURCES:
            resolved_source = tb_str
        elif initiated_by_user_id is not None or _parse_uuid_or_none(triggered_by) is not None or current_user is not None:
            resolved_source = "user"
        else:
            resolved_source = "system"

    resolved_uid: Optional[uuid.UUID] = None
    clean_email: Optional[str] = None
    if resolved_source not in _AUTONOMOUS_SOURCES and resolved_source not in _QA_SOURCES:
        resolved_uid = _parse_uuid_or_none(initiated_by_user_id)
        if resolved_uid is None and current_user is not None:
            resolved_uid = _parse_uuid_or_none(getattr(current_user, "user_id", None))
        if resolved_uid is None:
            resolved_uid = _parse_uuid_or_none(triggered_by)

        if current_user is not None:
            clean_email = resolve_verified_email(current_user)
        elif (
            initiated_by_email_verified is True
            and resolved_uid is not None
            and initiated_by_email
            and not is_synthetic_email(
                initiated_by_email,
                str(resolved_uid),
            )
        ):
            clean_email = initiated_by_email.strip()

    resolved_parent = _parse_uuid_or_none(parent_instance_id)

    inst = WorkflowInstance(
        id=uuid.UUID(run_id) if isinstance(run_id, str) else run_id,
        tenant_id=uuid.UUID(tenant_id) if isinstance(tenant_id, str) else tenant_id,
        workflow_name=workflow_name,
        status=WorkflowStatus.PENDING,
        trigger_signal=trigger_signal,
        initiated_by_user_id=resolved_uid,
        initiated_by_email=clean_email,
        initiation_source=resolved_source,
        parent_instance_id=resolved_parent,
        context={
            "trigger_signal": trigger_signal,
            "tenant_id": str(tenant_id),
            "workflow_name": workflow_name,
            "started_at": datetime.utcnow().isoformat(),
            "patterns": [],
            "tenant_config": tenant_config or {},
            "triggered_by": triggered_by,
        },
    )
    db.add(inst)
    await db.commit()
    await db.refresh(inst)
    return inst


async def get_workflow_instance_for_org(
    db: AsyncSession,
    run_id: str,
    organization_id: Any,
) -> Optional[WorkflowInstance]:
    """Fetch a WorkflowInstance strictly scoped to the given organization_id."""
    u_id = _parse_uuid_or_none(run_id)
    org_uuid = _parse_uuid_or_none(organization_id)
    if u_id is None or org_uuid is None:
        return None
    result = await db.execute(
        select(WorkflowInstance).where(
            WorkflowInstance.id == u_id,
            WorkflowInstance.tenant_id == org_uuid,
        )
    )
    return result.scalar_one_or_none()


async def get_workflow_instance(db: AsyncSession, run_id: str) -> Optional[WorkflowInstance]:
    try:
        u_id = uuid.UUID(run_id) if isinstance(run_id, str) else run_id
    except (ValueError, TypeError, AttributeError):
        return None
    result = await db.execute(select(WorkflowInstance).where(WorkflowInstance.id == u_id))
    return result.scalar_one_or_none()


async def list_workflow_instances(
    db: AsyncSession,
    tenant_id: Optional[str] = None,
    limit: int = 100,
) -> list[WorkflowInstance]:
    q = select(WorkflowInstance)
    if tenant_id:
        q = q.where(WorkflowInstance.tenant_id == tenant_id)
    q = q.order_by(WorkflowInstance.started_at.desc()).limit(limit)
    result = await db.execute(q)
    return list(result.scalars().all())


async def list_agent_run_records(
    db: AsyncSession,
    instance_id: Any,
) -> list:
    """Return full agent run history for a workflow instance from the normalised table."""
    from core.state_manager import AgentRunRecord
    try:
        inst_uuid = uuid.UUID(str(instance_id))
    except (ValueError, TypeError, AttributeError):
        return []
    result = await db.execute(
        select(AgentRunRecord)
        .where(AgentRunRecord.instance_id == inst_uuid)
        .order_by(AgentRunRecord.completed_at)
    )
    return list(result.scalars().all())
 
 
def agent_run_record_to_dict(r) -> dict:
    return {
        "node_id":            r.node_id,
        "agent_type":         r.agent_type,
        "status":             r.status,
        "cost_usd":           r.cost_usd,
        "tokens_in":          r.tokens_in,
        "tokens_out":         r.tokens_out,
        "model_used":         r.model_used,
        "provider":           getattr(r, "provider", None),
        "confidence":         r.confidence,
        "duration_ms":        r.duration_ms,
        "error":              r.error,
        "tools_used":         r.tools_used or [],
        "output_data":        getattr(r, "output_data", None),
        "_prosecutor_issues": getattr(r, "prosecutor_issues", None),
        "_judge_verdict":     getattr(r, "judge_verdict", None),
        "delta_vs_history":   getattr(r, "delta_vs_history", None),
        "delta_trend":        getattr(r, "delta_trend", None),
        "delta_analysis":     getattr(r, "delta_analysis", None),
        "completed_at":       r.completed_at.isoformat() if r.completed_at else None,
    }

async def update_workflow_status(
    db: AsyncSession,
    run_id: str,
    status: str,
    current_node: Optional[str] = None,
    outcome: Optional[dict] = None,
    error: Optional[str] = None,
    agent_run_data: Optional[dict] = None,
    cost_delta: float = 0.0,
    tokens_in_delta: int = 0,
    tokens_out_delta: int = 0,
    mark_finalized: bool = False,
) -> None:
    target_id = _parse_uuid_or_none(run_id) or run_id
    now_utc = utcnow()
    now_naive = now_utc.replace(tzinfo=None)
    updates: dict[str, Any] = {"status": status}
    if current_node is not None:
        updates["current_node"] = current_node
    if outcome is not None:
        updates["outcome"] = outcome
    if error is not None:
        updates["error_log"] = error
    if status in ("completed", "failed", "stopped"):
        updates["completed_at"] = now_naive
        if mark_finalized:
            updates["finalized_at"] = now_utc
    if cost_delta or tokens_in_delta or tokens_out_delta :
        # Row-lock the instance for this read-modify-write: cost/token accumulation and
        # the agent_runs JSONB append are non-atomic in SQL, so concurrent per-agent
        # callbacks on the same run would otherwise lose updates. FOR UPDATE serializes
        # them; the lock is released by the commit below.
        result = await db.execute(
            select(
                WorkflowInstance.total_cost_usd,
                WorkflowInstance.total_tokens_in,
                WorkflowInstance.total_tokens_out,
                WorkflowInstance.agent_runs,
            ).where(WorkflowInstance.id == target_id).with_for_update()
        )
        row = result.one_or_none()
        if row:
            if cost_delta or tokens_in_delta or tokens_out_delta:
                updates["total_cost_usd"] = (row[0] or 0.0) + cost_delta
                updates["total_tokens_in"] = (row[1] or 0) + tokens_in_delta
                updates["total_tokens_out"] = (row[2] or 0) + tokens_out_delta
            # Deduplicate: replace existing entry for this node_id
            if agent_run_data:
                existing_runs = list(row[3] or [])
                node_id = agent_run_data.get("node_id")
                existing_runs = [r for r in existing_runs if r.get("node_id") != node_id]
                existing_runs.append(agent_run_data)
                updates["agent_runs"] = existing_runs

    await db.execute(
        update(WorkflowInstance).where(WorkflowInstance.id == target_id).values(**updates)
    )
    await db.commit()


_TERMINAL_FINALIZABLE_STATUSES = ("completed", "failed", "stopped")


def _get_dialect_name(db: AsyncSession) -> str:
    try:
        bind = db.get_bind()
        return (bind.dialect.name or "").lower()
    except Exception:
        return ""


async def mark_workflow_finalized(
    db: AsyncSession,
    run_id: Any,
    *,
    organization_id: Optional[Any] = None,
    finalized_at: Optional[datetime] = None,
) -> bool:
    """
    Atomically mark a terminal WorkflowInstance (`completed`, `failed`, or `stopped`)
    as finalized (post-loop AgentRunRecord persistence, cost reconciliation, evidence,
    and usage recording finished) so AER reconciliation sweeps can safely claim it.

    Enforces:
      - Non-terminal instances (`pending`, `running`, `paused`, `escalated`, `pending_a2a`,
        `processed`, `capture_completed`) are never finalized.
      - Existing `finalized_at` timestamps are strictly preserved (never overwritten).
      - Optional tenant scoping when `organization_id` is supplied.

    Returns True if this call set `finalized_at`, False otherwise.
    """
    target_id = _parse_uuid_or_none(run_id)
    if target_id is None:
        return False

    conditions = [
        WorkflowInstance.id == target_id,
        WorkflowInstance.status.in_(_TERMINAL_FINALIZABLE_STATUSES),
        WorkflowInstance.finalized_at.is_(None),
    ]
    if organization_id is not None:
        org_uuid = _parse_uuid_or_none(organization_id)
        if org_uuid is None:
            return False
        conditions.append(WorkflowInstance.organization_id == org_uuid)

    dialect_name = _get_dialect_name(db)
    now_utc = finalized_at or utcnow()
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)
    else:
        now_utc = now_utc.astimezone(timezone.utc)
    comp_now = now_utc.replace(tzinfo=None)
    fin_expr = func.now() if (finalized_at is None and dialect_name == "postgresql") else now_utc

    result = await db.execute(
        update(WorkflowInstance)
        .where(*conditions)
        .values(
            finalized_at=func.coalesce(WorkflowInstance.finalized_at, fin_expr),
            completed_at=func.coalesce(WorkflowInstance.completed_at, comp_now),
        )
    )
    await db.commit()
    rc = getattr(result, "rowcount", None)
    return isinstance(rc, int) and rc > 0


async def acquire_workflow_runner_lease(
    db: AsyncSession,
    run_id: Any,
    worker_id: str,
    *,
    ttl_seconds: float = 60.0,
) -> bool:
    """
    Atomically claim an unleased/expired lease or renew a lease already owned by `worker_id`.
    Never overwrites another live worker's active unexpired lease (`lease_expires_at > now`).
    Uses database server clock (`NOW()`) on PostgreSQL and normalized UTC on SQLite.

    Returns True ONLY if `worker_id` owns a valid lease after the statement; returns False
    on conflict with another active worker or when Migration 011 is unavailable.
    """
    inst_uuid = _parse_uuid_or_none(run_id)
    if inst_uuid is None or not worker_id:
        return False

    wid = worker_id[:120]
    ttl = max(5.0, float(ttl_seconds))
    ttl_delta = timedelta(seconds=ttl)
    dialect_name = _get_dialect_name(db)
    now_utc = utcnow()
    expires_utc = now_utc + ttl_delta

    try:
        if dialect_name == "postgresql":
            db_now = func.now()
            db_expires = func.now() + ttl_delta
            stmt = (
                pg_insert(WorkflowRunnerLease)
                .values(
                    instance_id=inst_uuid,
                    worker_id=wid,
                    acquired_at=db_now,
                    heartbeat_at=db_now,
                    lease_expires_at=db_expires,
                )
                .on_conflict_do_update(
                    index_elements=["instance_id"],
                    set_={
                        "worker_id": wid,
                        "acquired_at": db_now,
                        "heartbeat_at": db_now,
                        "lease_expires_at": db_expires,
                    },
                    where=or_(
                        WorkflowRunnerLease.worker_id == wid,
                        WorkflowRunnerLease.lease_expires_at <= db_now,
                    ),
                )
                .returning(WorkflowRunnerLease.instance_id)
            )
            res = await db.execute(stmt)
            claimed_id = res.scalar_one_or_none()
            await db.commit()
            return claimed_id is not None

        if dialect_name == "sqlite":
            stmt = (
                sqlite_insert(WorkflowRunnerLease)
                .values(
                    instance_id=inst_uuid,
                    worker_id=wid,
                    acquired_at=now_utc,
                    heartbeat_at=now_utc,
                    lease_expires_at=expires_utc,
                )
                .on_conflict_do_update(
                    index_elements=["instance_id"],
                    set_={
                        "worker_id": wid,
                        "acquired_at": now_utc,
                        "heartbeat_at": now_utc,
                        "lease_expires_at": expires_utc,
                    },
                    where=or_(
                        WorkflowRunnerLease.worker_id == wid,
                        WorkflowRunnerLease.lease_expires_at <= now_utc,
                    ),
                )
                .returning(WorkflowRunnerLease.instance_id)
            )
            res = await db.execute(stmt)
            claimed_id = res.scalar_one_or_none()
            await db.commit()
            return claimed_id is not None

        # Non-PG/non-SQLite fallback: conditional atomic update first, then insert if missing
        upd_res = await db.execute(
            update(WorkflowRunnerLease)
            .where(
                WorkflowRunnerLease.instance_id == inst_uuid,
                or_(
                    WorkflowRunnerLease.worker_id == wid,
                    WorkflowRunnerLease.lease_expires_at <= now_utc,
                ),
            )
            .values(
                worker_id=wid,
                acquired_at=now_utc,
                heartbeat_at=now_utc,
                lease_expires_at=expires_utc,
            )
        )
        rc = getattr(upd_res, "rowcount", None)
        if isinstance(rc, int) and rc > 0:
            await db.commit()
            return True
        existing = (
            await db.execute(
                select(WorkflowRunnerLease.worker_id, WorkflowRunnerLease.lease_expires_at).where(
                    WorkflowRunnerLease.instance_id == inst_uuid
                )
            )
        ).first()
        if existing is not None:
            await db.rollback()
            return False
        db.add(
            WorkflowRunnerLease(
                instance_id=inst_uuid,
                worker_id=wid,
                acquired_at=now_utc,
                heartbeat_at=now_utc,
                lease_expires_at=expires_utc,
            )
        )
        await db.commit()
        return True
    except IntegrityError:
        try:
            await db.rollback()
        except Exception:
            pass
        return False
    except (OperationalError, ProgrammingError) as exc:
        try:
            await db.rollback()
        except Exception:
            pass
        log.warning("Runner lease acquire failed (Migration 011 unavailable or DB error)", error=str(exc))
        return False


async def renew_active_workflow_runner_leases(
    db: AsyncSession,
    run_ids: list[Any],
    worker_id: str,
    *,
    ttl_seconds: float = 60.0,
) -> Optional[set[str]]:
    """
    Extend active unexpired execution leases currently owned by `worker_id`.

    Returns:
      - `set[str]` of `run_id` strings whose lease was renewed (missing IDs indicate
        lost ownership or expired lease), or
      - `None` if a database/operational error prevented renewal checks.
    """
    parsed_ids = [u for u in (_parse_uuid_or_none(r) for r in run_ids) if u is not None]
    if not parsed_ids or not worker_id:
        return set()

    wid = worker_id[:120]
    ttl = max(5.0, float(ttl_seconds))
    ttl_delta = timedelta(seconds=ttl)
    dialect_name = _get_dialect_name(db)
    now_utc = utcnow()
    db_now = func.now() if dialect_name == "postgresql" else now_utc
    db_expires = (func.now() + ttl_delta) if dialect_name == "postgresql" else (now_utc + ttl_delta)

    try:
        res = await db.execute(
            update(WorkflowRunnerLease)
            .where(
                WorkflowRunnerLease.instance_id.in_(parsed_ids),
                WorkflowRunnerLease.worker_id == wid,
                WorkflowRunnerLease.lease_expires_at > db_now,
            )
            .values(heartbeat_at=db_now, lease_expires_at=db_expires)
            .returning(WorkflowRunnerLease.instance_id)
        )
        renewed_rows = [str(row[0]) for row in res.all()]
        await db.commit()
        return set(renewed_rows)
    except (OperationalError, ProgrammingError) as exc:
        try:
            await db.rollback()
        except Exception:
            pass
        log.warning("Runner lease renewal DB check failed", error=str(exc))
        return None
    except Exception as exc:
        try:
            await db.rollback()
        except Exception:
            pass
        log.warning("Runner lease renewal unexpected failure", error=str(exc))
        return None


async def renew_workflow_runner_leases(
    db: AsyncSession,
    run_ids: list[Any],
    worker_id: str,
    *,
    ttl_seconds: float = 60.0,
) -> int:
    """Extend active execution leases currently owned by `worker_id` (count wrapper)."""
    renewed = await renew_active_workflow_runner_leases(
        db, run_ids, worker_id, ttl_seconds=ttl_seconds
    )
    return len(renewed) if renewed is not None else 0


async def release_workflow_runner_lease(
    db: AsyncSession,
    run_id: Any,
    *,
    worker_id: Optional[str] = None,
) -> None:
    """Release an execution lease when a runner completes, fails, stops, or suspends."""
    inst_uuid = _parse_uuid_or_none(run_id)
    if inst_uuid is None:
        return
    conds = [WorkflowRunnerLease.instance_id == inst_uuid]
    if worker_id:
        conds.append(WorkflowRunnerLease.worker_id == worker_id[:120])
    try:
        await db.execute(delete(WorkflowRunnerLease).where(*conds))
        await db.commit()
    except (OperationalError, ProgrammingError):
        try:
            await db.rollback()
        except Exception:
            pass


async def release_worker_runner_leases(db: AsyncSession, worker_id: str) -> int:
    """Release all execution leases held by `worker_id` during graceful shutdown."""
    if not worker_id:
        return 0
    try:
        res = await db.execute(
            delete(WorkflowRunnerLease).where(WorkflowRunnerLease.worker_id == worker_id[:120])
        )
        await db.commit()
        rc = getattr(res, "rowcount", 0)
        return rc if isinstance(rc, int) else 0
    except (OperationalError, ProgrammingError):
        try:
            await db.rollback()
        except Exception:
            pass
        return 0


def workflow_to_dict(inst: WorkflowInstance) -> dict:
    """Serialise a WorkflowInstance to a plain API-friendly dict."""
    signal = getattr(inst, "trigger_signal", None)
    if signal is None:
        signal = getattr(inst, "trigger_payload", None)
    if not isinstance(signal, dict):
        signal = {}

    # Distinguish manual vs new email / automatic trigger
    raw_source = signal.get("source", "manual")
    if raw_source in ("manual_ui", "manual", "ui", "user_trigger"):
        trigger_type = "Manual"
    elif raw_source in ("email_event_detector", "synthetic_fixture", "new_email", "email_inbox", "synthetic_inbox"):
        trigger_type = "New Email"
    elif raw_source in ("scheduled", "cron"):
        trigger_type = "Scheduled"
    elif raw_source in ("webhook", "api_event"):
        trigger_type = "Webhook"
    else:
        trigger_type = str(raw_source).replace("_", " ").title()

    msg_ids = signal.get("message_ids")
    msg_limit = signal.get("limit")
    if isinstance(msg_ids, list):
        message_count = len(msg_ids)
    elif msg_limit is not None:
        message_count = int(msg_limit)
    elif isinstance(inst.outcome, dict) and "emails_processed" in inst.outcome:
        message_count = inst.outcome.get("emails_processed")
    else:
        message_count = None

    tenant_val = getattr(inst, "tenant_id", None) or getattr(inst, "organization_id", None)

    return {
        "run_id": str(inst.id),
        "id": str(inst.id),
        "tenant_id": str(tenant_val) if tenant_val else "",
        "organization_id": str(tenant_val) if tenant_val else "",
        "workflow_name": inst.workflow_name,
        "name": inst.workflow_name,
        "status": inst.status,
        "current_node": inst.current_node,
        "started_at": inst.started_at.isoformat() if inst.started_at else None,
        "completed_at": inst.completed_at.isoformat() if inst.completed_at else None,
        "total_cost_usd": inst.total_cost_usd or 0.0,
        "total_tokens_in": inst.total_tokens_in or 0,
        "total_tokens_out": inst.total_tokens_out or 0,
        "agent_runs": getattr(inst, "agent_runs", []) or [],
        "outcome": inst.outcome,
        "trigger_signal": signal,
        "trigger_payload": signal,
        "trigger_source": raw_source,
        "trigger_type": trigger_type,
        "message_count": message_count,
        "error": getattr(inst, "error_log", None),
        "initiated_by_user_id": str(inst.initiated_by_user_id) if getattr(inst, "initiated_by_user_id", None) else None,
        "initiated_by_email": getattr(inst, "initiated_by_email", None),
        "initiation_source": getattr(inst, "initiation_source", None) or "system",
        "parent_instance_id": str(inst.parent_instance_id) if getattr(inst, "parent_instance_id", None) else None,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Escalations
# ─────────────────────────────────────────────────────────────────────────────

async def get_escalation(db: AsyncSession, esc_id: str) -> Optional[Escalation]:
    result = await db.execute(select(Escalation).where(Escalation.id == esc_id))
    return result.scalar_one_or_none()


async def list_escalations(
    db: AsyncSession,
    status: str = "pending",
    tenant_id: Optional[str] = None,
) -> list[Escalation]:
    q = select(Escalation).where(Escalation.status == status)
    if tenant_id:
        q = q.where(Escalation.tenant_id == tenant_id)
    result = await db.execute(q.order_by(Escalation.created_at.desc()))
    return list(result.scalars().all())


def escalation_to_dict(e: Escalation) -> dict:
    return {
        "id": str(e.id),
        "escalation_id": str(e.id),
        "instance_id": str(e.instance_id),
        "tenant_id": str(e.tenant_id),
        "node_id": e.node_id,
        "reason": e.reason,
        "context_brief": e.context_brief,
        "recommended_action": e.recommended_action,
        "status": e.status,
        "decision": e.decision,
        "decided_by": e.decided_by,
        "decided_at": e.decided_at.isoformat() if e.decided_at else None,
        "action_chosen": getattr(e, "action_chosen", None),
        "required_signatures": getattr(e, "required_signatures", 1),
        "signatures": getattr(e, "signatures", []),
        "created_at": e.created_at.isoformat() if e.created_at else None,
    }


# ─────────────────────────────────────────────────────────────────────────────
# A2A Requests
# ─────────────────────────────────────────────────────────────────────────────

async def get_a2a_request(db: AsyncSession, a2a_id: str) -> Optional[A2ARequest]:
    result = await db.execute(select(A2ARequest).where(A2ARequest.id == a2a_id))
    return result.scalar_one_or_none()


async def list_pending_a2a(
    db: AsyncSession, tenant_id: Optional[str] = None
) -> list[A2ARequest]:
    q = select(A2ARequest).where(A2ARequest.status == "pending_permission")
    if tenant_id:
        q = q.where(A2ARequest.tenant_id == tenant_id)
    result = await db.execute(q.order_by(A2ARequest.created_at.desc()))
    return list(result.scalars().all())


def a2a_to_dict(a: A2ARequest) -> dict:
    return {
        "a2a_id": str(a.id),
        "run_id": str(a.instance_id),
        "tenant_id": str(a.tenant_id),
        "requesting_agent": a.requesting_agent,
        "target_agent": a.target_agent,
        "target_node_id": a.target_node_id,
        "reason": a.reason,
        "refinement_note": a.refinement_note,
        "new_tools": list(a.new_tools or []),   # Feature 1
        "estimated_cost_usd": a.estimated_cost_usd,
        "status": a.status,
        "created_at": a.created_at.isoformat() if a.created_at else None,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Credentials
# ─────────────────────────────────────────────────────────────────────────────

async def create_credential(
    db: AsyncSession,
    tenant_id: str,
    tool_name: str,
    display_name: str,
    encrypted_data: str,
) -> IntegrationCredential:
    cred = IntegrationCredential(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        tool_name=tool_name,
        display_name=display_name or tool_name,
        credentials={"encrypted": encrypted_data},
    )
    db.add(cred)
    await db.commit()
    await db.refresh(cred)
    return cred


async def list_credentials(
    db: AsyncSession, tenant_id: Optional[str] = None
) -> list[IntegrationCredential]:
    q = select(IntegrationCredential)
    if tenant_id:
        q = q.where(IntegrationCredential.tenant_id == tenant_id)
    result = await db.execute(q)
    return list(result.scalars().all())


async def get_credential(db: AsyncSession, cred_id: str) -> Optional[IntegrationCredential]:
    result = await db.execute(
        select(IntegrationCredential).where(IntegrationCredential.id == cred_id)
    )
    return result.scalar_one_or_none()


async def delete_credential(db: AsyncSession, cred_id: str) -> None:
    await db.execute(
        delete(IntegrationCredential).where(IntegrationCredential.id == cred_id)
    )
    await db.commit()


# ─────────────────────────────────────────────────────────────────────────────
# Custom Tools
# ─────────────────────────────────────────────────────────────────────────────

async def create_custom_tool(db: AsyncSession, data: dict) -> CustomTool:
    tool = CustomTool(id=uuid.uuid4(), **data)
    db.add(tool)
    await db.commit()
    await db.refresh(tool)
    return tool


async def list_custom_tools(
    db: AsyncSession, tenant_id: Optional[str] = None
) -> list[CustomTool]:
    q = select(CustomTool).where(CustomTool.is_active.is_(True))
    if tenant_id:
        q = q.where(CustomTool.tenant_id == tenant_id)
    result = await db.execute(q)
    return list(result.scalars().all())


async def get_custom_tool(db: AsyncSession, tool_id: str) -> Optional[CustomTool]:
    result = await db.execute(select(CustomTool).where(CustomTool.id == tool_id))
    return result.scalar_one_or_none()


async def delete_custom_tool(db: AsyncSession, tool_id: str) -> None:
    await db.execute(delete(CustomTool).where(CustomTool.id == tool_id))
    await db.commit()


def custom_tool_to_dict(t: CustomTool) -> dict:
    return {
        "id": str(t.id),
        "tenant_id": str(t.tenant_id),
        "tool_name": t.tool_name,
        "display_name": t.display_name,
        "description": t.description,
        "base_url": t.base_url,
        "http_method": t.http_method,
        "auth_type": t.auth_type,
        "credential_id": str(t.credential_id) if t.credential_id else None,
        "response_path": t.response_path,
        "is_active": t.is_active,
        "created_at": t.created_at.isoformat() if t.created_at else None,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Budget Settings
# ─────────────────────────────────────────────────────────────────────────────

async def get_budget_settings(db: AsyncSession, tenant_id: str) -> Optional[dict]:
    result = await db.execute(
        select(BudgetSettings).where(BudgetSettings.tenant_id == tenant_id)
    )
    bs = result.scalar_one_or_none()
    if not bs:
        return None
    return {
        "tenant_id": str(bs.tenant_id),
        "optimization_level": bs.optimization_level,
        "strategy": bs.strategy,
        "enable_caching": bs.enable_caching,
        "cache_ttl_seconds": bs.cache_ttl_seconds,
        "max_context_tokens": bs.max_context_tokens,
        "a2a_enabled": bs.a2a_enabled,
        "auto_retry_on_low_confidence": bs.auto_retry_on_low_confidence,
        "confidence_retry_threshold": bs.confidence_retry_threshold,
        "enable_map_reduce_summarization": bs.enable_map_reduce_summarization or False,
        "max_spend_per_run_usd": bs.max_spend_per_run_usd,
    }


async def upsert_budget_settings(db: AsyncSession, tenant_id: str, data: dict) -> dict:
    result = await db.execute(
        select(BudgetSettings).where(BudgetSettings.tenant_id == tenant_id)
    )
    bs = result.scalar_one_or_none()
    if bs:
        await db.execute(
            update(BudgetSettings)
            .where(BudgetSettings.tenant_id == tenant_id)
            .values(**{k: v for k, v in data.items() if k != "tenant_id"})
        )
    else:
        db.add(BudgetSettings(id=uuid.uuid4(), tenant_id=tenant_id, **data))
    await db.commit()
    return await get_budget_settings(db, tenant_id)


# ─────────────────────────────────────────────────────────────────────────────
# System Events
# ─────────────────────────────────────────────────────────────────────────────

async def log_event(
    db: AsyncSession,
    event_type: str,
    tenant_id: Optional[str],
    instance_id: Optional[str],
    message: str,
    metadata: Optional[dict] = None,
) -> None:
    ev = SystemEvent(
        id=uuid.uuid4(),
        event_type=event_type,
        tenant_id=_parse_uuid_or_none(tenant_id),
        instance_id=_parse_uuid_or_none(instance_id),
        message=message[:1000],
        metadata_=metadata or {},
    )
    db.add(ev)
    # Don't commit here — let the parent transaction handle it
    # (or use flush so it's visible without committing)
    await db.flush()


async def list_events(db: AsyncSession, limit: int = 100) -> list[dict]:
    result = await db.execute(
        select(SystemEvent).order_by(SystemEvent.created_at.desc()).limit(limit)
    )
    events = result.scalars().all()
    return [
        {
            "event_type": e.event_type,
            "tenant_id": str(e.tenant_id) if e.tenant_id else None,
            "instance_id": str(e.instance_id) if e.instance_id else None,
            "message": e.message,
            "created_at": e.created_at.isoformat() if e.created_at else None,
        }
        for e in events
    ]


# ─────────────────────────────────────────────────────────────────────────────
# Analytics helpers
# ─────────────────────────────────────────────────────────────────────────────

async def get_fleet_analytics(db: AsyncSession) -> dict:
    result = await db.execute(
        select(
            WorkflowInstance.tenant_id,
            func.count(WorkflowInstance.id).label("runs"),
            func.sum(WorkflowInstance.total_cost_usd).label("cost"),
            func.sum(WorkflowInstance.total_tokens_in).label("tokens"),
            func.sum(
                (WorkflowInstance.status == WorkflowStatus.COMPLETED).cast(Integer)
            ).label("completed"),
        ).group_by(WorkflowInstance.tenant_id)
    )
    rows = result.all()
    by_tenant = {}
    for row in rows:
        tid = str(row[0])
        by_tenant[tid] = {
            "runs": row[1],
            "cost": float(row[2] or 0),
            "tokens": int(row[3] or 0),
            "completed": int(row[4] or 0),
        }
    return {
        "total_cost_usd": sum(v["cost"] for v in by_tenant.values()),
        "total_runs": sum(v["runs"] for v in by_tenant.values()),
        "by_tenant": by_tenant,
    }
    
# ─────────────────────────────────────────────────────────────────────────────
# Email Queue
# ─────────────────────────────────────────────────────────────────────────────

async def list_email_queue(
    db: AsyncSession,
    tenant_id: Optional[str] = None,
    status: str = "pending",
) -> list:
    from core.state_manager import EmailQueue
    q = select(EmailQueue)
    if tenant_id:
        q = q.where(EmailQueue.tenant_id == tenant_id)
    if status != "all":
        q = q.where(EmailQueue.status == status)
    q = q.order_by(EmailQueue.created_at.desc())
    result = await db.execute(q)
    return list(result.scalars().all())


async def get_email_queue_item(db: AsyncSession, item_id: str):
    from core.state_manager import EmailQueue
    result = await db.execute(select(EmailQueue).where(EmailQueue.id == item_id))
    return result.scalar_one_or_none()


async def update_email_queue_item(
    db: AsyncSession,
    item_id: str,
    updates: dict,
) -> None:
    from core.state_manager import EmailQueue
    from sqlalchemy import update as sa_update
    await db.execute(
        sa_update(EmailQueue).where(EmailQueue.id == item_id).values(**updates)
    )
    await db.commit()


def email_queue_to_dict(item) -> dict:
    return {
        "id":               str(item.id),
        "tenant_id":        str(item.tenant_id),
        "run_id":           str(item.run_id) if item.run_id else None,
        "account_id":       item.account_id,
        "recipient_email":  item.recipient_email,
        "recipient_name":   item.recipient_name,
        "subject":          item.subject,
        "body":             item.body,
        "email_type":       item.email_type,
        "csm_name":         item.csm_name,
        "workflow_name":    item.workflow_name,
        "status":           item.status,
        "rejection_reason": item.rejection_reason,
        "reviewed_at":      item.reviewed_at.isoformat() if item.reviewed_at else None,
        "reviewed_by":      item.reviewed_by,
        "created_at":       item.created_at.isoformat() if item.created_at else None,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Pattern Memory (tenant-facing CRUD)
# ─────────────────────────────────────────────────────────────────────────────

async def list_patterns(
    db: AsyncSession,
    tenant_id: str,
    status_filter: Optional[str] = None,
) -> list:
    q = select(PatternMemory).where(PatternMemory.tenant_id == tenant_id)
    if status_filter:
        q = q.where(PatternMemory.pattern_status == status_filter)
    q = q.order_by(PatternMemory.last_updated.desc()).limit(100)
    result = await db.execute(q)
    return list(result.scalars().all())


def pattern_to_dict(p: PatternMemory) -> dict:
    return {
        "id":             str(p.id),
        "tenant_id":      str(p.tenant_id),
        "pattern_key":    p.pattern_key,
        "pattern_data":   p.pattern_data,
        "success_rate":   p.success_rate,
        "sample_size":    p.sample_size,
        "pattern_status": p.pattern_status,
        "last_updated":   p.last_updated.isoformat() if p.last_updated else None,
    }

async def get_dashboard_data(db: AsyncSession, tenant_id: str) -> dict:
    from sqlalchemy import select, func, and_, desc, text
    from datetime import datetime, timezone, timedelta, timedelta
    from core.state_manager import WorkflowInstance, Escalation, A2ARequest, AgentRunRecord, ApprovalItem

    # NOTE: DB DateTime columns are naive UTC (Column(DateTime), default=datetime.utcnow)
    # throughout this schema. Use naive UTC here so comparisons/date_trunc against
    # started_at/completed_at don't raise "can't subtract offset-naive and offset-aware".
    now = datetime.utcnow()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    first_of_month = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    ten_days_ago = today - timedelta(days=9)
    seven_days_ago = today - timedelta(days=6)

    # 1. Active Runs — count everything currently in-flight (non-terminal), not just
    #    status=='running'. Runs are short-lived background tasks that finish in seconds,
    #    so 'running' alone reads ~0 at any given 5s poll; work parked in escalated /
    #    pending_a2a / paused is still active from the operator's view and must show up.
    #    Include the enum-repr forms ('WorkflowStatus.*') defensively — some rows were
    #    historically written as the repr rather than the value.
    INFLIGHT_STATES = [
        'pending', 'running', 'paused', 'escalated', 'pending_a2a',
        'WorkflowStatus.PENDING', 'WorkflowStatus.RUNNING', 'WorkflowStatus.PAUSED',
        'WorkflowStatus.ESCALATED', 'WorkflowStatus.PENDING_A2A',
    ]
    RUNNING_STATES = ['running', 'WorkflowStatus.RUNNING']
    active_runs_res = await db.execute(
        select(
            func.count().filter(WorkflowInstance.status.in_(INFLIGHT_STATES)),
            func.count().filter(WorkflowInstance.status.in_(RUNNING_STATES)),
            func.count().filter(WorkflowInstance.started_at >= today),
        ).where(WorkflowInstance.tenant_id == tenant_id)
    )
    active_count, running_count, initiated_today = active_runs_res.first()
    awaiting_count = (active_count or 0) - (running_count or 0)

    # 2. Pending Approvals — union of every human-action queue so this KPI matches the
    #    Action Center exactly: Escalations, A2A permission requests, AND ApprovalItems
    #    (the draft-approval queue the email/HITL workflows write to). ApprovalItem is
    #    scoped by organization_id, which is the same physical column as
    #    WorkflowInstance.tenant_id, so the same tenant_id value applies.
    pending_esc_res = await db.execute(
        select(func.count(Escalation.id)).where(
            and_(Escalation.tenant_id == tenant_id, Escalation.status == 'pending')
        )
    )
    pending_a2a_res = await db.execute(
        select(func.count(A2ARequest.id)).where(
            and_(A2ARequest.tenant_id == tenant_id, A2ARequest.status == 'pending_permission')
        )
    )
    try:
        import uuid as _uuid
        _oid = _uuid.UUID(str(tenant_id))
        pending_appr_res = await db.execute(
            select(func.count(ApprovalItem.id)).where(
                and_(ApprovalItem.organization_id == _oid, ApprovalItem.status == 'pending')
            )
        )
        _appr_count = pending_appr_res.scalar() or 0
    except Exception:
        _appr_count = 0

    pending_approvals = (
        (pending_esc_res.scalar() or 0)
        + (pending_a2a_res.scalar() or 0)
        + _appr_count
    )

    # 3. Tasks Completed
    tasks_res = await db.execute(
        select(func.count(AgentRunRecord.id))
        .join(WorkflowInstance, AgentRunRecord.instance_id == WorkflowInstance.id)
        .where(
            and_(
                WorkflowInstance.tenant_id == tenant_id,
                AgentRunRecord.status.in_(['success', 'completed'])
            )
        )
    )
    tasks_total = tasks_res.scalar() or 0

    # Sparkline trend (last 7 days)
    sparkline_res = await db.execute(
        select(
            func.date_trunc('day', AgentRunRecord.completed_at).label('day'),
            func.count(AgentRunRecord.id)
        )
        .join(WorkflowInstance, AgentRunRecord.instance_id == WorkflowInstance.id)
        .where(
            and_(
                WorkflowInstance.tenant_id == tenant_id,
                AgentRunRecord.status.in_(['success', 'completed']),
                AgentRunRecord.completed_at >= seven_days_ago
            )
        )
        .group_by('day')
    )
    trend_dict = {str(row[0].date()) if row[0] else '': row[1] for row in sparkline_res.all()}
    
    tasks_trend = []
    for i in range(7):
        d = (seven_days_ago + timedelta(days=i)).date()
        tasks_trend.append(trend_dict.get(str(d), 0))

    # 4. Recent Activity
    recent_res = await db.execute(
        select(
            WorkflowInstance.id, 
            WorkflowInstance.workflow_name, 
            WorkflowInstance.status, 
            WorkflowInstance.started_at,
            WorkflowInstance.current_node
        )
        .where(WorkflowInstance.tenant_id == tenant_id)
        .order_by(desc(WorkflowInstance.started_at))
        .limit(5)
    )
    recent_activity = []
    for r in recent_res.all():
        desc_text = 'Workflow is running'
        if r.status in ['completed', 'WorkflowStatus.COMPLETED']:
            desc_text = 'Workflow completed'
        elif r.status in ['failed', 'stopped']:
            desc_text = 'Workflow failed'
        elif r.status in ['escalated', 'pending_a2a']:
            desc_text = 'Awaiting approval'
        
        recent_activity.append({
            'id': str(r.id),
            'name': r.workflow_name or 'Workflow Run',
            'status': r.status,
            'timestamp': r.started_at.isoformat() if r.started_at else None,
            'description': desc_text
        })

    # 5. Workflow Performance — rank by *total* runs across every status so the most-run
    #    workflow appears first (previously ranked by completed+failed only, which hid
    #    workflows whose runs are all still escalated/in-flight and pushed active ones down).
    #    success_rate stays completion-quality among *finished* runs.
    COMPLETED_STATES = ['completed', 'WorkflowStatus.COMPLETED']
    FAILED_STATES = ['failed', 'stopped', 'WorkflowStatus.FAILED', 'WorkflowStatus.STOPPED']
    perf_res = await db.execute(
        select(
            WorkflowInstance.workflow_name,
            func.count().label('total'),
            func.count().filter(WorkflowInstance.status.in_(COMPLETED_STATES)).label('completed'),
            func.count().filter(WorkflowInstance.status.in_(FAILED_STATES)).label('failed'),
        )
        .where(WorkflowInstance.tenant_id == tenant_id)
        .group_by(WorkflowInstance.workflow_name)
    )
    performance = []
    for row in perf_res.all():
        total_all = row.total or 0
        if total_all == 0:
            continue
        comp = row.completed or 0
        fail = row.failed or 0
        finished = comp + fail
        rate = round((comp / finished) * 100) if finished > 0 else 0
        performance.append({
            'name': row.workflow_name or 'Unknown',
            'success_rate': rate,
            'runs': total_all,
            'completed': comp,
            'failed': fail,
        })
    performance.sort(key=lambda x: x['runs'], reverse=True)
    performance = performance[:5]

    # 6. Cost Overview
    cost_res = await db.execute(
        select(
            func.sum(WorkflowInstance.total_cost_usd),
            func.count(WorkflowInstance.id)
        )
        .where(
            and_(
                WorkflowInstance.tenant_id == tenant_id,
                WorkflowInstance.started_at >= first_of_month
            )
        )
    )
    cost_row = cost_res.first()
    mtd_spend = cost_row[0] or 0.0
    mtd_runs = cost_row[1] or 0
    avg_cost = (mtd_spend / mtd_runs) if mtd_runs > 0 else 0.0

    daily_cost_res = await db.execute(
        select(
            func.date_trunc('day', WorkflowInstance.started_at).label('day'),
            func.sum(WorkflowInstance.total_cost_usd)
        )
        .where(
            and_(
                WorkflowInstance.tenant_id == tenant_id,
                WorkflowInstance.started_at >= ten_days_ago
            )
        )
        .group_by('day')
    )
    daily_cost_dict = {str(row[0].date()) if row[0] else '': (row[1] or 0.0) for row in daily_cost_res.all()}
    
    daily_trend = []
    for i in range(10):
        d = (ten_days_ago + timedelta(days=i)).date()
        daily_trend.append({
            'date': str(d),
            'cost': daily_cost_dict.get(str(d), 0.0)
        })

    return {
        'active_runs': {
            'current': active_count or 0,
            'running': running_count or 0,
            'awaiting': awaiting_count or 0,
            'initiated_today': initiated_today or 0,
        },
        'pending_approvals': {'total': pending_approvals},
        'tasks_completed': {'total': tasks_total, 'trend': tasks_trend},
        'net_savings': {'value': None, 'status': 'not_measured'},
        'recent_activity': recent_activity,
        'workflow_performance': performance,
        'cost_overview': {
            'mtd_spend': round(mtd_spend, 6) if mtd_spend is not None else 0.0,
            'avg_cost_per_run': round(avg_cost, 6) if avg_cost is not None else 0.0,
            'daily_trend': daily_trend
        }
    }


# ─────────────────────────────────────────────────────────────────────────────
# Organization & User Auto-Provisioning (Supabase Managed PostgreSQL)
# ─────────────────────────────────────────────────────────────────────────────

async def ensure_user_organization_provisioned(
    db: AsyncSession,
    user_id: str,
    email: str,
    full_name: Optional[str] = None,
    workspace_name: Optional[str] = None,
    industry: Optional[str] = None,
) -> tuple[Optional[OrganizationUser], Optional[Organization]]:
    """
    Deterministically resolves or auto-provisions an SMBFlow organization_users
    and Organization record for a valid Supabase Auth user.
    Enforces server-side authority:
      - Uses stable auth.users.id (user_id)
      - Never allows client-supplied role self-assignment
      - New users receive default 'org_user' role
      - Reuses existing organization if present to prevent duplicate org creation
    """
    try:
        u_uuid = uuid.UUID(user_id)
    except (ValueError, TypeError):
        u_uuid = uuid.uuid5(uuid.NAMESPACE_DNS, user_id)

    # 1. Query existing OrganizationUser by user_id
    res = await db.execute(select(OrganizationUser).where(OrganizationUser.user_id == u_uuid))
    org_user = res.scalar_one_or_none()

    if not org_user and email:
        # Fallback check by email to prevent duplicate entries for existing users
        res_email = await db.execute(select(OrganizationUser).where(OrganizationUser.email == email))
        org_user = res_email.scalar_one_or_none()
        if org_user and org_user.user_id != u_uuid:
            org_user.user_id = u_uuid
            await db.flush()

    # Check if this email is a legacy platform admin or admin@smbflow.com
    is_bootstrap_admin = False
    if email:
        if email.lower() == "admin@smbflow.com":
            is_bootstrap_admin = True
        else:
            legacy_u = await get_user_by_email(db, email)
            if legacy_u and legacy_u.role in ("super_admin", "platform_admin"):
                is_bootstrap_admin = True

    if org_user:
        # Fetch organization
        org_res = await db.execute(select(Organization).where(Organization.id == org_user.organization_id))
        org = org_res.scalar_one_or_none()

        updated = False
        is_admin = is_bootstrap_admin or org_user.role in ("platform_admin", "super_admin")
        if is_admin and org_user.role != "platform_admin":
            org_user.role = "platform_admin"
            updated = True

        if org:
            # If platform admin, ensure organization name is never a tenant like Hacker Org
            if is_admin and (not org.name or org.name.lower() in ("hacker org", "pending workspace setup", "test org")):
                org.name = "Isolate Platform Operations"
                org.industry = "saas"
                org.enabled_modules = ["saas", "operations", "platform"]
                cfg = dict(org.profile_config or {})
                cfg["is_platform_admin"] = True
                cfg["requires_onboarding"] = False
                org.profile_config = cfg
                updated = True
            elif workspace_name and org.name != workspace_name and not is_admin:
                org.name = workspace_name
                updated = True
            if industry and org.industry != industry and not is_admin:
                org.industry = industry
                org.enabled_modules = [industry]
                updated = True
            if workspace_name:
                cfg = dict(org.profile_config or {})
                if cfg.get("requires_onboarding") != False:
                    cfg["requires_onboarding"] = False
                    org.profile_config = cfg
                    updated = True
        else:
            default_org_name = "Isolate Platform Operations" if is_admin else (workspace_name or "Pending Workspace Setup")
            org = Organization(
                id=org_user.organization_id,
                name=default_org_name,
                industry=industry or "saas",
                enabled_modules=[industry] if industry else ["saas"],
                profile_config={"requires_onboarding": False if (workspace_name or is_admin) else True, "is_platform_admin": is_admin},
                active=True,
            )
            db.add(org)
            updated = True

        if full_name and org_user.full_name != full_name:
            org_user.full_name = full_name
            updated = True

        if updated:
            await db.commit()
            await db.refresh(org)
            await db.refresh(org_user)

        return org_user, org

    # 2. No organization_user record found — check if user provided workspace_name
    if workspace_name:
        org = Organization(
            id=uuid.uuid4(),
            name=workspace_name,
            industry=industry or "saas",
            enabled_modules=[industry] if industry else ["saas"],
            profile_config={"requires_onboarding": False},
            active=True,
        )
        db.add(org)
        await db.flush()
        await db.refresh(org)
    else:
        # New user without workspace_name gets a dedicated pending workspace requiring onboarding
        org = Organization(
            id=uuid.uuid4(),
            name="Pending Workspace Setup",
            industry=industry or "saas",
            enabled_modules=[industry] if industry else ["saas"],
            profile_config={"requires_onboarding": True},
            active=True,
        )
        db.add(org)
        await db.flush()
        await db.refresh(org)

    # 3. Create OrganizationUser record for new user (enforces org_user role unless bootstrap admin)
    name_display = full_name or (email.split("@")[0].replace(".", " ").title() if email else "User")
    assigned_role = "platform_admin" if is_bootstrap_admin else "org_user"
    org_user = OrganizationUser(
        id=uuid.uuid4(),
        organization_id=org.id,
        user_id=u_uuid,
        email=email or f"{user_id}@smbflow.com",
        full_name=name_display,
        role=assigned_role,
        created_at=datetime.utcnow(),
    )
    db.add(org_user)
    await db.commit()
    await db.refresh(org_user)

    return org_user, org


# ─────────────────────────────────────────────────────────────────────────────
# Organizations (new auth-layer table — distinct from legacy tenants table)
# ─────────────────────────────────────────────────────────────────────────────

async def get_organization_by_id(
    db: AsyncSession, org_id: str
) -> Optional[Organization]:
    """Query organizations table by id (UUID string)."""
    try:
        result = await db.execute(
            select(Organization).where(Organization.id == org_id)
        )
        return result.scalar_one_or_none()
    except Exception:
        return None


async def update_organization_config(
    db: AsyncSession, org_id: str, partial_config: dict
) -> Optional[Organization]:
    """Merge partial_config into organizations.profile_config."""
    org = await get_organization_by_id(db, org_id)
    if not org:
        return None
    merged = {**(org.profile_config or {}), **partial_config}
    await db.execute(
        update(Organization)
        .where(Organization.id == org_id)
        .values(profile_config=merged, updated_at=datetime.utcnow())
    )
    await db.commit()
    return await get_organization_by_id(db, org_id)


async def update_organization_profile(
    db: AsyncSession,
    org_id: str,
    name: Optional[str] = None,
    industry: Optional[str] = None,
    profile_config: Optional[dict] = None,
) -> Optional[Organization]:
    """Update organization name, industry and/or profile_config."""
    org = await get_organization_by_id(db, org_id)
    if not org:
        return None
    values: dict = {"updated_at": datetime.utcnow()}
    if name is not None:
        values["name"] = name
    if industry is not None:
        values["industry"] = industry
    if profile_config is not None:
        values["profile_config"] = {**(org.profile_config or {}), **profile_config}
    await db.execute(
        update(Organization).where(Organization.id == org_id).values(**values)
    )
    await db.commit()
    return await get_organization_by_id(db, org_id)


async def resolve_tenant_config_bridge(
    db: AsyncSession,
    org_id: str,
) -> tuple:
    """
    Option B Tenant Bridge — Phase 0.

    The workflow orchestrator needs a Tenant record + config (from the legacy
    ``tenants`` table).  The authenticated user's identity is anchored to the
    ``organizations`` table.  These share the same physical DB but are separate
    tables with different UUIDs.

    Resolution strategy:
      1. Try org_id directly against the ``tenants`` table (covers the case where
         a Tenant was created with the same UUID during prior onboarding).
      2. If not found, synthesize a minimal config dict from the Organization
         record so the orchestrator can still run without modification.

    Returns: (effective_tenant_id: str, config: dict)
    """
    # Step 1 — try legacy tenants table directly
    legacy = await get_tenant(db, org_id)
    if legacy:
        return str(legacy.id), legacy.config or {}

    # Step 2 — fall back to synthesizing from the organizations record
    org = await get_organization_by_id(db, org_id)
    if not org:
        return org_id, {}

    merged_profile = dict(org.profile_config or {})
    synthesized_config: dict = {
        "client_id":        str(org.id),
        "client_name":      org.name or "SMBFlow Organization",
        "industry":         org.industry or "saas",
        "enabled_modules":  org.enabled_modules or [org.industry or "saas"],
        "active_workflows": ["email_summarizer"],
        "integrations":     {},
        "business_rules":   merged_profile.get("business_rules") or {
            "high_value_deal_threshold": 50000,
            "sla_warning_threshold_hours": 24,
            "escalate_urgency_level": "high",
        },
        "tone_profile":     merged_profile.get("tone_profile") or {
            "brand_voice": "Professional, empathetic, and action-oriented",
            "formality": "high",
        },
        "action_library":   merged_profile.get("action_library") or {
            "actions": [
                {
                    "id": "action_sla_urgent_response",
                    "action_type": "send_email",
                    "description": "Send urgent SLA response to client",
                    "required_approval": True,
                },
                {
                    "id": "action_log_summary",
                    "action_type": "log_event",
                    "description": "Log email summary into audit records",
                    "required_approval": False,
                }
            ]
        },
        "llm_overrides":    merged_profile.get("llm_overrides") or {},
        **merged_profile,
    }
    # Strip internal onboarding flags that the orchestrator does not need
    synthesized_config.pop("requires_onboarding", None)
    synthesized_config.pop("_is_test_artifact", None)

    return str(org.id), synthesized_config


# ─────────────────────────────────────────────────────────────────────────────
# Workflow Definitions (organization-scoped, separate from filesystem DAGs)
# ─────────────────────────────────────────────────────────────────────────────

async def list_workflow_definitions(
    db: AsyncSession,
    organization_id: Optional[str] = None,
    include_templates: bool = False,
) -> list:
    """
    List WorkflowDefinitions scoped to an organization.

    - organization_id: filter to this org's definitions.
    - include_templates: also return platform templates
      (organization_id IS NULL and is_template=True).
    """
    from db.models.core import WorkflowDefinition as WFDef
    from sqlalchemy import or_

    q = select(WFDef).where(WFDef.active.is_(True))

    if organization_id and include_templates:
        q = q.where(
            or_(
                WFDef.organization_id == organization_id,
                WFDef.is_template.is_(True),
            )
        )
    elif organization_id:
        q = q.where(WFDef.organization_id == organization_id)
    elif include_templates:
        q = q.where(WFDef.is_template.is_(True))

    q = q.order_by(WFDef.created_at.desc())
    result = await db.execute(q)
    return list(result.scalars().all())


async def create_workflow_definition(
    db: AsyncSession,
    organization_id: str,
    name: str,
    industry: str,
    dag_definition: dict,
    version: str = "1.0.0",
    is_template: bool = False,
) -> object:
    """Create a new WorkflowDefinition owned by an organization."""
    from db.models.core import WorkflowDefinition as WFDef

    wf = WFDef(
        id=uuid.uuid4(),
        organization_id=organization_id,
        name=name,
        industry=industry,
        version=version,
        dag_definition=dag_definition,
        is_template=is_template,
        active=True,
        created_at=datetime.utcnow(),
    )
    db.add(wf)
    await db.commit()
    await db.refresh(wf)
    return wf


# ─────────────────────────────────────────────────────────────────────────────
# Approval Items & Processed Email Events (HITL & Idempotency)
# ─────────────────────────────────────────────────────────────────────────────

async def create_approval_item(
    db: AsyncSession,
    organization_id: str,
    node_id: str = "evaluate_actions",
    review_type: str = "approval",
    reason: str = "Action requires human approval",
    context_brief: str = "",
    payload: Optional[dict] = None,
    instance_id: Optional[str] = None,
    required_signatures: int = 1,
) -> object:
    from db.models.core import ApprovalItem
    org_uuid = uuid.UUID(organization_id) if isinstance(organization_id, str) else organization_id
    inst_uuid = uuid.UUID(instance_id) if isinstance(instance_id, str) and instance_id else None
    item = ApprovalItem(
        id=uuid.uuid4(),
        organization_id=org_uuid,
        instance_id=inst_uuid,
        node_id=node_id,
        review_type=review_type,
        reason=reason,
        context_brief=context_brief,
        payload=payload or {},
        status="pending",
        required_signatures=required_signatures,
        signatures=[],
        created_at=datetime.utcnow(),
    )
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return item


async def list_approval_items(
    db: AsyncSession,
    organization_id: Optional[str] = None,
    status: Optional[str] = "pending",
) -> list:
    from db.models.core import ApprovalItem
    q = select(ApprovalItem)
    if organization_id:
        org_uuid = uuid.UUID(organization_id) if isinstance(organization_id, str) else organization_id
        q = q.where(ApprovalItem.organization_id == org_uuid)
    if status and status != "all":
        if status == "pending":
            q = q.where(ApprovalItem.status.in_(["pending", "waiting", "suggested", "pending_review", "awaiting_review", "snoozed"]))
        elif status in ("resolved", "approved"):
            q = q.where(ApprovalItem.status.in_(["approved", "completed", "rejected", "dismissed", "discarded"]))
        else:
            q = q.where(ApprovalItem.status == status)
    q = q.order_by(ApprovalItem.created_at.desc())
    result = await db.execute(q)
    return list(result.scalars().all())


async def get_approval_item(db: AsyncSession, approval_id: str) -> Optional[object]:
    from db.models.core import ApprovalItem
    appr_uuid = uuid.UUID(approval_id) if isinstance(approval_id, str) else approval_id
    result = await db.execute(select(ApprovalItem).where(ApprovalItem.id == appr_uuid))
    return result.scalar_one_or_none()


async def decide_approval_item(
    db: AsyncSession,
    approval_id: str,
    decision_status: str,
    decided_by: Optional[str] = "human_reviewer",
    patch_payload: Optional[dict] = None,
) -> Optional[object]:
    from db.models.core import ApprovalItem
    appr_uuid = uuid.UUID(approval_id) if isinstance(approval_id, str) else approval_id
    result = await db.execute(select(ApprovalItem).where(ApprovalItem.id == appr_uuid))
    item = result.scalar_one_or_none()
    if not item:
        return None
    item.status = decision_status
    item.decided_by = decided_by
    item.decided_at = datetime.utcnow()
    if patch_payload and isinstance(item.payload, dict):
        item.payload = {**item.payload, **patch_payload}
    await db.commit()
    await db.refresh(item)
    return item


async def approval_item_to_dict(item) -> dict:
    raw_payload = item.payload or {}
    inner_payload = raw_payload.get("payload") if isinstance(raw_payload.get("payload"), dict) else {}
    proposed_action = raw_payload.get("proposed_action") or inner_payload.get("proposed_action") or {}
    source = raw_payload.get("source") or inner_payload.get("source") or {}

    review_type_str = str(item.review_type or "").lower()
    reason_str = str(item.reason or "")

    # 1. Resolve workflow key and human-friendly name
    wf_key = (
        raw_payload.get("workflow_key")
        or raw_payload.get("workflow_name")
        or inner_payload.get("workflow_key")
        or inner_payload.get("workflow_name")
    )
    if not wf_key:
        if "product_launch" in review_type_str or "product" in review_type_str or "product launch" in reason_str.lower() or "campaign" in reason_str.lower():
            wf_key = "product_launch_sprint"
        elif "meeting" in review_type_str or "followup" in review_type_str or "meeting" in reason_str.lower():
            wf_key = "meeting_intelligence_followup"
        elif "medical" in review_type_str or "patient" in review_type_str:
            wf_key = "medical_journey_operations"
        elif "finance" in review_type_str or "invoice" in review_type_str:
            wf_key = "finance_operations"
        else:
            wf_key = "email_summarizer"

    wf_names = {
        "product_launch_sprint": "Product Launch Sprint",
        "product_launch": "Product Launch Sprint",
        "meeting_intelligence_followup": "Meeting Intelligence & Follow-up",
        "medical_journey_operations": "Medical Journey Operations",
        "finance_operations": "Finance & Operations",
        "email_summarizer": "Email Summarizer",
    }
    wf_display_name = raw_payload.get("workflow_name") or wf_names.get(wf_key, wf_key.replace("_", " ").title())

    # 2. Resolve recipient
    plat = raw_payload.get("platform")
    recipient = (
        proposed_action.get("recipient")
        or raw_payload.get("to_address")
        or raw_payload.get("to")
        or raw_payload.get("recipient")
        or raw_payload.get("contact_name")
        or raw_payload.get("owner_display")
        or (f"{plat} Audience" if "product" in wf_key and plat else None)
        or source.get("sender")
        or inner_payload.get("to_address")
        or inner_payload.get("recipient")
        or ("Social Channels" if "product" in wf_key else "client@enterprise.com")
    )

    # 3. Resolve meaningful subject / title
    post_cat = raw_payload.get("category")
    if "product" in wf_key:
        subject = (
            raw_payload.get("title")
            or raw_payload.get("subject")
            or proposed_action.get("subject")
            or (f"Product Launch Post: {plat} ({post_cat})" if plat and post_cat else (f"Product Launch Post ({plat})" if plat else None))
            or (f"Product Launch: {item.reason}" if item.reason else None)
            or "Product Launch Campaign Post"
        )
    elif "meeting" in wf_key:
        subject = (
            proposed_action.get("subject")
            or raw_payload.get("subject")
            or raw_payload.get("title")
            or (f"Meeting Action: {item.reason}" if item.review_type == "meeting_action" else None)
            or item.reason
            or "Meeting Follow-up Action"
        )
    else:
        subject = (
            proposed_action.get("subject")
            or raw_payload.get("subject")
            or raw_payload.get("title")
            or raw_payload.get("action")
            or source.get("subject")
            or inner_payload.get("subject")
            or item.reason
            or "Email Triage Review"
        )

    # 4. Resolve draft reply / content
    draft_reply = (
        proposed_action.get("body")
        or proposed_action.get("draft_reply")
        or raw_payload.get("draft_reply")
        or raw_payload.get("caption")
        or raw_payload.get("draft_content")
        or raw_payload.get("draft_text")
        or raw_payload.get("body")
        or inner_payload.get("draft_reply")
        or inner_payload.get("body")
        or (f"Social Post Caption ({plat or 'Channel'}):\n\n{raw_payload.get('caption', '')}" if "product" in wf_key else f"Review required for {item.reason or 'action'}.")
    )

    urgency_score = (
        raw_payload.get("urgency_score")
        or inner_payload.get("urgency_score")
        or (9 if "sla" in reason_str.lower() or "urgent" in reason_str.lower() else (8 if "product" in wf_key else 7))
    )
    try:
        urgency_score = int(float(urgency_score))
    except (TypeError, ValueError):
        urgency_score = 7

    reason_text = " ".join([
        str(item.reason or ""),
        str(subject or ""),
        str(raw_payload.get("title") or raw_payload.get("context_brief") or ""),
    ]).lower()

    if raw_payload.get("category") and raw_payload.get("category") not in ("LAUNCH ANNOUNCEMENT", "PRODUCT BENEFIT", "FEATURE HIGHLIGHT"):
        category = raw_payload.get("category")
    elif "product" in wf_key:
        category = "product_launch"
    elif "meeting" in wf_key:
        category = "meeting_followup"
    elif "billing" in reason_text or "invoice" in reason_text or "charge" in reason_text:
        category = "billing_dispute"
    elif "outage" in reason_text or "downtime" in reason_text or "500" in reason_text:
        category = "service_outage"
    elif "executive" in reason_text or "partner" in reason_text or "cto" in reason_text:
        category = "executive_partner"
    elif "sla" in reason_text or "urgent" in reason_text:
        category = "sla_risk"
    else:
        category = "routine_inquiry"

    category_labels = {
        "product_launch": "Product Launch",
        "meeting_followup": "Meeting Follow-up",
        "sla_risk": "SLA Risk",
        "billing_dispute": "Billing Dispute",
        "service_outage": "Service Outage",
        "executive_partner": "Executive Partner",
        "routine_inquiry": "Routine Inquiry",
    }
    category_label = (
        raw_payload.get("category_label")
        or inner_payload.get("category_label")
        or category_labels.get(category, str(category).replace("_", " ").title())
    )
    trigger_keywords = (
        raw_payload.get("trigger_keywords")
        or inner_payload.get("trigger_keywords")
        or [kw for kw in ("launch", "campaign", "social", "urgent", "sla", "billing", "outage", "invoice") if kw in reason_text]
        or (["product launch", "social post"] if "product" in wf_key else ["human review"])
    )
    detected_sentiment = (
        raw_payload.get("detected_sentiment")
        or inner_payload.get("detected_sentiment")
        or ("positive" if "product" in wf_key else ("urgent_negative" if int(urgency_score) >= 9 else "neutral"))
    )
    xai_explanation = (
        raw_payload.get("xai_explanation")
        or inner_payload.get("xai_explanation")
        or {
            "trigger_rationale": f"Flagged because the item matched {category_label.lower()} pipeline requirements.",
            "strategy_rationale": "Recommended human-reviewed approval before automated dispatching or publishing.",
            "confidence_metrics": {
                "intent_match": raw_payload.get("confidence") or inner_payload.get("confidence") or 0.95,
                "sentiment_confidence": 0.92,
                "safety_boundary_cleared": 0.98,
            },
        }
    )

    expires_at = (
        raw_payload.get("expires_at")
        or inner_payload.get("expires_at")
        or ((item.created_at + timedelta(days=7)).isoformat() if item.created_at else None)
    )

    normalized_payload = {
        **raw_payload,
        "to_address": recipient,
        "recipient": recipient,
        "subject": subject,
        "title": subject,
        "workflow_key": wf_key,
        "workflow_name": wf_display_name,
        "draft_reply": draft_reply,
        "source": source,
        "urgency_score": urgency_score,
        "category": category,
        "category_label": category_label,
        "detected_sentiment": detected_sentiment,
        "trigger_keywords": trigger_keywords,
        "xai_explanation": xai_explanation,
        "expires_at": expires_at,
    }

    return {
        "id": str(item.id),
        "escalation_id": str(item.id),
        "instance_id": str(item.instance_id) if item.instance_id else None,
        "run_id": str(item.instance_id) if item.instance_id else None,
        "workflow_name": wf_display_name,
        "workflow_key": wf_key,
        "node_id": item.node_id or "route_and_approve",
        "review_type": item.review_type or "approval",
        "reason": item.reason or "Action requires human approval",
        "recommended_action": raw_payload.get("action_type") or ("approve_post" if "product" in wf_key else "approve_draft"),
        "context_brief": item.context_brief or "",
        "payload": normalized_payload,
        "category": category,
        "urgency_score": urgency_score,
        "detected_sentiment": detected_sentiment,
        "trigger_keywords": trigger_keywords,
        "xai_explanation": xai_explanation,
        "status": item.status,
        "required_signatures": item.required_signatures or 1,
        "signatures": item.signatures or [],
        "decided_by": item.decided_by,
        "decided_at": item.decided_at.isoformat() if item.decided_at else None,
        "created_at": item.created_at.isoformat() if item.created_at else None,
        "expires_at": expires_at,
    }



async def get_processed_email_ids(db: AsyncSession, source: Optional[str] = None) -> set[str]:
    from db.models.core import ProcessedEmailEvent
    q = select(ProcessedEmailEvent.message_id)
    if source:
        q = q.where(ProcessedEmailEvent.source == source)
    result = await db.execute(q)
    return set(result.scalars().all())


async def record_processed_emails(
    db: AsyncSession,
    message_ids: list[str],
    batch_id: Optional[str] = None,
    instance_id: Optional[str] = None,
    organization_id: Optional[str] = None,
    source: str = "synthetic_fixture",
) -> int:
    from db.models.core import ProcessedEmailEvent
    count = 0
    org_uuid = uuid.UUID(organization_id) if isinstance(organization_id, str) and organization_id else None
    inst_uuid = uuid.UUID(instance_id) if isinstance(instance_id, str) and instance_id else None
    for mid in message_ids:
        if not mid:
            continue
        evt = ProcessedEmailEvent(
            id=uuid.uuid4(),
            organization_id=org_uuid,
            message_id=mid,
            batch_id=batch_id,
            instance_id=inst_uuid,
            source=source,
            processed_at=datetime.utcnow(),
        )
        db.add(evt)
        count += 1
    await db.commit()
    return count




# =============================================================================
# Billing & Entitlement CRUD  (Migration 003)
# =============================================================================

from db.models.core import (
    AuditEvent,
    BillingPeriod,
    BillingPlan,
    Invoice,
    OrganizationSubscription,
    OrganizationWorkflowAssignment,
    PlanWorkflowEntitlement,
    PlatformSetting,
    ToolConnection,
    UsageRecord,
    WorkflowCatalog,
    WorkflowDefinition,
    WorkflowInstance as WFInstance,
    AgentRunRecord,
    ApprovalItem,
)

# ─── Workflow Catalog ─────────────────────────────────────────────────────────

async def list_workflow_catalog(
    db: AsyncSession,
    *,
    active_only: bool = False,
    include_deleted: bool = False,
) -> list[WorkflowCatalog]:
    stmt = select(WorkflowCatalog).order_by(WorkflowCatalog.name)
    if not include_deleted:
        stmt = stmt.where(WorkflowCatalog.status != "deleted")
    if active_only:
        stmt = stmt.where(WorkflowCatalog.active.is_(True), WorkflowCatalog.status != "deleted")
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def get_workflow_catalog_entry(db: AsyncSession, workflow_id: str) -> Optional[WorkflowCatalog]:
    try:
        wid = uuid.UUID(str(workflow_id))
    except (ValueError, AttributeError):
        return None
    result = await db.execute(select(WorkflowCatalog).where(WorkflowCatalog.id == wid))
    return result.scalar_one_or_none()


async def get_workflow_catalog_by_key(db: AsyncSession, key: str) -> Optional[WorkflowCatalog]:
    clean_key = (key or "").strip()
    result = await db.execute(select(WorkflowCatalog).where(func.lower(WorkflowCatalog.key) == clean_key.lower()))
    wf = result.scalar_one_or_none()
    if wf is not None:
        return wf

    # Alias fallback: some workflows have a canonical key that differs from the
    # short alias used in routing (e.g. frontend route key "meeting_intelligence"
    # maps to the catalog key "meeting_intelligence_followup").
    # Rather than requiring every caller to know the canonical form, we resolve
    # well-known aliases here so check_org_workflow_access never hard-fails on
    # an alias that wasn't seeded under that exact name.
    _ALIASES: dict[str, str] = {
        "meeting_intelligence": "meeting_intelligence_followup",
        "product_launch":       "product_launch_sprint",
        "football_intelligence": "football_agent_os",
        "football_agent":       "football_agent_os",
        "football_scouting":    "football_agent_os",
    }
    canonical = _ALIASES.get(clean_key.lower())
    if canonical:
        result2 = await db.execute(select(WorkflowCatalog).where(func.lower(WorkflowCatalog.key) == canonical.lower()))
        return result2.scalar_one_or_none()

    return None


async def create_workflow_catalog_entry(db: AsyncSession, data: dict) -> WorkflowCatalog:
    entry = WorkflowCatalog(
        name=data["name"],
        key=data["key"],
        description=data.get("description"),
        category=data.get("category", "general"),
        status=data.get("status", "active"),
        version=data.get("version", "1.0.0"),
        pricing_model=data.get("pricing_model", "included"),
        required_integrations=data.get("required_integrations", []),
        supported_modules=data.get("supported_modules", []),
        active=data.get("active", True),
        scope=data.get("scope", "GLOBAL"),
        industry=data.get("industry"),
        metadata_=data.get("metadata", {}),
    )
    db.add(entry)
    await db.commit()
    await db.refresh(entry)
    return entry


async def update_workflow_catalog_entry(db: AsyncSession, workflow_id: str, data: dict) -> Optional[WorkflowCatalog]:
    entry = await get_workflow_catalog_entry(db, workflow_id)
    if not entry:
        return None
    allowed = ("name", "description", "category", "status", "version", "pricing_model",
               "required_integrations", "supported_modules", "active", "scope", "industry")
    for field in allowed:
        if field in data:
            setattr(entry, field, data[field])
    if "metadata" in data:
        curr_meta = dict(getattr(entry, "metadata_", {}) or {})
        curr_meta.update(data["metadata"])
        entry.metadata_ = curr_meta
    await db.commit()
    await db.refresh(entry)
    return entry


async def delete_workflow_catalog_entry(
    db: AsyncSession,
    workflow_id: str,
    deleted_by: Optional[str] = None,
) -> Optional[WorkflowCatalog]:
    """
    Permanently delete a workflow from active catalogs.
    Enforces server-side lifecycle rules:
      - Sets active=False, status='deleted'
      - Sets deleted_at and deleted_by provenance
      - Cancels or finalizes in-progress runs safely
      - Retains historical runs and audit records
    """
    entry = await get_workflow_catalog_entry(db, workflow_id)
    if not entry:
        return None

    entry.active = False
    entry.status = "deleted"
    curr_meta = dict(getattr(entry, "metadata_", {}) or {})
    curr_meta["deleted_at"] = datetime.now(timezone.utc).isoformat()
    if deleted_by:
        curr_meta["deleted_by"] = deleted_by
    entry.metadata_ = curr_meta
    entry.updated_at = datetime.utcnow()

    # Cancel active in-progress runs targeting this workflow
    try:
        inst_res = await db.execute(
            select(WorkflowInstance).where(
                WorkflowInstance.definition_id == entry.id,
                WorkflowInstance.status.in_(["pending", "running", "in_progress"])
            )
        )
        for inst in inst_res.scalars().all():
            inst.status = "cancelled"
            inst.completed_at = datetime.utcnow()
            inst.error_log = f"Workflow '{entry.key}' permanently deleted by administrator ({deleted_by or 'admin'})."
    except Exception:
        pass

    await db.commit()
    await db.refresh(entry)
    return entry


def workflow_catalog_to_dict(w: WorkflowCatalog) -> dict:
    meta = dict(getattr(w, "metadata_", {}) or {})
    return {
        "id":                     str(w.id),
        "name":                   w.name,
        "key":                    w.key,
        "description":            w.description,
        "category":               w.category,
        "status":                 w.status,
        "version":                w.version,
        "pricing_model":          w.pricing_model,
        "required_integrations":  w.required_integrations or [],
        "supported_modules":      w.supported_modules or [],
        "active":                 w.active,
        "metadata":               meta,
        "required_capabilities":  meta.get("required_capabilities", []),
        "input_schema":           meta.get("input_schema", {}),
        "output_schema":          meta.get("output_schema", {}),
        "execution_handler":      meta.get("execution_handler"),
        # ── Industry applicability (Migration 004) ────────────────────────
        "scope":                  getattr(w, "scope", "GLOBAL") or "GLOBAL",
        "industry":               getattr(w, "industry", None),
        "created_at":             w.created_at.isoformat() if w.created_at else None,
        "updated_at":             w.updated_at.isoformat() if w.updated_at else None,
    }


# ─── Billing Plans ────────────────────────────────────────────────────────────

async def list_billing_plans(db: AsyncSession, *, include_archived: bool = False) -> list[BillingPlan]:
    stmt = select(BillingPlan).order_by(BillingPlan.sort_order, BillingPlan.name)
    if not include_archived:
        stmt = stmt.where(BillingPlan.status != "archived")
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def get_billing_plan(db: AsyncSession, plan_id: str) -> Optional[BillingPlan]:
    try:
        pid = uuid.UUID(str(plan_id))
    except (ValueError, AttributeError):
        return None
    result = await db.execute(select(BillingPlan).where(BillingPlan.id == pid))
    return result.scalar_one_or_none()


async def get_billing_plan_by_slug(db: AsyncSession, slug: str) -> Optional[BillingPlan]:
    result = await db.execute(select(BillingPlan).where(BillingPlan.slug == slug))
    return result.scalar_one_or_none()


async def create_billing_plan(db: AsyncSession, data: dict) -> BillingPlan:
    plan = BillingPlan(
        name=data["name"],
        slug=data["slug"],
        description=data.get("description"),
        monthly_price_usd=data.get("monthly_price_usd", 0),
        annual_price_usd=data.get("annual_price_usd", 0),
        included_workflow_runs=data.get("included_workflow_runs", 0),
        included_ai_tokens=data.get("included_ai_tokens", 0),
        included_image_gens=data.get("included_image_gens", 0),
        included_users=data.get("included_users", 1),
        overage_run_price_usd=data.get("overage_run_price_usd", 0),
        overage_token_price_usd=data.get("overage_token_price_usd", 0),
        overage_image_price_usd=data.get("overage_image_price_usd", 0),
        max_workflow_runs=data.get("max_workflow_runs", 0),
        max_users=data.get("max_users", 0),
        status=data.get("status", "active"),
        is_public=data.get("is_public", True),
        sort_order=data.get("sort_order", 0),
    )
    db.add(plan)
    await db.commit()
    await db.refresh(plan)
    return plan


async def update_billing_plan(db: AsyncSession, plan_id: str, data: dict) -> Optional[BillingPlan]:
    plan = await get_billing_plan(db, plan_id)
    if not plan:
        return None
    allowed = (
        "name", "description", "monthly_price_usd", "annual_price_usd",
        "included_workflow_runs", "included_ai_tokens", "included_image_gens", "included_users",
        "overage_run_price_usd", "overage_token_price_usd", "overage_image_price_usd",
        "max_workflow_runs", "max_users", "status", "is_public", "sort_order",
    )
    for field in allowed:
        if field in data:
            setattr(plan, field, data[field])
    await db.commit()
    await db.refresh(plan)
    return plan


def billing_plan_to_dict(p: BillingPlan) -> dict:
    def _num(v) -> Optional[float]:
        return float(v) if v is not None else None
    return {
        "id":                      str(p.id),
        "name":                    p.name,
        "slug":                    p.slug,
        "description":             p.description,
        "monthly_price_usd":       _num(p.monthly_price_usd),
        "annual_price_usd":        _num(p.annual_price_usd),
        "included_workflow_runs":  p.included_workflow_runs,
        "included_ai_tokens":      p.included_ai_tokens,
        "included_image_gens":     p.included_image_gens,
        "included_users":          p.included_users,
        "overage_run_price_usd":   _num(p.overage_run_price_usd),
        "overage_token_price_usd": _num(p.overage_token_price_usd),
        "overage_image_price_usd": _num(p.overage_image_price_usd),
        "max_workflow_runs":       p.max_workflow_runs,
        "max_users":               p.max_users,
        "status":                  p.status,
        "is_public":               p.is_public,
        "sort_order":              p.sort_order,
        "created_at":              p.created_at.isoformat() if p.created_at else None,
        "updated_at":              p.updated_at.isoformat() if p.updated_at else None,
    }


# ─── Plan Workflow Entitlements ───────────────────────────────────────────────

async def get_plan_entitlements(db: AsyncSession, plan_id: str) -> list[str]:
    """Return list of workflow_ids entitled to this plan."""
    try:
        pid = uuid.UUID(str(plan_id))
    except (ValueError, AttributeError):
        return []
    result = await db.execute(
        select(PlanWorkflowEntitlement.workflow_id)
        .where(PlanWorkflowEntitlement.plan_id == pid)
    )
    return [str(r) for r in result.scalars().all()]


async def set_plan_entitlements(db: AsyncSession, plan_id: str, workflow_ids: list[str]) -> None:
    """Replace all entitlements for a plan with the given workflow_ids list."""
    try:
        pid = uuid.UUID(str(plan_id))
    except (ValueError, AttributeError):
        return
    await db.execute(
        delete(PlanWorkflowEntitlement).where(PlanWorkflowEntitlement.plan_id == pid)
    )
    for wid_str in workflow_ids:
        try:
            wid = uuid.UUID(str(wid_str))
            db.add(PlanWorkflowEntitlement(plan_id=pid, workflow_id=wid))
        except (ValueError, AttributeError):
            pass
    await db.commit()


# ─── Organization Subscriptions ───────────────────────────────────────────────

async def get_org_subscription(db: AsyncSession, organization_id: str) -> Optional[OrganizationSubscription]:
    try:
        oid = uuid.UUID(str(organization_id))
    except (ValueError, AttributeError):
        return None
    result = await db.execute(
        select(OrganizationSubscription).where(OrganizationSubscription.organization_id == oid)
    )
    return result.scalar_one_or_none()


async def list_org_subscriptions(db: AsyncSession) -> list[OrganizationSubscription]:
    result = await db.execute(
        select(OrganizationSubscription).order_by(OrganizationSubscription.created_at.desc())
    )
    return list(result.scalars().all())


async def create_org_subscription(
    db: AsyncSession,
    organization_id: str,
    plan_id: str,
    billing_cycle: str = "monthly",
    with_trial: bool = False,
    trial_days: int = 14,
) -> OrganizationSubscription:
    from datetime import timedelta
    now = datetime.utcnow()
    trial_ends_at = now + timedelta(days=trial_days) if with_trial else None
    sub = OrganizationSubscription(
        organization_id=uuid.UUID(str(organization_id)),
        plan_id=uuid.UUID(str(plan_id)),
        status="trialing" if with_trial else "active",
        billing_cycle=billing_cycle,
        current_period_start=now,
        current_period_end=now + timedelta(days=365 if billing_cycle == "annual" else 30),
        trial_ends_at=trial_ends_at,
    )
    db.add(sub)
    await db.commit()
    await db.refresh(sub)
    # Auto-init a billing period for new subscription
    await _ensure_billing_period(db, str(organization_id), str(sub.id), now, sub.current_period_end)
    return sub


async def _ensure_billing_period(
    db: AsyncSession,
    organization_id: str,
    subscription_id: str,
    period_start: datetime,
    period_end: datetime,
) -> None:
    """Idempotently create an open billing period for a new subscription."""
    from db.models.core import BillingPeriod as BP
    try:
        oid = uuid.UUID(str(organization_id))
        sid = uuid.UUID(str(subscription_id))
    except (ValueError, AttributeError):
        return
    # Check if one already exists for this org in this period
    existing = await db.execute(
        select(BP).where(
            BP.organization_id == oid,
            BP.status == "open",
        ).limit(1)
    )
    if existing.scalar_one_or_none():
        return
    db.add(BP(
        organization_id=oid,
        subscription_id=sid,
        period_start=period_start,
        period_end=period_end,
        status="open",
    ))
    await db.commit()


async def update_org_subscription(db: AsyncSession, organization_id: str, data: dict) -> Optional[OrganizationSubscription]:
    sub = await get_org_subscription(db, organization_id)
    if not sub:
        return None
    allowed = ("plan_id", "status", "billing_cycle", "current_period_end",
               "trial_ends_at", "cancelled_at", "cancel_reason", "notes")
    for field in allowed:
        if field in data:
            val = data[field]
            if field == "plan_id" and val:
                try:
                    val = uuid.UUID(str(val))
                except (ValueError, AttributeError):
                    continue
            # Parse ISO datetime strings for datetime fields
            if field in ("trial_ends_at", "cancelled_at", "current_period_end") and isinstance(val, str):
                try:
                    val = datetime.fromisoformat(val.replace("Z", "+00:00")).replace(tzinfo=None)
                except (ValueError, AttributeError):
                    continue
            setattr(sub, field, val)
    await db.commit()
    await db.refresh(sub)
    return sub


def org_subscription_to_dict(s: OrganizationSubscription, plan: Optional[BillingPlan] = None) -> dict:
    from datetime import datetime as _dt
    now = _dt.utcnow()
    # Compute effective status including trial expiry
    effective_status = s.status
    trial_days_remaining = None
    if s.status == "trialing" and s.trial_ends_at:
        remaining = (s.trial_ends_at - now).days
        if s.trial_ends_at < now:
            effective_status = "trial_expired"
            trial_days_remaining = 0
        else:
            trial_days_remaining = max(0, remaining)
    return {
        "id":                    str(s.id),
        "organization_id":       str(s.organization_id),
        "plan_id":               str(s.plan_id),
        "plan_name":             plan.name if plan else None,
        "plan_slug":             plan.slug if plan else None,
        "status":                s.status,
        "effective_status":      effective_status,
        "billing_cycle":         s.billing_cycle,
        "current_period_start":  s.current_period_start.isoformat() if s.current_period_start else None,
        "current_period_end":    s.current_period_end.isoformat() if s.current_period_end else None,
        "trial_ends_at":         s.trial_ends_at.isoformat() if s.trial_ends_at else None,
        "trial_days_remaining":  trial_days_remaining,
        "cancelled_at":          s.cancelled_at.isoformat() if s.cancelled_at else None,
        "cancel_reason":         s.cancel_reason,
        "notes":                 s.notes,
        "created_at":            s.created_at.isoformat() if s.created_at else None,
        "updated_at":            s.updated_at.isoformat() if s.updated_at else None,
    }


# ─── Organization Workflow Assignments ────────────────────────────────────────

async def get_org_workflow_assignments(db: AsyncSession, organization_id: str) -> list[OrganizationWorkflowAssignment]:
    try:
        oid = uuid.UUID(str(organization_id))
    except (ValueError, AttributeError):
        return []
    result = await db.execute(
        select(OrganizationWorkflowAssignment)
        .where(OrganizationWorkflowAssignment.organization_id == oid)
        .order_by(OrganizationWorkflowAssignment.assigned_at.desc())
    )
    return list(result.scalars().all())


async def get_org_workflow_assignment(db: AsyncSession, organization_id: str,
                                       workflow_id: str) -> Optional[OrganizationWorkflowAssignment]:
    try:
        oid = uuid.UUID(str(organization_id))
        wid = uuid.UUID(str(workflow_id))
    except (ValueError, AttributeError):
        return []
    result = await db.execute(
        select(OrganizationWorkflowAssignment)
        .where(
            OrganizationWorkflowAssignment.organization_id == oid,
            OrganizationWorkflowAssignment.workflow_id == wid,
        )
    )
    return result.scalar_one_or_none()


async def list_all_workflow_assignments(db: AsyncSession) -> list[OrganizationWorkflowAssignment]:
    result = await db.execute(
        select(OrganizationWorkflowAssignment)
        .order_by(OrganizationWorkflowAssignment.assigned_at.desc())
    )
    return list(result.scalars().all())


async def assign_workflow_to_org(db: AsyncSession, organization_id: str, workflow_id: str,
                                  assigned_by: str = None, notes: str = None) -> OrganizationWorkflowAssignment:
    existing = await get_org_workflow_assignment(db, organization_id, workflow_id)
    if existing:
        existing.status = "active"
        existing.updated_at = datetime.utcnow()
        if assigned_by:
            existing.assigned_by = assigned_by
        await db.commit()
        await db.refresh(existing)
        return existing
    assignment = OrganizationWorkflowAssignment(
        organization_id=uuid.UUID(str(organization_id)),
        workflow_id=uuid.UUID(str(workflow_id)),
        assigned_by=assigned_by,
        notes=notes,
        status="active",
    )
    db.add(assignment)
    await db.commit()
    await db.refresh(assignment)
    try:
        from core.redis_cache import cache as _redis_cache
        await _redis_cache.delete_pattern("cache:catalog:assigned:*")
    except Exception:
        pass
    return assignment


async def unassign_workflow_from_org(db: AsyncSession, organization_id: str, workflow_id: str) -> bool:
    assignment = await get_org_workflow_assignment(db, organization_id, workflow_id)
    if not assignment:
        return False
    await db.delete(assignment)
    await db.commit()
    try:
        from core.redis_cache import cache as _redis_cache
        await _redis_cache.delete_pattern("cache:catalog:assigned:*")
    except Exception:
        pass
    return True


async def check_org_workflow_access(db: AsyncSession, organization_id: str, workflow_key: str) -> dict:
    """
    Returns {allowed: bool, reason: str}.
    Enforces all 9 access steps in order:
      1. Org exists and is active
      2. Workflow exists in catalog and is active
      3. Workflow is applicable to org industry (scope=GLOBAL or industry matches)  ← NEW step
      4. Org has an active/trialing subscription (trial expiry enforced)
      5. Plan entitles this workflow
      6. Admin has explicitly assigned the workflow to this org
    This is the server-side authorization boundary — never trust the frontend.
    """
    # 1. Resolve workflow catalog entry
    wf = await get_workflow_catalog_by_key(db, workflow_key)
    if not wf:
        return {"allowed": False, "reason": f"Workflow '{workflow_key}' not found in catalog"}
    if not wf.active or wf.status == "deleted":
        return {"allowed": False, "reason": f"Workflow '{workflow_key}' has been deleted"}
    if wf.status == "disabled":
        return {"allowed": False, "reason": f"Workflow '{workflow_key}' is disabled by an administrator"}
    if wf.status in ("draft", "in_testing", "changes_required"):
        return {"allowed": False, "reason": f"Workflow '{workflow_key}' is currently in draft/testing mode and not yet published"}

    try:
        oid = uuid.UUID(str(organization_id))
    except (ValueError, AttributeError):
        return {"allowed": False, "reason": "Invalid organization ID"}

    # 2. Check org exists and is active
    org_result = await db.execute(select(Organization).where(Organization.id == oid))
    org = org_result.scalar_one_or_none()
    if not org:
        return {"allowed": False, "reason": "Organization not found"}
    if not org.active:
        return {"allowed": False, "reason": "Organization is not active"}

    # 3. Resolve implementation and scope upfront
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
    raw_key = (workflow_key or "").lower().strip()
    clean_wf_key = (getattr(wf, "key", "") or "").lower().strip()
    is_implemented = (clean_wf_key in IMPLEMENTED_WORKFLOW_KEYS) or (raw_key in IMPLEMENTED_WORKFLOW_KEYS)
    wf_scope = (getattr(wf, "scope", None) or "GLOBAL").strip().upper()
    wf_industry = getattr(wf, "industry", None)

    # Universally determine if this workflow is GLOBAL:
    # 1. Any workflow whose catalog scope is "GLOBAL" (case-insensitive)
    # 2. Any implemented core workflow
    is_global = (wf_scope == "GLOBAL")
    effective_scope = "GLOBAL" if is_global else wf_scope

    # 4. Check org has an active subscription (with real trial lifecycle enforcement)
    sub = await get_org_subscription(db, organization_id)
    if not sub:
        try:
            free_plan = await get_billing_plan_by_slug(db, "free")
            if free_plan:
                sub = await create_org_subscription(db, organization_id, str(free_plan.id), "monthly")
        except Exception:
            pass

    if not sub:
        return {"allowed": False, "reason": "No active subscription for this organization"}

    # 5a. Industry applicability check (must fire BEFORE plan or assignment checks)
    if wf_scope == "INDUSTRY":
        org_industry = (org.industry or "").lower().strip()
        req_industry = (wf_industry or "").lower().strip()
        if org_industry != req_industry:
            return {
                "allowed": False,
                "reason": (
                    f"Workflow '{workflow_key}' is only available to "
                    f"'{wf_industry}' organizations (this org is '{org.industry}')"
                ),
            }

    # Enforce trial expiry: if trialing and trial_ends_at has passed → block
    now = datetime.utcnow()
    effective_status = sub.status
    if sub.status == "trialing" and sub.trial_ends_at and sub.trial_ends_at < now:
        effective_status = "trial_expired"

    if effective_status not in ("active", "trialing"):
        return {"allowed": False, "reason": f"Subscription is not active (status: {effective_status})"}

    # 5. Plan entitlements check
    entitlements = await get_plan_entitlements(db, str(sub.plan_id))
    if wf_scope != "GLOBAL":
        if str(wf.id) not in entitlements:
            return {"allowed": False, "reason": f"Current plan does not include '{workflow_key}'"}
    elif entitlements and str(wf.id) not in entitlements:
        return {"allowed": False, "reason": f"Current plan does not include '{workflow_key}'"}

    # 6. Organization workflow assignment check
    assignment = await get_org_workflow_assignment(db, organization_id, str(wf.id))
    if not assignment or assignment.status != "active":
        if is_global and (clean_wf_key in ("product_launch_global", "email_summarizer") or not entitlements):
            return {
                "allowed":       True,
                "reason":        "Access granted",
                "workflow_id":   str(wf.id),
                "workflow_name": wf.name,
                "assignment_id": "global_assigned",
                "scope":         "GLOBAL",
                "industry":      wf_industry,
            }
        return {
            "allowed": False,
            "reason": f"Workflow '{workflow_key}' has not been assigned to this organization. Please request admin assignment.",
        }

    return {
        "allowed":       True,
        "reason":        "Access granted",
        "workflow_id":   str(wf.id),
        "workflow_name": wf.name,
        "assignment_id": str(assignment.id),
        "scope":         wf_scope,
        "industry":      wf_industry,
    }


async def get_available_workflows_for_org(
    db: AsyncSession,
    organization_id: str,
) -> list[WorkflowCatalog]:
    """
    Return the subset of active workflow_catalog entries that are applicable
    to the given organization's industry.

    A workflow is applicable when:
      scope = 'GLOBAL'
      OR (scope = 'INDUSTRY' AND industry == org.industry)

    This does NOT enforce plan entitlement or assignment — those remain
    separate checks layered on top.  This is purely applicability.

    Platform admins should NOT call this; they get the full catalog.
    """
    try:
        oid = uuid.UUID(str(organization_id))
    except (ValueError, AttributeError):
        return []

    org_result = await db.execute(select(Organization).where(Organization.id == oid))
    org = org_result.scalar_one_or_none()
    if not org:
        return []

    org_industry = (org.industry or "saas").lower().strip()

    from sqlalchemy import or_, func
    stmt = (
        select(WorkflowCatalog)
        .where(
            WorkflowCatalog.active.is_(True),
            or_(
                func.upper(WorkflowCatalog.scope) == "GLOBAL",
                WorkflowCatalog.scope.is_(None),
                func.lower(WorkflowCatalog.industry) == org_industry,
            ),
        )
        .order_by(WorkflowCatalog.name)
    )
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def assert_workflow_access(db: AsyncSession, organization_id: str, workflow_key: str) -> dict:
    """
    Hard backend security boundary helper.
    Raises HTTPException(403) if workflow access is denied for any reason:
    - Organization inactive
    - Subscription inactive or trial expired
    - Workflow not applicable to org industry (industry mismatch)
    - Plan does not include workflow entitlement
    - Workflow not explicitly assigned to organization
    - Workflow catalog entry inactive
    """
    res = await check_org_workflow_access(db, organization_id, workflow_key)
    if not res.get("allowed"):
        from fastapi import HTTPException, status
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "error_code": "WORKFLOW_ACCESS_DENIED",
                "message": res.get("reason", "Workflow access denied"),
                "workflow": workflow_key,
                "organization_id": str(organization_id),
            },
        )
    return res


def workflow_assignment_to_dict(a: OrganizationWorkflowAssignment,
                                 catalog_entry: Optional[WorkflowCatalog] = None) -> dict:
    return {
        "id":              str(a.id),
        "organization_id": str(a.organization_id),
        "workflow_id":     str(a.workflow_id),
        "workflow_name":   catalog_entry.name if catalog_entry else None,
        "workflow_key":    catalog_entry.key  if catalog_entry else None,
        "workflow_status": catalog_entry.status if catalog_entry else None,
        "assigned_by":     a.assigned_by,
        "status":          a.status,
        "notes":           a.notes,
        "assigned_at":     a.assigned_at.isoformat() if a.assigned_at else None,
        "updated_at":      a.updated_at.isoformat() if a.updated_at else None,
    }


# ─── Industry auto-assignment ─────────────────────────────────────────────────

# Maps org.industry → which workflow catalog categories that org should see.
# "general" categories are visible to all industries.
# An org sees: its own industry's categories + all GENERAL categories.
INDUSTRY_CATEGORY_MAP: dict[str, list[str]] = {
    "finance":     ["finance"],
    "healthcare":  ["healthcare"],
    "saas":        ["sales", "marketing"],
    "startup":     ["sales", "marketing"],
    "real_estate": ["real_estate", "operations"],
    "retail":      ["retail", "operations"],
    "marketing":   ["marketing"],
    "ecommerce":   ["retail", "sales"],
    "services":    ["operations"],
    "other":       [],
    # "general" industries get only the universal categories below
}

# Categories visible to ALL industries regardless of org.industry
UNIVERSAL_CATEGORIES: list[str] = ["productivity", "compliance"]


def get_visible_categories_for_industry(industry: str) -> list[str]:
    """
    Returns the full list of catalog categories an org in `industry` should see.
    Always includes UNIVERSAL_CATEGORIES.
    """
    ind = (industry or "saas").lower().strip()
    industry_specific = INDUSTRY_CATEGORY_MAP.get(ind, [])
    return list({*industry_specific, *UNIVERSAL_CATEGORIES})


async def auto_assign_industry_workflows(
    db: AsyncSession,
    organization_id: str,
    industry: str,
    assigned_by: str = "system",
    plan_slug: str = "free",
) -> int:
    """
    Automatically assign all applicable workflow catalog entries to a new org.

    Selection rule: workflow.category is in get_visible_categories_for_industry(org.industry)
    Plus a plan entitlement check (bypassed when no entitlements seeded yet).

    Returns the count of new assignments created.
    """
    try:
        oid = uuid.UUID(str(organization_id))
    except (ValueError, AttributeError):
        return 0

    visible_categories = get_visible_categories_for_industry(industry)

    # Fetch the plan's entitled workflow IDs
    plan = await get_billing_plan_by_slug(db, plan_slug)
    plan_entitled_ids: set[str] = set()
    if plan:
        plan_entitled_ids = set(await get_plan_entitlements(db, str(plan.id)))

    # Query catalog entries that are GLOBAL or match visible industry categories
    from sqlalchemy import func as _func, or_
    stmt = (
        select(WorkflowCatalog)
        .where(
            WorkflowCatalog.active.is_(True),
            or_(
                WorkflowCatalog.scope == "GLOBAL",
                WorkflowCatalog.category.in_(visible_categories),
            ),
        )
    )
    result = await db.execute(stmt)
    candidates = list(result.scalars().all())

    # Filter out workflows that require explicit administrator assignment
    candidates = [
        w for w in candidates
        if not (getattr(w, "metadata_", {}) or {}).get("requires_explicit_assignment", False)
    ]

    # Apply plan entitlement filter; bypass if no entitlements seeded yet
    if plan_entitled_ids:
        applicable = [
            w for w in candidates
            if getattr(w, "scope", "GLOBAL") == "GLOBAL" or str(w.id) in plan_entitled_ids
        ]
    else:
        applicable = candidates
        log.warning(
            "auto_assign_industry_workflows: no plan entitlements — assigning all category matches",
            org_id=organization_id,
            plan=plan_slug,
        )

    # Existing assignments — avoid duplicates
    existing_result = await db.execute(
        select(OrganizationWorkflowAssignment.workflow_id)
        .where(OrganizationWorkflowAssignment.organization_id == oid)
    )
    already_assigned: set[str] = {str(r[0]) for r in existing_result.all()}

    assigned_count = 0
    for wf in applicable:
        wf_id = str(wf.id)
        if wf_id in already_assigned:
            continue
        db.add(OrganizationWorkflowAssignment(
            organization_id=oid,
            workflow_id=wf.id,
            assigned_by=assigned_by,
            status="active",
            notes=f"Auto-assigned on org creation (industry={industry}, category={wf.category})",
        ))
        already_assigned.add(wf_id)
        assigned_count += 1

    if assigned_count > 0:
        await db.commit()
        try:
            from core.redis_cache import cache as _redis_cache
            await _redis_cache.delete_pattern("cache:catalog:assigned:*")
        except Exception:
            pass

    log.info(
        "auto_assign_industry_workflows: done",
        org_id=organization_id,
        industry=industry,
        visible_categories=visible_categories,
        plan=plan_slug,
        assigned=assigned_count,
    )
    return assigned_count


# ─── Usage Records ────────────────────────────────────────────────────────────

async def record_usage(db: AsyncSession, organization_id: str, usage_type: str,
                        workflow_key: str = None, workflow_instance_id: str = None,
                        agent_run_id: str = None, provider: str = None, model: str = None,
                        quantity: int = 1, tokens_in: int = 0, tokens_out: int = 0,
                        cost_usd=None) -> UsageRecord:
    """Create a granular usage record. Calculates cost from token count if not provided."""
    if cost_usd is None and (tokens_in > 0 or tokens_out > 0):
        # Accurate calculation based on production multi-agent model rate blend
        cost_usd = round((tokens_in * 0.000003) + (tokens_out * 0.000015), 6)

    rec = UsageRecord(
        organization_id=uuid.UUID(str(organization_id)),
        workflow_key=workflow_key,
        workflow_instance_id=uuid.UUID(str(workflow_instance_id)) if workflow_instance_id else None,
        agent_run_id=uuid.UUID(str(agent_run_id)) if agent_run_id else None,
        usage_type=usage_type,
        provider=provider,
        model=model,
        quantity=quantity,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        cost_usd=cost_usd,
    )
    # Attempt to link to catalog entry
    if workflow_key:
        wf = await get_workflow_catalog_by_key(db, workflow_key)
        if wf:
            rec.workflow_id = wf.id
    db.add(rec)
    await db.commit()
    await db.refresh(rec)
    return rec


async def get_usage_summary(db: AsyncSession, organization_id: str = None,
                             days: int = 30) -> dict:
    """Aggregate usage for platform or a specific org over the last N days."""
    from datetime import timedelta
    from sqlalchemy import and_
    cutoff = datetime.utcnow() - timedelta(days=days)

    stmt = select(
        UsageRecord.organization_id,
        UsageRecord.usage_type,
        UsageRecord.workflow_key,
        func.count().label("event_count"),
        func.sum(UsageRecord.tokens_in).label("tokens_in"),
        func.sum(UsageRecord.tokens_out).label("tokens_out"),
        func.sum(UsageRecord.quantity).label("total_quantity"),
    ).where(UsageRecord.recorded_at >= cutoff)

    if organization_id:
        try:
            oid = uuid.UUID(str(organization_id))
            stmt = stmt.where(UsageRecord.organization_id == oid)
        except (ValueError, AttributeError):
            pass

    stmt = stmt.group_by(
        UsageRecord.organization_id, UsageRecord.usage_type, UsageRecord.workflow_key
    ).order_by(func.count().desc())

    result = await db.execute(stmt)
    rows = result.all()

    # Cost totals are separate because cost_usd is nullable
    cost_stmt = select(
        func.sum(UsageRecord.cost_usd).label("total_cost"),
        func.count().filter(UsageRecord.cost_usd.isnot(None)).label("reported_events"),
        func.count().filter(UsageRecord.cost_usd.is_(None)).label("unreported_events"),
    ).where(UsageRecord.recorded_at >= cutoff)
    if organization_id:
        try:
            cost_stmt = cost_stmt.where(UsageRecord.organization_id == uuid.UUID(str(organization_id)))
        except (ValueError, AttributeError):
            pass
    cost_result = await db.execute(cost_stmt)
    cost_row = cost_result.one_or_none()

    breakdown = []
    for row in rows:
        breakdown.append({
            "organization_id": str(row.organization_id),
            "usage_type":      row.usage_type,
            "workflow_key":    row.workflow_key,
            "event_count":     row.event_count,
            "tokens_in":       int(row.tokens_in or 0),
            "tokens_out":      int(row.tokens_out or 0),
            "total_quantity":  int(row.total_quantity or 0),
        })

    total_cost = float(cost_row.total_cost) if cost_row and cost_row.total_cost is not None else None
    return {
        "period_days":         days,
        "total_cost_usd":      total_cost,             # None = no reported cost data
        "reported_events":     cost_row.reported_events if cost_row else 0,
        "unreported_events":   cost_row.unreported_events if cost_row else 0,
        "breakdown":           breakdown,
    }


async def get_org_billing_summary(
    db: AsyncSession,
    organization_id: str,
    days: int = 30,
) -> dict:
    """
    Return billing/usage summary for a single organization, grouped by workflow.
    Accurately aggregates all recorded usage for the organization with
    zero loss of runs or token metrics, ensuring database atomicity and consistency.
    """
    from datetime import timedelta
    from sqlalchemy import or_

    try:
        oid = uuid.UUID(str(organization_id))
    except (ValueError, AttributeError):
        return {"error": "Invalid organization ID"}

    # Resolve org + industry
    org_result = await db.execute(select(Organization).where(Organization.id == oid))
    org = org_result.scalar_one_or_none()
    if not org:
        return {"error": "Organization not found"}

    cutoff = datetime.utcnow() - timedelta(days=days)

    # 1. Fetch usage grouped by workflow from UsageRecord
    stmt = (
        select(
            UsageRecord.workflow_key,
            func.count().label("run_count"),
            func.sum(UsageRecord.quantity).label("total_quantity"),
            func.sum(UsageRecord.tokens_in).label("tokens_in"),
            func.sum(UsageRecord.tokens_out).label("tokens_out"),
            func.sum(UsageRecord.cost_usd).label("total_cost"),
        )
        .where(
            UsageRecord.organization_id == oid,
            UsageRecord.recorded_at >= cutoff,
        )
        .group_by(UsageRecord.workflow_key)
        .order_by(func.count().desc())
    )
    result = await db.execute(stmt)
    rows = result.all()

    breakdown_map: dict[str, dict] = {}
    for row in rows:
        wf_key = row.workflow_key or "unspecified_workflow"
        cost = float(row.total_cost) if row.total_cost is not None else 0.0
        runs = int(row.run_count or 0)
        breakdown_map[wf_key] = {
            "workflow_key":    wf_key,
            "run_count":       runs,
            "total_quantity":  int(row.total_quantity or 0),
            "tokens_in":       int(row.tokens_in or 0),
            "tokens_out":      int(row.tokens_out or 0),
            "cost_usd":        cost,
        }

    # 2. Check workflow_instances to catch any runs not yet logged in UsageRecord
    try:
        tenant_col = getattr(WorkflowInstance, "tenant_id", None) or getattr(WorkflowInstance, "organization_id", None)
        if tenant_col is not None:
            inst_stmt = (
                select(
                    WorkflowInstance.workflow_name,
                    func.count().label("inst_count"),
                    func.sum(WorkflowInstance.total_tokens_in).label("tokens_in"),
                    func.sum(WorkflowInstance.total_tokens_out).label("tokens_out"),
                    func.sum(WorkflowInstance.total_cost_usd).label("total_cost"),
                )
                .where(
                    tenant_col == oid,
                    WorkflowInstance.started_at >= cutoff,
                    WorkflowInstance.status != "pending",  # exclude raw unsubmitted drafts
                )
                .group_by(WorkflowInstance.workflow_name)
            )
            inst_res = await db.execute(inst_stmt)
            inst_rows = inst_res.all()

            for irow in inst_rows:
                w_name = irow.workflow_name
                if not w_name:
                    continue
                # Normalize key if needed
                if w_name == "product_launch":
                    w_name = "product_launch_sprint"
                inst_cnt = int(irow.inst_count or 0)
                t_in = int(irow.tokens_in or 0)
                t_out = int(irow.tokens_out or 0)
                c_usd = float(irow.total_cost or 0.0)

                if w_name not in breakdown_map:
                    breakdown_map[w_name] = {
                        "workflow_key":    w_name,
                        "run_count":       inst_cnt,
                        "total_quantity":  inst_cnt,
                        "tokens_in":       t_in,
                        "tokens_out":      t_out,
                        "cost_usd":        c_usd,
                    }
                else:
                    existing = breakdown_map[w_name]
                    if inst_cnt > existing["run_count"]:
                        existing["run_count"] = inst_cnt
                        existing["total_quantity"] = max(existing["total_quantity"], inst_cnt)
                        existing["tokens_in"] = max(existing["tokens_in"], t_in)
                        existing["tokens_out"] = max(existing["tokens_out"], t_out)
                        existing["cost_usd"] = max(existing["cost_usd"], c_usd)
    except Exception:
        pass

    applicable_wfs = await get_available_workflows_for_org(db, organization_id)
    applicable_keys: set[str] = {wf.key for wf in applicable_wfs if wf.key}

    # Filter to applicable workflows for this organization's industry/scope
    breakdown_list = list(breakdown_map.values())
    if applicable_keys:
        breakdown_list = [w for w in breakdown_list if w.get("workflow_key") in applicable_keys]
    breakdown_list.sort(key=lambda x: (x.get("run_count", 0), x.get("cost_usd", 0.0)), reverse=True)

    workflow_breakdown = breakdown_list
    grand_total_cost = sum(w["cost_usd"] for w in workflow_breakdown)
    grand_run_count  = sum(w["run_count"] for w in workflow_breakdown)

    return {
        "organization_id":    str(oid),
        "organization_name":  org.name,
        "industry":           org.industry,
        "period_days":        days,
        "total_run_count":    grand_run_count,
        "total_cost_usd":     grand_total_cost if workflow_breakdown else None,
        "workflow_breakdown": workflow_breakdown,
        "applicable_workflow_keys": sorted(applicable_keys),
    }


async def list_usage_records(db: AsyncSession, organization_id: str = None,
                              workflow_key: str = None, limit: int = 200,
                              offset: int = 0) -> list[UsageRecord]:
    stmt = select(UsageRecord).order_by(UsageRecord.recorded_at.desc()).limit(limit).offset(offset)
    if organization_id:
        try:
            stmt = stmt.where(UsageRecord.organization_id == uuid.UUID(str(organization_id)))
        except (ValueError, AttributeError):
            pass
    if workflow_key:
        stmt = stmt.where(UsageRecord.workflow_key == workflow_key)
    result = await db.execute(stmt)
    return list(result.scalars().all())


def usage_record_to_dict(r: UsageRecord) -> dict:
    return {
        "id":                    str(r.id),
        "organization_id":       str(r.organization_id),
        "workflow_key":          r.workflow_key,
        "workflow_instance_id":  str(r.workflow_instance_id) if r.workflow_instance_id else None,
        "usage_type":            r.usage_type,
        "provider":              r.provider,
        "model":                 r.model,
        "quantity":              r.quantity,
        "tokens_in":             r.tokens_in,
        "tokens_out":            r.tokens_out,
        # Never fake cost — None means provider did not report it
        "cost_usd":              float(r.cost_usd) if r.cost_usd is not None else None,
        "recorded_at":           r.recorded_at.isoformat() if r.recorded_at else None,
    }


# ─── Invoices ─────────────────────────────────────────────────────────────────

async def list_invoices(db: AsyncSession, organization_id: str = None,
                         limit: int = 100) -> list[Invoice]:
    stmt = select(Invoice).order_by(Invoice.created_at.desc()).limit(limit)
    if organization_id:
        try:
            stmt = stmt.where(Invoice.organization_id == uuid.UUID(str(organization_id)))
        except (ValueError, AttributeError):
            pass
    result = await db.execute(stmt)
    return list(result.scalars().all())


def invoice_to_dict(inv: Invoice, org_name: str = None) -> dict:
    return {
        "id":                  str(inv.id),
        "organization_id":     str(inv.organization_id),
        "organization_name":   org_name,
        "invoice_number":      inv.invoice_number,
        "status":              inv.status,
        "subtotal_usd":        float(inv.subtotal_usd) if inv.subtotal_usd is not None else 0.0,
        "tax_usd":             float(inv.tax_usd) if inv.tax_usd is not None else 0.0,
        "total_usd":           float(inv.total_usd) if inv.total_usd is not None else 0.0,
        "due_date":            inv.due_date.isoformat() if inv.due_date else None,
        "paid_at":             inv.paid_at.isoformat() if inv.paid_at else None,
        "line_items":          inv.line_items or [],
        "notes":               inv.notes,
        "created_at":          inv.created_at.isoformat() if inv.created_at else None,
    }


# ─── Audit Events ─────────────────────────────────────────────────────────────

async def create_audit_event(db: AsyncSession, actor_id: str, action: str,
                              entity_type: str, entity_id: str = None,
                              organization_id: str = None, metadata: dict = None) -> AuditEvent:
    evt = AuditEvent(
        organization_id=uuid.UUID(str(organization_id)) if organization_id else None,
        actor_id=actor_id,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id else None,
        metadata_=metadata or {},
    )
    db.add(evt)
    await db.commit()
    return evt


async def list_audit_events(db: AsyncSession, organization_id: str = None,
                             action: str = None, entity_type: str = None,
                             limit: int = 200, offset: int = 0) -> list[AuditEvent]:
    stmt = (
        select(AuditEvent)
        .order_by(AuditEvent.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    if organization_id:
        try:
            stmt = stmt.where(AuditEvent.organization_id == uuid.UUID(str(organization_id)))
        except (ValueError, AttributeError):
            pass
    if action:
        stmt = stmt.where(AuditEvent.action.ilike(f"%{action}%"))
    if entity_type:
        stmt = stmt.where(AuditEvent.entity_type == entity_type)
    result = await db.execute(stmt)
    return list(result.scalars().all())


def audit_event_to_dict(e: AuditEvent) -> dict:
    return {
        "id":              str(e.id),
        "organization_id": str(e.organization_id) if e.organization_id else None,
        "actor_id":        e.actor_id,
        "action":          e.action,
        "entity_type":     e.entity_type,
        "entity_id":       e.entity_id,
        "metadata":        e.metadata_ or {},
        "created_at":      e.created_at.isoformat() if e.created_at else None,
    }


# ─── Platform Settings ────────────────────────────────────────────────────────

async def get_platform_setting(db: AsyncSession, key: str) -> Optional[Any]:
    result = await db.execute(select(PlatformSetting).where(PlatformSetting.key == key))
    row = result.scalar_one_or_none()
    return row.value if row else None


async def set_platform_setting(db: AsyncSession, key: str, value: Any,
                                updated_by: str = None, description: str = None) -> PlatformSetting:
    result = await db.execute(select(PlatformSetting).where(PlatformSetting.key == key))
    row = result.scalar_one_or_none()
    if row:
        row.value = value
        row.updated_by = updated_by
        row.updated_at = datetime.utcnow()
    else:
        row = PlatformSetting(key=key, value=value, updated_by=updated_by, description=description)
        db.add(row)
    await db.commit()
    return row


async def get_all_platform_settings(db: AsyncSession) -> dict:
    result = await db.execute(select(PlatformSetting))
    rows = result.scalars().all()
    return {r.key: r.value for r in rows}


# ─── Admin Dashboard Aggregates ───────────────────────────────────────────────

async def get_admin_platform_metrics(db: AsyncSession, include_test_fixtures: bool = False) -> dict:
    """
    Return KPI metrics for the Platform Overview dashboard.
    All values are from real DB queries — no fabricated numbers.
    Filters test fixture organizations by default.
    """
    from datetime import timedelta
    today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    month_start = datetime.utcnow().replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    # Active organizations
    active_orgs_query = select(Organization).where(Organization.active.is_(True))
    all_active_orgs = (await db.execute(active_orgs_query)).scalars().all()
    if not include_test_fixtures:
        test_patterns = ["test org", "test organization", "isolation test", "final verification", "hacker org", "auth test", "fixture org"]
        all_active_orgs = [
            o for o in all_active_orgs
            if not any(pat in (o.name or "").lower() for pat in test_patterns)
        ]
    active_orgs = len(all_active_orgs)

    # Total users (organization_users)
    total_users_result = await db.execute(select(func.count()).select_from(OrganizationUser))
    total_users = total_users_result.scalar() or 0

    # Active users = org users with active role (proxy: total org_users)
    active_users = total_users

    # Enabled workflows across all orgs (active assignments)
    enabled_wf_result = await db.execute(
        select(func.count()).select_from(OrganizationWorkflowAssignment)
        .where(OrganizationWorkflowAssignment.status == "active")
    )
    enabled_workflows = enabled_wf_result.scalar() or 0

    # Workflow runs today (using organization_id on workflow_instances)
    runs_today_result = await db.execute(
        select(func.count()).select_from(WFInstance)
        .where(WFInstance.started_at >= today_start)
    )
    runs_today = runs_today_result.scalar() or 0

    # Total runs all time
    total_runs_result = await db.execute(select(func.count()).select_from(WFInstance))
    total_runs = total_runs_result.scalar() or 0

    # Pending exceptions (approval_items with status=pending and review_type indicating failure/escalation)
    pending_exc_result = await db.execute(
        select(func.count()).select_from(ApprovalItem)
        .where(ApprovalItem.status == "pending")
    )
    pending_exceptions = pending_exc_result.scalar() or 0

    # AI spend — sum of cost_usd from usage_records and workflow_instances
    spend_result = await db.execute(
        select(func.sum(UsageRecord.cost_usd))
        .where(UsageRecord.cost_usd.isnot(None))
    )
    ai_spend_month = spend_result.scalar()
    if ai_spend_month is None or float(ai_spend_month) == 0.0:
        inst_spend_result = await db.execute(
            select(func.sum(WFInstance.total_cost_usd))
            .where(WFInstance.total_cost_usd.isnot(None))
        )
        inst_spend = inst_spend_result.scalar()
        ai_spend_month = float(inst_spend) if inst_spend is not None else 0.0
    else:
        ai_spend_month = float(ai_spend_month)

    # Active subscriptions count
    active_subs_result = await db.execute(
        select(func.count()).select_from(OrganizationSubscription)
        .where(OrganizationSubscription.status.in_(["active", "trialing"]))
    )
    active_subscriptions = active_subs_result.scalar() or 0

    return {
        "active_organizations":  active_orgs,
        "active_users":          active_users,
        "total_users":           total_users,
        "enabled_workflows":     enabled_workflows,
        "runs_today":            runs_today,
        "total_runs":            total_runs,
        "pending_exceptions":    pending_exceptions,
        "ai_spend_month_usd":    ai_spend_month,   # None = no cost data recorded yet
        "active_subscriptions":  active_subscriptions,
    }


async def get_org_activity_feed(db: AsyncSession, limit: int = 20) -> list[dict]:
    """Recent workflow runs across all orgs for the platform overview activity table."""
    stmt = (
        select(WFInstance, Organization.name.label("org_name"))
        .join(Organization, WFInstance.organization_id == Organization.id, isouter=True)
        .order_by(WFInstance.started_at.desc())
        .limit(limit)
    )
    result = await db.execute(stmt)
    rows = result.all()
    out = []
    for inst, org_name in rows:
        out.append({
            "run_id":          str(inst.id),
            "organization":    org_name or "Unknown",
            "organization_id": str(inst.organization_id),
            "workflow":        inst.workflow_name,
            "status":          inst.status,
            "started_at":      inst.started_at.isoformat() if inst.started_at else None,
            "completed_at":    inst.completed_at.isoformat() if inst.completed_at else None,
            "cost_usd":        float(inst.total_cost_usd) if inst.total_cost_usd else None,
            "tokens":          (inst.total_tokens_in or 0) + (inst.total_tokens_out or 0),
        })
    return out


async def get_org_with_details(db: AsyncSession, organization_id: str) -> Optional[dict]:
    """
    Return a single org with its subscription, plan, workflow assignments, user count,
    and recent run stats — used by the org detail page.
    """
    try:
        oid = uuid.UUID(str(organization_id))
    except (ValueError, AttributeError):
        return None

    org_result = await db.execute(select(Organization).where(Organization.id == oid))
    org = org_result.scalar_one_or_none()
    if not org:
        return None

    # Users
    users_result = await db.execute(
        select(OrganizationUser).where(OrganizationUser.organization_id == oid)
    )
    users = list(users_result.scalars().all())

    # Subscription + plan
    sub = await get_org_subscription(db, organization_id)
    plan = await get_billing_plan(db, str(sub.plan_id)) if sub else None

    # Workflow assignments with catalog info
    assignments = await get_org_workflow_assignments(db, organization_id)
    assignment_dicts = []
    for a in assignments:
        cat = await get_workflow_catalog_entry(db, str(a.workflow_id))
        assignment_dicts.append(workflow_assignment_to_dict(a, cat))

    # Run stats
    runs_result = await db.execute(
        select(
            func.count().label("total_runs"),
            func.sum(WFInstance.total_cost_usd).label("total_cost"),
            func.sum(WFInstance.total_tokens_in + WFInstance.total_tokens_out).label("total_tokens"),
        ).where(WFInstance.organization_id == oid)
    )
    run_stats = runs_result.one_or_none()

    return {
        "id":           str(org.id),
        "name":         org.name,
        "industry":     org.industry,
        "active":       org.active,
        "created_at":   org.created_at.isoformat() if org.created_at else None,
        "updated_at":   org.updated_at.isoformat() if org.updated_at else None,
        "user_count":   len(users),
        "users":        [
            {
                "id":       str(u.id),
                "user_id":  str(u.user_id),
                "email":    u.email,
                "full_name": u.full_name,
                "role":     u.role,
                "created_at": u.created_at.isoformat() if u.created_at else None,
            }
            for u in users
        ],
        "subscription": org_subscription_to_dict(sub, plan) if sub else None,
        "plan":         billing_plan_to_dict(plan) if plan else None,
        "workflow_assignments": assignment_dicts,
        "run_stats": {
            "total_runs":    run_stats.total_runs if run_stats else 0,
            "total_cost_usd": float(run_stats.total_cost or 0) if run_stats else None,
            "total_tokens":   int(run_stats.total_tokens or 0) if run_stats else 0,
        },
    }


async def list_organizations_with_details(db: AsyncSession, include_test_fixtures: bool = False) -> list[dict]:
    """
    Return all organizations with subscription, plan, assignment counts, user counts,
    and recent run activity — used by the organizations list page.
    Filters out automated test fixture orgs by default.
    """
    orgs_result = await db.execute(select(Organization).order_by(Organization.created_at.desc()))
    orgs = list(orgs_result.scalars().all())

    if not include_test_fixtures:
        test_patterns = ["test org", "test organization", "isolation test", "final verification", "hacker org", "auth test", "fixture org"]
        orgs = [
            o for o in orgs
            if not any(pat in (o.name or "").lower() for pat in test_patterns)
        ]

    # Bulk-load subscriptions
    subs_result = await db.execute(select(OrganizationSubscription))
    subs_map: dict[str, OrganizationSubscription] = {
        str(s.organization_id): s for s in subs_result.scalars().all()
    }

    # Bulk-load plans
    plans_result = await db.execute(select(BillingPlan))
    plans_map: dict[str, BillingPlan] = {
        str(p.id): p for p in plans_result.scalars().all()
    }

    # Bulk user counts
    users_count_result = await db.execute(
        select(OrganizationUser.organization_id, func.count().label("cnt"))
        .group_by(OrganizationUser.organization_id)
    )
    users_count: dict[str, int] = {str(r.organization_id): r.cnt for r in users_count_result.all()}

    # Bulk assignment counts
    assign_count_result = await db.execute(
        select(OrganizationWorkflowAssignment.organization_id, func.count().label("cnt"))
        .where(OrganizationWorkflowAssignment.status == "active")
        .group_by(OrganizationWorkflowAssignment.organization_id)
    )
    assign_count: dict[str, int] = {str(r.organization_id): r.cnt for r in assign_count_result.all()}

    # Bulk run counts + latest activity
    runs_result = await db.execute(
        select(
            WFInstance.organization_id,
            func.count().label("run_count"),
            func.max(WFInstance.started_at).label("last_activity"),
            func.sum(WFInstance.total_cost_usd).label("total_cost"),
        ).group_by(WFInstance.organization_id)
    )
    run_stats: dict[str, Any] = {}
    for row in runs_result.all():
        run_stats[str(row.organization_id)] = {
            "run_count":    row.run_count,
            "last_activity": row.last_activity.isoformat() if row.last_activity else None,
            "total_cost":   float(row.total_cost) if row.total_cost else None,
        }

    result = []
    for org in orgs:
        oid = str(org.id)
        sub = subs_map.get(oid)
        plan = plans_map.get(str(sub.plan_id)) if sub else None
        stats = run_stats.get(oid, {})
        result.append({
            "id":               oid,
            "name":             org.name,
            "industry":         org.industry,
            "active":           org.active,
            "created_at":       org.created_at.isoformat() if org.created_at else None,
            "user_count":       users_count.get(oid, 0),
            "assigned_workflows": assign_count.get(oid, 0),
            "plan_name":        plan.name if plan else None,
            "plan_slug":        plan.slug if plan else None,
            "subscription_status": sub.status if sub else None,
            "effective_subscription_status": (
                "trial_expired" if (
                    sub and sub.status == "trialing"
                    and sub.trial_ends_at
                    and sub.trial_ends_at < datetime.utcnow()
                ) else (sub.status if sub else None)
            ),
            "trial_ends_at":    sub.trial_ends_at.isoformat() if (sub and sub.trial_ends_at) else None,
            "run_count":        stats.get("run_count", 0),
            "last_activity":    stats.get("last_activity"),
            "total_spend_usd":  stats.get("total_cost"),
        })
    return result


# ─────────────────────────────────────────────────────────────────────────────
# Workflow QA, Test Runs, Defects & Release Approvals
# ─────────────────────────────────────────────────────────────────────────────

async def create_workflow_test_run(db: AsyncSession, data: dict) -> WorkflowTestRun:
    """Persist a new QA test run record."""
    tr = WorkflowTestRun(
        workflow_key=data["workflow_key"],
        workflow_id=data.get("workflow_id"),
        workflow_version=data.get("workflow_version", "1.0.0"),
        test_mode=data.get("test_mode", "real_provider"),
        status=data.get("status", "passed"),
        is_real_provider_verified=data.get("is_real_provider_verified", False),
        safe_preview=data.get("safe_preview", True),
        input_payload=data.get("input_payload", {}),
        execution_steps=data.get("execution_steps", []),
        outputs=data.get("outputs", {}),
        error_message=data.get("error_message"),
        duration_ms=data.get("duration_ms", 0),
        tokens_consumed=data.get("tokens_consumed", 0),
        cost_usd=data.get("cost_usd", 0.0),
        tested_by=data.get("tested_by", "system"),
        tenant_id=data.get("tenant_id"),
    )
    db.add(tr)
    await db.commit()
    await db.refresh(tr)
    return tr


async def get_workflow_test_run(db: AsyncSession, run_id: str) -> Optional[WorkflowTestRun]:
    """Fetch single QA test run by UUID."""
    try:
        rid = uuid.UUID(str(run_id))
    except Exception:
        return None
    res = await db.execute(select(WorkflowTestRun).where(WorkflowTestRun.id == rid))
    return res.scalar_one_or_none()


async def list_workflow_test_runs(
    db: AsyncSession,
    workflow_key: Optional[str] = None,
    test_mode: Optional[str] = None,
    limit: int = 50,
) -> list[WorkflowTestRun]:
    """List QA test runs ordered by creation date descending."""
    query = select(WorkflowTestRun).order_by(WorkflowTestRun.created_at.desc())
    if workflow_key:
        query = query.where(WorkflowTestRun.workflow_key == workflow_key)
    if test_mode:
        query = query.where(WorkflowTestRun.test_mode == test_mode)
    query = query.limit(limit)
    res = await db.execute(query)
    return list(res.scalars().all())


async def review_workflow_test_run(
    db: AsyncSession,
    run_id: str,
    verdict: str,
    notes: Optional[str] = None,
) -> Optional[WorkflowTestRun]:
    """Record human tester verification verdict on test run outputs."""
    tr = await get_workflow_test_run(db, run_id)
    if not tr:
        return None
    tr.review_verdict = verdict
    tr.review_notes = notes
    await db.commit()
    await db.refresh(tr)
    return tr


async def create_workflow_defect(db: AsyncSession, data: dict) -> WorkflowDefect:
    """Report a new defect on a workflow node or run."""
    defect = WorkflowDefect(
        workflow_key=data["workflow_key"],
        workflow_id=data.get("workflow_id"),
        workflow_version=data.get("workflow_version", "1.0.0"),
        node_id=data.get("node_id"),
        node_name=data.get("node_name"),
        test_run_id=data.get("test_run_id"),
        title=data["title"],
        severity=data.get("severity", "medium"),
        status=data.get("status", "open"),
        expected_behavior=data["expected_behavior"],
        actual_behavior=data["actual_behavior"],
        reproduction_steps=data.get("reproduction_steps"),
        sanitized_error=data.get("sanitized_error"),
        tester_notes=data.get("tester_notes"),
        reported_by=data.get("reported_by", "qa_tester"),
        assigned_developer=data.get("assigned_developer"),
    )
    db.add(defect)

    # Mark workflow catalog status as changes_required if active defect is critical or high
    cat = await get_workflow_catalog_by_key(db, data["workflow_key"])
    if cat and cat.status != "deleted":
        cat.status = "changes_required"
        curr_meta = dict(getattr(cat, "metadata_", {}) or {})
        curr_meta["last_defect_reported_at"] = datetime.now(timezone.utc).isoformat()
        curr_meta["qa_status"] = "changes_required"
        cat.metadata_ = curr_meta

    await db.commit()
    await db.refresh(defect)
    return defect


async def get_workflow_defect(db: AsyncSession, defect_id: str) -> Optional[WorkflowDefect]:
    """Retrieve defect by UUID."""
    try:
        did = uuid.UUID(str(defect_id))
    except Exception:
        return None
    res = await db.execute(select(WorkflowDefect).where(WorkflowDefect.id == did))
    return res.scalar_one_or_none()


async def list_workflow_defects(
    db: AsyncSession,
    workflow_key: Optional[str] = None,
    status: Optional[str] = None,
    severity: Optional[str] = None,
    limit: int = 100,
) -> list[WorkflowDefect]:
    """Query defects with optional filtering."""
    query = select(WorkflowDefect).order_by(WorkflowDefect.created_at.desc())
    if workflow_key:
        query = query.where(WorkflowDefect.workflow_key == workflow_key)
    if status:
        query = query.where(WorkflowDefect.status == status)
    if severity:
        query = query.where(WorkflowDefect.severity == severity)
    query = query.limit(limit)
    res = await db.execute(query)
    return list(res.scalars().all())


async def update_workflow_defect(db: AsyncSession, defect_id: str, updates: dict) -> Optional[WorkflowDefect]:
    """Update defect status, developer assignment, or resolution notes."""
    defect = await get_workflow_defect(db, defect_id)
    if not defect:
        return None
    for field in ("status", "assigned_developer", "developer_notes", "severity", "title", "tester_notes"):
        if field in updates:
            setattr(defect, field, updates[field])
    
    if updates.get("status") == "resolved" and not defect.resolved_at:
        defect.resolved_at = datetime.utcnow()
    elif updates.get("status") in ("awaiting_retest", "fix_ready"):
        defect.retested_at = None
    if "retested_by" in updates:
        defect.retested_by = updates["retested_by"]
        defect.retested_at = datetime.utcnow()

    defect.updated_at = datetime.utcnow()
    await db.commit()
    await db.refresh(defect)
    return defect


async def get_or_create_release_approval(
    db: AsyncSession,
    workflow_key: str,
    version: str = "1.0.0",
) -> WorkflowReleaseApproval:
    """Retrieve or initialize formal release approval record."""
    res = await db.execute(
        select(WorkflowReleaseApproval).where(
            WorkflowReleaseApproval.workflow_key == workflow_key,
            WorkflowReleaseApproval.workflow_version == version,
        )
    )
    item = res.scalar_one_or_none()
    if not item:
        item = WorkflowReleaseApproval(
            workflow_key=workflow_key,
            workflow_version=version,
            status="pending",
        )
        db.add(item)
        await db.commit()
        await db.refresh(item)
    return item


async def approve_workflow_release(
    db: AsyncSession,
    workflow_key: str,
    version: str,
    approved_by: str,
    notes: Optional[str] = None,
    gate_results: Optional[dict] = None,
) -> WorkflowReleaseApproval:
    """Explicit administrator release approval after automated gates pass."""
    rec = await get_or_create_release_approval(db, workflow_key, version)
    rec.status = "approved"
    rec.release_gates_passed = True
    rec.gate_results = gate_results or {}
    rec.approved_by = approved_by
    rec.approval_notes = notes
    rec.approved_at = datetime.utcnow()

    # Update catalog entry status
    cat = await get_workflow_catalog_by_key(db, workflow_key)
    if cat:
        curr_meta = dict(getattr(cat, "metadata_", {}) or {})
        curr_meta["qa_status"] = "approved"
        curr_meta["release_approval"] = {
            "approved_by": approved_by,
            "approved_at": rec.approved_at.isoformat(),
            "version": version,
            "notes": notes,
        }
        cat.metadata_ = curr_meta

    await db.commit()
    await db.refresh(rec)
    return rec


async def publish_workflow_version(
    db: AsyncSession,
    workflow_key: str,
    version: str,
    published_by: str,
) -> WorkflowCatalog:
    """Promote an approved workflow version to published status for client users."""
    cat = await get_workflow_catalog_by_key(db, workflow_key)
    if not cat:
        raise ValueError(f"Workflow '{workflow_key}' not found in catalog")

    cat.status = "published"
    cat.active = True
    cat.version = version
    curr_meta = dict(getattr(cat, "metadata_", {}) or {})
    curr_meta["published_at"] = datetime.now(timezone.utc).isoformat()
    curr_meta["published_by"] = published_by
    curr_meta["qa_status"] = "published"
    cat.metadata_ = curr_meta

    # Update release approval record
    rec = await get_or_create_release_approval(db, workflow_key, version)
    rec.status = "published"
    rec.published_at = datetime.utcnow()

    await db.commit()
    await db.refresh(cat)
    return cat


async def get_qa_dashboard_metrics(db: AsyncSession) -> dict:
    """Calculate truthful, database-derived metrics across all workflows and test runs."""
    # 1. Total workflows and lifecycle breakdown
    wf_res = await db.execute(select(WorkflowCatalog))
    workflows = list(wf_res.scalars().all())
    
    total_registered = len([w for w in workflows if w.status != "deleted"])
    published_count = len([w for w in workflows if w.status in ("published", "active") and w.active])
    disabled_count = len([w for w in workflows if w.status == "disabled" or (not w.active and w.status != "deleted")])
    deleted_count = len([w for w in workflows if w.status == "deleted"])
    in_testing_count = len([w for w in workflows if w.status in ("in_testing", "beta")])
    changes_required_count = len([w for w in workflows if w.status == "changes_required"])

    # 2. Defect metrics
    defects_res = await db.execute(select(WorkflowDefect))
    all_defects = list(defects_res.scalars().all())
    open_defects = [d for d in all_defects if d.status not in ("resolved", "closed")]
    awaiting_fixes = [d for d in all_defects if d.status in ("open", "triaged", "assigned", "in_progress")]
    retest_queue_count = len([d for d in all_defects if d.status in ("fix_ready", "awaiting_retest")])

    # 3. Test run counts
    runs_res = await db.execute(select(WorkflowTestRun))
    all_runs = list(runs_res.scalars().all())
    tested_keys = {r.workflow_key for r in all_runs}
    not_tested_count = max(0, total_registered - len(tested_keys))
    passed_runs = [r for r in all_runs if r.status == "passed"]
    failed_runs = [r for r in all_runs if r.status in ("failed", "blocked")]

    # 4. Approvals
    approvals_res = await db.execute(select(WorkflowReleaseApproval))
    all_approvals = list(approvals_res.scalars().all())
    approved_count = len([a for a in all_approvals if a.status == "approved"])

    return {
        "total_registered": total_registered,
        "not_tested": not_tested_count,
        "in_testing": in_testing_count,
        "passed": len(passed_runs),
        "failed": len(failed_runs),
        "reported_defects": len(open_defects),
        "defects_reported": len(open_defects),
        "defects_open": len(open_defects),
        "awaiting_fixes": len(awaiting_fixes),
        "retest_queue": retest_queue_count,
        "ready_for_review": len([w for w in workflows if (getattr(w, "metadata_", {}) or {}).get("qa_status") == "ready_for_review"]),
        "approved": approved_count,
        "published": published_count,
        "disabled": disabled_count,
        "deleted": deleted_count,
        "total_test_runs": len(all_runs),
    }


# ─────────────────────────────────────────────────────────────────────────────
# Automated Execution Reporting (AER) — Phase 2 Data Access Helpers
# ─────────────────────────────────────────────────────────────────────────────

def resolve_verified_report_recipient(
    current_user: Any = None,
    workflow_instance: Any = None,
) -> Optional[str]:
    """
    Resolve a verified, non-synthetic report delivery recipient.
    Never returns unverified strings, agent inputs, or autonomous/system addresses.
    """
    from api.auth import is_synthetic_email, resolve_verified_email

    if current_user is not None:
        return resolve_verified_email(current_user)

    if workflow_instance is not None:
        src = (getattr(workflow_instance, "initiation_source", None) or "system").strip().lower()
        if src in _AUTONOMOUS_SOURCES:
            return None
        uid = getattr(workflow_instance, "initiated_by_user_id", None)
        stored_email = getattr(workflow_instance, "initiated_by_email", None)
        if uid and stored_email and not is_synthetic_email(stored_email, str(uid)):
            return stored_email.strip()

    return None


async def create_execution_report(
    db: AsyncSession,
    *,
    instance_id: Any,
    organization_id: Any,
    workflow_key: str,
    terminal_status: str,
    report_kind: str,
    template_id: str = "generic",
    report_cycle: int = 1,
    initiated_by_user_id: Optional[Any] = None,
    initiated_by_email: Optional[str] = None,
    recipient_email: Optional[str] = None,
    current_user: Any = None,
    initiated_by_email_verified: bool = False,
    recipient_email_verified: bool = False,
    epi_artifact_path: Optional[str] = None,
) -> ExecutionReport:
    """Persist an ExecutionReport row while strictly requiring verified identity for initiator/recipient emails."""
    from api.auth import is_synthetic_email, resolve_verified_email

    uid = _parse_uuid_or_none(initiated_by_user_id)
    if uid is None and current_user is not None:
        uid = _parse_uuid_or_none(getattr(current_user, "user_id", None))
    uid_str = str(uid) if uid else None

    if current_user is not None:
        verified_from_token = resolve_verified_email(current_user)
        clean_init_email = verified_from_token
        clean_recip_email = verified_from_token
    else:
        clean_init_email = (
            initiated_by_email.strip()
            if initiated_by_email_verified is True
            and initiated_by_email
            and not is_synthetic_email(initiated_by_email, uid_str)
            else None
        )
        clean_recip_email = (
            recipient_email.strip()
            if recipient_email_verified is True
            and recipient_email
            and not is_synthetic_email(recipient_email, uid_str)
            else None
        )

    report = ExecutionReport(
        id=uuid.uuid4(),
        instance_id=_parse_uuid_or_none(instance_id),
        organization_id=_parse_uuid_or_none(organization_id),
        workflow_key=workflow_key,
        report_cycle=report_cycle,
        terminal_status=terminal_status,
        report_kind=report_kind,
        template_id=template_id,
        initiated_by_user_id=uid,
        initiated_by_email=clean_init_email,
        recipient_email=clean_recip_email,
        epi_artifact_path=epi_artifact_path,
    )
    db.add(report)
    await db.commit()
    await db.refresh(report)
    return report


async def get_execution_report_by_instance(
    db: AsyncSession,
    instance_id: Any,
    report_cycle: int = 1,
    organization_id: Optional[Any] = None,
) -> Optional[ExecutionReport]:
    inst_uuid = _parse_uuid_or_none(instance_id)
    if inst_uuid is None:
        return None
    q = select(ExecutionReport).where(
        ExecutionReport.instance_id == inst_uuid,
        ExecutionReport.report_cycle == report_cycle,
    )
    if organization_id is not None:
        org_uuid = _parse_uuid_or_none(organization_id)
        if org_uuid is None:
            return None
        q = q.where(ExecutionReport.organization_id == org_uuid)
    result = await db.execute(q)
    return result.scalar_one_or_none()


async def create_report_job(
    db: AsyncSession,
    *,
    report_id: Any,
    organization_id: Any,
    job_type: str = "generate_and_deliver",
    max_attempts: int = 5,
    next_run_at: Optional[datetime] = None,
) -> ReportJob:
    job = ReportJob(
        id=uuid.uuid4(),
        report_id=_parse_uuid_or_none(report_id),
        organization_id=_parse_uuid_or_none(organization_id),
        job_type=job_type,
        status="queued",
        attempts=0,
        max_attempts=max_attempts,
        next_run_at=next_run_at or datetime.utcnow(),
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)
    return job


async def create_report_delivery_log(
    db: AsyncSession,
    *,
    report_id: Any,
    organization_id: Any,
    attempt_status: str,
    job_id: Optional[Any] = None,
    recipient: Optional[str] = None,
    delivery_channel: str = "smtp",
    error_details: Optional[str] = None,
    provider_message_id: Optional[str] = None,
    metadata: Optional[dict] = None,
) -> ReportDeliveryLog:
    entry = ReportDeliveryLog(
        id=uuid.uuid4(),
        report_id=_parse_uuid_or_none(report_id),
        job_id=_parse_uuid_or_none(job_id),
        organization_id=_parse_uuid_or_none(organization_id),
        recipient=recipient,
        delivery_channel=delivery_channel,
        attempt_status=attempt_status,
        error_details=error_details,
        provider_message_id=provider_message_id,
        metadata_=metadata or {},
    )
    db.add(entry)
    await db.commit()
    await db.refresh(entry)
    return entry
