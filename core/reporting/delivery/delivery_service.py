"""Durable PostgreSQL outbox job claiming, lease fencing, retry scheduling, and delivery execution."""

from __future__ import annotations

import asyncio
import inspect
import random
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Awaitable, Callable, Optional

import structlog
from sqlalchemy import and_, func, or_, select, text as sa_text, update as sa_update
from sqlalchemy.exc import OperationalError, ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from api import crud
from core.reporting.delivery.config import AERDeliveryConfig
from core.reporting.delivery.smtp_sender import (
    AEREmailSender,
    SMTPDeliveryResult,
    build_report_email_message,
    build_stable_message_id,
    validate_recipient_email,
)
from core.reporting.exceptions import (
    ReportDeliveryError,
    ReportDeliveryOwnershipError,
    ReportNotFoundError,
    ReportPersistenceError,
    ReportRenderingError,
    ReportRenderingOwnershipError,
    ReportStorageError,
    ReportStorageSecurityError,
    TenantAccessError,
    WorkflowInstanceNotFoundError,
)
from core.reporting.rendering.base import sanitize_error_message
from core.reporting.rendering.renderer_service import RenderingService
from core.reporting.report_service import ReportService
from core.reporting.storage.local_storage import ReportStorage
from db.models.core import ExecutionReport, ReportDeliveryLog, ReportJob, utcnow

log = structlog.get_logger()

# Status vocabulary consistent across DB constraints, ORM, workers, logs, and tests.
JOB_STATUS_QUEUED = "queued"
JOB_STATUS_PROCESSING = "processing"
JOB_STATUS_RETRY_SCHEDULED = "retry_scheduled"
JOB_STATUS_COMPLETED = "completed"
JOB_STATUS_FAILED = "failed"
JOB_STATUS_SUPPRESSED = "suppressed"
JOB_STATUS_CANCELLED = "cancelled"

DELIVERY_STATUS_PENDING = "pending"
DELIVERY_STATUS_PROCESSING = "processing"
DELIVERY_STATUS_RETRY_SCHEDULED = "retry_scheduled"
DELIVERY_STATUS_DELIVERED = "delivered"
DELIVERY_STATUS_FAILED = "failed"
DELIVERY_STATUS_SKIPPED = "skipped"

_REPORT_JOB_UNDEFER = (
    undefer(ReportJob.owner_token),
    undefer(ReportJob.idempotency_key),
    undefer(ReportJob.message_id),
    undefer(ReportJob.started_at),
    undefer(ReportJob.completed_at),
)

_EXECUTION_REPORT_RENDERING_UNDEFER = (
    undefer(ExecutionReport.rendering_status),
    undefer(ExecutionReport.rendered_formats),
    undefer(ExecutionReport.rendering_error),
    undefer(ExecutionReport.rendered_at),
    undefer(ExecutionReport.rendering_owner_token),
    undefer(ExecutionReport.rendering_started_at),
    undefer(ExecutionReport.rendering_lease_expires_at),
)


@dataclass(frozen=True)
class ClaimedReportJob:
    """Snapshot of a claimed report delivery job committed with an active worker lease."""

    job_id: uuid.UUID
    report_id: uuid.UUID
    organization_id: uuid.UUID
    job_type: str
    attempts: int
    max_attempts: int
    worker_id: str
    owner_token: str
    idempotency_key: str
    message_id: str


@dataclass(frozen=True)
class JobProcessOutcome:
    """Structured final outcome returned by ReportDeliveryService.process_claimed_job."""

    job_id: str
    report_id: str
    organization_id: str
    job_status: str
    delivery_status: str
    attempt_number: int
    delivered: bool = False
    suppressed: bool = False
    retry_scheduled: bool = False
    error_category: Optional[str] = None
    error_message: Optional[str] = None
    message_id: Optional[str] = None


def compute_retry_backoff_seconds(
    attempt_number: int,
    *,
    base_seconds: float = 30.0,
    max_seconds: float = 3600.0,
    jitter_ratio: float = 0.2,
    rng: Optional[random.Random] = None,
) -> float:
    """
    Bounded exponential backoff with positive jitter.
    Does not run nested in-process sleeps; schedules persisted `next_run_at`.
    """
    exp = min(float(max_seconds), float(base_seconds) * (2 ** max(0, int(attempt_number) - 1)))
    if jitter_ratio <= 0:
        return round(exp, 3)
    random_src = rng or random
    jitter = exp * min(0.5, max(0.0, float(jitter_ratio))) * random_src.random()
    return round(min(float(max_seconds), exp + jitter), 3)


def _as_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        from datetime import timezone

        return dt.replace(tzinfo=timezone.utc)
    return dt


class ReportDeliveryService:
    """
    Tenant-isolated Phase 7 delivery service managing atomic PostgreSQL job claiming,
    renewable ownership leases, PDF integrity verification, SMTP dispatch, retry
    scheduling, delivery audit logging, and stale lease recovery.
    """

    def __init__(
        self,
        *,
        config: Optional[AERDeliveryConfig] = None,
        report_service: Optional[ReportService] = None,
        storage: Optional[ReportStorage] = None,
        rendering_service: Optional[RenderingService] = None,
        email_sender: Optional[AEREmailSender] = None,
    ) -> None:
        self.config = config or AERDeliveryConfig.from_env()
        self.report_service = report_service or ReportService()
        self.storage = storage or ReportStorage()
        self.rendering_service = rendering_service or RenderingService()
        self.email_sender = email_sender or AEREmailSender(config=self.config)

    @staticmethod
    def _dialect_name(db: AsyncSession) -> str:
        try:
            bind = db.get_bind()
            return (bind.dialect.name or "").lower()
        except Exception:
            return ""

    @staticmethod
    async def _safe_rollback(db: AsyncSession) -> None:
        try:
            await db.rollback()
        except Exception:
            pass

    @staticmethod
    async def _open_session(session_factory: Callable[[], Any]) -> AsyncSession:
        raw = session_factory()
        return await raw if inspect.isawaitable(raw) else raw

    async def claim_next_jobs(
        self,
        db: AsyncSession,
        *,
        worker_id: str,
        batch_size: Optional[int] = None,
        lease_seconds: Optional[float] = None,
    ) -> list[ClaimedReportJob]:
        """
        Atomically claim eligible jobs whose `next_run_at <= now` or whose lease has expired,
        setting unique per-job ownership tokens and committing before returning.

        PostgreSQL uses `FOR UPDATE OF rj SKIP LOCKED`; SQLite uses conditional atomic
        `UPDATE ... WHERE ... RETURNING`.
        """
        eff_batch = max(1, int(batch_size or self.config.worker_batch_size))
        eff_lease = max(5.0, float(lease_seconds or self.config.job_lease_seconds))
        now = utcnow()
        lease_expires = now + timedelta(seconds=eff_lease)
        dialect = self._dialect_name(db)
        claimed: list[ClaimedReportJob] = []

        try:
            if dialect == "postgresql":
                # Claim rows one batch via FOR UPDATE OF rj SKIP LOCKED, giving each job a distinct nonce token.
                cand_sql = sa_text(
                    """
                    SELECT rj.id, rj.report_id, rj.organization_id, rj.job_type, rj.attempts, rj.max_attempts
                    FROM report_jobs rj
                    JOIN execution_reports er
                      ON er.id = rj.report_id
                     AND er.organization_id = rj.organization_id
                    WHERE (
                        (rj.status IN ('queued', 'retry_scheduled') AND rj.next_run_at <= :now AND rj.attempts < rj.max_attempts)
                        OR (rj.status = 'processing' AND (rj.lease_expires_at IS NULL OR rj.lease_expires_at <= :now) AND rj.attempts < rj.max_attempts)
                    )
                    ORDER BY rj.next_run_at ASC, rj.created_at ASC, rj.id ASC
                    LIMIT :batch_size
                    FOR UPDATE OF rj SKIP LOCKED
                    """
                )
                candidates = (await db.execute(cand_sql, {"now": now, "batch_size": eff_batch})).all()
                for cand in candidates:
                    job_uuid = uuid.UUID(str(cand[0]))
                    report_uuid = uuid.UUID(str(cand[1]))
                    org_uuid = uuid.UUID(str(cand[2]))
                    job_type = str(cand[3])
                    token = f"{worker_id}:{uuid.uuid4().hex[:16]}"
                    idem_key = f"{report_uuid}:{job_type}"
                    msg_id = build_stable_message_id(
                        str(report_uuid),
                        job_type,
                        sender_email=self.config.smtp_from,
                    )
                    upd_stmt = (
                        sa_update(ReportJob)
                        .where(
                            ReportJob.id == job_uuid,
                            ReportJob.organization_id == org_uuid,
                            ReportJob.attempts < ReportJob.max_attempts,
                            or_(
                                and_(
                                    ReportJob.status.in_((JOB_STATUS_QUEUED, JOB_STATUS_RETRY_SCHEDULED)),
                                    ReportJob.next_run_at <= now,
                                ),
                                and_(
                                    ReportJob.status == JOB_STATUS_PROCESSING,
                                    or_(
                                        ReportJob.lease_expires_at.is_(None),
                                        ReportJob.lease_expires_at <= now,
                                    ),
                                ),
                            ),
                        )
                        .values(
                            status=JOB_STATUS_PROCESSING,
                            attempts=ReportJob.attempts + 1,
                            locked_by=worker_id,
                            owner_token=token,
                            idempotency_key=func.coalesce(ReportJob.idempotency_key, idem_key),
                            message_id=func.coalesce(ReportJob.message_id, msg_id),
                            locked_at=func.coalesce(ReportJob.locked_at, now),
                            started_at=func.coalesce(ReportJob.started_at, now),
                            heartbeat_at=now,
                            lease_expires_at=lease_expires,
                            updated_at=now,
                        )
                        .returning(
                            ReportJob.id,
                            ReportJob.report_id,
                            ReportJob.organization_id,
                            ReportJob.job_type,
                            ReportJob.attempts,
                            ReportJob.max_attempts,
                            ReportJob.idempotency_key,
                            ReportJob.message_id,
                        )
                    )
                    row = (await db.execute(upd_stmt)).first()
                    if row is not None:
                        claimed.append(
                            ClaimedReportJob(
                                job_id=row[0],
                                report_id=row[1],
                                organization_id=row[2],
                                job_type=str(row[3]),
                                attempts=int(row[4]),
                                max_attempts=int(row[5]),
                                worker_id=worker_id,
                                owner_token=token,
                                idempotency_key=str(row[6] or idem_key),
                                message_id=str(row[7] or msg_id),
                            )
                        )
                await db.commit()
                return claimed

            # Non-PostgreSQL (SQLite test/dev path): select candidates joined with tenant report,
            # then contend via conditional atomic UPDATE ... WHERE ... RETURNING per row.
            cand_stmt = (
                select(
                    ReportJob.id,
                    ReportJob.report_id,
                    ReportJob.organization_id,
                    ReportJob.job_type,
                )
                .join(
                    ExecutionReport,
                    and_(
                        ExecutionReport.id == ReportJob.report_id,
                        ExecutionReport.organization_id == ReportJob.organization_id,
                    ),
                )
                .where(
                    ReportJob.attempts < ReportJob.max_attempts,
                    or_(
                        and_(
                            ReportJob.status.in_((JOB_STATUS_QUEUED, JOB_STATUS_RETRY_SCHEDULED)),
                            ReportJob.next_run_at <= now,
                        ),
                        and_(
                            ReportJob.status == JOB_STATUS_PROCESSING,
                            or_(
                                ReportJob.lease_expires_at.is_(None),
                                ReportJob.lease_expires_at <= now,
                            ),
                        ),
                    ),
                )
                .order_by(ReportJob.next_run_at.asc(), ReportJob.created_at.asc(), ReportJob.id.asc())
                .limit(eff_batch)
            )
            candidates = (await db.execute(cand_stmt)).all()
            for cand in candidates:
                job_uuid, report_uuid, org_uuid, job_type = cand[0], cand[1], cand[2], str(cand[3])
                token = f"{worker_id}:{uuid.uuid4().hex[:16]}"
                idem_key = f"{report_uuid}:{job_type}"
                msg_id = build_stable_message_id(
                    str(report_uuid),
                    job_type,
                    sender_email=self.config.smtp_from,
                )
                upd_stmt = (
                    sa_update(ReportJob)
                    .where(
                        ReportJob.id == job_uuid,
                        ReportJob.organization_id == org_uuid,
                        ReportJob.attempts < ReportJob.max_attempts,
                        or_(
                            and_(
                                ReportJob.status.in_((JOB_STATUS_QUEUED, JOB_STATUS_RETRY_SCHEDULED)),
                                ReportJob.next_run_at <= now,
                            ),
                            and_(
                                ReportJob.status == JOB_STATUS_PROCESSING,
                                or_(
                                    ReportJob.lease_expires_at.is_(None),
                                    ReportJob.lease_expires_at <= now,
                                ),
                            ),
                        ),
                    )
                    .values(
                        status=JOB_STATUS_PROCESSING,
                        attempts=ReportJob.attempts + 1,
                        locked_by=worker_id,
                        owner_token=token,
                        idempotency_key=func.coalesce(ReportJob.idempotency_key, idem_key),
                        message_id=func.coalesce(ReportJob.message_id, msg_id),
                        locked_at=func.coalesce(ReportJob.locked_at, now),
                        started_at=func.coalesce(ReportJob.started_at, now),
                        heartbeat_at=now,
                        lease_expires_at=lease_expires,
                        updated_at=now,
                    )
                    .returning(
                        ReportJob.id,
                        ReportJob.report_id,
                        ReportJob.organization_id,
                        ReportJob.job_type,
                        ReportJob.attempts,
                        ReportJob.max_attempts,
                        ReportJob.idempotency_key,
                        ReportJob.message_id,
                    )
                )
                row = (await db.execute(upd_stmt)).first()
                if row is not None:
                    claimed.append(
                        ClaimedReportJob(
                            job_id=row[0],
                            report_id=row[1],
                            organization_id=row[2],
                            job_type=str(row[3]),
                            attempts=int(row[4]),
                            max_attempts=int(row[5]),
                            worker_id=worker_id,
                            owner_token=token,
                            idempotency_key=str(row[6] or idem_key),
                            message_id=str(row[7] or msg_id),
                        )
                    )
            await db.commit()
            return claimed
        except (OperationalError, ProgrammingError) as exc:
            await self._safe_rollback(db)
            raise ReportPersistenceError(
                "AER delivery schema (Migration 009/013) is unavailable; cannot claim report_jobs."
            ) from exc

    async def renew_job_lease(
        self,
        db: AsyncSession,
        *,
        job_id: uuid.UUID,
        organization_id: uuid.UUID,
        owner_token: str,
        lease_seconds: Optional[float] = None,
    ) -> bool:
        """Renew lease expiry & heartbeat only while caller still owns the processing job."""
        eff_lease = max(5.0, float(lease_seconds or self.config.job_lease_seconds))
        now = utcnow()
        new_expiry = now + timedelta(seconds=eff_lease)
        try:
            stmt = (
                sa_update(ReportJob)
                .where(
                    ReportJob.id == job_id,
                    ReportJob.organization_id == organization_id,
                    ReportJob.status == JOB_STATUS_PROCESSING,
                    ReportJob.owner_token == owner_token,
                )
                .values(
                    heartbeat_at=now,
                    lease_expires_at=new_expiry,
                    updated_at=now,
                )
                .returning(ReportJob.id)
            )
            res = await db.execute(stmt)
            ok = res.scalar_one_or_none() is not None
            await db.commit()
            return ok
        except Exception:
            await self._safe_rollback(db)
            raise

    async def verify_job_ownership(
        self,
        db: AsyncSession,
        *,
        job_id: uuid.UUID,
        organization_id: uuid.UUID,
        owner_token: str,
    ) -> bool:
        """Check whether `owner_token` still holds an unexpired processing lease on `job_id`."""
        now = utcnow()
        stmt = (
            select(ReportJob.id)
            .where(
                ReportJob.id == job_id,
                ReportJob.organization_id == organization_id,
                ReportJob.status == JOB_STATUS_PROCESSING,
                ReportJob.owner_token == owner_token,
                or_(ReportJob.lease_expires_at.is_(None), ReportJob.lease_expires_at > now),
            )
        )
        res = await db.execute(stmt)
        return res.scalar_one_or_none() is not None

    async def release_job_before_smtp(
        self,
        db: AsyncSession,
        job: ClaimedReportJob,
        *,
        reason: str = "Worker shutdown before SMTP handoff",
    ) -> bool:
        """
        Safely release a claimed job back to `retry_scheduled` ONLY if SMTP send was never started
        and caller still owns the lease token, keeping `execution_reports.delivery_status` consistent
        and never overwriting a newer worker or a `delivered` state.
        """
        now = utcnow()
        safe_reason = sanitize_error_message(reason)
        try:
            stmt = (
                sa_update(ReportJob)
                .where(
                    ReportJob.id == job.job_id,
                    ReportJob.organization_id == job.organization_id,
                    ReportJob.status == JOB_STATUS_PROCESSING,
                    ReportJob.owner_token == job.owner_token,
                )
                .values(
                    status=JOB_STATUS_RETRY_SCHEDULED,
                    attempts=max(0, int(job.attempts) - 1),
                    next_run_at=now,
                    locked_by=None,
                    owner_token=None,
                    lease_expires_at=None,
                    last_error=safe_reason,
                    updated_at=now,
                )
                .returning(ReportJob.id)
            )
            res = await db.execute(stmt)
            released = res.scalar_one_or_none() is not None
            if released:
                await db.execute(
                    sa_update(ExecutionReport)
                    .where(
                        ExecutionReport.id == job.report_id,
                        ExecutionReport.organization_id == job.organization_id,
                        ExecutionReport.delivery_status == DELIVERY_STATUS_PROCESSING,
                    )
                    .values(
                        delivery_status=DELIVERY_STATUS_RETRY_SCHEDULED,
                        delivery_attempts=max(0, int(job.attempts) - 1),
                        last_error=safe_reason,
                        updated_at=now,
                    )
                )
            await db.commit()
            return released
        except Exception:
            await self._safe_rollback(db)
            return False

    async def recover_stale_delivery_jobs(
        self,
        db: AsyncSession,
        *,
        batch_size: int = 50,
    ) -> int:
        """
        Finalize expired `processing` jobs that already exhausted `max_attempts` (moving them
        permanently to `failed` with an audit log), and make remaining expired leases explicitly
        claimable as `retry_scheduled` while never stealing active unexpired leases.
        """
        now = utcnow()
        recovered = 0
        try:
            stmt = (
                select(ReportJob)
                .options(*_REPORT_JOB_UNDEFER)
                .where(
                    ReportJob.status == JOB_STATUS_PROCESSING,
                    or_(
                        ReportJob.lease_expires_at.is_(None),
                        ReportJob.lease_expires_at <= now,
                    ),
                )
                .order_by(ReportJob.lease_expires_at.asc(), ReportJob.id.asc())
                .limit(max(1, int(batch_size)))
            )
            rows = list((await db.execute(stmt)).scalars().all())
        except (OperationalError, ProgrammingError):
            await self._safe_rollback(db)
            return 0

        for row in rows:
            row_id = row.id
            row_org = row.organization_id
            row_rep = row.report_id
            row_owner = getattr(row, "owner_token", None)
            row_attempts = int(row.attempts or 0)
            row_max = int(row.max_attempts or self.config.delivery_max_attempts)
            exhausted = row_attempts >= row_max
            next_status = JOB_STATUS_FAILED if exhausted else JOB_STATUS_RETRY_SCHEDULED
            err_cat = "stale_lease_exhausted" if exhausted else "stale_lease_recovered"
            err_msg = (
                "Delivery worker lease expired after maximum attempts were reached."
                if exhausted
                else "Previous delivery worker lease expired; rescheduled for recovery."
            )

            owner_cond = (
                ReportJob.owner_token.is_(None)
                if row_owner is None
                else ReportJob.owner_token == row_owner
            )
            upd_job = (
                sa_update(ReportJob)
                .where(
                    ReportJob.id == row_id,
                    ReportJob.organization_id == row_org,
                    ReportJob.status == JOB_STATUS_PROCESSING,
                    owner_cond,
                    or_(
                        ReportJob.lease_expires_at.is_(None),
                        ReportJob.lease_expires_at <= now,
                    ),
                )
                .values(
                    status=next_status,
                    locked_by=None,
                    owner_token=None,
                    lease_expires_at=None,
                    next_run_at=now,
                    completed_at=now if exhausted else None,
                    last_error=err_msg,
                    updated_at=now,
                )
                .returning(ReportJob.id)
            )
            res = await db.execute(upd_job)
            if res.scalar_one_or_none() is None:
                await self._safe_rollback(db)
                continue

            if exhausted:
                await db.execute(
                    sa_update(ExecutionReport)
                    .where(
                        ExecutionReport.id == row_rep,
                        ExecutionReport.organization_id == row_org,
                        ExecutionReport.delivery_status != DELIVERY_STATUS_DELIVERED,
                    )
                    .values(
                        delivery_status=DELIVERY_STATUS_FAILED,
                        delivery_attempts=row_attempts,
                        last_error=err_msg,
                        updated_at=now,
                    )
                )
                db.add(
                    ReportDeliveryLog(
                        id=uuid.uuid4(),
                        report_id=row_rep,
                        job_id=row_id,
                        organization_id=row_org,
                        recipient=None,
                        delivery_channel="smtp",
                        attempt_status=JOB_STATUS_FAILED,
                        attempt_number=row_attempts,
                        worker_id=row.locked_by,
                        owner_token=row_owner,
                        error_category=err_cat,
                        error_details=err_msg,
                        attempted_at=now,
                        completed_at=now,
                        metadata_={"recovered_by": "stale_delivery_recovery"},
                    )
                )
            await db.commit()
            recovered += 1
        return recovered

    async def process_claimed_job(
        self,
        job: ClaimedReportJob,
        *,
        session_factory: Callable[[], Any],
        worker_id: Optional[str] = None,
    ) -> JobProcessOutcome:
        """
        Execute the full tenant-isolated delivery pipeline for one claimed job:
          - Background lease renewal loop with automatic fencing on loss of ownership.
          - Scoped ExecutionReport + WorkflowInstance validation.
          - Phase 6 render + SHA-256 verification (never attaches unverified PDFs).
          - Verified human initiator recipient enforcement.
          - Thread-offloaded SMTP send using stable Message-ID.
          - Atomic ownership-fenced persistence across report_jobs, execution_reports,
            and report_delivery_logs.
        """
        eff_worker_id = worker_id or job.worker_id
        attempt_started_at = utcnow()
        lost_event = asyncio.Event()
        stop_hb = asyncio.Event()
        smtp_handoff_started = False
        current_task = asyncio.current_task()

        async def _lease_heartbeat() -> None:
            interval = max(0.05, float(self.config.job_heartbeat_seconds))
            lease_ttl = max(5.0, float(self.config.job_lease_seconds))
            deadline_mono = time.monotonic() + lease_ttl
            safety_margin = min(lease_ttl * 0.25, max(0.5, interval))
            while not stop_hb.is_set():
                try:
                    await asyncio.wait_for(stop_hb.wait(), timeout=interval)
                    break
                except asyncio.TimeoutError:
                    pass
                except asyncio.CancelledError:
                    break

                hb_db: Optional[AsyncSession] = None
                try:
                    hb_db = await self._open_session(session_factory)
                    async with hb_db:
                        renewed = await self.renew_job_lease(
                            hb_db,
                            job_id=job.job_id,
                            organization_id=job.organization_id,
                            owner_token=job.owner_token,
                            lease_seconds=lease_ttl,
                        )
                    if not renewed:
                        lost_event.set()
                        if current_task is not None and not current_task.done():
                            current_task.cancel()
                        return
                    deadline_mono = time.monotonic() + lease_ttl
                except asyncio.CancelledError:
                    break
                except Exception:
                    if time.monotonic() >= (deadline_mono - safety_margin):
                        lost_event.set()
                        if current_task is not None and not current_task.done():
                            current_task.cancel()
                        return

        hb_task = asyncio.create_task(_lease_heartbeat())
        try:
            return await self._execute_job_steps(
                job=job,
                eff_worker_id=eff_worker_id,
                attempt_started_at=attempt_started_at,
                session_factory=session_factory,
                lost_event=lost_event,
            )
        except asyncio.CancelledError:
            if lost_event.is_set():
                raise ReportDeliveryOwnershipError(
                    f"Job {job.job_id} lost ownership lease during processing."
                )
            raise
        finally:
            stop_hb.set()
            if not hb_task.done():
                hb_task.cancel()
                try:
                    await hb_task
                except asyncio.CancelledError:
                    pass

    async def _execute_job_steps(
        self,
        *,
        job: ClaimedReportJob,
        eff_worker_id: str,
        attempt_started_at: datetime,
        session_factory: Callable[[], Any],
        lost_event: asyncio.Event,
    ) -> JobProcessOutcome:
        smtp_attempted = False
        validated_recipient: Optional[str] = None
        try:
            # Phase A: Short DB transaction — verify ownership + load tenant-scoped report & instance
            db = await self._open_session(session_factory)
            async with db:
                if lost_event.is_set() or not await self.verify_job_ownership(
                    db,
                    job_id=job.job_id,
                    organization_id=job.organization_id,
                    owner_token=job.owner_token,
                ):
                    raise ReportDeliveryOwnershipError(f"Lost ownership before starting job {job.job_id}.")

                rep_res = await db.execute(
                    select(ExecutionReport)
                    .options(*_EXECUTION_REPORT_RENDERING_UNDEFER)
                    .where(
                        ExecutionReport.id == job.report_id,
                        ExecutionReport.organization_id == job.organization_id,
                    )
                )
                report_row = rep_res.scalar_one_or_none()
                if report_row is None:
                    raise ReportNotFoundError(
                        f"ExecutionReport {job.report_id} not found for organization {job.organization_id}."
                    )

                inst = await crud.get_workflow_instance(db, str(report_row.instance_id))
                if inst is None:
                    raise WorkflowInstanceNotFoundError(
                        f"WorkflowInstance {report_row.instance_id} not found."
                    )
                inst_org = self.report_service._parse_uuid_or_none(
                    getattr(inst, "organization_id", None) or getattr(inst, "tenant_id", None)
                )
                if inst_org != job.organization_id or report_row.organization_id != job.organization_id:
                    raise TenantAccessError("Cross-tenant delivery target rejected.")

                instance_id = report_row.instance_id
                report_cycle = int(report_row.report_cycle or 1)
                already_delivered = str(report_row.delivery_status or "").lower() == DELIVERY_STATUS_DELIVERED

                if already_delivered:
                    return await self._finalize_outcome(
                        db,
                        job=job,
                        report_id=report_row.id,
                        worker_id=eff_worker_id,
                        attempt_started_at=attempt_started_at,
                        job_status=JOB_STATUS_COMPLETED,
                        delivery_status=DELIVERY_STATUS_DELIVERED,
                        recipient=report_row.recipient_email,
                        attempt_status="delivered_idempotent",
                        error_category=None,
                        error_message=None,
                        message_id=job.message_id,
                    )

                # Mark report as actively processing while claim is active
                await db.execute(
                    sa_update(ExecutionReport)
                    .where(
                        ExecutionReport.id == report_row.id,
                        ExecutionReport.organization_id == job.organization_id,
                        ExecutionReport.delivery_status != DELIVERY_STATUS_DELIVERED,
                    )
                    .values(delivery_status=DELIVERY_STATUS_PROCESSING, updated_at=utcnow())
                )
                await db.commit()

                # Check verified initiator identity strictly from persisted WorkflowInstance/ExecutionReport
                verified_recipient = crud.resolve_verified_report_recipient(workflow_instance=inst)
                if not verified_recipient:
                    return await self._finalize_outcome(
                        db,
                        job=job,
                        report_id=report_row.id,
                        worker_id=eff_worker_id,
                        attempt_started_at=attempt_started_at,
                        job_status=JOB_STATUS_SUPPRESSED,
                        delivery_status=DELIVERY_STATUS_SKIPPED,
                        recipient=None,
                        attempt_status="skipped",
                        error_category="unverified_recipient",
                        error_message="Delivery suppressed: no verified human initiator email is associated with this workflow execution.",
                        message_id=job.message_id,
                    )

                # Never accept mismatched/untrusted override if ExecutionReport recorded a different address
                if report_row.recipient_email and report_row.recipient_email.strip().lower() != verified_recipient.lower():
                    return await self._finalize_outcome(
                        db,
                        job=job,
                        report_id=report_row.id,
                        worker_id=eff_worker_id,
                        attempt_started_at=attempt_started_at,
                        job_status=JOB_STATUS_FAILED,
                        delivery_status=DELIVERY_STATUS_FAILED,
                        recipient=None,
                        attempt_status=JOB_STATUS_FAILED,
                        error_category="recipient_mismatch",
                        error_message="Persisted report recipient conflicts with verified workflow initiator.",
                        message_id=job.message_id,
                    )

                valid_email, clean_recipient, invalid_reason = validate_recipient_email(
                    verified_recipient,
                    user_id=str(getattr(inst, "initiated_by_user_id", "") or ""),
                )
                if not valid_email or not clean_recipient:
                    return await self._finalize_outcome(
                        db,
                        job=job,
                        report_id=report_row.id,
                        worker_id=eff_worker_id,
                        attempt_started_at=attempt_started_at,
                        job_status=JOB_STATUS_FAILED,
                        delivery_status=DELIVERY_STATUS_FAILED,
                        recipient=None,
                        attempt_status=JOB_STATUS_FAILED,
                        error_category="invalid_recipient",
                        error_message=f"Verified recipient rejected by email validation ({invalid_reason}).",
                        message_id=job.message_id,
                    )

                validated_recipient = clean_recipient

                if not self.config.email_enabled:
                    return await self._finalize_outcome(
                        db,
                        job=job,
                        report_id=report_row.id,
                        worker_id=eff_worker_id,
                        attempt_started_at=attempt_started_at,
                        job_status=JOB_STATUS_SUPPRESSED,
                        delivery_status=DELIVERY_STATUS_SKIPPED,
                        recipient=clean_recipient,
                        attempt_status="skipped",
                        error_category="delivery_disabled",
                        error_message="AER email delivery is disabled (AER_EMAIL_ENABLED=false).",
                        message_id=job.message_id,
                    )

                if not self.config.is_smtp_configured:
                    return await self._finalize_outcome(
                        db,
                        job=job,
                        report_id=report_row.id,
                        worker_id=eff_worker_id,
                        attempt_started_at=attempt_started_at,
                        job_status=JOB_STATUS_FAILED,
                        delivery_status=DELIVERY_STATUS_FAILED,
                        recipient=clean_recipient,
                        attempt_status=JOB_STATUS_FAILED,
                        error_category="smtp_not_configured",
                        error_message="SMTP delivery is not configured (SMTP_HOST and/or SMTP_FROM unset).",
                        message_id=job.message_id,
                    )

                # Phase B: Ensure structured report exists; render & verify PDF unless workflow uses text-only digest
                gen_res = await self.report_service.generate_report(
                    db,
                    instance_id,
                    job.organization_id,
                    report_cycle=report_cycle,
                    persist=True,
                )
                is_text_only_email = (
                    gen_res.report.metadata.workflow_key == "email_summarizer"
                    or gen_res.rendered.template_id == "email_summarizer"
                )

                pdf_bytes: Optional[bytes] = None
                if not is_text_only_email:
                    bundle = await self.report_service.get_report_with_artifacts(
                        db, instance_id, job.organization_id, report_cycle=report_cycle
                    )
                    if "pdf" not in bundle.artifacts:
                        try:
                            bundle = await self.report_service.render_and_store_report(
                                db,
                                instance_id,
                                job.organization_id,
                                report_cycle=report_cycle,
                                formats=["pdf", "html", "txt"],
                                storage=self.storage,
                                rendering_service=self.rendering_service,
                                raise_on_failure=False,
                            )
                        except ReportRenderingOwnershipError as own_exc:
                            return await self._schedule_or_fail(
                                db,
                                job=job,
                                report_id=report_row.id,
                                worker_id=eff_worker_id,
                                attempt_started_at=attempt_started_at,
                                recipient=clean_recipient,
                                retryable=True,
                                error_category="rendering_ownership_conflict",
                                error_message=sanitize_error_message(own_exc),
                            )

                    if "pdf" not in bundle.artifacts:
                        return await self._schedule_or_fail(
                            db,
                            job=job,
                            report_id=report_row.id,
                            worker_id=eff_worker_id,
                            attempt_started_at=attempt_started_at,
                            recipient=clean_recipient,
                            retryable=False,
                            error_category="missing_pdf",
                            error_message="Required PDF report artifact could not be rendered for email attachment.",
                        )

                    # Verify SHA-256 checksum & read PDF bytes before attaching
                    integrity = await self.report_service.verify_report_artifact_integrity(
                        db,
                        instance_id,
                        job.organization_id,
                        "pdf",
                        report_cycle=report_cycle,
                        storage=self.storage,
                    )
                    if not integrity.verified:
                        category = "checksum_mismatch" if integrity.status == "mismatch" else "missing_pdf"
                        return await self._schedule_or_fail(
                            db,
                            job=job,
                            report_id=report_row.id,
                            worker_id=eff_worker_id,
                            attempt_started_at=attempt_started_at,
                            recipient=clean_recipient,
                            retryable=False,
                            error_category=category,
                            error_message=sanitize_error_message(integrity.message),
                        )

                    pdf_bytes, _ = await self.report_service.get_report_artifact_bytes(
                        db,
                        instance_id,
                        job.organization_id,
                        "pdf",
                        report_cycle=report_cycle,
                        storage=self.storage,
                        verify_integrity=True,
                    )

                    if len(pdf_bytes) > self.config.max_attachment_bytes:
                        return await self._schedule_or_fail(
                            db,
                            job=job,
                            report_id=report_row.id,
                            worker_id=eff_worker_id,
                            attempt_started_at=attempt_started_at,
                            recipient=clean_recipient,
                            retryable=False,
                            error_category="attachment_too_large",
                            error_message=(
                                f"PDF attachment ({len(pdf_bytes)} bytes) exceeds AER_MAX_ATTACHMENT_BYTES "
                                f"({self.config.max_attachment_bytes} bytes)."
                            ),
                        )

                msg = build_report_email_message(
                    sender_email=self.config.smtp_from,
                    recipient_email=clean_recipient,
                    message_id=job.message_id,
                    report=gen_res.report,
                    structured=gen_res.rendered,
                    pdf_bytes=pdf_bytes,
                    text_only=is_text_only_email,
                )

                # Re-verify ownership right before exiting transaction to touch SMTP
                if lost_event.is_set() or not await self.verify_job_ownership(
                    db,
                    job_id=job.job_id,
                    organization_id=job.organization_id,
                    owner_token=job.owner_token,
                ):
                    raise ReportDeliveryOwnershipError(
                        f"Job {job.job_id} lost ownership prior to SMTP handoff."
                    )

            # Phase C: NO DB TRANSACTION HELD during blocking SMTP network I/O
            smtp_attempted = True
            smtp_outcome: SMTPDeliveryResult = await asyncio.to_thread(
                self.email_sender.send_message, msg
            )

            # Phase D: Persist delivery outcome atomically, fenced by owner_token
            fin_db = await self._open_session(session_factory)
            async with fin_db:
                if lost_event.is_set():
                    raise ReportDeliveryOwnershipError(
                        f"Job {job.job_id} lost lease ownership while SMTP send was in flight."
                    )

                if smtp_outcome.accepted:
                    return await self._finalize_outcome(
                        fin_db,
                        job=job,
                        report_id=job.report_id,
                        worker_id=eff_worker_id,
                        attempt_started_at=attempt_started_at,
                        job_status=JOB_STATUS_COMPLETED,
                        delivery_status=DELIVERY_STATUS_DELIVERED,
                        recipient=clean_recipient,
                        attempt_status=DELIVERY_STATUS_DELIVERED,
                        error_category=None,
                        error_message=None,
                        smtp_response_code=smtp_outcome.smtp_response_code or 250,
                        message_id=job.message_id,
                    )

                return await self._schedule_or_fail(
                    fin_db,
                    job=job,
                    report_id=job.report_id,
                    worker_id=eff_worker_id,
                    attempt_started_at=attempt_started_at,
                    recipient=clean_recipient,
                    retryable=smtp_outcome.retryable,
                    error_category=smtp_outcome.error_category or "smtp_delivery_failed",
                    error_message=smtp_outcome.error_message or "SMTP delivery failed.",
                    smtp_response_code=smtp_outcome.smtp_response_code,
                    ambiguous_acceptance=smtp_outcome.ambiguous_acceptance,
                )

        except asyncio.CancelledError:
            if not smtp_attempted and not lost_event.is_set():
                rel_db = await self._open_session(session_factory)
                async with rel_db:
                    await self.release_job_before_smtp(
                        rel_db, job, reason="Worker shutdown cancelled pending delivery before SMTP handoff."
                    )
            raise
        except (ReportDeliveryOwnershipError, TenantAccessError):
            raise
        except ReportNotFoundError as exc:
            err_db = await self._open_session(session_factory)
            async with err_db:
                return await self._schedule_or_fail(
                    err_db,
                    job=job,
                    report_id=job.report_id,
                    worker_id=eff_worker_id,
                    attempt_started_at=attempt_started_at,
                    recipient=validated_recipient,
                    retryable=False,
                    error_category="missing_pdf",
                    error_message=sanitize_error_message(exc),
                )
        except ReportStorageSecurityError as exc:
            err_db = await self._open_session(session_factory)
            async with err_db:
                return await self._schedule_or_fail(
                    err_db,
                    job=job,
                    report_id=job.report_id,
                    worker_id=eff_worker_id,
                    attempt_started_at=attempt_started_at,
                    recipient=validated_recipient,
                    retryable=False,
                    error_category="artifact_security_error",
                    error_message=sanitize_error_message(exc),
                )
        except ReportRenderingError as exc:
            err_db = await self._open_session(session_factory)
            async with err_db:
                return await self._schedule_or_fail(
                    err_db,
                    job=job,
                    report_id=job.report_id,
                    worker_id=eff_worker_id,
                    attempt_started_at=attempt_started_at,
                    recipient=validated_recipient,
                    retryable=False,
                    error_category="artifact_error",
                    error_message=sanitize_error_message(exc),
                )
        except (ReportStorageError, ReportPersistenceError) as exc:
            err_db = await self._open_session(session_factory)
            async with err_db:
                return await self._schedule_or_fail(
                    err_db,
                    job=job,
                    report_id=job.report_id,
                    worker_id=eff_worker_id,
                    attempt_started_at=attempt_started_at,
                    recipient=validated_recipient,
                    retryable=True,
                    error_category="transient_storage_or_db_error",
                    error_message=sanitize_error_message(exc),
                )
        except Exception as exc:
            err_db = await self._open_session(session_factory)
            async with err_db:
                return await self._schedule_or_fail(
                    err_db,
                    job=job,
                    report_id=job.report_id,
                    worker_id=eff_worker_id,
                    attempt_started_at=attempt_started_at,
                    recipient=validated_recipient,
                    retryable=True,
                    error_category="unexpected_worker_error",
                    error_message=sanitize_error_message(exc),
                )

    async def _schedule_or_fail(
        self,
        db: AsyncSession,
        *,
        job: ClaimedReportJob,
        report_id: uuid.UUID,
        worker_id: str,
        attempt_started_at: datetime,
        recipient: Optional[str],
        retryable: bool,
        error_category: str,
        error_message: str,
        smtp_response_code: Optional[int] = None,
        ambiguous_acceptance: bool = False,
    ) -> JobProcessOutcome:
        safe_err = sanitize_error_message(error_message)
        if retryable and job.attempts < job.max_attempts:
            delay_secs = compute_retry_backoff_seconds(
                job.attempts,
                base_seconds=self.config.retry_base_seconds,
                max_seconds=self.config.retry_max_seconds,
            )
            next_run = utcnow() + timedelta(seconds=delay_secs)
            return await self._finalize_outcome(
                db,
                job=job,
                report_id=report_id,
                worker_id=worker_id,
                attempt_started_at=attempt_started_at,
                job_status=JOB_STATUS_RETRY_SCHEDULED,
                delivery_status=DELIVERY_STATUS_RETRY_SCHEDULED,
                recipient=recipient,
                attempt_status=JOB_STATUS_RETRY_SCHEDULED,
                error_category=error_category,
                error_message=safe_err,
                smtp_response_code=smtp_response_code,
                next_run_at=next_run,
                message_id=job.message_id,
                extra_metadata={"backoff_seconds": delay_secs, "ambiguous_acceptance": ambiguous_acceptance},
            )

        return await self._finalize_outcome(
            db,
            job=job,
            report_id=report_id,
            worker_id=worker_id,
            attempt_started_at=attempt_started_at,
            job_status=JOB_STATUS_FAILED,
            delivery_status=DELIVERY_STATUS_FAILED,
            recipient=recipient,
            attempt_status=JOB_STATUS_FAILED,
            error_category=error_category,
            error_message=safe_err,
            smtp_response_code=smtp_response_code,
            message_id=job.message_id,
            extra_metadata={"ambiguous_acceptance": ambiguous_acceptance},
        )

    async def _finalize_outcome(
        self,
        db: AsyncSession,
        *,
        job: ClaimedReportJob,
        report_id: uuid.UUID,
        worker_id: str,
        attempt_started_at: datetime,
        job_status: str,
        delivery_status: str,
        recipient: Optional[str],
        attempt_status: str,
        error_category: Optional[str],
        error_message: Optional[str],
        smtp_response_code: Optional[int] = None,
        next_run_at: Optional[datetime] = None,
        message_id: Optional[str] = None,
        extra_metadata: Optional[dict[str, Any]] = None,
    ) -> JobProcessOutcome:
        now = utcnow()
        safe_err = sanitize_error_message(error_message) if error_message else None
        is_terminal_job = job_status in (JOB_STATUS_COMPLETED, JOB_STATUS_FAILED, JOB_STATUS_SUPPRESSED, JOB_STATUS_CANCELLED)

        try:
            job_upd = (
                sa_update(ReportJob)
                .where(
                    ReportJob.id == job.job_id,
                    ReportJob.organization_id == job.organization_id,
                    ReportJob.status == JOB_STATUS_PROCESSING,
                    ReportJob.owner_token == job.owner_token,
                )
                .values(
                    status=job_status,
                    locked_by=None,
                    owner_token=None,
                    lease_expires_at=None,
                    next_run_at=next_run_at or now,
                    completed_at=now if is_terminal_job else None,
                    last_error=safe_err,
                    updated_at=now,
                )
                .returning(ReportJob.id)
            )
            job_res = await db.execute(job_upd)
            if job_res.scalar_one_or_none() is None:
                await self._safe_rollback(db)
                raise ReportDeliveryOwnershipError(
                    f"Job {job.job_id} lost ownership before persisting final delivery outcome '{job_status}'."
                )

            report_values: dict[str, Any] = {
                "delivery_status": delivery_status,
                "delivery_attempts": job.attempts,
                "last_error": safe_err if delivery_status != DELIVERY_STATUS_DELIVERED else None,
                "updated_at": now,
            }
            if delivery_status == DELIVERY_STATUS_DELIVERED:
                report_values["delivered_at"] = now
            if recipient:
                report_values["recipient_email"] = recipient

            await db.execute(
                sa_update(ExecutionReport)
                .where(
                    ExecutionReport.id == report_id,
                    ExecutionReport.organization_id == job.organization_id,
                )
                .values(**report_values)
            )

            db.add(
                ReportDeliveryLog(
                    id=uuid.uuid4(),
                    report_id=report_id,
                    job_id=job.job_id,
                    organization_id=job.organization_id,
                    recipient=recipient,
                    delivery_channel="smtp",
                    attempt_status=attempt_status,
                    attempt_number=job.attempts,
                    worker_id=worker_id,
                    owner_token=job.owner_token,
                    error_category=error_category,
                    smtp_response_code=smtp_response_code,
                    error_details=safe_err,
                    provider_message_id=message_id,
                    attempted_at=attempt_started_at,
                    completed_at=now,
                    metadata_=dict(extra_metadata or {}),
                )
            )
            await db.commit()
        except ReportDeliveryOwnershipError:
            raise
        except (OperationalError, ProgrammingError) as exc:
            await self._safe_rollback(db)
            raise ReportPersistenceError(
                "AER delivery schema (Migration 009/013) is unavailable; failed persisting delivery outcome."
            ) from exc

        return JobProcessOutcome(
            job_id=str(job.job_id),
            report_id=str(report_id),
            organization_id=str(job.organization_id),
            job_status=job_status,
            delivery_status=delivery_status,
            attempt_number=job.attempts,
            delivered=(delivery_status == DELIVERY_STATUS_DELIVERED),
            suppressed=(job_status == JOB_STATUS_SUPPRESSED),
            retry_scheduled=(job_status == JOB_STATUS_RETRY_SCHEDULED),
            error_category=error_category,
            error_message=safe_err,
            message_id=message_id,
        )
