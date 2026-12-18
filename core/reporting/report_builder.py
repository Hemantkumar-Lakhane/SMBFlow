"""
core/reporting/report_builder.py
================================
Loads persisted workflow execution records across resumed segments, normalizes
metrics/timestamps/statuses, redacts sensitive data, and produces a validated
NormalizedExecutionReport.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.exc import OperationalError, ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession

from api import crud
from api.auth import is_synthetic_email
from core.reporting.exceptions import TenantAccessError, WorkflowInstanceNotFoundError
from core.reporting.sanitizer import redact_secrets, sanitize_text, summarize_node_output
from core.reporting.schemas import (
    ApprovalDecisionRef,
    AuditRef,
    EvidenceRef,
    ExecutionSummary,
    InitiatorInfo,
    NodeExecutionDetail,
    NormalizedExecutionReport,
    ReportMetadata,
)
from core.reporting.template_registry import (
    UNSAFE_FALLBACK_KEY,
    is_safe_workflow_key,
    normalize_workflow_key,
)

_AUTONOMOUS_SOURCES = frozenset({"system", "webhook", "event_detector", "startup_demo", "scheduled", "cron"})
_STATUS_KIND_MAP = {
    "completed": "final",
    "failed": "failure",
    "stopped": "partial",
}
_DAGS_DIR = Path(__file__).resolve().parent.parent.parent / "workflows" / "dags"


def _normalize_node_status(raw_status: Any) -> str:
    val = str(raw_status or "unknown").strip().lower()
    if val in ("succeeded", "completed", "ok", "passed"):
        return "success"
    if val in ("error", "errored"):
        return "failed"
    return val


def _report_kind_for_status(execution_status: str) -> str:
    return _STATUS_KIND_MAP.get(execution_status.strip().lower(), "partial")


def _parse_dt(value: Any) -> Optional[datetime]:
    if value is None or isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    return None


def _compute_duration_ms(started_at: Optional[datetime], completed_at: Optional[datetime]) -> Optional[int]:
    if started_at is None or completed_at is None:
        return None
    start_cmp = started_at.replace(tzinfo=None) if started_at.tzinfo else started_at
    end_cmp = completed_at.replace(tzinfo=None) if completed_at.tzinfo else completed_at
    delta = (end_cmp - start_cmp).total_seconds()
    if delta < 0:
        return None
    return int(round(delta * 1000))


async def _safe_scalars(db: AsyncSession, stmt: Any) -> list[Any]:
    """Execute a read-only SELECT, returning [] if an optional table/column is absent."""
    try:
        if hasattr(db, "begin_nested"):
            async with db.begin_nested():
                res = await db.execute(stmt)
                return list(res.scalars().all())
        res = await db.execute(stmt)
        return list(res.scalars().all())
    except (OperationalError, ProgrammingError):
        return []


def _load_static_dag_nodes(canonical_key: str) -> dict[str, dict[str, Any]]:
    """
    Safely read static DAG node definitions from workflows/dags/{canonical_key}.json.
    Rejects unsafe keys and verifies resolved path containment inside _DAGS_DIR.
    """
    if not is_safe_workflow_key(canonical_key) or canonical_key == UNSAFE_FALLBACK_KEY:
        return {}
    try:
        dag_dir_resolved = _DAGS_DIR.resolve()
        candidate = (_DAGS_DIR / f"{canonical_key}.json").resolve()
        if candidate.parent != dag_dir_resolved or not candidate.is_relative_to(dag_dir_resolved):
            return {}
        if not candidate.is_file():
            return {}
        dag = json.loads(candidate.read_text(encoding="utf-8"))
        nodes = dag.get("nodes", []) if isinstance(dag, dict) else []
        return {
            str(n["id"]): n
            for n in nodes
            if isinstance(n, dict) and n.get("id")
        }
    except Exception:
        return {}


class ReportBuilder:
    """
    Gathers persisted execution data for a WorkflowInstance across initial and
    resumed execution segments without modifying source records.
    """

    async def build(
        self,
        db: AsyncSession,
        instance_id: Any,
        organization_id: Any,
        *,
        report_cycle: int = 1,
        report_id: Optional[str] = None,
        template_id: str = "generic",
    ) -> NormalizedExecutionReport:
        inst_uuid = self._parse_uuid(instance_id)
        if inst_uuid is None:
            raise WorkflowInstanceNotFoundError(f"Invalid workflow instance ID: {instance_id}")

        org_uuid = self._parse_uuid(organization_id)
        if org_uuid is None:
            raise TenantAccessError("Valid organization_id is required for report construction.")

        inst = await crud.get_workflow_instance(db, str(inst_uuid))
        if inst is None:
            raise WorkflowInstanceNotFoundError(f"Workflow instance {inst_uuid} not found")

        inst_org_uuid = self._parse_uuid(
            getattr(inst, "organization_id", None) or getattr(inst, "tenant_id", None)
        )
        if inst_org_uuid is None or inst_org_uuid != org_uuid:
            raise TenantAccessError(
                f"Workflow instance {inst_uuid} does not belong to organization {org_uuid}."
            )
        org_str = str(inst_org_uuid)

        raw_workflow_name = str(getattr(inst, "workflow_name", None) or "unknown_workflow")
        canonical_key = normalize_workflow_key(raw_workflow_name)

        # Snapshot WorkflowInstance attributes upfront so fallback queries never trigger lazy reloads
        legacy_agent_runs = list(getattr(inst, "agent_runs", None) or [])
        ctx = dict(getattr(inst, "context", None) or {})
        raw_outcome = getattr(inst, "outcome", None)
        outcome = dict(raw_outcome) if isinstance(raw_outcome, dict) else {}
        exec_status = str(getattr(inst, "status", None) or "unknown").strip().lower()
        started_at = getattr(inst, "started_at", None)
        completed_at = getattr(inst, "completed_at", None)
        inst_cost = float(getattr(inst, "total_cost_usd", None) or 0.0)
        inst_tin = int(getattr(inst, "total_tokens_in", None) or 0)
        inst_tout = int(getattr(inst, "total_tokens_out", None) or 0)
        initiator = self._build_initiator_info(inst)
        inst_error_log = getattr(inst, "error_log", None)
        inst_current_node = getattr(inst, "current_node", None)
        inst_parent_id = getattr(inst, "parent_instance_id", None)
        raw_signal = getattr(inst, "trigger_signal", None) or getattr(inst, "trigger_payload", None) or {}

        display_name, catalog_meta = await self._resolve_workflow_display_info(
            db, canonical_key, raw_workflow_name
        )

        # Load full persisted node history from agent_run_records first (NOT limited to last 10)
        run_records = await self._load_agent_run_records(db, inst_uuid)
        static_dag_nodes = _load_static_dag_nodes(canonical_key)

        nodes = self._aggregate_node_details(
            run_records=run_records,
            legacy_agent_runs=legacy_agent_runs,
            context=ctx,
            static_dag_nodes=static_dag_nodes,
        )

        approvals = await self._load_approvals(db, inst_uuid, inst_org_uuid)
        evidence = await self._load_evidence(db, inst_uuid, inst_org_uuid)
        audit_refs = await self._load_audit_events(db, inst_uuid, inst_org_uuid)

        report_kind = _report_kind_for_status(exec_status)

        if completed_at is None and nodes:
            node_completed_dates = [n.completed_at for n in nodes if n.completed_at is not None]
            if node_completed_dates:
                completed_at = max(node_completed_dates)

        total_duration_ms = _compute_duration_ms(started_at, completed_at)
        if total_duration_ms is None:
            node_durations = [n.duration_ms for n in nodes if n.duration_ms is not None]
            if node_durations:
                total_duration_ms = sum(node_durations)
        total_duration_seconds = (
            round(total_duration_ms / 1000.0, 3) if total_duration_ms is not None else None
        )

        # Cost / tokens: preserve instance totals or derive from full node history if instance totals are 0
        node_cost_sum = round(sum(n.cost_usd for n in nodes), 6)
        node_tin_sum = sum(n.tokens_in for n in nodes)
        node_tout_sum = sum(n.tokens_out for n in nodes)

        total_cost_usd = inst_cost if inst_cost > 0 else node_cost_sum
        total_tokens_in = inst_tin if inst_tin > 0 else node_tin_sum
        total_tokens_out = inst_tout if inst_tout > 0 else node_tout_sum

        # Node summary counts (based only on persisted records)
        nodes_skipped = sum(1 for n in nodes if n.status == "skipped")
        nodes_succeeded = sum(1 for n in nodes if n.status == "success")
        nodes_failed = sum(1 for n in nodes if n.status == "failed")
        nodes_executed = sum(1 for n in nodes if n.status != "skipped")

        overall_result = self._derive_overall_result(exec_status, nodes_failed)
        concise_summary = self._build_concise_summary(
            workflow_name=display_name,
            execution_status=exec_status,
            nodes_executed=nodes_executed,
            nodes_succeeded=nodes_succeeded,
            nodes_failed=nodes_failed,
            nodes_skipped=nodes_skipped,
            error_log=sanitize_text(inst_error_log, max_len=240),
        )

        epi_path = self._resolve_epi_path(outcome=outcome, context=ctx, evidence=evidence)
        execution_metadata = self._build_execution_metadata(
            current_node=inst_current_node,
            error_log=inst_error_log,
            parent_instance_id=inst_parent_id,
            raw_signal=raw_signal,
            outcome=outcome,
            context=ctx,
            catalog_meta=catalog_meta,
            record_count=len(run_records),
        )

        metadata = ReportMetadata(
            report_id=str(report_id) if report_id else None,
            instance_id=str(inst_uuid),
            organization_id=org_str,
            workflow_name=display_name,
            workflow_key=canonical_key,
            report_cycle=report_cycle,
            execution_status=exec_status,
            report_kind=report_kind,
            template_id=template_id,
            initiator=initiator,
            started_at=started_at,
            completed_at=completed_at,
            total_duration_ms=total_duration_ms,
            total_duration_seconds=total_duration_seconds,
            total_cost_usd=round(total_cost_usd, 6),
            total_tokens_in=total_tokens_in,
            total_tokens_out=total_tokens_out,
        )

        summary = ExecutionSummary(
            overall_result=overall_result,
            concise_summary=concise_summary,
            nodes_executed=nodes_executed,
            nodes_succeeded=nodes_succeeded,
            nodes_failed=nodes_failed,
            nodes_skipped=nodes_skipped,
        )

        return NormalizedExecutionReport(
            metadata=metadata,
            summary=summary,
            nodes=nodes,
            approvals=approvals,
            evidence=evidence,
            audit_refs=audit_refs,
            epi_artifact_path=epi_path,
            execution_metadata=execution_metadata,
        )

    @staticmethod
    def _parse_uuid(val: Any) -> Optional[uuid.UUID]:
        if isinstance(val, uuid.UUID):
            return val
        if not val:
            return None
        try:
            return uuid.UUID(str(val))
        except (ValueError, TypeError, AttributeError):
            return None

    async def _load_agent_run_records(self, db: AsyncSession, inst_uuid: uuid.UUID) -> list[Any]:
        """
        Load full execution records from agent_run_records across all resumed segments.
        Supports both StateBase.AgentRunRecord (with output_data) and CoreBase.AgentRunRecord
        (without output_data column in minimal schemas).
        """
        from core.state_manager import AgentRunRecord as StateAgentRunRecord

        try:
            stmt = (
                select(StateAgentRunRecord)
                .where(StateAgentRunRecord.instance_id == inst_uuid)
                .order_by(StateAgentRunRecord.completed_at.asc(), StateAgentRunRecord.id.asc())
            )
            if hasattr(db, "begin_nested"):
                async with db.begin_nested():
                    res = await db.execute(stmt)
                    return list(res.scalars().all())
            res = await db.execute(stmt)
            return list(res.scalars().all())
        except (OperationalError, ProgrammingError):
            from db.models.core import AgentRunRecord as CoreAgentRunRecord

            return await _safe_scalars(
                db,
                select(CoreAgentRunRecord)
                .where(CoreAgentRunRecord.instance_id == inst_uuid)
                .order_by(CoreAgentRunRecord.completed_at.asc(), CoreAgentRunRecord.id.asc()),
            )

    def _aggregate_node_details(
        self,
        *,
        run_records: list[Any],
        legacy_agent_runs: list[Any],
        context: dict[str, Any],
        static_dag_nodes: dict[str, dict[str, Any]],
    ) -> list[NodeExecutionDetail]:
        """
        Aggregate per-node execution across initial + resumed segments.
        Preserves chronological node order without relying on WorkflowInstance.agent_runs'
        10-item cap when AgentRunRecord rows exist.
        """
        grouped: dict[str, list[dict[str, Any]]] = {}
        node_order: list[str] = []

        for rec in run_records:
            nid = str(getattr(rec, "node_id", "") or "").strip()
            if not nid:
                continue
            if nid not in grouped:
                grouped[nid] = []
                node_order.append(nid)
            cap = getattr(rec, "agent_type", None) or getattr(rec, "agent_capability", None) or "unknown"
            grouped[nid].append(
                {
                    "node_id": nid,
                    "agent_type": str(cap),
                    "status": getattr(rec, "status", None),
                    "duration_ms": getattr(rec, "duration_ms", None),
                    "tokens_in": getattr(rec, "tokens_in", 0) or 0,
                    "tokens_out": getattr(rec, "tokens_out", 0) or 0,
                    "cost_usd": float(getattr(rec, "cost_usd", 0.0) or 0.0),
                    "model_used": getattr(rec, "model_used", None),
                    "confidence": getattr(rec, "confidence", None),
                    "error": getattr(rec, "error", None),
                    "tools_used": list(getattr(rec, "tools_used", None) or []),
                    "output_data": getattr(rec, "output_data", None),
                    "started_at": None,
                    "completed_at": getattr(rec, "completed_at", None),
                }
            )

        # Supplement only nodes not represented in AgentRunRecord (e.g. legacy or custom paths)
        for entry in legacy_agent_runs:
            if not isinstance(entry, dict):
                continue
            nid = str(entry.get("node_id") or "").strip()
            if not nid:
                continue
            if nid not in grouped:
                grouped[nid] = []
                node_order.append(nid)
                grouped[nid].append(
                    {
                        "node_id": nid,
                        "agent_type": str(entry.get("agent_type") or entry.get("agent_capability") or "unknown"),
                        "status": entry.get("status"),
                        "duration_ms": entry.get("duration_ms"),
                        "tokens_in": int(entry.get("tokens_in") or 0),
                        "tokens_out": int(entry.get("tokens_out") or 0),
                        "cost_usd": float(entry.get("cost_usd") or 0.0),
                        "model_used": entry.get("model_used"),
                        "confidence": entry.get("confidence"),
                        "error": entry.get("error") or entry.get("error_safe_detail"),
                        "tools_used": list(entry.get("tools_used") or []),
                        "output_data": entry.get("output_data"),
                        "started_at": _parse_dt(entry.get("started_at")),
                        "completed_at": _parse_dt(entry.get("completed_at")),
                    }
                )

        details: list[NodeExecutionDetail] = []
        for nid in node_order:
            attempts = grouped[nid]
            latest = attempts[-1]
            dag_meta = static_dag_nodes.get(nid, {})

            node_type = str(dag_meta.get("agent") or latest.get("agent_type") or "unknown")
            node_name = str(
                dag_meta.get("name")
                or dag_meta.get("description")
                or nid.replace("_", " ").title()
            )
            norm_status = _normalize_node_status(latest.get("status"))

            durations = [int(a["duration_ms"]) for a in attempts if a.get("duration_ms") is not None]
            total_node_dur = sum(durations) if durations else None

            started_candidates = [a["started_at"] for a in attempts if a.get("started_at") is not None]
            completed_candidates = [a["completed_at"] for a in attempts if a.get("completed_at") is not None]
            started_at = min(started_candidates) if started_candidates else None
            completed_at = max(completed_candidates) if completed_candidates else None

            tools_seen: list[str] = []
            for a in attempts:
                for t in a.get("tools_used") or []:
                    ts = str(t)
                    if ts not in tools_seen:
                        tools_seen.append(ts)

            # Pick latest non-empty output_data, falling back cleanly to context[nid] if absent
            raw_output = None
            for a in reversed(attempts):
                if a.get("output_data") is not None:
                    raw_output = a["output_data"]
                    break
            if raw_output is None and nid in context and isinstance(context[nid], (dict, list, str)):
                raw_output = context[nid]

            # Preserve latest error when node ended unsuccessfully or latest attempt recorded an error
            raw_error = latest.get("error")
            if raw_error is None and norm_status == "failed":
                for a in reversed(attempts):
                    if a.get("error"):
                        raw_error = a["error"]
                        break

            details.append(
                NodeExecutionDetail(
                    node_id=nid,
                    node_name=node_name,
                    node_type=node_type,
                    status=norm_status,
                    started_at=started_at,
                    completed_at=completed_at,
                    duration_ms=total_node_dur,
                    error=sanitize_text(raw_error, max_len=500),
                    output_summary=summarize_node_output(raw_output),
                    model_used=latest.get("model_used") or None,
                    confidence=latest.get("confidence"),
                    tokens_in=sum(int(a.get("tokens_in") or 0) for a in attempts),
                    tokens_out=sum(int(a.get("tokens_out") or 0) for a in attempts),
                    cost_usd=round(sum(float(a.get("cost_usd") or 0.0) for a in attempts), 6),
                    tools_used=tools_seen,
                    attempt_count=len(attempts),
                )
            )

        return details

    async def _resolve_workflow_display_info(
        self,
        db: AsyncSession,
        canonical_key: str,
        raw_name: str,
    ) -> tuple[str, dict[str, Any]]:
        from db.models.core import WorkflowCatalog

        safe_lookup_keys = [k for k in (canonical_key, raw_name) if is_safe_workflow_key(k) and k != UNSAFE_FALLBACK_KEY]
        if safe_lookup_keys:
            catalog_rows = await _safe_scalars(
                db,
                select(WorkflowCatalog).where(WorkflowCatalog.key.in_(safe_lookup_keys)),
            )
            if catalog_rows:
                cat = catalog_rows[0]
                return str(cat.name or raw_name), {
                    "category": getattr(cat, "category", None),
                    "version": getattr(cat, "version", None),
                    "scope": getattr(cat, "scope", None),
                    "industry": getattr(cat, "industry", None),
                }

        # Never pass unsafe/traversal keys into core.workflow_manifest.get_workflow_manifest
        if is_safe_workflow_key(canonical_key) and canonical_key != UNSAFE_FALLBACK_KEY:
            try:
                from core.workflow_manifest import get_workflow_manifest

                manifest = get_workflow_manifest(canonical_key)
                if isinstance(manifest, dict):
                    return str(manifest.get("name") or raw_name), {
                        "category": manifest.get("category"),
                        "version": manifest.get("version"),
                        "scope": manifest.get("scope"),
                        "industry": manifest.get("industry"),
                    }
            except Exception:
                pass

        safe_display = sanitize_text(raw_name, max_len=255) or canonical_key
        if canonical_key == UNSAFE_FALLBACK_KEY:
            safe_display = "Unrecognized Workflow"
        return safe_display, {}

    async def _load_approvals(
        self,
        db: AsyncSession,
        inst_uuid: uuid.UUID,
        org_uuid: uuid.UUID,
    ) -> list[ApprovalDecisionRef]:
        from core.state_manager import Escalation
        from db.models.core import ApprovalItem

        refs: list[ApprovalDecisionRef] = []

        approval_items = await _safe_scalars(
            db,
            select(ApprovalItem)
            .where(ApprovalItem.instance_id == inst_uuid, ApprovalItem.organization_id == org_uuid)
            .order_by(ApprovalItem.created_at.asc()),
        )
        for item in approval_items:
            refs.append(
                ApprovalDecisionRef(
                    approval_id=str(item.id),
                    source="approval_item",
                    node_id=getattr(item, "node_id", None),
                    review_type=str(getattr(item, "review_type", None) or "approval"),
                    status=str(getattr(item, "status", None) or "pending"),
                    reason=sanitize_text(getattr(item, "reason", None), max_len=300),
                    decided_by=sanitize_text(getattr(item, "decided_by", None), max_len=255),
                    decided_at=getattr(item, "decided_at", None),
                    created_at=getattr(item, "created_at", None),
                    decision_summary=summarize_node_output(
                        getattr(item, "payload", None), max_keys=6, max_list_items=3, max_str_len=200
                    ),
                )
            )

        escalations = await _safe_scalars(
            db,
            select(Escalation)
            .where(Escalation.instance_id == inst_uuid, Escalation.tenant_id == org_uuid)
            .order_by(Escalation.created_at.asc()),
        )
        for esc in escalations:
            decision_payload = getattr(esc, "decision", None)
            refs.append(
                ApprovalDecisionRef(
                    approval_id=str(esc.id),
                    source="escalation",
                    node_id=getattr(esc, "node_id", None),
                    review_type=str(getattr(esc, "action_chosen", None) or "hitl_escalation"),
                    status=str(getattr(esc, "status", None) or "pending"),
                    reason=sanitize_text(getattr(esc, "reason", None), max_len=300),
                    decided_by=sanitize_text(getattr(esc, "decided_by", None), max_len=255),
                    decided_at=getattr(esc, "decided_at", None),
                    created_at=getattr(esc, "created_at", None),
                    decision_summary=summarize_node_output(
                        decision_payload, max_keys=6, max_list_items=3, max_str_len=200
                    ),
                )
            )

        return refs

    async def _load_evidence(
        self,
        db: AsyncSession,
        inst_uuid: uuid.UUID,
        org_uuid: uuid.UUID,
    ) -> list[EvidenceRef]:
        from db.models.core import EvidenceRecord

        rows = await _safe_scalars(
            db,
            select(EvidenceRecord)
            .where(EvidenceRecord.instance_id == inst_uuid, EvidenceRecord.organization_id == org_uuid)
            .order_by(EvidenceRecord.created_at.asc()),
        )
        return [
            EvidenceRef(
                evidence_id=str(row.id),
                evidence_path=str(row.evidence_json_path),
                checksum=getattr(row, "checksum", None),
                created_at=getattr(row, "created_at", None),
            )
            for row in rows
        ]

    async def _load_audit_events(
        self,
        db: AsyncSession,
        inst_uuid: uuid.UUID,
        org_uuid: uuid.UUID,
    ) -> list[AuditRef]:
        from db.models.core import AuditEvent

        q = (
            select(AuditEvent)
            .where(
                AuditEvent.entity_id == str(inst_uuid),
                AuditEvent.organization_id == org_uuid,
            )
            .order_by(AuditEvent.created_at.asc())
        )

        rows = await _safe_scalars(db, q)
        return [
            AuditRef(
                audit_id=str(row.id),
                action=str(row.action),
                actor_id=sanitize_text(getattr(row, "actor_id", None), max_len=255),
                entity_type=str(row.entity_type),
                entity_id=getattr(row, "entity_id", None),
                created_at=getattr(row, "created_at", None),
                metadata_summary=summarize_node_output(
                    getattr(row, "metadata_", None), max_keys=6, max_list_items=3, max_str_len=200
                ),
            )
            for row in rows
        ]

    @staticmethod
    def _build_initiator_info(inst: Any) -> InitiatorInfo:
        source = str(getattr(inst, "initiation_source", None) or "system").strip().lower() or "system"
        uid = getattr(inst, "initiated_by_user_id", None)
        uid_str = str(uid) if uid else None
        raw_email = getattr(inst, "initiated_by_email", None)
        safe_email: Optional[str] = None
        if source not in _AUTONOMOUS_SOURCES and raw_email and not is_synthetic_email(raw_email, uid_str):
            safe_email = raw_email.strip()

        parent_id = getattr(inst, "parent_instance_id", None)
        return InitiatorInfo(
            user_id=None if source in _AUTONOMOUS_SOURCES else uid_str,
            email=safe_email,
            source=source,
            parent_instance_id=str(parent_id) if parent_id else None,
        )

    @staticmethod
    def _resolve_epi_path(
        *,
        outcome: dict[str, Any],
        context: dict[str, Any],
        evidence: list[EvidenceRef],
    ) -> Optional[str]:
        for candidate in (
            outcome.get("epi_artifact_path"),
            outcome.get("epi_path"),
            context.get("_epi_path"),
        ):
            if isinstance(candidate, str) and candidate.strip():
                return candidate.strip()
        for ev in evidence:
            if ev.evidence_path.lower().endswith(".epi"):
                return ev.evidence_path
        return None

    @staticmethod
    def _derive_overall_result(execution_status: str, nodes_failed: int) -> str:
        if execution_status == "completed":
            return "succeeded_with_warnings" if nodes_failed > 0 else "succeeded"
        if execution_status == "failed":
            return "failed"
        if execution_status == "stopped":
            return "stopped"
        return execution_status

    @staticmethod
    def _build_concise_summary(
        *,
        workflow_name: str,
        execution_status: str,
        nodes_executed: int,
        nodes_succeeded: int,
        nodes_failed: int,
        nodes_skipped: int,
        error_log: Optional[str],
    ) -> str:
        counts = f"{nodes_succeeded}/{nodes_executed} executed node(s) succeeded"
        if nodes_failed:
            counts += f", {nodes_failed} failed"
        if nodes_skipped:
            counts += f", {nodes_skipped} skipped"
        if execution_status == "completed":
            return f"{workflow_name} completed ({counts})."
        if execution_status == "failed":
            suffix = f" Reason: {error_log}" if error_log else ""
            return f"{workflow_name} failed ({counts}).{suffix}"
        if execution_status == "stopped":
            return f"{workflow_name} was stopped ({counts})."
        return f"{workflow_name} status is {execution_status} ({counts})."

    @staticmethod
    def _build_execution_metadata(
        *,
        current_node: Optional[str],
        error_log: Optional[str],
        parent_instance_id: Any,
        raw_signal: Any,
        outcome: dict[str, Any],
        context: dict[str, Any],
        catalog_meta: dict[str, Any],
        record_count: int,
    ) -> dict[str, Any]:
        signal = raw_signal if isinstance(raw_signal, dict) else {}

        meta: dict[str, Any] = {
            "current_node": current_node,
            "trigger_source": signal.get("source"),
            "agent_run_record_count": record_count,
        }
        if catalog_meta:
            meta["catalog"] = redact_secrets(catalog_meta)

        sanitized_error = sanitize_text(error_log, max_len=500)
        if sanitized_error:
            meta["error_log"] = sanitized_error

        suspension = context.get("_suspension")
        if isinstance(suspension, dict) and suspension:
            meta["resumed_from_node"] = suspension.get("resume_from_node")

        if signal.get("_forked_from") or parent_instance_id:
            meta["fork_origin"] = {
                "parent_instance_id": str(parent_instance_id or signal.get("_forked_from")),
                "from_node": signal.get("_fork_node"),
            }

        trigger_payload_safe = {
            k: v
            for k, v in signal.items()
            if k not in ("source", "_forked_from", "_fork_node", "tenant_id", "organization_id")
        }
        if trigger_payload_safe:
            meta["trigger_summary"] = summarize_node_output(
                trigger_payload_safe,
                max_keys=10,
                max_list_items=5,
                max_str_len=350,
            )

        if outcome:
            meta["outcome_summary"] = summarize_node_output(
                {k: v for k, v in outcome.items() if k not in ("_epi_steps",)},
                max_keys=16,
                max_list_items=5,
                max_str_len=350,
            )

        return redact_secrets(meta)
