"""
core/reporting/report_service.py
================================
Coordinates report normalization, template resolution, structured generation,
and idempotent ExecutionReport summary persistence without rendering files,
scheduling jobs, or sending emails.
"""

from __future__ import annotations

import asyncio
import inspect
import os
import socket
import uuid
from datetime import datetime, timedelta
from typing import Any, Awaitable, Callable, Literal, Optional

import structlog
from pydantic import BaseModel, ConfigDict
from sqlalchemy import and_, func, insert as sa_insert, or_, select, update as sa_update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError, OperationalError, ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from api import crud
from core.reporting.exceptions import (
    InvalidExecutionStateError,
    ReportNotFoundError,
    ReportPersistenceError,
    ReportRenderingError,
    ReportRenderingOwnershipError,
    ReportStorageError,
    TenantAccessError,
    WorkflowInstanceNotFoundError,
)
from core.reporting.rendering.base import (
    IntegrityVerificationResult,
    RenderExecutionResult,
    SUPPORTED_RENDER_FORMATS,
    StoredArtifactMeta,
)
from core.reporting.rendering.renderer_service import RenderingService
from core.reporting.report_builder import _AUTONOMOUS_SOURCES, _STATUS_KIND_MAP, ReportBuilder
from core.reporting.schemas import NormalizedExecutionReport, RenderedReportContent
from core.reporting.storage.local_storage import ReportStorage
from core.reporting.template_registry import TemplateRegistry, create_default_registry, normalize_workflow_key
from db.models.core import ExecutionReport, ReportJob, WorkflowInstance, utcnow

log = structlog.get_logger()

REPORTABLE_TERMINAL_STATUSES = frozenset({"completed", "failed", "stopped"})
NON_TERMINAL_STATUSES = frozenset(
    {"pending", "running", "paused", "escalated", "pending_a2a", "capture_completed", "processed"}
)
_RENDER_WORKER_ID = f"{socket.gethostname()}:{os.getpid()}"
_RENDERING_UNDEFER_OPTIONS = (
    undefer(ExecutionReport.rendering_status),
    undefer(ExecutionReport.rendered_formats),
    undefer(ExecutionReport.rendering_error),
    undefer(ExecutionReport.rendered_at),
    undefer(ExecutionReport.rendering_owner_token),
    undefer(ExecutionReport.rendering_started_at),
    undefer(ExecutionReport.rendering_lease_expires_at),
)
_QA_INITIATION_SOURCES = frozenset(
    {"qa", "qa_test", "admin_qa", "workflow_test", "test_run"}
)
_QA_TRIGGERED_BY_VALUES = frozenset(
    {"admin_qa", "workflow_test", "qa_test", "qa_runner", "test_runner"}
)


def is_qa_or_test_execution(inst: Any) -> bool:
    """
    Determine whether a WorkflowInstance represents a server-classified QA or admin
    test execution that must be excluded from automatic AER reporting.

    SECURITY: Trusts ONLY server-controlled classification attributes
    (`initiation_source`, `triggered_by`). Untrusted user trigger payloads,
    fork patches, and agent-writable `context` fields are explicitly ignored so
    reporting policies cannot be suppressed by spoofing QA flags.
    """
    init_source = str(getattr(inst, "initiation_source", None) or "").strip().lower()
    if init_source in _QA_INITIATION_SOURCES:
        return True

    triggered_by = str(getattr(inst, "triggered_by", None) or "").strip().lower()
    if triggered_by in _QA_TRIGGERED_BY_VALUES:
        return True

    return False


class ReconciliationSummary(BaseModel):
    """Structured telemetry returned by startup/periodic AER missing-enqueue sweeps."""

    scanned: int = 0
    finalized_crashed: int = 0
    enqueued: int = 0
    already_claimed: int = 0
    skipped_excluded: int = 0
    failed: int = 0
    recovered_instance_ids: list[str] = []
    errors: list[str] = []


class EnqueueReportResult(BaseModel):
    """Structured result returned by atomic AER outbox enqueue operations."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    status: Literal["enqueued", "already_claimed", "skipped_non_terminal", "skipped_excluded"]
    enqueued: bool = False
    instance_id: str
    organization_id: str
    workflow_key: Optional[str] = None
    report_cycle: int = 1
    terminal_status: Optional[str] = None
    report_kind: Optional[str] = None
    report_id: Optional[str] = None
    job_id: Optional[str] = None
    reason: Optional[str] = None


class ReportGenerationResult(BaseModel):
    """Result returned by ReportService.generate_report."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    report: NormalizedExecutionReport
    rendered: RenderedReportContent
    template_id: str
    execution_report: Optional[ExecutionReport] = None
    persisted: bool = False
    created: bool = False


class ReportArtifactBundle(BaseModel):
    """Tenant-scoped execution report metadata paired with stored Phase 6 artifact descriptors."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    execution_report: ExecutionReport
    report_id: str
    instance_id: str
    organization_id: str
    report_cycle: int = 1
    generation_status: str
    rendering_status: str
    rendered_formats: list[str] = []
    artifacts: dict[str, StoredArtifactMeta] = {}
    rendering_error: Optional[str] = None
    rendered_at: Optional[datetime] = None
    render_result: Optional[RenderExecutionResult] = None


class ReportService:
    """
    Core AER orchestration service for Phase 3:
      WorkflowInstance + AgentRunRecords -> NormalizedExecutionReport ->
      TemplateRegistry -> Generic/Workflow Template -> ExecutionReport.summary_json
    """

    def __init__(
        self,
        *,
        builder: Optional[ReportBuilder] = None,
        registry: Optional[TemplateRegistry] = None,
    ) -> None:
        self.builder = builder or ReportBuilder()
        self.registry = registry or create_default_registry()

    @staticmethod
    def is_reportable_status(status: Optional[str]) -> bool:
        return (status or "").strip().lower() in REPORTABLE_TERMINAL_STATUSES

    async def build_normalized_report(
        self,
        db: AsyncSession,
        instance_id: Any,
        organization_id: Any,
        *,
        report_cycle: int = 1,
        report_id: Optional[str] = None,
    ) -> NormalizedExecutionReport:
        """Build a NormalizedExecutionReport after verifying org ownership and terminal state."""
        inst_uuid = self._validate_instance(instance_id)
        org_uuid = self._validate_organization(organization_id)
        inst = await self._load_scoped_instance(db, inst_uuid, org_uuid)

        status_val = str(getattr(inst, "status", None) or "").strip().lower()
        if not self.is_reportable_status(status_val):
            raise InvalidExecutionStateError(
                f"Workflow instance {inst_uuid} is in non-reportable state '{status_val}'. "
                f"Reports can only be generated for terminal states: {sorted(REPORTABLE_TERMINAL_STATUSES)}."
            )

        template = self.registry.resolve(getattr(inst, "workflow_name", None))
        return await self.builder.build(
            db,
            inst_uuid,
            org_uuid,
            report_cycle=report_cycle,
            report_id=report_id,
            template_id=template.template_id,
        )

    def render_structured_report(self, report: NormalizedExecutionReport) -> RenderedReportContent:
        """Resolve the registered template (or generic fallback) and render structured content."""
        if not self._parse_uuid_or_none(report.metadata.organization_id):
            raise TenantAccessError("Report metadata must include a valid organization_id.")
        template = self.registry.resolve(report.metadata.workflow_key)
        report.metadata.template_id = template.template_id
        return template.render(report)

    async def get_report(
        self,
        db: AsyncSession,
        instance_id: Any,
        organization_id: Any,
        *,
        report_cycle: int = 1,
    ) -> Optional[ExecutionReport]:
        """
        Retrieve an ExecutionReport strictly scoped to (instance_id, organization_id, report_cycle).
        Rejects missing/invalid organization scope or cross-organization instance access.
        """
        if report_cycle < 1:
            raise ValueError("report_cycle must be >= 1")
        inst_uuid = self._validate_instance(instance_id)
        org_uuid = self._validate_organization(organization_id)
        await self._load_scoped_instance(db, inst_uuid, org_uuid)
        return await self._fetch_existing_report(db, str(inst_uuid), org_uuid, report_cycle)

    async def generate_report(
        self,
        db: AsyncSession,
        instance_id: Any,
        organization_id: Any,
        *,
        report_cycle: int = 1,
        persist: bool = True,
    ) -> ReportGenerationResult:
        """
        Build and render a structured execution report for a terminal WorkflowInstance.

        Requires explicit organization_id scoping and enforces that the workflow instance
        and any existing report belong to the same verified organization.
        """
        if report_cycle < 1:
            raise ValueError("report_cycle must be >= 1")

        org_uuid = self._validate_organization(organization_id)
        normalized = await self.build_normalized_report(
            db,
            instance_id,
            org_uuid,
            report_cycle=report_cycle,
        )
        rendered = self.render_structured_report(normalized)

        if not persist:
            return ReportGenerationResult(
                report=normalized,
                rendered=rendered,
                template_id=rendered.template_id,
                execution_report=None,
                persisted=False,
                created=False,
            )

        inst_uuid = self._validate_instance(normalized.metadata.instance_id)
        inst = await self._load_scoped_instance(db, inst_uuid, org_uuid)
        verified_org_uuid = self._parse_uuid_or_none(
            getattr(inst, "organization_id", None) or getattr(inst, "tenant_id", None)
        )
        if verified_org_uuid is None or verified_org_uuid != org_uuid:
            raise TenantAccessError(
                f"Workflow instance {inst_uuid} does not belong to organization {org_uuid}."
            )

        existing = await self._fetch_existing_report(db, str(inst_uuid), verified_org_uuid, report_cycle)
        if existing is not None:
            normalized.metadata.report_id = str(existing.id)
            self._sync_report_id_in_rendered(rendered, str(existing.id))
            if existing.generation_status == "ready" and existing.summary_json:
                return ReportGenerationResult(
                    report=normalized,
                    rendered=rendered,
                    template_id=existing.template_id or rendered.template_id,
                    execution_report=existing,
                    persisted=True,
                    created=False,
                )

            existing.template_id = rendered.template_id
            existing.summary_json = rendered.summary_snapshot
            existing.epi_artifact_path = normalized.epi_artifact_path
            existing.generation_status = "ready"
            existing.generation_attempts = (existing.generation_attempts or 0) + 1
            existing.generated_at = existing.generated_at or utcnow()
            existing.updated_at = utcnow()
            try:
                await db.commit()
                await db.refresh(existing)
            except (OperationalError, ProgrammingError) as exc:
                await self._safe_rollback(db)
                raise ReportPersistenceError(
                    "Failed updating ExecutionReport (ensure Migration 009 is applied)."
                ) from exc

            return ReportGenerationResult(
                report=normalized,
                rendered=rendered,
                template_id=rendered.template_id,
                execution_report=existing,
                persisted=True,
                created=False,
            )

        verified_recipient = crud.resolve_verified_report_recipient(workflow_instance=inst)
        init_uid = getattr(inst, "initiated_by_user_id", None) if normalized.metadata.initiator.user_id else None

        new_id = uuid.uuid4()
        normalized.metadata.report_id = str(new_id)
        self._sync_report_id_in_rendered(rendered, str(new_id))

        record = ExecutionReport(
            id=new_id,
            instance_id=inst_uuid,
            organization_id=verified_org_uuid,
            workflow_key=normalized.metadata.workflow_key,
            report_cycle=report_cycle,
            terminal_status=normalized.metadata.execution_status,
            report_kind=normalized.metadata.report_kind,
            template_id=rendered.template_id,
            initiated_by_user_id=init_uid,
            initiated_by_email=verified_recipient,
            recipient_email=verified_recipient,
            generation_status="ready",
            delivery_status="pending",
            generation_attempts=1,
            delivery_attempts=0,
            artifacts={},
            summary_json=rendered.summary_snapshot,
            epi_artifact_path=normalized.epi_artifact_path,
            generated_at=utcnow(),
        )

        db.add(record)
        try:
            await db.commit()
            await db.refresh(record)
            return ReportGenerationResult(
                report=normalized,
                rendered=rendered,
                template_id=rendered.template_id,
                execution_report=record,
                persisted=True,
                created=True,
            )
        except IntegrityError:
            # Concurrent writer created the same (instance_id, report_cycle) first
            await self._safe_rollback(db)
            winner = await self._fetch_existing_report(db, str(inst_uuid), verified_org_uuid, report_cycle)
            if winner is None:
                raise ReportPersistenceError(
                    f"IntegrityError creating report for ({inst_uuid}, {report_cycle})"
                )
            normalized.metadata.report_id = str(winner.id)
            self._sync_report_id_in_rendered(rendered, str(winner.id))
            return ReportGenerationResult(
                report=normalized,
                rendered=rendered,
                template_id=winner.template_id or rendered.template_id,
                execution_report=winner,
                persisted=True,
                created=False,
            )
        except (OperationalError, ProgrammingError) as exc:
            await self._safe_rollback(db)
            raise ReportPersistenceError(
                "AER schema (Migration 009) is unavailable; execution_reports table cannot be accessed."
            ) from exc

    @staticmethod
    def _parse_stored_artifacts(raw_artifacts: Any) -> dict[str, StoredArtifactMeta]:
        if not isinstance(raw_artifacts, dict):
            return {}
        parsed: dict[str, StoredArtifactMeta] = {}
        for fmt_key, meta_val in raw_artifacts.items():
            if not isinstance(meta_val, dict):
                continue
            try:
                parsed[str(fmt_key)] = StoredArtifactMeta.model_validate(meta_val)
            except Exception:
                continue
        return parsed

    @classmethod
    def _build_artifact_bundle(
        cls,
        record: ExecutionReport,
        *,
        render_result: Optional[RenderExecutionResult] = None,
    ) -> ReportArtifactBundle:
        from sqlalchemy import inspect as _sa_inspect

        unloaded = set(_sa_inspect(record).unloaded)
        artifacts = cls._parse_stored_artifacts(getattr(record, "artifacts", None))
        raw_formats = None if "rendered_formats" in unloaded else getattr(record, "rendered_formats", None)
        if isinstance(raw_formats, list):
            rendered_formats = [str(f) for f in raw_formats if f]
        else:
            rendered_formats = list(artifacts.keys())
        r_status = "pending" if "rendering_status" in unloaded else (getattr(record, "rendering_status", None) or "pending")
        r_err = None if "rendering_error" in unloaded else getattr(record, "rendering_error", None)
        r_at = None if "rendered_at" in unloaded else getattr(record, "rendered_at", None)
        return ReportArtifactBundle(
            execution_report=record,
            report_id=str(record.id),
            instance_id=str(record.instance_id),
            organization_id=str(record.organization_id),
            report_cycle=int(record.report_cycle or 1),
            generation_status=str(record.generation_status or "pending"),
            rendering_status=str(r_status),
            rendered_formats=rendered_formats,
            artifacts=artifacts,
            rendering_error=r_err,
            rendered_at=r_at,
            render_result=render_result,
        )

    @staticmethod
    def _cleanup_uncommitted_artifacts(
        storage: ReportStorage,
        artifacts: dict[str, StoredArtifactMeta],
        *,
        organization_id: Any,
        instance_id: Any,
        report_id: Any,
    ) -> None:
        for meta in artifacts.values():
            try:
                storage.delete_artifact_ref(
                    organization_id=organization_id,
                    storage_ref=meta.storage_ref,
                    expected_instance_id=instance_id,
                    expected_report_id=report_id,
                )
            except Exception:
                pass

    async def _fetch_rendering_record(
        self,
        db: AsyncSession,
        report_id: Any,
        org_uuid: uuid.UUID,
    ) -> Optional[ExecutionReport]:
        try:
            stmt = (
                select(ExecutionReport)
                .options(*_RENDERING_UNDEFER_OPTIONS)
                .execution_options(populate_existing=True)
                .where(
                    ExecutionReport.id == report_id,
                    ExecutionReport.organization_id == org_uuid,
                )
            )
            res = await db.execute(stmt)
            return res.scalar_one_or_none()
        except (OperationalError, ProgrammingError) as exc:
            await self._safe_rollback(db)
            raise ReportPersistenceError(
                "AER rendering schema (Migration 012) is unavailable; execution_reports cannot be queried for rendering."
            ) from exc

    async def render_and_store_report(
        self,
        db: AsyncSession,
        instance_id: Any,
        organization_id: Any,
        *,
        report_cycle: int = 1,
        formats: Optional[list[str] | tuple[str, ...]] = None,
        storage: Optional[ReportStorage] = None,
        rendering_service: Optional[RenderingService] = None,
        lease_ttl_seconds: Optional[float] = None,
        raise_on_failure: bool = False,
    ) -> ReportArtifactBundle:
        """
        Atomically claim rendering ownership via DB lease, render documents from
        normalized DTOs into versioned isolated files, verify surviving artifacts,
        and finalize DB metadata only while still holding the ownership token.

        Keeps `generation_status` and `summary_json` isolated from rendering failures.
        """
        inst_uuid = self._validate_instance(instance_id)
        org_uuid = self._validate_organization(organization_id)
        inst = await self._load_scoped_instance(db, inst_uuid, org_uuid)
        inst_org_uuid = self._parse_uuid_or_none(
            getattr(inst, "organization_id", None) or getattr(inst, "tenant_id", None)
        )
        if inst_org_uuid is None or inst_org_uuid != org_uuid:
            raise TenantAccessError("Workflow instance organization mismatch.")

        gen_result = await self.generate_report(
            db,
            inst_uuid,
            org_uuid,
            report_cycle=report_cycle,
            persist=True,
        )
        record = gen_result.execution_report
        if record is None:
            raise ReportPersistenceError("ExecutionReport record was not persisted prior to rendering.")
        report_uuid = record.id
        if self._parse_uuid_or_none(record.organization_id) != org_uuid:
            raise TenantAccessError("ExecutionReport belongs to a different organization.")

        effective_storage = storage or ReportStorage()
        effective_renderer = rendering_service or RenderingService()

        # Verify Migration 012 columns exist before attempting an ownership claim.
        await self._fetch_rendering_record(db, report_uuid, org_uuid)

        ttl = max(
            5.0,
            float(
                lease_ttl_seconds
                if lease_ttl_seconds is not None
                else os.getenv("AER_RENDERING_LEASE_SECONDS", "120.0")
            ),
        )
        claim_nonce = uuid.uuid4().hex[:16]
        owner_token = f"{_RENDER_WORKER_ID}:{claim_nonce}"
        now = utcnow()
        lease_expires_at = now + timedelta(seconds=ttl)

        try:
            claim_stmt = (
                sa_update(ExecutionReport)
                .where(
                    ExecutionReport.id == report_uuid,
                    ExecutionReport.organization_id == org_uuid,
                    or_(
                        ExecutionReport.rendering_status.in_(("pending", "completed", "partial", "failed")),
                        and_(
                            ExecutionReport.rendering_status == "rendering",
                            or_(
                                ExecutionReport.rendering_lease_expires_at.is_(None),
                                ExecutionReport.rendering_lease_expires_at <= now,
                            ),
                        ),
                    ),
                )
                .values(
                    rendering_status="rendering",
                    rendering_owner_token=owner_token,
                    rendering_started_at=now,
                    rendering_lease_expires_at=lease_expires_at,
                    updated_at=now,
                )
                .returning(ExecutionReport.id)
            )
            claim_res = await db.execute(claim_stmt)
            claimed_id = claim_res.scalar_one_or_none()
            if claimed_id is None:
                await self._safe_rollback(db)
                raise ReportRenderingOwnershipError(
                    f"Report {report_uuid} rendering is currently held by another active worker."
                )
            await db.commit()
        except ReportRenderingOwnershipError:
            raise
        except (OperationalError, ProgrammingError) as exc:
            await self._safe_rollback(db)
            raise ReportPersistenceError(
                "AER rendering schema (Migration 012) is unavailable; cannot claim rendering ownership."
            ) from exc

        claimed_record = await self._fetch_rendering_record(db, report_uuid, org_uuid)
        prior_artifacts = self._parse_stored_artifacts(getattr(claimed_record, "artifacts", None))
        prior_rendered_at = getattr(claimed_record, "rendered_at", None) if claimed_record else None

        render_res = await asyncio.to_thread(
            effective_renderer.render_report,
            gen_result.report,
            gen_result.rendered,
            formats=formats,
            storage=effective_storage,
            report_id=str(report_uuid),
            version_id=claim_nonce,
            raise_on_total_failure=False,
        )

        # Preserve previously valid formats that were not re-rendered only if verified intact on disk.
        merged_artifacts: dict[str, dict[str, Any]] = {}
        merged_errors: dict[str, str] = dict(render_res.errors)

        for fmt_key, existing_meta in prior_artifacts.items():
            if fmt_key in render_res.artifacts:
                continue
            try:
                v_res = effective_storage.verify_artifact_integrity(
                    organization_id=org_uuid,
                    storage_ref=existing_meta.storage_ref,
                    expected_sha256=existing_meta.sha256,
                    fmt=fmt_key,
                    instance_id=inst_uuid,
                    report_id=report_uuid,
                )
                if v_res.verified:
                    merged_artifacts[fmt_key] = existing_meta.model_dump(mode="json")
                else:
                    merged_errors.setdefault(
                        fmt_key,
                        f"Previously stored {fmt_key.upper()} artifact failed integrity check ({v_res.status}).",
                    )
            except Exception:
                merged_errors.setdefault(
                    fmt_key,
                    f"Previously stored {fmt_key.upper()} artifact could not be verified.",
                )

        for fmt_key, new_meta in render_res.artifacts.items():
            merged_artifacts[fmt_key] = new_meta.model_dump(mode="json")

        rendered_formats = sorted(merged_artifacts.keys())
        if not rendered_formats:
            final_status = "failed"
        elif merged_errors:
            final_status = "partial"
        else:
            final_status = "completed"

        final_error = (
            "; ".join(f"{k}: {v}" for k, v in merged_errors.items())
            if merged_errors
            else None
        )
        final_rendered_at = (render_res.rendered_at or prior_rendered_at) if rendered_formats else prior_rendered_at
        finish_now = utcnow()

        try:
            finalize_stmt = (
                sa_update(ExecutionReport)
                .where(
                    ExecutionReport.id == report_uuid,
                    ExecutionReport.organization_id == org_uuid,
                    ExecutionReport.rendering_status == "rendering",
                    ExecutionReport.rendering_owner_token == owner_token,
                )
                .values(
                    artifacts=merged_artifacts,
                    rendered_formats=rendered_formats,
                    rendering_status=final_status,
                    rendering_error=final_error,
                    rendered_at=final_rendered_at,
                    rendering_owner_token=None,
                    rendering_lease_expires_at=None,
                    updated_at=finish_now,
                )
                .returning(ExecutionReport.id)
            )
            fin_res = await db.execute(finalize_stmt)
            if fin_res.scalar_one_or_none() is None:
                await self._safe_rollback(db)
                self._cleanup_uncommitted_artifacts(
                    effective_storage,
                    render_res.artifacts,
                    organization_id=org_uuid,
                    instance_id=inst_uuid,
                    report_id=report_uuid,
                )
                raise ReportRenderingOwnershipError(
                    f"Lost rendering ownership for report {report_uuid}; stale artifacts were discarded."
                )
            await db.commit()
        except ReportRenderingOwnershipError:
            raise
        except (OperationalError, ProgrammingError) as exc:
            await self._safe_rollback(db)
            self._cleanup_uncommitted_artifacts(
                effective_storage,
                render_res.artifacts,
                organization_id=org_uuid,
                instance_id=inst_uuid,
                report_id=report_uuid,
            )
            raise ReportPersistenceError(
                "AER rendering metadata could not be persisted; verify Migration 012 is applied."
            ) from exc
        except Exception as exc:
            await self._safe_rollback(db)
            self._cleanup_uncommitted_artifacts(
                effective_storage,
                render_res.artifacts,
                organization_id=org_uuid,
                instance_id=inst_uuid,
                report_id=report_uuid,
            )
            raise ReportPersistenceError(f"Failed committing rendered report metadata cleanly: {exc}") from exc

        # Best-effort cleanup of superseded artifact versions & stale temp files after commit succeeds.
        try:
            keep_refs = [
                meta_dict["storage_ref"]
                for meta_dict in merged_artifacts.values()
                if isinstance(meta_dict, dict) and meta_dict.get("storage_ref")
            ]
            effective_storage.cleanup_report_directory(
                organization_id=org_uuid,
                instance_id=inst_uuid,
                report_id=report_uuid,
                keep_storage_refs=keep_refs,
                include_temp=True,
            )
        except Exception:
            pass

        final_record = await self._fetch_rendering_record(db, report_uuid, org_uuid)
        if final_record is None:
            raise ReportPersistenceError("Finalized ExecutionReport disappeared unexpectedly.")

        if raise_on_failure and final_status == "failed":
            raise ReportRenderingError(
                final_error or "All requested report rendering formats failed."
            )

        return self._build_artifact_bundle(final_record, render_result=render_res)

    async def recover_stale_rendering_reports(
        self,
        db: AsyncSession,
        *,
        organization_id: Optional[Any] = None,
        storage: Optional[ReportStorage] = None,
        batch_size: int = 50,
    ) -> int:
        """
        Safely recover ExecutionReport rows stuck in `rendering_status='rendering'` whose
        lease expired after a worker crash, preserving any committed intact artifacts and
        never touching active unexpired renders.
        """
        now = utcnow()
        scoped_org = self._validate_organization(organization_id) if organization_id is not None else None
        effective_storage = storage or ReportStorage()
        recovered = 0
        try:
            stmt = (
                select(ExecutionReport)
                .options(*_RENDERING_UNDEFER_OPTIONS)
                .where(
                    ExecutionReport.rendering_status == "rendering",
                    or_(
                        ExecutionReport.rendering_lease_expires_at.is_(None),
                        ExecutionReport.rendering_lease_expires_at <= now,
                    ),
                )
                .order_by(ExecutionReport.updated_at.asc(), ExecutionReport.id.asc())
                .limit(max(1, int(batch_size)))
            )
            if scoped_org is not None:
                stmt = stmt.where(ExecutionReport.organization_id == scoped_org)
            rows = list((await db.execute(stmt)).scalars().all())
        except (OperationalError, ProgrammingError) as exc:
            await self._safe_rollback(db)
            raise ReportPersistenceError(
                "AER rendering schema (Migration 012) is unavailable for stale render recovery."
            ) from exc

        for row in rows:
            row_id = row.id
            row_org_id = row.organization_id
            row_inst_id = row.instance_id
            row_owner_token = getattr(row, "rendering_owner_token", None)
            parsed = self._parse_stored_artifacts(getattr(row, "artifacts", None))
            valid_artifacts: dict[str, dict[str, Any]] = {}
            for fmt_key, meta in parsed.items():
                try:
                    check = effective_storage.verify_artifact_integrity(
                        organization_id=row_org_id,
                        storage_ref=meta.storage_ref,
                        expected_sha256=meta.sha256,
                        fmt=fmt_key,
                        instance_id=row_inst_id,
                        report_id=row_id,
                    )
                    if check.verified:
                        valid_artifacts[fmt_key] = meta.model_dump(mode="json")
                except Exception:
                    continue

            next_status = "partial" if valid_artifacts else "failed"
            next_err = "Previous rendering lease expired after an interrupted worker; safe to retry."
            owner_cond = (
                ExecutionReport.rendering_owner_token.is_(None)
                if row_owner_token is None
                else ExecutionReport.rendering_owner_token == row_owner_token
            )
            upd = (
                sa_update(ExecutionReport)
                .where(
                    ExecutionReport.id == row_id,
                    ExecutionReport.organization_id == row_org_id,
                    ExecutionReport.rendering_status == "rendering",
                    owner_cond,
                    or_(
                        ExecutionReport.rendering_lease_expires_at.is_(None),
                        ExecutionReport.rendering_lease_expires_at <= now,
                    ),
                )
                .values(
                    artifacts=valid_artifacts,
                    rendered_formats=sorted(valid_artifacts.keys()),
                    rendering_status=next_status,
                    rendering_error=next_err,
                    rendering_owner_token=None,
                    rendering_lease_expires_at=None,
                    updated_at=now,
                )
                .returning(ExecutionReport.id)
            )
            upd_res = await db.execute(upd)
            if upd_res.scalar_one_or_none() is not None:
                await db.commit()
                recovered += 1
                try:
                    keep_refs = [m["storage_ref"] for m in valid_artifacts.values() if m.get("storage_ref")]
                    effective_storage.cleanup_report_directory(
                        organization_id=row_org_id,
                        instance_id=row_inst_id,
                        report_id=row_id,
                        keep_storage_refs=keep_refs,
                        include_temp=True,
                    )
                except Exception:
                    pass
            else:
                await self._safe_rollback(db)
        return recovered

    async def get_report_with_artifacts(
        self,
        db: AsyncSession,
        instance_id: Any,
        organization_id: Any,
        *,
        report_cycle: int = 1,
    ) -> ReportArtifactBundle:
        """Retrieve a tenant-scoped ExecutionReport and its stored Phase 6 artifact metadata."""
        inst_uuid = self._validate_instance(instance_id)
        org_uuid = self._validate_organization(organization_id)
        await self._load_scoped_instance(db, inst_uuid, org_uuid)

        record = await self._fetch_existing_report(
            db, str(inst_uuid), org_uuid, report_cycle, include_rendering=True
        )
        if record is None:
            raise ReportNotFoundError(
                f"Execution report for instance {inst_uuid} cycle {report_cycle} was not found."
            )
        if self._parse_uuid_or_none(record.organization_id) != org_uuid:
            raise TenantAccessError("ExecutionReport does not belong to the requesting organization.")
        return self._build_artifact_bundle(record)

    async def get_report_artifact_bytes(
        self,
        db: AsyncSession,
        instance_id: Any,
        organization_id: Any,
        fmt: str,
        *,
        report_cycle: int = 1,
        storage: Optional[ReportStorage] = None,
        verify_integrity: bool = False,
    ) -> tuple[bytes, StoredArtifactMeta]:
        """Load stored artifact bytes for a verified tenant and report, optionally verifying SHA-256."""
        normalized_fmt = str(fmt or "").strip().lower()
        if normalized_fmt not in SUPPORTED_RENDER_FORMATS:
            raise ReportStorageError(f"Unsupported report format requested: {fmt!r}")

        bundle = await self.get_report_with_artifacts(
            db,
            instance_id,
            organization_id,
            report_cycle=report_cycle,
        )
        meta = bundle.artifacts.get(normalized_fmt)
        if meta is None:
            raise ReportNotFoundError(
                f"No stored {normalized_fmt.upper()} artifact exists for report {bundle.report_id}."
            )

        effective_storage = storage or ReportStorage()
        payload = effective_storage.read_artifact_bytes(
            organization_id=bundle.organization_id,
            storage_ref=meta.storage_ref,
            expected_instance_id=bundle.instance_id,
            expected_report_id=bundle.report_id,
        )
        if verify_integrity:
            verification = effective_storage.verify_artifact_integrity(
                organization_id=bundle.organization_id,
                storage_ref=meta.storage_ref,
                expected_sha256=meta.sha256,
                fmt=normalized_fmt,
                instance_id=bundle.instance_id,
                report_id=bundle.report_id,
            )
            if not verification.verified:
                raise ReportStorageError(verification.message)
        return payload, meta

    async def verify_report_artifact_integrity(
        self,
        db: AsyncSession,
        instance_id: Any,
        organization_id: Any,
        fmt: str,
        *,
        report_cycle: int = 1,
        storage: Optional[ReportStorage] = None,
    ) -> IntegrityVerificationResult:
        """Verify stored artifact SHA-256 integrity for a verified tenant and report."""
        normalized_fmt = str(fmt or "").strip().lower()
        if normalized_fmt not in SUPPORTED_RENDER_FORMATS:
            raise ReportStorageError(f"Unsupported report format requested: {fmt!r}")

        bundle = await self.get_report_with_artifacts(
            db,
            instance_id,
            organization_id,
            report_cycle=report_cycle,
        )
        meta = bundle.artifacts.get(normalized_fmt)
        if meta is None:
            raise ReportNotFoundError(
                f"No stored {normalized_fmt.upper()} artifact exists for report {bundle.report_id}."
            )

        effective_storage = storage or ReportStorage()
        return effective_storage.verify_artifact_integrity(
            organization_id=bundle.organization_id,
            storage_ref=meta.storage_ref,
            expected_sha256=meta.sha256,
            fmt=normalized_fmt,
            instance_id=bundle.instance_id,
            report_id=bundle.report_id,
        )

    async def enqueue_report_job(
        self,
        db: AsyncSession,
        instance_id: Any,
        organization_id: Any,
        *,
        terminal_status: Optional[str] = None,
        report_cycle: int = 1,
        job_type: str = "generate_and_deliver",
        max_attempts: int = 5,
    ) -> EnqueueReportResult:
        """
        Atomically claim `(instance_id, report_cycle)` in `execution_reports` and insert
        a durable `report_jobs` outbox row in the same transaction.

        Idempotency relies on PostgreSQL/SQLite `UNIQUE(instance_id, report_cycle)` via
        `INSERT ... ON CONFLICT DO NOTHING RETURNING id` — never a racy SELECT-then-INSERT.
        """
        if report_cycle < 1:
            raise ValueError("report_cycle must be >= 1")

        inst_uuid = self._validate_instance(instance_id)
        org_uuid = self._validate_organization(organization_id)
        inst = await self._load_scoped_instance(db, inst_uuid, org_uuid)

        if is_qa_or_test_execution(inst):
            return EnqueueReportResult(
                status="skipped_excluded",
                enqueued=False,
                instance_id=str(inst_uuid),
                organization_id=str(org_uuid),
                report_cycle=report_cycle,
                reason="QA, dry-run, or test executions are excluded from AER reporting.",
            )

        persisted_status = str(getattr(inst, "status", None) or "").strip().lower()
        if not self.is_reportable_status(persisted_status):
            return EnqueueReportResult(
                status="skipped_non_terminal",
                enqueued=False,
                instance_id=str(inst_uuid),
                organization_id=str(org_uuid),
                report_cycle=report_cycle,
                terminal_status=persisted_status,
                reason=f"Persisted workflow status '{persisted_status}' is not terminal.",
            )

        if terminal_status is not None:
            requested_status = str(terminal_status).strip().lower()
            if not self.is_reportable_status(requested_status):
                return EnqueueReportResult(
                    status="skipped_non_terminal",
                    enqueued=False,
                    instance_id=str(inst_uuid),
                    organization_id=str(org_uuid),
                    report_cycle=report_cycle,
                    terminal_status=requested_status,
                    reason=f"Requested status '{requested_status}' is not terminal.",
                )

        canonical_key = normalize_workflow_key(getattr(inst, "workflow_name", None))
        template = self.registry.resolve(canonical_key)
        report_kind = _STATUS_KIND_MAP.get(persisted_status, "partial")

        verified_recipient = crud.resolve_verified_report_recipient(workflow_instance=inst)
        init_src = str(getattr(inst, "initiation_source", None) or "system").strip().lower() or "system"
        raw_uid = getattr(inst, "initiated_by_user_id", None)
        init_uid = None if init_src in _AUTONOMOUS_SOURCES else ReportBuilder._parse_uuid(raw_uid)

        raw_outcome = getattr(inst, "outcome", None)
        outcome = dict(raw_outcome) if isinstance(raw_outcome, dict) else {}
        raw_ctx = getattr(inst, "context", None)
        ctx = dict(raw_ctx) if isinstance(raw_ctx, dict) else {}
        epi_path = ReportBuilder._resolve_epi_path(outcome=outcome, context=ctx, evidence=[])

        now = utcnow()
        report_uuid = uuid.uuid4()
        job_uuid = uuid.uuid4()

        values = {
            "id": report_uuid,
            "instance_id": inst_uuid,
            "organization_id": org_uuid,
            "workflow_key": canonical_key,
            "report_cycle": report_cycle,
            "terminal_status": persisted_status,
            "report_kind": report_kind,
            "template_id": template.template_id,
            "initiated_by_user_id": init_uid,
            "initiated_by_email": verified_recipient,
            "recipient_email": verified_recipient,
            "generation_status": "pending",
            "delivery_status": "pending",
            "generation_attempts": 0,
            "delivery_attempts": 0,
            "artifacts": {},
            "summary_json": {},
            "epi_artifact_path": epi_path,
            "created_at": now,
            "updated_at": now,
        }

        dialect_name = ""
        try:
            bind = db.get_bind()
            dialect_name = (bind.dialect.name or "").lower()
        except Exception:
            dialect_name = ""

        if dialect_name == "postgresql":
            claim_stmt = (
                pg_insert(ExecutionReport)
                .values(**values)
                .on_conflict_do_nothing(index_elements=["instance_id", "report_cycle"])
                .returning(ExecutionReport.id)
            )
        elif dialect_name == "sqlite":
            claim_stmt = (
                sqlite_insert(ExecutionReport)
                .values(**values)
                .on_conflict_do_nothing(index_elements=["instance_id", "report_cycle"])
                .returning(ExecutionReport.id)
            )
        else:
            claim_stmt = sa_insert(ExecutionReport).values(**values).returning(ExecutionReport.id)

        try:
            claim_res = await db.execute(claim_stmt)
            claimed_id = claim_res.scalar_one_or_none()
            if claimed_id is None:
                await self._safe_rollback(db)
                existing = await self._fetch_existing_report(db, str(inst_uuid), org_uuid, report_cycle)
                return EnqueueReportResult(
                    status="already_claimed",
                    enqueued=False,
                    instance_id=str(inst_uuid),
                    organization_id=str(org_uuid),
                    workflow_key=canonical_key,
                    report_cycle=report_cycle,
                    terminal_status=persisted_status,
                    report_kind=report_kind,
                    report_id=str(existing.id) if existing else None,
                    reason="Report claim already exists for (instance_id, report_cycle).",
                )

            await db.execute(
                sa_insert(ReportJob).values(
                    id=job_uuid,
                    report_id=claimed_id,
                    organization_id=org_uuid,
                    job_type=job_type,
                    status="queued",
                    attempts=0,
                    max_attempts=max_attempts,
                    next_run_at=now,
                    created_at=now,
                    updated_at=now,
                )
            )
            await db.commit()
            return EnqueueReportResult(
                status="enqueued",
                enqueued=True,
                instance_id=str(inst_uuid),
                organization_id=str(org_uuid),
                workflow_key=canonical_key,
                report_cycle=report_cycle,
                terminal_status=persisted_status,
                report_kind=report_kind,
                report_id=str(claimed_id),
                job_id=str(job_uuid),
            )
        except IntegrityError:
            await self._safe_rollback(db)
            existing = await self._fetch_existing_report(db, str(inst_uuid), org_uuid, report_cycle)
            return EnqueueReportResult(
                status="already_claimed",
                enqueued=False,
                instance_id=str(inst_uuid),
                organization_id=str(org_uuid),
                workflow_key=canonical_key,
                report_cycle=report_cycle,
                terminal_status=persisted_status,
                report_kind=report_kind,
                report_id=str(existing.id) if existing else None,
                reason="Concurrent claim won uniqueness constraint for (instance_id, report_cycle).",
            )
        except (OperationalError, ProgrammingError) as exc:
            await self._safe_rollback(db)
            raise ReportPersistenceError(
                "AER schema (Migration 009) is unavailable; execution_reports or report_jobs table cannot be accessed."
            ) from exc

    @staticmethod
    def _parse_uuid_or_none(value: Any) -> Optional[uuid.UUID]:
        if isinstance(value, uuid.UUID):
            return value
        if not value:
            return None
        try:
            return uuid.UUID(str(value))
        except (ValueError, TypeError, AttributeError):
            return None

    @classmethod
    def _validate_instance(cls, instance_id: Any) -> uuid.UUID:
        parsed = cls._parse_uuid_or_none(instance_id)
        if parsed is None:
            raise WorkflowInstanceNotFoundError(f"Invalid workflow instance ID: {instance_id}")
        return parsed

    @classmethod
    def _validate_organization(cls, organization_id: Any) -> uuid.UUID:
        parsed = cls._parse_uuid_or_none(organization_id)
        if parsed is None:
            raise TenantAccessError("Valid organization_id is required.")
        return parsed

    @classmethod
    async def _load_scoped_instance(
        cls,
        db: AsyncSession,
        inst_uuid: uuid.UUID,
        org_uuid: uuid.UUID,
    ) -> Any:
        inst = await crud.get_workflow_instance(db, str(inst_uuid))
        if inst is None:
            raise WorkflowInstanceNotFoundError(f"Workflow instance {inst_uuid} not found")
        inst_org_uuid = cls._parse_uuid_or_none(
            getattr(inst, "organization_id", None) or getattr(inst, "tenant_id", None)
        )
        if inst_org_uuid is None or inst_org_uuid != org_uuid:
            raise TenantAccessError(
                f"Workflow instance {inst_uuid} does not belong to organization {org_uuid}."
            )
        return inst

    @staticmethod
    async def _safe_rollback(db: AsyncSession) -> None:
        try:
            await db.rollback()
        except Exception:
            pass

    async def _fetch_existing_report(
        self,
        db: AsyncSession,
        instance_id: str,
        organization_id: uuid.UUID,
        report_cycle: int,
        *,
        include_rendering: bool = False,
    ) -> Optional[ExecutionReport]:
        try:
            if include_rendering:
                inst_uuid = self._parse_uuid_or_none(instance_id)
                if inst_uuid is None:
                    return None
                q = (
                    select(ExecutionReport)
                    .options(*_RENDERING_UNDEFER_OPTIONS)
                    .execution_options(populate_existing=True)
                    .where(
                        ExecutionReport.instance_id == inst_uuid,
                        ExecutionReport.report_cycle == report_cycle,
                        ExecutionReport.organization_id == organization_id,
                    )
                )
                report = (await db.execute(q)).scalar_one_or_none()
            else:
                report = await crud.get_execution_report_by_instance(
                    db,
                    instance_id,
                    report_cycle=report_cycle,
                    organization_id=organization_id,
                )
        except (OperationalError, ProgrammingError) as exc:
            await self._safe_rollback(db)
            raise ReportPersistenceError(
                "AER schema (Migration 012/009) is unavailable; execution_reports cannot be queried."
                if include_rendering
                else "AER schema (Migration 009) is unavailable; execution_reports table not found."
            ) from exc

        if report is not None:
            rep_org_uuid = self._parse_uuid_or_none(getattr(report, "organization_id", None))
            if rep_org_uuid is None or rep_org_uuid != organization_id:
                raise TenantAccessError(
                    f"Report for instance {instance_id} does not belong to organization {organization_id}."
                )
        return report

    @staticmethod
    def _sync_report_id_in_rendered(rendered: RenderedReportContent, report_id: str) -> None:
        rendered.summary_snapshot["report_id"] = report_id
        for section in rendered.sections:
            if section.id == "workflow_identification":
                section.fields["report_id"] = report_id
                break
        if isinstance(rendered.summary_snapshot.get("sections"), list):
            for sec in rendered.summary_snapshot["sections"]:
                if isinstance(sec, dict) and sec.get("id") == "workflow_identification":
                    fields = sec.get("fields")
                    if isinstance(fields, dict):
                        fields["report_id"] = report_id
                    break

    async def finalize_crashed_instances_on_startup(
        self,
        db: AsyncSession,
        *,
        active_run_ids: set[str] | frozenset[str] = frozenset(),
        batch_size: int = 100,
    ) -> int:
        """
        Startup crash recovery for terminal WorkflowInstances (`completed`, `failed`,
        `stopped`) whose process died after committing terminal `status` (e.g., inside
        `stop_workflow()` while an orchestrator was active) and before the background
        runner set `finalized_at`.

        Drains ALL eligible crashed terminal rows across bounded keyset-paginated
        batches (`ORDER BY id ASC`, `LIMIT batch_size`), skipping `active_run_ids`,
        preserving existing terminal status and existing `finalized_at` values,
        and isolating individual item failures without risking infinite loops.
        """
        effective_batch = max(1, int(batch_size))
        finalized_count = 0
        last_id: Optional[uuid.UUID] = None
        now = utcnow()
        now_naive = now.replace(tzinfo=None)

        try:
            while True:
                stmt = (
                    select(WorkflowInstance.id, WorkflowInstance.completed_at)
                    .where(
                        WorkflowInstance.status.in_(REPORTABLE_TERMINAL_STATUSES),
                        WorkflowInstance.finalized_at.is_(None),
                    )
                    .order_by(WorkflowInstance.id.asc())
                    .limit(effective_batch)
                )
                if last_id is not None:
                    stmt = stmt.where(WorkflowInstance.id > last_id)

                res = await db.execute(stmt)
                rows = res.all()
                if not rows:
                    break

                last_id = rows[-1][0]
                snapshots = [
                    (row[0], row[1])
                    for row in rows
                    if str(row[0]) not in active_run_ids
                ]

                if snapshots:
                    batch_applied = 0
                    try:
                        for inst_id, comp_at in snapshots:
                            upd_res = await db.execute(
                                sa_update(WorkflowInstance)
                                .where(
                                    WorkflowInstance.id == inst_id,
                                    WorkflowInstance.status.in_(REPORTABLE_TERMINAL_STATUSES),
                                    WorkflowInstance.finalized_at.is_(None),
                                )
                                .values(
                                    finalized_at=func.coalesce(WorkflowInstance.finalized_at, now),
                                    completed_at=func.coalesce(WorkflowInstance.completed_at, comp_at or now_naive),
                                )
                            )
                            rc = getattr(upd_res, "rowcount", None)
                            if isinstance(rc, int) and rc > 0:
                                batch_applied += rc
                        await db.commit()
                        finalized_count += batch_applied
                    except (OperationalError, ProgrammingError):
                        raise
                    except Exception as batch_exc:
                        await self._safe_rollback(db)
                        log.warning(
                            "Startup crash finalization batch fell back to per-item recovery",
                            error=str(batch_exc),
                        )
                        for inst_id, comp_at in snapshots:
                            try:
                                upd_res = await db.execute(
                                    sa_update(WorkflowInstance)
                                    .where(
                                        WorkflowInstance.id == inst_id,
                                        WorkflowInstance.status.in_(REPORTABLE_TERMINAL_STATUSES),
                                        WorkflowInstance.finalized_at.is_(None),
                                    )
                                    .values(
                                        finalized_at=func.coalesce(WorkflowInstance.finalized_at, now),
                                        completed_at=func.coalesce(WorkflowInstance.completed_at, comp_at or now_naive),
                                    )
                                )
                                await db.commit()
                                rc = getattr(upd_res, "rowcount", None)
                                if isinstance(rc, int) and rc > 0:
                                    finalized_count += rc
                            except Exception as item_exc:
                                await self._safe_rollback(db)
                                log.error(
                                    "Startup crash finalization failed for instance (continuing batch)",
                                    instance_id=str(inst_id),
                                    error=str(item_exc),
                                )

                if len(rows) < effective_batch:
                    break

            if finalized_count:
                log.warning(
                    "Startup crash recovery: finalized crashed unfinalized terminal workflows",
                    count=finalized_count,
                )
            return finalized_count
        except (OperationalError, ProgrammingError) as exc:
            await self._safe_rollback(db)
            log.warning(
                "Startup crash finalization skipped (AER Migration 009/010 schema unavailable)",
                error=str(exc),
            )
            return finalized_count
        except Exception as exc:
            await self._safe_rollback(db)
            log.warning("Startup crash finalization failed (non-fatal)", error=str(exc))
            return finalized_count

    async def reconcile_missing_reports(
        self,
        db: AsyncSession,
        *,
        batch_size: int = 50,
        report_cycle: int = 1,
    ) -> ReconciliationSummary:
        """
        Discover finalized terminal WorkflowInstances (`completed`, `failed`, `stopped`
        with `finalized_at IS NOT NULL`) that have no `execution_reports` claim for
        `report_cycle`, and atomically enqueue them via `enqueue_report_job()`.

        Strictly skips unfinalized rows (`finalized_at IS NULL`) so active runners
        completing cost/usage/AgentRunRecord writes never produce premature reports.
        """
        summary = ReconciliationSummary()
        try:
            stmt = (
                select(
                    WorkflowInstance.id,
                    WorkflowInstance.organization_id,
                    WorkflowInstance.status,
                )
                .outerjoin(
                    ExecutionReport,
                    (ExecutionReport.instance_id == WorkflowInstance.id)
                    & (ExecutionReport.report_cycle == report_cycle),
                )
                .where(
                    WorkflowInstance.status.in_(REPORTABLE_TERMINAL_STATUSES),
                    WorkflowInstance.finalized_at.is_not(None),
                    func.lower(func.coalesce(WorkflowInstance.initiation_source, "system")).notin_(
                        _QA_INITIATION_SOURCES
                    ),
                    ExecutionReport.id.is_(None),
                )
                .order_by(WorkflowInstance.finalized_at.asc(), WorkflowInstance.id.asc())
                .limit(batch_size)
            )
            res = await db.execute(stmt)
            candidates = [(row[0], row[1], row[2]) for row in res.all()]
        except (OperationalError, ProgrammingError) as exc:
            await self._safe_rollback(db)
            msg = f"AER reconciliation skipped (schema unavailable): {exc}"
            summary.errors.append(msg)
            log.warning("AER missing-report reconciliation skipped", error=str(exc))
            return summary
        except Exception as exc:
            await self._safe_rollback(db)
            msg = f"AER reconciliation query failed: {exc}"
            summary.errors.append(msg)
            log.warning("AER missing-report reconciliation query failed", error=str(exc))
            return summary

        summary.scanned = len(candidates)
        for inst_id, org_id, term_status in candidates:
            try:
                res_enq = await self.enqueue_report_job(
                    db,
                    inst_id,
                    org_id,
                    terminal_status=term_status,
                    report_cycle=report_cycle,
                )
                if res_enq.enqueued:
                    summary.enqueued += 1
                    summary.recovered_instance_ids.append(str(inst_id))
                elif res_enq.status == "already_claimed":
                    summary.already_claimed += 1
                elif res_enq.status == "skipped_excluded":
                    summary.skipped_excluded += 1
            except Exception as item_exc:
                await self._safe_rollback(db)
                summary.failed += 1
                err_str = f"{inst_id}: {item_exc}"
                summary.errors.append(err_str)
                log.error(
                    "AER reconciliation failed for workflow instance (will retry later)",
                    instance_id=str(inst_id),
                    organization_id=str(org_id),
                    terminal_status=term_status,
                    error=str(item_exc),
                )

        if summary.enqueued or summary.failed:
            log.info(
                "AER missing-report reconciliation sweep completed",
                scanned=summary.scanned,
                enqueued=summary.enqueued,
                already_claimed=summary.already_claimed,
                skipped_excluded=summary.skipped_excluded,
                failed=summary.failed,
            )
        return summary


async def safe_enqueue_report_for_instance(
    instance_id: Any,
    organization_id: Any,
    *,
    terminal_status: Optional[str] = None,
    report_cycle: int = 1,
    job_type: str = "generate_and_deliver",
    max_attempts: int = 5,
    session_factory: Optional[Callable[[], Awaitable[AsyncSession]]] = None,
    service: Optional[ReportService] = None,
) -> Optional[EnqueueReportResult]:
    """
    Isolated, failure-safe wrapper around ReportService.enqueue_report_job.

    Runs inside a dedicated DB session so enqueue failures or missing Migration 009
    tables can never roll back or alter a committed workflow execution outcome.
    """
    if session_factory is None:
        from core.database import get_raw_session as session_factory

    report_service = service or ReportService()
    isolated_db: Optional[AsyncSession] = None
    try:
        raw_sess = session_factory()
        isolated_db = await raw_sess if inspect.isawaitable(raw_sess) else raw_sess
        async with isolated_db:
            result = await report_service.enqueue_report_job(
                isolated_db,
                instance_id=instance_id,
                organization_id=organization_id,
                terminal_status=terminal_status,
                report_cycle=report_cycle,
                job_type=job_type,
                max_attempts=max_attempts,
            )
            log.info(
                "AER outbox enqueue evaluated",
                instance_id=str(instance_id),
                organization_id=str(organization_id),
                terminal_status=terminal_status,
                enqueue_status=result.status,
                report_id=result.report_id,
                job_id=result.job_id,
            )
            return result
    except Exception as exc:
        if isolated_db is not None:
            await ReportService._safe_rollback(isolated_db)
        log.error(
            "AER outbox enqueue failed (non-fatal to workflow execution)",
            instance_id=str(instance_id),
            organization_id=str(organization_id),
            terminal_status=terminal_status,
            error=str(exc),
        )
        return None


async def safe_reconcile_missing_reports(
    *,
    include_startup_crash_finalization: bool = False,
    active_run_ids: set[str] | frozenset[str] = frozenset(),
    batch_size: int = 50,
    report_cycle: int = 1,
    session_factory: Optional[Callable[[], Awaitable[AsyncSession]]] = None,
    service: Optional[ReportService] = None,
) -> ReconciliationSummary:
    """
    Isolated, failure-safe AER reconciliation runner for startup & periodic sweeps.
    Never raises or disrupts application startup or active workflow execution.
    """
    if session_factory is None:
        from core.database import get_raw_session as session_factory

    report_service = service or ReportService()
    summary = ReconciliationSummary()
    isolated_db: Optional[AsyncSession] = None
    try:
        raw_sess = session_factory()
        isolated_db = await raw_sess if inspect.isawaitable(raw_sess) else raw_sess
        async with isolated_db:
            finalized_crashed = 0
            if include_startup_crash_finalization:
                finalized_crashed = await report_service.finalize_crashed_instances_on_startup(
                    isolated_db,
                    active_run_ids=active_run_ids,
                    batch_size=max(batch_size, 100),
                )
            summary = await report_service.reconcile_missing_reports(
                isolated_db,
                batch_size=batch_size,
                report_cycle=report_cycle,
            )
            summary.finalized_crashed = finalized_crashed
            return summary
    except Exception as exc:
        if isolated_db is not None:
            await ReportService._safe_rollback(isolated_db)
        summary.errors.append(str(exc))
        log.warning("AER reconciliation cycle failed (non-fatal)", error=str(exc))
        return summary
