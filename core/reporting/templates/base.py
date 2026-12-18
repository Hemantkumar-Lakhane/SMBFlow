"""
core/reporting/templates/base.py
================================
Abstract template contract for workflow execution reports.
Templates produce structured, renderer-agnostic RenderedReportContent payloads.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from core.reporting.schemas import NormalizedExecutionReport, RenderedReportContent


class BaseReportTemplate(ABC):
    """Base interface implemented by the generic fallback and Phase 4 workflow templates."""

    template_id: str = "base"
    supported_workflow_keys: tuple[str, ...] = ()

    @abstractmethod
    def render(self, report: NormalizedExecutionReport) -> RenderedReportContent:
        """Transform a NormalizedExecutionReport into structured RenderedReportContent."""

    def build_summary_snapshot(self, report: NormalizedExecutionReport) -> dict[str, Any]:
        """Build a compact, redacted JSON summary suitable for ExecutionReport.summary_json."""
        meta = report.metadata
        summary = report.summary
        return {
            "schema_version": report.schema_version,
            "template_id": self.template_id,
            "workflow_key": meta.workflow_key,
            "workflow_name": meta.workflow_name,
            "report_kind": meta.report_kind,
            "execution_status": meta.execution_status,
            "overall_result": summary.overall_result,
            "concise_summary": summary.concise_summary,
            "nodes_executed": summary.nodes_executed,
            "nodes_succeeded": summary.nodes_succeeded,
            "nodes_failed": summary.nodes_failed,
            "nodes_skipped": summary.nodes_skipped,
            "total_duration_ms": meta.total_duration_ms,
            "total_duration_seconds": meta.total_duration_seconds,
            "total_cost_usd": meta.total_cost_usd,
            "total_tokens_in": meta.total_tokens_in,
            "total_tokens_out": meta.total_tokens_out,
            "approvals_count": len(report.approvals),
            "evidence_count": len(report.evidence),
            "audit_count": len(report.audit_refs),
            "epi_artifact_path": report.epi_artifact_path,
        }
