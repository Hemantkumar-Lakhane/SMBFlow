"""Standalone durable AER email delivery worker & stale rendering maintenance scheduler."""

from __future__ import annotations

import asyncio
import inspect
import os
import signal
import socket
import sys
import time
import uuid
from typing import Any, Callable, Optional

import structlog
from sqlalchemy import text as sa_text

from core.reporting.delivery.config import AERDeliveryConfig
from core.reporting.delivery.delivery_service import ClaimedReportJob, JobProcessOutcome, ReportDeliveryService
from core.reporting.exceptions import ReportDeliveryOwnershipError
from core.reporting.rendering.base import sanitize_error_message
from db.models.core import utcnow

log = structlog.get_logger()

_RECOVERY_ADVISORY_LOCK_KEY = 7420917


class ReportDeliveryWorker:
    """
    Durable asynchronous worker polling PostgreSQL `report_jobs` outbox, dispatching
    verified PDF execution report emails off the event loop, enforcing bounded
    concurrency, and scheduling periodic Phase 6 stale rendering recovery.
    """

    def __init__(
        self,
        *,
        config: Optional[AERDeliveryConfig] = None,
        delivery_service: Optional[ReportDeliveryService] = None,
        session_factory: Optional[Callable[[], Any]] = None,
        worker_id: Optional[str] = None,
    ) -> None:
        self.config = config or AERDeliveryConfig.from_env()
        self.delivery_service = delivery_service or ReportDeliveryService(config=self.config)
        self.session_factory = session_factory
        self.worker_id = worker_id or f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"

        self._stop_event = asyncio.Event()
        self._semaphore = asyncio.Semaphore(self.config.worker_concurrency)
        self._active_tasks: set[asyncio.Task] = set()
        self._last_recovery_mono: float = 0.0
        self._running: bool = False
        self._started_at = None
        self._last_poll_at = None
        self._last_recovery_at = None
        self._last_error: Optional[str] = None
        self._stats: dict[str, int] = {
            "polls": 0,
            "claimed": 0,
            "delivered": 0,
            "suppressed": 0,
            "retry_scheduled": 0,
            "failed": 0,
            "ownership_lost": 0,
            "stale_renders_recovered": 0,
            "stale_jobs_recovered": 0,
        }

    def _get_session_factory(self) -> Callable[[], Any]:
        if self.session_factory is not None:
            return self.session_factory
        from core.database import get_raw_session

        return get_raw_session

    async def _open_session(self):
        factory = self._get_session_factory()
        raw = factory()
        return await raw if inspect.isawaitable(raw) else raw

    def request_stop(self) -> None:
        """Signal the worker loop to stop claiming new jobs and drain active ones cleanly."""
        self._stop_event.set()

    def get_health_status(self) -> dict[str, Any]:
        """Return safe runtime diagnostics containing zero SMTP secrets."""
        return {
            "worker_id": self.worker_id,
            "running": self._running,
            "stopping": self._stop_event.is_set(),
            "active_jobs": len(self._active_tasks),
            "started_at": self._started_at.isoformat() if self._started_at else None,
            "last_poll_at": self._last_poll_at.isoformat() if self._last_poll_at else None,
            "last_recovery_at": self._last_recovery_at.isoformat() if self._last_recovery_at else None,
            "last_error": self._last_error,
            "stats": dict(self._stats),
            "config": self.config.to_safe_dict(),
        }

    async def run_maintenance_sweep(self, *, force: bool = False) -> tuple[int, int]:
        """
        Periodically run `ReportService.recover_stale_rendering_reports()` and
        `ReportDeliveryService.recover_stale_delivery_jobs()`.

        On PostgreSQL, holds a dedicated session-level advisory lock
        (`pg_try_advisory_lock` / `pg_advisory_unlock`) on `lock_db` across the entire
        sweep while committing batches on a separate `work_db` session so intermediate
        commits never prematurely release the coordination lock. Exceptions always
        release the advisory lock in `finally`.
        """
        now_mono = time.monotonic()
        if not force and (now_mono - self._last_recovery_mono) < self.config.stale_render_recovery_interval_seconds:
            return 0, 0
        self._last_recovery_mono = now_mono

        renders_recovered = 0
        jobs_recovered = 0
        try:
            lock_db = await self._open_session()
            async with lock_db:
                dialect = ""
                try:
                    dialect = (lock_db.get_bind().dialect.name or "").lower()
                except Exception:
                    dialect = ""

                if dialect == "postgresql":
                    got_lock = bool(
                        (
                            await lock_db.execute(
                                sa_text("SELECT pg_try_advisory_lock(:key)"),
                                {"key": _RECOVERY_ADVISORY_LOCK_KEY},
                            )
                        ).scalar()
                    )
                    if not got_lock:
                        return 0, 0
                    try:
                        work_db = await self._open_session()
                        async with work_db:
                            renders_recovered = await self.delivery_service.report_service.recover_stale_rendering_reports(
                                work_db,
                                storage=self.delivery_service.storage,
                                batch_size=self.config.stale_render_recovery_batch_size,
                            )
                            jobs_recovered = await self.delivery_service.recover_stale_delivery_jobs(
                                work_db,
                                batch_size=self.config.stale_render_recovery_batch_size,
                            )
                    finally:
                        try:
                            await lock_db.execute(
                                sa_text("SELECT pg_advisory_unlock(:key)"),
                                {"key": _RECOVERY_ADVISORY_LOCK_KEY},
                            )
                        except Exception:
                            pass
                else:
                    renders_recovered = await self.delivery_service.report_service.recover_stale_rendering_reports(
                        lock_db,
                        storage=self.delivery_service.storage,
                        batch_size=self.config.stale_render_recovery_batch_size,
                    )
                    jobs_recovered = await self.delivery_service.recover_stale_delivery_jobs(
                        lock_db,
                        batch_size=self.config.stale_render_recovery_batch_size,
                    )

                self._last_recovery_at = utcnow()
                self._stats["stale_renders_recovered"] += renders_recovered
                self._stats["stale_jobs_recovered"] += jobs_recovered
                if renders_recovered or jobs_recovered:
                    log.info(
                        "AER worker maintenance sweep recovered stale state",
                        worker_id=self.worker_id,
                        stale_renders_recovered=renders_recovered,
                        stale_jobs_recovered=jobs_recovered,
                    )
        except Exception as exc:
            safe_err = sanitize_error_message(exc)
            self._last_error = safe_err
            log.warning(
                "AER worker maintenance sweep failed (non-fatal)",
                worker_id=self.worker_id,
                error=safe_err,
            )
        return renders_recovered, jobs_recovered

    async def _run_job_guarded(self, job: ClaimedReportJob) -> Optional[JobProcessOutcome]:
        async with self._semaphore:
            if self._stop_event.is_set():
                try:
                    rel_db = await self._open_session()
                    async with rel_db:
                        await self.delivery_service.release_job_before_smtp(
                            rel_db,
                            job,
                            reason="Worker shutdown requested while job awaited concurrency slot.",
                        )
                except Exception:
                    pass
                return None

            try:
                outcome = await self.delivery_service.process_claimed_job(
                    job,
                    session_factory=self._get_session_factory(),
                    worker_id=self.worker_id,
                )
                if outcome.delivered:
                    self._stats["delivered"] += 1
                elif outcome.suppressed:
                    self._stats["suppressed"] += 1
                elif outcome.retry_scheduled:
                    self._stats["retry_scheduled"] += 1
                else:
                    self._stats["failed"] += 1
                return outcome
            except ReportDeliveryOwnershipError as exc:
                self._stats["ownership_lost"] += 1
                log.warning(
                    "AER delivery job aborted due to lost ownership lease",
                    worker_id=self.worker_id,
                    job_id=str(job.job_id),
                    error=sanitize_error_message(exc),
                )
                return None
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self._stats["failed"] += 1
                self._last_error = sanitize_error_message(exc)
                log.error(
                    "AER delivery job raised unexpected error",
                    worker_id=self.worker_id,
                    job_id=str(job.job_id),
                    error=self._last_error,
                )
                return None

    async def run_once(self, *, run_maintenance: bool = True) -> list[JobProcessOutcome]:
        """Execute a single bounded poll/claim/process cycle (useful for tests & one-shot runs)."""
        if self._stop_event.is_set():
            return []

        if run_maintenance:
            await self.run_maintenance_sweep(force=False)

        self._stats["polls"] += 1
        self._last_poll_at = utcnow()
        try:
            claim_db = await self._open_session()
            async with claim_db:
                claimed = await self.delivery_service.claim_next_jobs(
                    claim_db,
                    worker_id=self.worker_id,
                    batch_size=self.config.worker_batch_size,
                    lease_seconds=self.config.job_lease_seconds,
                )
        except Exception as exc:
            safe_err = sanitize_error_message(exc)
            self._last_error = safe_err
            log.warning("AER worker claim poll failed (non-fatal)", worker_id=self.worker_id, error=safe_err)
            return []

        if not claimed:
            return []

        self._stats["claimed"] += len(claimed)
        batch_tasks: list[asyncio.Task] = []
        for idx, job in enumerate(claimed):
            if self._stop_event.is_set():
                # Release any remaining freshly claimed jobs in this batch that were never started.
                for unstarted in claimed[idx:]:
                    try:
                        rel_db = await self._open_session()
                        async with rel_db:
                            await self.delivery_service.release_job_before_smtp(
                                rel_db,
                                unstarted,
                                reason="Worker shutdown requested before job execution began.",
                            )
                    except Exception:
                        pass
                break
            task = asyncio.create_task(self._run_job_guarded(job))
            self._active_tasks.add(task)
            task.add_done_callback(self._active_tasks.discard)
            batch_tasks.append(task)

        if not batch_tasks:
            return []

        results = await asyncio.gather(*batch_tasks, return_exceptions=True)
        outcomes: list[JobProcessOutcome] = []
        for res in results:
            if isinstance(res, JobProcessOutcome):
                outcomes.append(res)
        return outcomes

    async def run_forever(self) -> None:
        """Poll PostgreSQL continuously until `request_stop()` and drain active jobs."""
        self._running = True
        self._started_at = utcnow()
        self._stop_event.clear()

        issues = self.config.validate()
        if issues:
            log.warning(
                "AER delivery worker started with SMTP configuration warnings",
                worker_id=self.worker_id,
                issues=issues,
            )
        else:
            log.info("AER delivery worker started", worker_id=self.worker_id, **self.config.to_safe_dict())

        # Perform initial stale-render/job recovery pass immediately on worker boot.
        await self.run_maintenance_sweep(force=True)

        try:
            while not self._stop_event.is_set():
                await self.run_once(run_maintenance=True)
                if self._stop_event.is_set():
                    break
                try:
                    await asyncio.wait_for(
                        self._stop_event.wait(),
                        timeout=self.config.worker_poll_interval_seconds,
                    )
                    break
                except asyncio.TimeoutError:
                    continue
        finally:
            await self._drain_active_tasks()
            self._running = False
            log.info("AER delivery worker stopped", worker_id=self.worker_id, stats=dict(self._stats))

    async def _drain_active_tasks(self) -> None:
        if not self._active_tasks:
            return
        pending = list(self._active_tasks)
        try:
            await asyncio.wait_for(
                asyncio.gather(*pending, return_exceptions=True),
                timeout=self.config.shutdown_grace_seconds,
            )
        except asyncio.TimeoutError:
            for t in pending:
                if not t.done():
                    t.cancel()
            await asyncio.gather(*pending, return_exceptions=True)


async def _run_cli_worker() -> None:
    try:
        from dotenv import load_dotenv

        load_dotenv(override=False)
    except ImportError:
        pass

    worker = ReportDeliveryWorker()
    loop = asyncio.get_running_loop()
    for sig_name in ("SIGINT", "SIGTERM"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                loop.add_signal_handler(sig, worker.request_stop)
            except (NotImplementedError, RuntimeError):
                pass
    try:
        await worker.run_forever()
    except KeyboardInterrupt:
        worker.request_stop()


if __name__ == "__main__":
    try:
        asyncio.run(_run_cli_worker())
    except KeyboardInterrupt:
        sys.exit(0)
