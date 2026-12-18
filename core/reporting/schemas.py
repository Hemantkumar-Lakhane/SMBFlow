"""
core/reporting/schemas.py
=========================
Validated Pydantic schemas for normalized workflow execution reports and
structured template output consumed by downstream renderers.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field


class InitiatorInfo(BaseModel):
    """Verified/nullable initiator identity persisted on a workflow execution."""

    user_id: Optional[str] = None
    email: Optional[str] = None
    source: str = "system"
    parent_instance_id: Optional[str] = None


class ReportMetadata(BaseModel):
    """Canonical identification, timing, and cost metadata for a report."""

    report_id: Optional[str] = None
    instance_id: str
    organization_id: str
    workflow_name: str
    workflow_key: str
    report_cycle: int = 1
    execution_status: str
    report_kind: str
    template_id: str = "generic"
    initiator: InitiatorInfo = Field(default_factory=InitiatorInfo)
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    total_duration_ms: Optional[int] = None
    total_duration_seconds: Optional[float] = None
    total_cost_usd: float = 0.0
    total_tokens_in: int = 0
    total_tokens_out: int = 0


class ExecutionSummary(BaseModel):
    """High-level normalized execution counts and narrative summary."""

    overall_result: str
    concise_summary: str
    nodes_executed: int = 0
    nodes_succeeded: int = 0
    nodes_failed: int = 0
    nodes_skipped: int = 0


class NodeExecutionDetail(BaseModel):
    """Aggregated execution record for a single logical workflow node."""

    node_id: str
    node_name: str
    node_type: str = "unknown"
    status: str
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    duration_ms: Optional[int] = None
    error: Optional[str] = None
    output_summary: dict[str, Any] = Field(default_factory=dict)
    model_used: Optional[str] = None
    confidence: Optional[float] = None
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    tools_used: list[str] = Field(default_factory=list)
    attempt_count: int = 1


class ApprovalDecisionRef(BaseModel):
    """Normalized reference to an ApprovalItem or Escalation decision."""

    approval_id: str
    source: str  # approval_item | escalation
    node_id: Optional[str] = None
    review_type: str
    status: str
    reason: Optional[str] = None
    decided_by: Optional[str] = None
    decided_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    decision_summary: dict[str, Any] = Field(default_factory=dict)


class EvidenceRef(BaseModel):
    """Normalized reference to a persisted EvidenceRecord."""

    evidence_id: str
    evidence_path: str
    checksum: Optional[str] = None
    created_at: Optional[datetime] = None


class AuditRef(BaseModel):
    """Normalized reference to an AuditEvent linked to the workflow run."""

    audit_id: str
    action: str
    actor_id: Optional[str] = None
    entity_type: str
    entity_id: Optional[str] = None
    created_at: Optional[datetime] = None
    metadata_summary: dict[str, Any] = Field(default_factory=dict)


class NormalizedExecutionReport(BaseModel):
    """
    Canonical normalized representation of a workflow execution across all
    segments, independent of rendering format or workflow-specific layout.
    """

    schema_version: str = "1.0"
    metadata: ReportMetadata
    summary: ExecutionSummary
    nodes: list[NodeExecutionDetail] = Field(default_factory=list)
    approvals: list[ApprovalDecisionRef] = Field(default_factory=list)
    evidence: list[EvidenceRef] = Field(default_factory=list)
    audit_refs: list[AuditRef] = Field(default_factory=list)
    epi_artifact_path: Optional[str] = None
    execution_metadata: dict[str, Any] = Field(default_factory=dict)
    template_extensions: dict[str, Any] = Field(default_factory=dict)


class ReportSection(BaseModel):
    """A renderer-agnostic structured section produced by a report template."""

    id: str
    title: str
    kind: str = "narrative"  # narrative | metrics | table | list | key_value
    summary: Optional[str] = None
    fields: dict[str, Any] = Field(default_factory=dict)
    items: list[dict[str, Any]] = Field(default_factory=list)


class RenderedReportContent(BaseModel):
    """
    Structured template output consumed by later PDF/HTML/DOCX/TXT renderers
    and persisted as redacted summary metadata.
    """

    template_id: str
    report_kind: str
    title: str
    subtitle: Optional[str] = None
    generated_at: datetime
    sections: list[ReportSection] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    summary_snapshot: dict[str, Any] = Field(default_factory=dict)
