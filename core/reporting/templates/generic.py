"""
core/reporting/templates/generic.py
===================================
Universal generic report template used for any workflow without a dedicated
Phase 4 workflow-specific template, as well as dynamic/custom workflows.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from core.reporting.schemas import (
    NormalizedExecutionReport,
    RenderedReportContent,
    ReportSection,
)
from core.reporting.templates.base import BaseReportTemplate


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def _format_duration(ms: int | None, seconds: float | None) -> str:
    if ms is None and seconds is None:
        return "Unavailable"
    sec = seconds if seconds is not None else (ms / 1000.0 if ms is not None else 0.0)
    if sec < 60:
        return f"{sec:.2f}s"
    mins, rem = divmod(sec, 60)
    return f"{int(mins)}m {rem:.1f}s"


class GenericReportTemplate(BaseReportTemplate):
    """Structured fallback report template supporting all workflow types and terminal outcomes."""

    template_id: str = "generic"

    def render(self, report: NormalizedExecutionReport) -> RenderedReportContent:
        meta = report.metadata
        summary = report.summary
        generated_at = datetime.utcnow()

        identification_section = ReportSection(
            id="workflow_identification",
            title="Workflow Identification",
            kind="key_value",
            fields={
                "report_id": meta.report_id,
                "instance_id": meta.instance_id,
                "organization_id": meta.organization_id,
                "workflow_name": meta.workflow_name,
                "workflow_key": meta.workflow_key,
                "report_cycle": meta.report_cycle,
                "report_kind": meta.report_kind,
                "execution_status": meta.execution_status,
                "started_at": _iso(meta.started_at),
                "completed_at": _iso(meta.completed_at),
                "duration": _format_duration(meta.total_duration_ms, meta.total_duration_seconds),
                "total_duration_ms": meta.total_duration_ms,
            },
        )

        summary_section = ReportSection(
            id="execution_summary",
            title="Execution Summary",
            kind="metrics",
            summary=summary.concise_summary,
            fields={
                "overall_result": summary.overall_result,
                "nodes_executed": summary.nodes_executed,
                "nodes_succeeded": summary.nodes_succeeded,
                "nodes_failed": summary.nodes_failed,
                "nodes_skipped": summary.nodes_skipped,
                "total_tokens_in": meta.total_tokens_in,
                "total_tokens_out": meta.total_tokens_out,
                "total_cost_usd": round(meta.total_cost_usd, 6),
                "duration": _format_duration(meta.total_duration_ms, meta.total_duration_seconds),
            },
        )

        node_items: list[dict[str, Any]] = [
            {
                "node_id": n.node_id,
                "node_name": n.node_name,
                "node_type": n.node_type,
                "status": n.status,
                "attempt_count": n.attempt_count,
                "duration_ms": n.duration_ms,
                "started_at": _iso(n.started_at),
                "completed_at": _iso(n.completed_at),
                "model_used": n.model_used,
                "confidence": n.confidence,
                "tokens_in": n.tokens_in,
                "tokens_out": n.tokens_out,
                "cost_usd": round(n.cost_usd, 6),
                "tools_used": list(n.tools_used),
                "error": n.error,
                "output_summary": dict(n.output_summary),
            }
            for n in report.nodes
        ]
        node_section = ReportSection(
            id="node_breakdown",
            title="Node Execution Breakdown",
            kind="table",
            summary=(
                f"{len(node_items)} node(s) recorded."
                if node_items
                else "No node-level execution records were persisted for this run."
            ),
            items=node_items,
        )

        failure_items: list[dict[str, Any]] = []
        run_error = report.execution_metadata.get("error_log")
        if run_error:
            failure_items.append(
                {
                    "scope": "workflow",
                    "node_id": None,
                    "status": meta.execution_status,
                    "error": run_error,
                }
            )
        for n in report.nodes:
            if n.error or n.status == "failed":
                failure_items.append(
                    {
                        "scope": "node",
                        "node_id": n.node_id,
                        "node_name": n.node_name,
                        "status": n.status,
                        "error": n.error or "Node ended in failed status without an explicit error message.",
                    }
                )

        if meta.execution_status == "stopped" and not failure_items:
            failure_summary = "Execution was stopped before full completion."
        elif failure_items:
            failure_summary = f"{len(failure_items)} error/failure entry(ies) recorded."
        else:
            failure_summary = "No errors or failures recorded."

        errors_section = ReportSection(
            id="errors_and_failures",
            title="Errors & Failure Explanations",
            kind="list",
            summary=failure_summary,
            items=failure_items,
        )

        ref_items: list[dict[str, Any]] = []
        for a in report.approvals:
            ref_items.append(
                {
                    "reference_type": "approval",
                    "source": a.source,
                    "id": a.approval_id,
                    "node_id": a.node_id,
                    "review_type": a.review_type,
                    "status": a.status,
                    "reason": a.reason,
                    "decided_by": a.decided_by,
                    "decided_at": _iso(a.decided_at),
                    "decision_summary": a.decision_summary,
                }
            )
        for ev in report.evidence:
            ref_items.append(
                {
                    "reference_type": "evidence",
                    "id": ev.evidence_id,
                    "path": ev.evidence_path,
                    "checksum": ev.checksum,
                    "created_at": _iso(ev.created_at),
                }
            )
        for aud in report.audit_refs:
            ref_items.append(
                {
                    "reference_type": "audit",
                    "id": aud.audit_id,
                    "action": aud.action,
                    "actor_id": aud.actor_id,
                    "entity_type": aud.entity_type,
                    "entity_id": aud.entity_id,
                    "created_at": _iso(aud.created_at),
                    "metadata_summary": aud.metadata_summary,
                }
            )
        approvals_evidence_section = ReportSection(
            id="approvals_and_evidence",
            title="Approvals, Evidence & Audit References",
            kind="list",
            summary=(
                f"{len(report.approvals)} approval(s), {len(report.evidence)} evidence record(s), "
                f"{len(report.audit_refs)} audit event(s)."
            ),
            fields={
                "epi_artifact_path": report.epi_artifact_path,
                "approvals_count": len(report.approvals),
                "evidence_count": len(report.evidence),
                "audit_count": len(report.audit_refs),
            },
            items=ref_items,
        )

        initiator_section = ReportSection(
            id="initiator_and_metadata",
            title="Initiator & Execution Metadata",
            kind="key_value",
            fields={
                "initiated_by_user_id": meta.initiator.user_id,
                "initiated_by_email": meta.initiator.email,
                "initiation_source": meta.initiator.source,
                "parent_instance_id": meta.initiator.parent_instance_id,
                "execution_metadata": dict(report.execution_metadata),
            },
        )

        sections = [
            identification_section,
            summary_section,
            node_section,
            errors_section,
            approvals_evidence_section,
            initiator_section,
        ]

        snapshot = self.build_summary_snapshot(report)
        snapshot["sections"] = [s.model_dump(mode="json") for s in sections]

        return RenderedReportContent(
            template_id=self.template_id,
            report_kind=meta.report_kind,
            title=f"{meta.workflow_name} — Execution Report",
            subtitle=f"Status: {meta.execution_status.upper()} | Cycle #{meta.report_cycle}",
            generated_at=generated_at,
            sections=sections,
            metadata={
                "workflow_key": meta.workflow_key,
                "instance_id": meta.instance_id,
                "organization_id": meta.organization_id,
                "template_id": self.template_id,
            },
            summary_snapshot=snapshot,
        )
