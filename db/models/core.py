"""
db/models/core.py
=================
Core Platform ORM Models: Organizations, Users, Tool Connections, Workflows, Agents, Approvals, Evidence, Audit.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import Boolean, CheckConstraint, Column, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, deferred, synonym
from sqlalchemy.types import TypeDecorator


def utcnow() -> datetime:
    """Return a timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


class UTCDateTime(TypeDecorator):
    """
    Timezone-aware UTC DateTime backed by TIMESTAMPTZ on PostgreSQL and DATETIME on SQLite.
    Normalizes bound naive/aware datetimes to UTC and always returns aware UTC datetimes.
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(DateTime(timezone=True))
        return dialect.type_descriptor(DateTime(timezone=False))

    def process_bind_param(self, value: Optional[datetime], dialect):
        if value is None:
            return None
        dt = value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
        if dialect.name == "sqlite":
            return dt.replace(tzinfo=None)
        return dt

    def process_result_value(self, value: Optional[datetime], dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

class Base(DeclarativeBase):
    pass

class Organization(Base):
    __tablename__ = "organizations"

    id              = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name            = Column(String(255), nullable=False)
    industry        = Column(String(100), nullable=False, default="saas")
    enabled_modules = Column(JSONB, nullable=False, default=["medical_tourism"])
    profile_config  = Column(JSONB, nullable=False, default={})
    active          = Column(Boolean, default=True)
    created_at      = Column(DateTime, default=datetime.utcnow)
    updated_at      = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

class OrganizationUser(Base):
    __tablename__ = "organization_users"

    id              = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id = Column(UUID(as_uuid=True), nullable=False)
    tenant_id       = synonym("organization_id")
    user_id         = Column(UUID(as_uuid=True), nullable=False)
    email           = Column(String(255), nullable=False)
    full_name       = Column(String(255))
    role            = Column(String(50), nullable=False, default="org_user") # platform_admin, org_admin, org_user
    onboarding_tour_status = Column(String(32), nullable=True) # 'completed' | 'skipped' | None
    created_at      = Column(DateTime, default=datetime.utcnow)

class ToolConnection(Base):
    __tablename__ = "tool_connections"

    id                    = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id       = Column(UUID(as_uuid=True), nullable=False)
    tenant_id             = synonym("organization_id")
    tool_name             = Column(String(100), nullable=False)
    display_name          = Column(String(255))
    status                = Column(String(50), nullable=False, default="not_connected") # not_connected, connected, error
    encrypted_credentials = Column(Text)
    config                = Column(JSONB, default={})
    last_tested_at        = Column(DateTime)
    created_at            = Column(DateTime, default=datetime.utcnow)

class WorkflowDefinition(Base):
    __tablename__ = "workflow_definitions"

    id              = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id = Column(UUID(as_uuid=True), nullable=True)
    tenant_id       = synonym("organization_id")
    name            = Column(String(255), nullable=False)
    industry        = Column(String(100), nullable=False, default="general")
    version         = Column(String(20), nullable=False, default="1.0.0")
    dag_definition  = Column(JSONB, nullable=False)
    is_template     = Column(Boolean, default=False)
    active          = Column(Boolean, default=True)
    created_at      = Column(DateTime, default=datetime.utcnow)

class WorkflowInstance(Base):
    __tablename__ = "workflow_instances"

    id               = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id  = Column(UUID(as_uuid=True), nullable=False)
    tenant_id        = synonym("organization_id")
    definition_id    = Column(UUID(as_uuid=True), nullable=True)
    workflow_name    = Column(String(255), nullable=False)
    status           = Column(String(50), nullable=False, default="pending")
    trigger_payload  = Column(JSONB, nullable=False, default={})
    current_node     = Column(String(100))
    context          = Column(JSONB, default={})
    started_at       = Column(DateTime, default=datetime.utcnow)
    completed_at     = Column(DateTime)
    finalized_at     = Column(UTCDateTime(), nullable=True, index=True)
    outcome          = Column(JSONB)
    error_log        = Column(Text)
    total_tokens_in      = Column(Integer, default=0)
    total_tokens_out     = Column(Integer, default=0)
    total_cost_usd       = Column(Float, default=0.0)
    agent_runs           = Column(JSONB, default=list)
    initiated_by_user_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    initiated_by_email   = Column(String(255), nullable=True)
    initiation_source    = Column(String(50), nullable=False, default="system", index=True)
    parent_instance_id   = Column(UUID(as_uuid=True), ForeignKey("workflow_instances.id", ondelete="SET NULL"), nullable=True, index=True)

class CampaignVideoJob(Base):
    __tablename__ = "campaign_video_jobs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    instance_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    post_id = Column(String(255), nullable=False)
    video_format = Column(String(16), nullable=False)
    requested_by_email = Column(String(255), nullable=False)
    status = Column(String(24), nullable=False, default="queued", index=True)
    progress_percent = Column(Integer, nullable=False, default=0)
    video_id = Column(String(32), nullable=False, unique=True)
    object_key = Column(Text)
    error = Column(Text)
    attempts = Column(Integer, nullable=False, default=0)
    lease_expires_at = Column(DateTime(timezone=True), index=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

class UserNotification(Base):
    __tablename__ = "user_notifications"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    user_email = Column(String(255), nullable=False, index=True)
    notification_type = Column(String(64), nullable=False, default="system")
    title = Column(String(255), nullable=False)
    message = Column(Text, nullable=False)
    meta = Column(JSONB, nullable=False, default=dict)
    read = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, index=True)

class AgentRunRecord(Base):
    __tablename__ = "agent_run_records"

    id               = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    instance_id      = Column(UUID(as_uuid=True), nullable=False)
    node_id          = Column(String(100), nullable=False)
    agent_capability = Column(String(100), nullable=False)
    status           = Column(String(50), default="pending")
    cost_usd         = Column(Float, default=0.0)
    tokens_in        = Column(Integer, default=0)
    tokens_out       = Column(Integer, default=0)
    model_used       = Column(String(200))
    confidence       = Column(Float)
    duration_ms      = Column(Integer)
    error            = Column(Text)
    tools_used       = Column(JSONB, default=list)
    completed_at     = Column(DateTime, default=datetime.utcnow)

class ApprovalItem(Base):
    __tablename__ = "approval_items"

    id                  = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id     = Column(UUID(as_uuid=True), nullable=False)
    tenant_id           = synonym("organization_id")
    instance_id         = Column(UUID(as_uuid=True), nullable=True)
    node_id             = Column(String(100))
    review_type         = Column(String(100), nullable=False)
    reason              = Column(Text, nullable=False)
    context_brief       = Column(Text, nullable=False)
    payload             = Column(JSONB, default={})
    status              = Column(String(50), default="pending")
    required_signatures = Column(Integer, default=1)
    signatures          = Column(JSONB, default=list)
    decided_by          = Column(String(255))
    decided_at          = Column(DateTime)
    created_at          = Column(DateTime, default=datetime.utcnow)

class EvidenceRecord(Base):
    __tablename__ = "evidence_records"

    id                 = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id    = Column(UUID(as_uuid=True), nullable=False)
    tenant_id          = synonym("organization_id")
    instance_id        = Column(UUID(as_uuid=True), nullable=False)
    evidence_json_path = Column(String(500), nullable=False)
    checksum           = Column(String(64))
    created_at         = Column(DateTime, default=datetime.utcnow)

class AuditEvent(Base):
    __tablename__ = "audit_events"

    id              = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id = Column(UUID(as_uuid=True))
    tenant_id       = synonym("organization_id")
    actor_id        = Column(String(255), nullable=False)
    action          = Column(String(100), nullable=False)
    entity_type     = Column(String(100), nullable=False)
    entity_id       = Column(String(255))
    metadata_       = Column("metadata", JSONB, default={})
    created_at      = Column(DateTime, default=datetime.utcnow)

class ProcessedEmailEvent(Base):
    __tablename__ = "processed_email_events"

    id              = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id = Column(UUID(as_uuid=True), nullable=True)
    message_id      = Column(String(255), unique=True, nullable=False, index=True)
    batch_id        = Column(String(255), nullable=True, index=True)
    instance_id     = Column(UUID(as_uuid=True), nullable=True)
    source          = Column(String(100), default="synthetic_email")
    processed_at    = Column(DateTime, default=datetime.utcnow)


# =============================================================================
# Billing & Entitlement Models (Migration 003)
# =============================================================================

from sqlalchemy import Numeric, UniqueConstraint

class WorkflowCatalog(Base):
    """Platform-level catalog of all workflow products SMBFlow offers."""
    __tablename__ = "workflow_catalog"

    id                    = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name                  = Column(String(255), nullable=False)
    key                   = Column(String(100), nullable=False, unique=True)
    description           = Column(Text)
    category              = Column(String(100), nullable=False, default="general")
    status                = Column(String(50),  nullable=False, default="active")   # active | beta | deprecated
    version               = Column(String(20),  nullable=False, default="1.0.0")
    pricing_model         = Column(String(50),  nullable=False, default="included")  # included | per_run | metered
    required_integrations = Column(JSONB, nullable=False, default=list)
    supported_modules     = Column(JSONB, nullable=False, default=list)
    metadata_             = Column("metadata", JSONB, nullable=False, default=dict)
    active                = Column(Boolean, nullable=False, default=True)
    # ── Industry applicability (Migration 004) ────────────────────────────────
    # scope:    'GLOBAL'   — available to all orgs subject to plan + assignment
    #           'INDUSTRY' — only available when org.industry == workflow.industry
    scope                 = Column(String(20),  nullable=False, default="GLOBAL")
    industry              = Column(String(100), nullable=True)   # NULL for GLOBAL scope
    created_at            = Column(DateTime, default=datetime.utcnow)
    updated_at            = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class BillingPlan(Base):
    """SaaS billing plans (Free, Starter, Growth, Enterprise)."""
    __tablename__ = "billing_plans"

    id                      = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name                    = Column(String(100), nullable=False)
    slug                    = Column(String(100), nullable=False, unique=True)
    description             = Column(Text)
    monthly_price_usd       = Column(Numeric(10, 2), nullable=False, default=0)
    annual_price_usd        = Column(Numeric(10, 2), nullable=False, default=0)
    included_workflow_runs  = Column(Integer, nullable=False, default=0)
    included_ai_tokens      = Column(Integer, nullable=False, default=0)
    included_image_gens     = Column(Integer, nullable=False, default=0)
    included_users          = Column(Integer, nullable=False, default=1)
    overage_run_price_usd   = Column(Numeric(10, 6), nullable=False, default=0)
    overage_token_price_usd = Column(Numeric(10, 9), nullable=False, default=0)
    overage_image_price_usd = Column(Numeric(10, 6), nullable=False, default=0)
    max_workflow_runs       = Column(Integer, nullable=False, default=0)  # 0 = unlimited
    max_users               = Column(Integer, nullable=False, default=0)  # 0 = unlimited
    status                  = Column(String(50), nullable=False, default="active")  # active | archived | hidden
    is_public               = Column(Boolean, nullable=False, default=True)
    sort_order              = Column(Integer, nullable=False, default=0)
    metadata_               = Column("metadata", JSONB, nullable=False, default=dict)
    created_at              = Column(DateTime, default=datetime.utcnow)
    updated_at              = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class PlanWorkflowEntitlement(Base):
    """Which workflow catalog entries a billing plan includes."""
    __tablename__ = "plan_workflow_entitlements"
    __table_args__ = (UniqueConstraint("plan_id", "workflow_id"),)

    id          = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    plan_id     = Column(UUID(as_uuid=True), nullable=False)
    workflow_id = Column(UUID(as_uuid=True), nullable=False)
    created_at  = Column(DateTime, default=datetime.utcnow)


class OrganizationSubscription(Base):
    """One active subscription per organization, linking org → plan."""
    __tablename__ = "organization_subscriptions"
    __table_args__ = (UniqueConstraint("organization_id"),)

    id                   = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id      = Column(UUID(as_uuid=True), nullable=False)
    plan_id              = Column(UUID(as_uuid=True), nullable=False)
    status               = Column(String(50), nullable=False, default="active")  # active | trialing | past_due | cancelled | paused
    billing_cycle        = Column(String(20), nullable=False, default="monthly")  # monthly | annual
    current_period_start = Column(DateTime, default=datetime.utcnow)
    current_period_end   = Column(DateTime)
    trial_ends_at        = Column(DateTime)
    cancelled_at         = Column(DateTime)
    cancel_reason        = Column(Text)
    notes                = Column(Text)
    metadata_            = Column("metadata", JSONB, nullable=False, default=dict)
    created_at           = Column(DateTime, default=datetime.utcnow)
    updated_at           = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class OrganizationWorkflowAssignment(Base):
    """Admin-assigned workflow → organization mapping. Both plan entitlement AND this record are required."""
    __tablename__ = "organization_workflow_assignments"
    __table_args__ = (UniqueConstraint("organization_id", "workflow_id"),)

    id              = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id = Column(UUID(as_uuid=True), nullable=False)
    workflow_id     = Column(UUID(as_uuid=True), nullable=False)
    assigned_by     = Column(String(255))
    status          = Column(String(50), nullable=False, default="active")  # active | suspended
    config_override = Column(JSONB, nullable=False, default=dict)
    notes           = Column(Text)
    assigned_at     = Column(DateTime, default=datetime.utcnow)
    updated_at      = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class BillingPeriod(Base):
    """Billing period per organization; aggregated totals populated at period close."""
    __tablename__ = "billing_periods"

    id                   = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id      = Column(UUID(as_uuid=True), nullable=False)
    tenant_id            = synonym("organization_id")
    subscription_id      = Column(UUID(as_uuid=True))
    period_start         = Column(DateTime, nullable=False)
    period_end           = Column(DateTime, nullable=False)
    status               = Column(String(50), nullable=False, default="open")  # open | closed | invoiced
    total_workflow_runs  = Column(Integer, nullable=False, default=0)
    total_tokens_in      = Column(Integer, nullable=False, default=0)
    total_tokens_out     = Column(Integer, nullable=False, default=0)
    total_token_cost_usd = Column(Numeric(12, 6), nullable=False, default=0)
    total_image_gens     = Column(Integer, nullable=False, default=0)
    total_image_cost_usd = Column(Numeric(12, 6), nullable=False, default=0)
    total_cost_usd       = Column(Numeric(12, 6), nullable=False, default=0)
    billable_runs        = Column(Integer, nullable=False, default=0)
    billable_tokens      = Column(Integer, nullable=False, default=0)
    billable_amount_usd  = Column(Numeric(12, 6), nullable=False, default=0)
    created_at           = Column(DateTime, default=datetime.utcnow)
    updated_at           = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class UsageRecord(Base):
    """Granular per-event usage — one row per billable event. cost_usd=NULL means provider did not report cost."""
    __tablename__ = "usage_records"

    id                   = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id      = Column(UUID(as_uuid=True), nullable=False)
    tenant_id            = synonym("organization_id")
    billing_period_id    = Column(UUID(as_uuid=True))
    workflow_id          = Column(UUID(as_uuid=True))
    workflow_key         = Column(String(100))
    workflow_instance_id = Column(UUID(as_uuid=True))
    agent_run_id         = Column(UUID(as_uuid=True))
    usage_type           = Column(String(50), nullable=False)   # workflow_run | llm_tokens | image_gen | tool_call
    provider             = Column(String(100))
    model                = Column(String(200))
    quantity             = Column(Integer, nullable=False, default=1)
    tokens_in            = Column(Integer, nullable=False, default=0)
    tokens_out           = Column(Integer, nullable=False, default=0)
    cost_usd             = Column(Numeric(12, 9))   # NULL = not reported; do NOT default to 0
    recorded_at          = Column(DateTime, default=datetime.utcnow)


class Invoice(Base):
    """Invoice / billing ledger per organization per period."""
    __tablename__ = "invoices"

    id                  = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id     = Column(UUID(as_uuid=True), nullable=False)
    tenant_id           = synonym("organization_id")
    billing_period_id   = Column(UUID(as_uuid=True))
    subscription_id     = Column(UUID(as_uuid=True))
    invoice_number      = Column(String(50), unique=True)
    status              = Column(String(50), nullable=False, default="draft")  # draft | open | paid | void | uncollectible
    subtotal_usd        = Column(Numeric(12, 2), nullable=False, default=0)
    tax_usd             = Column(Numeric(12, 2), nullable=False, default=0)
    total_usd           = Column(Numeric(12, 2), nullable=False, default=0)
    due_date            = Column(DateTime)
    paid_at             = Column(DateTime)
    voided_at           = Column(DateTime)
    payment_provider    = Column(String(50))
    external_invoice_id = Column(String(255))
    line_items          = Column(JSONB, nullable=False, default=list)
    notes               = Column(Text)
    created_at          = Column(DateTime, default=datetime.utcnow)
    updated_at          = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class PlatformSetting(Base):
    """Key-value store for platform-wide admin settings."""
    __tablename__ = "platform_settings"

    key         = Column(String(255), primary_key=True)
    value       = Column(JSONB, nullable=False, default=dict)
    description = Column(Text)
    updated_by  = Column(String(255))
    updated_at  = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


# =============================================================================
# Relationship Intelligence & Central Memory Models (Node 3)
# =============================================================================

class RelationshipContact(Base):
    """
    Persistent, organization-scoped contact entity for relationship intelligence.
    Enforces deterministic contact resolution via normalized_name scoped by organization_id.
    """
    __tablename__ = "relationship_contacts"
    __table_args__ = (
        UniqueConstraint("organization_id", "normalized_name", name="uq_relationship_contacts_org_normalized_name"),
    )

    id              = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    name            = Column(String(255), nullable=False)
    normalized_name = Column(String(255), nullable=False, index=True)
    role            = Column(String(255), nullable=True)
    company         = Column(String(255), nullable=True)
    metadata_       = Column("metadata", JSONB, nullable=False, default=dict)
    created_at      = Column(DateTime, default=datetime.utcnow)
    updated_at      = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class RelationshipConversation(Base):
    """
    Append-only persistent record of a single conversation associated with a contact and workflow instance.
    Survives page refresh, server restarts, and future workflow runs.
    """
    __tablename__ = "relationship_conversations"
    __table_args__ = (
        UniqueConstraint("organization_id", "workflow_instance_id", name="uq_relationship_conv_org_instance"),
    )

    id                   = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id      = Column(UUID(as_uuid=True), nullable=False, index=True)
    contact_id           = Column(UUID(as_uuid=True), ForeignKey("relationship_contacts.id", ondelete="CASCADE"), nullable=False, index=True)
    workflow_instance_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    title                = Column(String(255), nullable=False)
    conversation_type    = Column(String(100), nullable=False, default="meeting")
    conversation_date    = Column(String(50), nullable=True)
    detected_language    = Column(String(20), nullable=False, default="en")
    transcript           = Column(Text, nullable=False)
    summary              = Column(Text, nullable=True)
    structured_memory    = Column(JSONB, nullable=False, default=dict)
    created_at           = Column(DateTime, default=datetime.utcnow)
    updated_at           = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class RelationshipMemoryItem(Base):
    """
    Granular, traceable memory element (fact, interest, need, opportunity, commitment, AI suggestion, open question).
    Maintains provenance to source conversation, workflow instance, and conversation date.
    Preserves strict separation between factual extracted knowledge and AI-generated suggestions.
    """
    __tablename__ = "relationship_memory_items"

    id                   = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id      = Column(UUID(as_uuid=True), nullable=False, index=True)
    contact_id           = Column(UUID(as_uuid=True), ForeignKey("relationship_contacts.id", ondelete="CASCADE"), nullable=False, index=True)
    conversation_id      = Column(UUID(as_uuid=True), ForeignKey("relationship_conversations.id", ondelete="CASCADE"), nullable=False, index=True)
    workflow_instance_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    category             = Column(String(50), nullable=False, index=True)
    content              = Column(Text, nullable=False)
    details              = Column(JSONB, nullable=False, default=dict)
    source_date          = Column(String(50), nullable=True)
    is_ai_generated      = Column(Boolean, nullable=False, default=False)
    created_at           = Column(DateTime, default=datetime.utcnow)


# =============================================================================
# Workflow QA, Defect Tracking & Release Approval Models
# =============================================================================

class WorkflowTestRun(Base):
    """
    Persistent record of an administrative QA test run across Unit, Integration, or Real Provider modes.
    Stores complete node steps, actual inputs, outputs, tokens, costs, and human review verdict.
    """
    __tablename__ = "workflow_test_runs"

    id                        = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workflow_key              = Column(String(100), nullable=False, index=True)
    workflow_id               = Column(UUID(as_uuid=True), nullable=True)
    workflow_version          = Column(String(50), nullable=False, default="1.0.0")
    test_mode                 = Column(String(50), nullable=False, default="real_provider")  # unit | integration | real_provider
    status                    = Column(String(50), nullable=False, default="passed")         # passed | failed | blocked | incomplete
    is_real_provider_verified = Column(Boolean, nullable=False, default=False)
    safe_preview              = Column(Boolean, nullable=False, default=True)
    input_payload             = Column(JSONB, nullable=False, default=dict)
    execution_steps           = Column(JSONB, nullable=False, default=list)
    outputs                   = Column(JSONB, nullable=False, default=dict)
    error_message             = Column(Text, nullable=True)
    duration_ms               = Column(Integer, nullable=False, default=0)
    tokens_consumed           = Column(Integer, nullable=False, default=0)
    cost_usd                  = Column(Float, nullable=False, default=0.0)
    tested_by                 = Column(String(255), nullable=False)
    tenant_id                 = Column(UUID(as_uuid=True), nullable=True)
    review_verdict            = Column(String(50), nullable=True)  # correct | incomplete | irrelevant | unsafe
    review_notes              = Column(Text, nullable=True)
    created_at                = Column(DateTime, default=datetime.utcnow)


class WorkflowDefect(Base):
    """
    Tracked QA defect on a specific workflow version, run, or node.
    Supports full lifecycle from reporting, developer triage/assignment, fix readiness, to retesting.
    """
    __tablename__ = "workflow_defects"

    id                 = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workflow_key       = Column(String(100), nullable=False, index=True)
    workflow_id        = Column(UUID(as_uuid=True), nullable=True)
    workflow_version   = Column(String(50), nullable=False, default="1.0.0")
    node_id            = Column(String(100), nullable=True)
    node_name          = Column(String(255), nullable=True)
    test_run_id        = Column(UUID(as_uuid=True), nullable=True)
    title              = Column(String(255), nullable=False)
    severity           = Column(String(50), nullable=False, default="medium")  # critical | high | medium | low
    status             = Column(String(50), nullable=False, default="open")    # open | triaged | assigned | in_progress | fix_ready | awaiting_retest | retest_failed | resolved | reopened
    expected_behavior  = Column(Text, nullable=False)
    actual_behavior    = Column(Text, nullable=False)
    reproduction_steps = Column(Text, nullable=True)
    sanitized_error    = Column(Text, nullable=True)
    tester_notes       = Column(Text, nullable=True)
    reported_by        = Column(String(255), nullable=False)
    assigned_developer = Column(String(255), nullable=True)
    developer_notes    = Column(Text, nullable=True)
    resolved_at        = Column(DateTime, nullable=True)
    retested_at        = Column(DateTime, nullable=True)
    retested_by        = Column(String(255), nullable=True)
    created_at         = Column(DateTime, default=datetime.utcnow)
    updated_at         = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class WorkflowReleaseApproval(Base):
    """
    Formal release approval and publishing record for workflow versions.
    Records automated release gate checks, explicit administrator sign-off, and publication metadata.
    """
    __tablename__ = "workflow_release_approvals"

    id                   = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workflow_key         = Column(String(100), nullable=False, index=True)
    workflow_version     = Column(String(50), nullable=False, default="1.0.0")
    status               = Column(String(50), nullable=False, default="pending")  # pending | approved | rejected | published | rolled_back
    release_gates_passed = Column(Boolean, nullable=False, default=False)
    gate_results         = Column(JSONB, nullable=False, default=dict)
    approved_by          = Column(String(255), nullable=True)
    approval_notes       = Column(Text, nullable=True)
    approved_at          = Column(DateTime, nullable=True)
    published_at         = Column(DateTime, nullable=True)
    created_at           = Column(DateTime, default=datetime.utcnow)
    updated_at           = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)



# =============================================================================
# Daily Briefing Model (Meeting Intelligence)
# =============================================================================

class DailyBriefing(Base):
    __tablename__ = 'daily_briefings'

    id               = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id  = Column(UUID(as_uuid=True), nullable=False, index=True)
    briefing_date    = Column(String(10), nullable=False, index=True)
    status           = Column(String(50), nullable=False, default='pending')
    content          = Column(JSONB, nullable=False, default=dict)
    idempotency_key  = Column(String(255), nullable=False, unique=True, index=True)
    scheduled_time_utc = Column(String(10), nullable=True)
    generated_at     = Column(DateTime, nullable=True)
    error            = Column(Text, nullable=True)
    created_at       = Column(DateTime, default=datetime.utcnow)
    updated_at       = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


# =============================================================================
# Conversation Ingestion Model (Meeting Intelligence - Automatic Ingestion)
# =============================================================================

class ConversationIngestionRecord(Base):
    __tablename__ = 'conversation_ingestion_records'
    __table_args__ = (
        UniqueConstraint('organization_id', 'external_event_id', name='uq_conv_ingest_org_event'),
    )

    id                 = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id    = Column(UUID(as_uuid=True), nullable=False, index=True)
    external_event_id  = Column(String(255), nullable=False, index=True)
    source             = Column(String(100), default='webhook', nullable=False)
    status             = Column(String(50), default='received', nullable=False)
    conversation_title = Column(String(255), nullable=False)
    contact_name       = Column(String(255), nullable=False)
    conversation_type  = Column(String(100), default='Online Meeting', nullable=False)
    conversation_date  = Column(String(50), nullable=False)
    language           = Column(String(50), default='Auto Detect', nullable=False)
    recording_data     = Column(JSONB, nullable=False, default=dict)
    instance_id        = Column(UUID(as_uuid=True), nullable=True, index=True)
    error_message      = Column(Text, nullable=True)
    retry_count        = Column(Integer, default=0, nullable=False)
    received_at        = Column(DateTime, default=datetime.utcnow, nullable=False)
    completed_at       = Column(DateTime, nullable=True)
    last_attempt_at    = Column(DateTime, nullable=True)
    metadata_          = Column('metadata', JSONB, default=dict)


# =============================================================================
# Automated Execution Reporting (AER) Models (Migration 009)
# =============================================================================

class ExecutionReport(Base):
    """Stores metadata, generation state, and delivery state for workflow execution reports."""
    __tablename__ = "execution_reports"
    __table_args__ = (
        UniqueConstraint("instance_id", "report_cycle", name="uq_execution_reports_instance_cycle"),
        CheckConstraint(
            "rendering_status IN ('pending', 'rendering', 'completed', 'partial', 'failed')",
            name="chk_execution_reports_rendering_status",
        ),
        Index("idx_execution_reports_org_created", "organization_id", "created_at"),
        Index("idx_execution_reports_rendering_status", "rendering_status"),
        Index("idx_execution_reports_rendering_lease", "rendering_status", "rendering_lease_expires_at"),
    )

    id                   = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    instance_id          = Column(UUID(as_uuid=True), ForeignKey("workflow_instances.id", ondelete="CASCADE"), nullable=False, index=True)
    organization_id      = Column(UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    tenant_id            = synonym("organization_id")
    workflow_key         = Column(String(255), nullable=False)
    report_cycle         = Column(Integer, nullable=False, default=1)
    terminal_status      = Column(String(50), nullable=False)
    report_kind          = Column(String(50), nullable=False)
    template_id          = Column(String(100), nullable=False, default="generic")
    initiated_by_user_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    initiated_by_email   = Column(String(255), nullable=True)
    recipient_email      = Column(String(255), nullable=True)
    generation_status    = Column(String(50), nullable=False, default="pending", index=True)
    # Phase 6 rendering columns are deferred so Phase 3-5 queries remain compatible if Migration 012 is pending.
    rendering_status           = deferred(Column(String(50), nullable=False, server_default=text("'pending'")))
    delivery_status            = Column(String(50), nullable=False, default="pending", index=True)
    generation_attempts        = Column(Integer, nullable=False, default=0)
    delivery_attempts          = Column(Integer, nullable=False, default=0)
    last_error                 = Column(Text, nullable=True)
    rendering_error            = deferred(Column(Text, nullable=True, server_default=text("NULL")))
    rendered_formats           = deferred(Column(JSONB, nullable=False, server_default=text("'[]'")))
    artifacts                  = Column(JSONB, nullable=False, default=dict)
    summary_json               = Column(JSONB, nullable=False, default=dict)
    epi_artifact_path          = Column(String(500), nullable=True)
    generated_at               = Column(UTCDateTime(), nullable=True)
    rendered_at                = deferred(Column(UTCDateTime(), nullable=True, server_default=text("NULL")))
    rendering_owner_token      = deferred(Column(String(128), nullable=True, server_default=text("NULL")))
    rendering_started_at       = deferred(Column(UTCDateTime(), nullable=True, server_default=text("NULL")))
    rendering_lease_expires_at = deferred(Column(UTCDateTime(), nullable=True, server_default=text("NULL")))
    delivered_at               = Column(UTCDateTime(), nullable=True)
    created_at                 = Column(UTCDateTime(), nullable=False, default=utcnow)
    updated_at                 = Column(UTCDateTime(), nullable=False, default=utcnow, onupdate=utcnow)


class ReportJob(Base):
    """Durable PostgreSQL-backed outbox job queue with lease renewal and ownership fencing for AER."""
    __tablename__ = "report_jobs"
    __table_args__ = (
        UniqueConstraint("report_id", "job_type", name="uq_report_jobs_report_job_type"),
        CheckConstraint(
            "status IN ('queued', 'processing', 'retry_scheduled', 'completed', 'failed', 'suppressed', 'cancelled')",
            name="chk_report_jobs_status",
        ),
        Index("idx_report_jobs_status_next_run", "status", "next_run_at"),
        Index("idx_report_jobs_owner_token", "id", "owner_token"),
        Index("idx_report_jobs_idempotency_key", "idempotency_key"),
    )

    id               = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    report_id        = Column(UUID(as_uuid=True), ForeignKey("execution_reports.id", ondelete="CASCADE"), nullable=False, index=True)
    organization_id  = Column(UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    tenant_id        = synonym("organization_id")
    job_type         = Column(String(50), nullable=False, default="generate_and_deliver")
    status           = Column(String(50), nullable=False, default="queued")
    attempts         = Column(Integer, nullable=False, default=0)
    max_attempts     = Column(Integer, nullable=False, default=5)
    next_run_at      = Column(UTCDateTime(), nullable=False, default=utcnow)
    locked_by        = Column(String(120), nullable=True)
    # Phase 7 columns deferred with server_default so Phase 2-5 enqueue_report_job stays compatible if Migration 013 is pending.
    owner_token      = deferred(Column(String(128), nullable=True, server_default=text("NULL")))
    idempotency_key  = deferred(Column(String(255), nullable=True, server_default=text("NULL")))
    message_id       = deferred(Column(String(255), nullable=True, server_default=text("NULL")))
    locked_at        = Column(UTCDateTime(), nullable=True)
    started_at       = deferred(Column(UTCDateTime(), nullable=True, server_default=text("NULL")))
    heartbeat_at     = Column(UTCDateTime(), nullable=True)
    lease_expires_at = Column(UTCDateTime(), nullable=True)
    completed_at     = deferred(Column(UTCDateTime(), nullable=True, server_default=text("NULL")))
    last_error       = Column(Text, nullable=True)
    created_at       = Column(UTCDateTime(), nullable=False, default=utcnow)
    updated_at       = Column(UTCDateTime(), nullable=False, default=utcnow, onupdate=utcnow)


class ReportDeliveryLog(Base):
    """Immutable audit log of every AER delivery attempt."""
    __tablename__ = "report_delivery_logs"
    __table_args__ = (
        Index("idx_report_delivery_logs_status", "attempt_status", "attempted_at"),
    )

    id                  = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    report_id           = Column(UUID(as_uuid=True), ForeignKey("execution_reports.id", ondelete="CASCADE"), nullable=False, index=True)
    job_id              = Column(UUID(as_uuid=True), ForeignKey("report_jobs.id", ondelete="SET NULL"), nullable=True, index=True)
    organization_id     = Column(UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    tenant_id           = synonym("organization_id")
    recipient           = Column(String(255), nullable=True)
    delivery_channel    = Column(String(50), nullable=False, default="smtp")
    attempt_status      = Column(String(50), nullable=False)
    attempt_number      = deferred(Column(Integer, nullable=False, server_default=text("1")))
    worker_id           = deferred(Column(String(120), nullable=True, server_default=text("NULL")))
    owner_token         = deferred(Column(String(128), nullable=True, server_default=text("NULL")))
    error_category      = deferred(Column(String(100), nullable=True, server_default=text("NULL")))
    smtp_response_code  = deferred(Column(Integer, nullable=True, server_default=text("NULL")))
    error_details       = Column(Text, nullable=True)
    provider_message_id = Column(String(255), nullable=True)
    attempted_at        = Column(UTCDateTime(), nullable=False, default=utcnow, index=True)
    completed_at        = deferred(Column(UTCDateTime(), nullable=True, server_default=text("NULL")))
    metadata_           = Column("metadata", JSONB, nullable=False, default=dict)


class WorkflowRunnerLease(Base):
    """Durable multi-worker execution lease preventing cross-worker recovery collisions."""
    __tablename__ = "workflow_runner_leases"

    instance_id      = Column(UUID(as_uuid=True), ForeignKey("workflow_instances.id", ondelete="CASCADE"), primary_key=True)
    worker_id        = Column(String(120), nullable=False, index=True)
    acquired_at      = Column(UTCDateTime(), nullable=False, default=utcnow)
    heartbeat_at     = Column(UTCDateTime(), nullable=False, default=utcnow)
    lease_expires_at = Column(UTCDateTime(), nullable=False, index=True)

