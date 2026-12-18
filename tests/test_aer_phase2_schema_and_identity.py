"""
tests/test_aer_phase2_schema_and_identity.py
==========================================
Focused Phase 2 tests for Automated Execution Reporting (AER):
  1. WorkflowInstance identity fields
  2. Consistency between db.models.core.WorkflowInstance and core.state_manager.WorkflowInstance
  3. Human-initiated workflow identity persistence (CRUD + /workflows/trigger)
  4. Autonomous/system execution with null user identity (webhook, system, event_detector)
  5. Fork initiator & parent_instance_id persistence (CRUD + /workflows/{run_id}/fork)
  6. Missing, unverified, and synthetic email exclusion
  7. AER table relationships & Unique(instance_id, report_cycle) constraint
  8. ReportJob lease, heartbeat, and retry schema fields
  9. Organization-level & user-level RLS isolation checks (SQL migration + org/user isolation)
 10. Backward compatibility with legacy create_workflow_instance callers
"""

from __future__ import annotations

import os
import re
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import inspect as sa_inspect, select, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles

from api import crud
from api.auth import (
    TokenData,
    create_access_token,
    decode_token,
    is_synthetic_email,
    resolve_verified_email,
)
from api.dependencies import get_db
from api.main import AER_TABLE_NAMES, app, check_aer_schema_readiness, create_non_aer_tables
from core.state_manager import Base as StateBase
from core.state_manager import WorkflowInstance as StateWorkflowInstance
from db.models.core import (
    Base as CoreBase,
    ExecutionReport,
    Organization,
    OrganizationUser,
    ReportDeliveryLog,
    ReportJob,
    WorkflowInstance as CoreWorkflowInstance,
)


@compiles(JSONB, "sqlite")
def _compile_jsonb_sqlite(type_, compiler, **kw):
    return "JSON"


@pytest_asyncio.fixture
async def db_session():
    """Fresh in-memory SQLite async session with both CoreBase and StateBase tables."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(CoreBase.metadata.create_all)
        await conn.run_sync(StateBase.metadata.create_all)

    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        yield session

    await engine.dispose()


# ── 1 & 2. WorkflowInstance Fields & Dual ORM Consistency ────────────────────


def test_workflow_instance_identity_fields_and_dual_orm_consistency():
    """Both WorkflowInstance ORM definitions must expose identical Phase 2 columns."""
    aer_cols = (
        "initiated_by_user_id",
        "initiated_by_email",
        "initiation_source",
        "parent_instance_id",
    )
    for col_name in aer_cols:
        assert col_name in CoreWorkflowInstance.__table__.columns, f"Missing {col_name} on db.models.core.WorkflowInstance"
        assert col_name in StateWorkflowInstance.__table__.columns, f"Missing {col_name} on core.state_manager.WorkflowInstance"

        core_col = CoreWorkflowInstance.__table__.columns[col_name]
        state_col = StateWorkflowInstance.__table__.columns[col_name]

        assert core_col.nullable == state_col.nullable, f"Nullability mismatch on {col_name}"
        assert type(core_col.type) is type(state_col.type), f"Type mismatch on {col_name}"
        assert (core_col.default.arg if core_col.default else None) == (
            state_col.default.arg if state_col.default else None
        ), f"Default mismatch on {col_name}"

    core_fk_targets = {fk.target_fullname for fk in CoreWorkflowInstance.__table__.columns["parent_instance_id"].foreign_keys}
    state_fk_targets = {fk.target_fullname for fk in StateWorkflowInstance.__table__.columns["parent_instance_id"].foreign_keys}
    assert "workflow_instances.id" in core_fk_targets
    assert core_fk_targets == state_fk_targets


# ── 3. Human-Initiated Identity Persistence ──────────────────────────────────


@pytest.mark.asyncio
async def test_human_initiated_workflow_identity_persistence(db_session: AsyncSession):
    org_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())
    run_id = str(uuid.uuid4())

    token_user = TokenData(
        user_id=user_id,
        email="alice@acme.io",
        role="org_user",
        organization_id=org_id,
        email_verified=True,
        verified_email="alice@acme.io",
    )
    uid, verified_email, source = crud.resolve_initiator_identity(token_user, initiation_source="user")
    assert uid == uuid.UUID(user_id)
    assert verified_email == "alice@acme.io"
    assert source == "user"

    inst = await crud.create_workflow_instance(
        db_session,
        run_id=run_id,
        tenant_id=org_id,
        workflow_name="email_summarizer",
        trigger_signal={"source": "synthetic_demo"},
        triggered_by=user_id,
        initiated_by_user_id=uid,
        initiated_by_email=verified_email,
        initiation_source=source,
        current_user=token_user,
    )

    assert inst.initiated_by_user_id == uuid.UUID(user_id)
    assert inst.initiated_by_email == "alice@acme.io"
    assert inst.initiation_source == "user"
    assert inst.parent_instance_id is None

    serialized = crud.workflow_to_dict(inst)
    assert serialized["initiated_by_user_id"] == user_id
    assert serialized["initiated_by_email"] == "alice@acme.io"
    assert serialized["initiation_source"] == "user"
    assert serialized["parent_instance_id"] is None


@pytest.mark.asyncio
async def test_trigger_and_fork_endpoints_persist_initiator_and_parent(db_session: AsyncSession):
    org_id = uuid.uuid4()
    user_a_id = uuid.uuid4()
    user_b_id = uuid.uuid4()

    db_session.add(
        Organization(
            id=org_id,
            name="Acme Corp",
            industry="saas",
            enabled_modules=["saas"],
            profile_config={"client_name": "Acme Corp", "industry": "saas"},
            active=True,
        )
    )
    db_session.add(
        OrganizationUser(
            id=uuid.uuid4(),
            organization_id=org_id,
            user_id=user_a_id,
            email="alice@acme.io",
            full_name="Alice",
            role="org_admin",
        )
    )
    db_session.add(
        OrganizationUser(
            id=uuid.uuid4(),
            organization_id=org_id,
            user_id=user_b_id,
            email="bob@acme.io",
            full_name="Bob",
            role="org_admin",
        )
    )
    await db_session.commit()

    async def _override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    try:
        tok_a = create_access_token(
            {
                "sub": str(user_a_id),
                "email": "alice@acme.io",
                "email_verified": True,
                "role": "org_admin",
                "organization_id": str(org_id),
            }
        )
        tok_b = create_access_token(
            {
                "sub": str(user_b_id),
                "email": "bob@acme.io",
                "email_verified": True,
                "role": "org_admin",
                "organization_id": str(org_id),
            }
        )
        tok_missing_verified = create_access_token(
            {
                "sub": str(user_a_id),
                "email": "alice@acme.io",
                "role": "org_admin",
                "organization_id": str(org_id),
            }
        )

        with (
            patch("api.main._execute_workflow_background"),
            patch("api.main._fork_workflow_background"),
            patch("api.main.broadcast_event"),
            patch("api.deps.auth._resolve_org_context", return_value=(str(org_id), "org_admin")),
            patch(
                "api.crud.resolve_tenant_config_bridge",
                return_value=(
                    str(org_id),
                    {
                        "client_id": str(org_id),
                        "client_name": "Acme Corp",
                        "industry": "saas",
                        "business_rules": {"confidence_threshold": 0.75},
                        "tone_profile": {"brand_voice": "Professional", "sign_off_name": "Acme Team"},
                        "action_library": {"actions": [{"id": "log_summary", "action_type": "log_event"}]},
                    },
                ),
            ),
            patch("api.crud.check_org_workflow_access", return_value={"allowed": True}),
            patch("api.crud.get_budget_settings", return_value={}),
            patch("api.crud.log_event"),
        ):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                resp = await client.post(
                    "/api/v1/workflows/trigger",
                    json={"workflow_name": "email_summarizer", "trigger_signal": {"source": "synthetic_demo"}},
                    headers={"Authorization": f"Bearer {tok_a}"},
                )
                assert resp.status_code == 200, resp.text
                parent_run_id = resp.json()["run_id"]

                parent_inst = await crud.get_workflow_instance(db_session, parent_run_id)
                assert parent_inst is not None
                assert parent_inst.initiated_by_user_id == user_a_id
                assert parent_inst.initiated_by_email == "alice@acme.io"
                assert parent_inst.initiation_source == "user"
                assert parent_inst.parent_instance_id is None

                fork_resp = await client.post(
                    f"/api/v1/workflows/{parent_run_id}/fork",
                    json={"from_node_id": "summarize_emails"},
                    headers={"Authorization": f"Bearer {tok_b}"},
                )
                assert fork_resp.status_code == 200, fork_resp.text
                fork_run_id = fork_resp.json()["run_id"]

                fork_inst = await crud.get_workflow_instance(db_session, fork_run_id)
                assert fork_inst is not None
                assert fork_inst.initiated_by_user_id == user_b_id
                assert fork_inst.initiated_by_email == "bob@acme.io"
                assert fork_inst.initiation_source == "fork"
                assert fork_inst.parent_instance_id == uuid.UUID(parent_run_id)

                # Missing email_verified claim must STILL allow execution while storing null email
                unverified_resp = await client.post(
                    "/api/v1/workflows/trigger",
                    json={"workflow_name": "email_summarizer", "trigger_signal": {"source": "synthetic_demo"}},
                    headers={"Authorization": f"Bearer {tok_missing_verified}"},
                )
                assert unverified_resp.status_code == 200, unverified_resp.text
                unverified_inst = await crud.get_workflow_instance(db_session, unverified_resp.json()["run_id"])
                assert unverified_inst is not None
                assert unverified_inst.initiated_by_user_id == user_a_id
                assert unverified_inst.initiated_by_email is None
                assert unverified_inst.initiation_source == "user"
    finally:
        app.dependency_overrides.pop(get_db, None)


# ── 4. Autonomous Execution with Null User Identity ──────────────────────────


@pytest.mark.asyncio
async def test_autonomous_executions_allow_null_user_identity(db_session: AsyncSession):
    org_id = str(uuid.uuid4())
    for source in ("system", "webhook", "event_detector", "scheduled"):
        uid, email, resolved_src = crud.resolve_initiator_identity(None, initiation_source=source)
        assert uid is None
        assert email is None
        assert resolved_src == source

        inst = await crud.create_workflow_instance(
            db_session,
            run_id=str(uuid.uuid4()),
            tenant_id=org_id,
            workflow_name="email_summarizer",
            trigger_signal={"source": source},
            triggered_by=source,
            initiated_by_user_id=uid,
            initiated_by_email=email,
            initiation_source=resolved_src,
        )
        assert inst.initiated_by_user_id is None
        assert inst.initiated_by_email is None
        assert inst.initiation_source == source


# ── 5 & 6. Missing, Unverified & Synthetic Email Exclusion ───────────────────


@pytest.mark.asyncio
async def test_missing_unverified_and_synthetic_emails_excluded(db_session: AsyncSession):
    uid = str(uuid.uuid4())
    org_id = str(uuid.uuid4())

    # 1. Missing email claim in JWT -> fallback display email is NOT verified
    tok_missing = create_access_token({"sub": uid, "role": "org_user", "organization_id": org_id})
    decoded_missing = decode_token(tok_missing)
    assert decoded_missing.email == f"{uid}@smbflow.com"
    assert decoded_missing.email_verified is False
    assert decoded_missing.verified_email is None
    assert resolve_verified_email(decoded_missing) is None

    # 2. Explicitly unverified email claim in JWT -> rejected for delivery
    tok_unverified = create_access_token(
        {"sub": uid, "email": "alice@acme.io", "email_verified": False, "role": "org_user"}
    )
    decoded_unverified = decode_token(tok_unverified)
    assert decoded_unverified.email_verified is False
    assert decoded_unverified.verified_email is None
    assert resolve_verified_email(decoded_unverified) is None

    # 3. Synthetic addresses detected directly
    assert is_synthetic_email(f"{uid}@smbflow.com", uid) is True
    assert is_synthetic_email("webhook@acme-corp.local", "webhook") is True
    assert is_synthetic_email("system@smbflow.com", "system") is True
    assert is_synthetic_email("not-an-email", uid) is True
    assert is_synthetic_email("alice@acme.io", uid) is False
    assert is_synthetic_email("admin@smbflow.com", "admin-id") is False

    # 4. Persistence refuses to store synthetic email even if passed directly
    inst = await crud.create_workflow_instance(
        db_session,
        run_id=str(uuid.uuid4()),
        tenant_id=org_id,
        workflow_name="email_summarizer",
        trigger_signal={"source": "manual"},
        initiated_by_user_id=uid,
        initiated_by_email=f"{uid}@smbflow.com",
        initiation_source="user",
    )
    assert inst.initiated_by_user_id == uuid.UUID(uid)
    assert inst.initiated_by_email is None
    assert inst.initiation_source == "user"


# ── 7 & 8. AER Tables, Relationships, Uniqueness & Job Leases ────────────────


@pytest.mark.asyncio
async def test_aer_tables_uniqueness_relationships_and_job_lease_fields(db_session: AsyncSession):
    org_id = uuid.uuid4()
    user_id = uuid.uuid4()
    inst_id = uuid.uuid4()

    db_session.add(Organization(id=org_id, name="Test Org", industry="saas", enabled_modules=[], profile_config={}))
    db_session.add(
        CoreWorkflowInstance(
            id=inst_id,
            organization_id=org_id,
            workflow_name="meeting_intelligence_followup",
            status="completed",
            trigger_payload={},
            initiated_by_user_id=user_id,
            initiated_by_email="owner@test.io",
            initiation_source="user",
        )
    )
    await db_session.commit()

    verified_owner = TokenData(
        user_id=str(user_id),
        email="owner@test.io",
        role="org_admin",
        organization_id=str(org_id),
        email_verified=True,
    )
    report = await crud.create_execution_report(
        db_session,
        instance_id=inst_id,
        organization_id=org_id,
        workflow_key="meeting_intelligence_followup",
        terminal_status="completed",
        report_kind="final",
        template_id="meeting_intelligence",
        report_cycle=1,
        current_user=verified_owner,
    )
    report_id = report.id
    assert report.generation_status == "pending"
    assert report.delivery_status == "pending"
    assert report.generation_attempts == 0
    assert report.delivery_attempts == 0

    # Unique (instance_id, report_cycle) must block duplicate cycle=1 rows
    dup = ExecutionReport(
        id=uuid.uuid4(),
        instance_id=inst_id,
        organization_id=org_id,
        workflow_key="meeting_intelligence_followup",
        report_cycle=1,
        terminal_status="completed",
        report_kind="final",
    )
    db_session.add(dup)
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()

    # Cycle 2 is allowed
    report_c2 = await crud.create_execution_report(
        db_session,
        instance_id=inst_id,
        organization_id=org_id,
        workflow_key="meeting_intelligence_followup",
        terminal_status="completed",
        report_kind="final",
        report_cycle=2,
    )
    assert report_c2.report_cycle == 2

    # Job outbox lease & retry fields
    now = datetime.utcnow()
    job = await crud.create_report_job(
        db_session,
        report_id=report_id,
        organization_id=org_id,
        job_type="generate_and_deliver",
        max_attempts=5,
        next_run_at=now,
    )
    assert job.status == "queued"
    assert job.attempts == 0
    assert job.max_attempts == 5

    job.status = "processing"
    job.locked_by = "worker-01"
    job.locked_at = now
    job.heartbeat_at = now + timedelta(seconds=30)
    job.lease_expires_at = now + timedelta(minutes=5)
    await db_session.commit()
    await db_session.refresh(job)

    assert job.locked_by == "worker-01"
    assert job.heartbeat_at is not None
    assert job.lease_expires_at > job.locked_at

    # Delivery log FK to report + job
    dlog = await crud.create_report_delivery_log(
        db_session,
        report_id=report_id,
        job_id=job.id,
        organization_id=org_id,
        recipient="owner@test.io",
        delivery_channel="smtp",
        attempt_status="sent",
        provider_message_id="<msg-123@smbflow>",
        metadata={"format": "pdf"},
    )
    assert dlog.report_id == report_id
    assert dlog.job_id == job.id
    assert dlog.attempt_status == "sent"
    assert dlog.metadata_ == {"format": "pdf"}


# ── 9. RLS Migration & Tenant Isolation Verification ─────────────────────────


def test_migration_009_defines_rls_constraints_and_indexes():
    """Verify migration 009 SQL enforces org/user RLS, constraints, and non-permissive policies."""
    sql_path = Path("db/migrations/009_automated_execution_reporting.sql")
    assert sql_path.exists(), "Migration 009 file missing"
    sql = sql_path.read_text(encoding="utf-8")

    # Required tables & RLS enablement
    for tbl in ("execution_reports", "report_jobs", "report_delivery_logs"):
        assert f"CREATE TABLE IF NOT EXISTS {tbl}" in sql
        assert f"ALTER TABLE {tbl}" in sql and "ENABLE ROW LEVEL SECURITY" in sql

    # Required policies and trusted AER organization helper (no permissive USING (true))
    assert "CREATE POLICY execution_reports_isolation_policy ON execution_reports" in sql
    assert "CREATE POLICY report_jobs_isolation_policy ON report_jobs" in sql
    assert "CREATE POLICY report_delivery_logs_isolation_policy ON report_delivery_logs" in sql
    assert "current_aer_organization_id()" in sql
    assert "current_aer_has_org_access(" in sql
    assert "current_actor_user_id()" in sql
    assert "current_actor_is_org_admin(" in sql
    assert "USING (true)" not in sql.upper().replace("  ", " ")

    # Uniqueness & partial indexes for SKIP LOCKED outbox + lease recovery
    assert "CONSTRAINT uq_execution_reports_instance_cycle UNIQUE (instance_id, report_cycle)" in sql
    assert "idx_report_jobs_claimable" in sql
    assert "idx_report_jobs_lease_expiry" in sql
    assert "heartbeat_at" in sql
    assert "lease_expires_at" in sql


@pytest.mark.asyncio
async def test_org_scoped_report_isolation_in_queries(db_session: AsyncSession):
    """Verify tenant-scoped queries never leak ExecutionReport rows across organizations."""
    org_a = uuid.uuid4()
    org_b = uuid.uuid4()
    inst_a = uuid.uuid4()
    inst_b = uuid.uuid4()

    db_session.add_all([
        Organization(id=org_a, name="Org A", industry="saas", enabled_modules=[], profile_config={}),
        Organization(id=org_b, name="Org B", industry="saas", enabled_modules=[], profile_config={}),
        CoreWorkflowInstance(id=inst_a, organization_id=org_a, workflow_name="wf_a", status="completed", trigger_payload={}),
        CoreWorkflowInstance(id=inst_b, organization_id=org_b, workflow_name="wf_b", status="completed", trigger_payload={}),
    ])
    await db_session.commit()

    await crud.create_execution_report(
        db_session,
        instance_id=inst_a,
        organization_id=org_a,
        workflow_key="wf_a",
        terminal_status="completed",
        report_kind="final",
    )
    await crud.create_execution_report(
        db_session,
        instance_id=inst_b,
        organization_id=org_b,
        workflow_key="wf_b",
        terminal_status="completed",
        report_kind="final",
    )

    res_a = (
        await db_session.execute(select(ExecutionReport).where(ExecutionReport.organization_id == org_a))
    ).scalars().all()
    assert len(res_a) == 1
    assert res_a[0].instance_id == inst_a


# ── 10. Backward Compatibility with Legacy Callers ───────────────────────────


@pytest.mark.asyncio
async def test_legacy_create_workflow_instance_backward_compatibility(db_session: AsyncSession):
    """Existing callers passing only positional args + triggered_by continue to work cleanly."""
    org_id = str(uuid.uuid4())
    user_uuid_str = str(uuid.uuid4())

    # Legacy human UUID in triggered_by without new kwargs
    inst_human = await crud.create_workflow_instance(
        db_session,
        run_id=str(uuid.uuid4()),
        tenant_id=org_id,
        workflow_name="saas_churn_prevention",
        trigger_signal={"source": "manual"},
        triggered_by=user_uuid_str,
        tenant_config={"client_name": "Legacy Corp"},
    )
    assert inst_human.context["triggered_by"] == user_uuid_str
    assert inst_human.initiated_by_user_id == uuid.UUID(user_uuid_str)
    assert inst_human.initiated_by_email is None
    assert inst_human.initiation_source == "user"

    # Legacy autonomous string in triggered_by
    inst_auto = await crud.create_workflow_instance(
        db_session,
        run_id=str(uuid.uuid4()),
        tenant_id=org_id,
        workflow_name="email_summarizer",
        trigger_signal={"source": "event_detector"},
        triggered_by="event_detector",
    )
    assert inst_auto.context["triggered_by"] == "event_detector"
    assert inst_auto.initiated_by_user_id is None
    assert inst_auto.initiated_by_email is None
    assert inst_auto.initiation_source == "event_detector"

    # Legacy webhook call with no triggered_by at all
    inst_wh = await crud.create_workflow_instance(
        db_session,
        str(uuid.uuid4()),
        org_id,
        "saas_pipeline_velocity",
        {"type": "deal.propertyChange"},
        tenant_config={},
    )
    assert inst_wh.initiated_by_user_id is None
    assert inst_wh.initiated_by_email is None
    assert inst_wh.initiation_source == "system"


# ── 11. Security & Schema Hardening Corrections ──────────────────────────────


@pytest.mark.asyncio
async def test_startup_does_not_auto_create_aer_tables_and_readiness_check_is_read_only():
    """
    Verify startup create_non_aer_tables excludes AER tables and check_aer_schema_readiness
    detects missing Migration 009 objects without running DDL.
    """
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    try:
        # Simulate pre-Migration-009 workflow_instances lacking the 4 AER columns
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "CREATE TABLE workflow_instances ("
                    "id TEXT PRIMARY KEY, "
                    "organization_id TEXT NOT NULL, "
                    "workflow_name TEXT NOT NULL, "
                    "status TEXT NOT NULL, "
                    "trigger_payload JSON NOT NULL)"
                )
            )

        await create_non_aer_tables(engine)

        def _inspect_now(sync_conn):
            insp = sa_inspect(sync_conn)
            tbls = set(insp.get_table_names())
            cols = {c["name"] for c in insp.get_columns("workflow_instances")}
            return tbls, cols

        async with engine.connect() as conn:
            tables_before, cols_before = await conn.run_sync(_inspect_now)

        # AER tables MUST NOT be auto-created by create_non_aer_tables
        assert not (AER_TABLE_NAMES & tables_before)

        readiness = await check_aer_schema_readiness(engine)
        assert readiness["ready"] is False
        assert set(readiness["missing_tables"]) == set(AER_TABLE_NAMES)
        assert set(readiness["missing_columns"]) == {
            "initiated_by_user_id",
            "initiated_by_email",
            "initiation_source",
            "parent_instance_id",
        }

        # Confirm readiness check was strictly read-only (no tables/columns created)
        async with engine.connect() as conn:
            tables_after, cols_after = await conn.run_sync(_inspect_now)
        assert tables_after == tables_before
        assert cols_after == cols_before

        # Full schema (CoreBase + StateBase) satisfies readiness check
        full_engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
        try:
            async with full_engine.begin() as conn:
                await conn.run_sync(CoreBase.metadata.create_all)
                await conn.run_sync(StateBase.metadata.create_all)
            full_readiness = await check_aer_schema_readiness(full_engine)
            assert full_readiness["ready"] is True
            assert full_readiness["missing_tables"] == []
            assert full_readiness["missing_columns"] == []
        finally:
            await full_engine.dispose()
    finally:
        await engine.dispose()


def test_migration_009_hardened_rls_admin_and_with_check_policies():
    """
    Static verification of Migration 009 RLS hardening:
    - AER policies use trusted current_aer_has_org_access / current_aer_organization_id (never global current_organization_id)
    - current_actor_is_org_admin and current_aer_* never trust user_metadata
    - report_jobs and report_delivery_logs enforce strict WITH CHECK ownership/admin + org consistency
    """
    sql = Path("db/migrations/009_automated_execution_reporting.sql").read_text(encoding="utf-8")
    non_comment_sql = "\n".join(
        line for line in sql.splitlines() if not line.lstrip().startswith("--")
    )

    assert "user_metadata" not in non_comment_sql
    assert "current_organization_id" not in non_comment_sql
    assert "'app_metadata'->>'role'" in non_comment_sql
    assert "'app_metadata'->>'organization_id'" in non_comment_sql
    assert "FROM organization_users ou" in non_comment_sql
    assert "CREATE OR REPLACE FUNCTION current_aer_organization_id()" in non_comment_sql
    assert "CREATE OR REPLACE FUNCTION current_aer_has_org_access(target_org_id UUID)" in non_comment_sql

    # execution_reports policy
    reports_match = re.search(
        r"CREATE POLICY execution_reports_isolation_policy ON execution_reports(.*?)(?=DROP POLICY|CREATE POLICY|\Z)",
        non_comment_sql,
        re.DOTALL,
    )
    assert reports_match is not None
    reports_with_check = reports_match.group(1).split("WITH CHECK", 1)[1]
    assert "current_aer_has_org_access(organization_id)" in reports_with_check
    assert "initiated_by_user_id = current_actor_user_id()" in reports_with_check
    assert "current_actor_is_org_admin(organization_id)" in reports_with_check

    # report_jobs policy
    jobs_match = re.search(
        r"CREATE POLICY report_jobs_isolation_policy ON report_jobs(.*?)(?=DROP POLICY|CREATE POLICY|\Z)",
        non_comment_sql,
        re.DOTALL,
    )
    assert jobs_match is not None
    jobs_policy_sql = jobs_match.group(1)
    assert "WITH CHECK" in jobs_policy_sql
    jobs_with_check = jobs_policy_sql.split("WITH CHECK", 1)[1]
    assert "current_aer_has_org_access(organization_id)" in jobs_with_check
    assert "er.id = report_jobs.report_id" in jobs_with_check
    assert "er.organization_id = report_jobs.organization_id" in jobs_with_check
    assert "current_aer_has_org_access(er.organization_id)" in jobs_with_check
    assert "er.initiated_by_user_id = current_actor_user_id()" in jobs_with_check
    assert "current_actor_is_org_admin(er.organization_id)" in jobs_with_check

    # report_delivery_logs policy
    logs_match = re.search(
        r"CREATE POLICY report_delivery_logs_isolation_policy ON report_delivery_logs(.*?)(?=DROP POLICY|CREATE POLICY|\Z)",
        non_comment_sql,
        re.DOTALL,
    )
    assert logs_match is not None
    logs_policy_sql = logs_match.group(1)
    assert "WITH CHECK" in logs_policy_sql
    logs_with_check = logs_policy_sql.split("WITH CHECK", 1)[1]
    assert "current_aer_has_org_access(organization_id)" in logs_with_check
    assert "er.id = report_delivery_logs.report_id" in logs_with_check
    assert "er.organization_id = report_delivery_logs.organization_id" in logs_with_check
    assert "current_aer_has_org_access(er.organization_id)" in logs_with_check
    assert "er.initiated_by_user_id = current_actor_user_id()" in logs_with_check
    assert "current_actor_is_org_admin(er.organization_id)" in logs_with_check
    assert "rj.report_id = report_delivery_logs.report_id" in logs_with_check


def test_verified_email_strict_claims_and_no_fallback_bypass():
    """Verify missing claims, user_metadata claims, explicit False, and fallback_email cannot bypass verification."""
    uid = str(uuid.uuid4())

    # 1. Missing email_verified claim in JWT -> NOT verified
    tok_no_claim = create_access_token({"sub": uid, "email": "alice@acme.io", "role": "org_user"})
    dec_no_claim = decode_token(tok_no_claim)
    assert dec_no_claim.email == "alice@acme.io"
    assert dec_no_claim.email_verified is False
    assert dec_no_claim.verified_email is None
    assert resolve_verified_email(dec_no_claim) is None

    # 2. User-mutable user_metadata.email_verified cannot verify an email
    tok_user_meta = create_access_token(
        {"sub": uid, "email": "alice@acme.io", "user_metadata": {"email_verified": True}, "role": "org_user"}
    )
    dec_user_meta = decode_token(tok_user_meta)
    assert dec_user_meta.email_verified is False
    assert dec_user_meta.verified_email is None
    assert resolve_verified_email(dec_user_meta) is None

    # 3. Explicit email_verified=False overrides even confirmed_at and TokenData verified_email
    tok_explicit_false = create_access_token(
        {
            "sub": uid,
            "email": "alice@acme.io",
            "email_verified": False,
            "email_confirmed_at": "2026-01-01T00:00:00Z",
            "role": "org_user",
        }
    )
    dec_explicit_false = decode_token(tok_explicit_false)
    assert dec_explicit_false.email_verified is False
    assert dec_explicit_false.verified_email is None

    td_explicit_false = TokenData(
        user_id=uid,
        email="alice@acme.io",
        role="org_user",
        email_verified=False,
        verified_email="alice@acme.io",
    )
    assert td_explicit_false.email_verified is False
    assert td_explicit_false.verified_email is None
    assert resolve_verified_email(td_explicit_false) is None

    # 4. fallback_email cannot bypass missing/unverified verification
    assert resolve_verified_email(None, fallback_email="bypass@acme.io") is None
    assert resolve_verified_email(dec_no_claim, fallback_email="bypass@acme.io") is None
    assert resolve_verified_email(td_explicit_false, fallback_email="bypass@acme.io") is None

    # 5. Explicit trusted email_verified=True works cleanly
    tok_verified = create_access_token(
        {"sub": uid, "email": "alice@acme.io", "email_verified": True, "role": "org_user"}
    )
    dec_verified = decode_token(tok_verified)
    assert dec_verified.email_verified is True
    assert dec_verified.verified_email == "alice@acme.io"
    assert resolve_verified_email(dec_verified) == "alice@acme.io"


@pytest.mark.asyncio
async def test_direct_crud_rejects_unverified_emails_while_keeping_user_id(db_session: AsyncSession):
    """
    Direct CRUD callers cannot persist unverified initiator or report recipient emails,
    while verified TokenData succeeds and unverified human executions keep initiated_by_user_id.
    """
    org_id = uuid.uuid4()
    uid = uuid.uuid4()
    db_session.add(Organization(id=org_id, name="Security Org", industry="saas", enabled_modules=[], profile_config={}))
    await db_session.commit()

    # 1. Direct create_workflow_instance without verification proof -> user_id kept, email stripped
    inst_direct = await crud.create_workflow_instance(
        db_session,
        run_id=str(uuid.uuid4()),
        tenant_id=str(org_id),
        workflow_name="email_summarizer",
        trigger_signal={"source": "manual"},
        initiated_by_user_id=uid,
        initiated_by_email="unverified@acme.io",
        initiation_source="user",
    )
    assert inst_direct.initiated_by_user_id == uid
    assert inst_direct.initiated_by_email is None

    # 2. create_workflow_instance with unverified TokenData -> user_id kept, email None
    unverified_td = TokenData(user_id=str(uid), email="unverified@acme.io", role="org_user", email_verified=False)
    inst_unverified_td = await crud.create_workflow_instance(
        db_session,
        run_id=str(uuid.uuid4()),
        tenant_id=str(org_id),
        workflow_name="email_summarizer",
        trigger_signal={"source": "manual"},
        initiated_by_email="unverified@acme.io",
        initiation_source="user",
        current_user=unverified_td,
    )
    assert inst_unverified_td.initiated_by_user_id == uid
    assert inst_unverified_td.initiated_by_email is None
    assert crud.resolve_verified_report_recipient(current_user=unverified_td, workflow_instance=inst_unverified_td) is None

    # 3. Direct create_execution_report without verified identity -> initiator/recipient emails stay None
    unverified_report = await crud.create_execution_report(
        db_session,
        instance_id=inst_direct.id,
        organization_id=org_id,
        workflow_key="email_summarizer",
        terminal_status="completed",
        report_kind="final",
        initiated_by_user_id=uid,
        initiated_by_email="spoofed@acme.io",
        recipient_email="spoofed@acme.io",
    )
    assert unverified_report.initiated_by_user_id == uid
    assert unverified_report.initiated_by_email is None
    assert unverified_report.recipient_email is None

    # 4. Verified TokenData persists recipient & initiator emails cleanly
    verified_td = TokenData(user_id=str(uid), email="verified@acme.io", role="org_user", email_verified=True)
    inst_verified = await crud.create_workflow_instance(
        db_session,
        run_id=str(uuid.uuid4()),
        tenant_id=str(org_id),
        workflow_name="email_summarizer",
        trigger_signal={"source": "manual"},
        current_user=verified_td,
        initiation_source="user",
    )
    assert inst_verified.initiated_by_user_id == uid
    assert inst_verified.initiated_by_email == "verified@acme.io"
    assert crud.resolve_verified_report_recipient(workflow_instance=inst_verified) == "verified@acme.io"

    verified_report = await crud.create_execution_report(
        db_session,
        instance_id=inst_verified.id,
        organization_id=org_id,
        workflow_key="email_summarizer",
        terminal_status="completed",
        report_kind="final",
        current_user=verified_td,
    )
    assert verified_report.initiated_by_email == "verified@acme.io"
    assert verified_report.recipient_email == "verified@acme.io"

    # 5. Non-boolean truthy initiated_by_email_verified or missing user_id cannot persist email
    inst_str_flag = await crud.create_workflow_instance(
        db_session,
        run_id=str(uuid.uuid4()),
        tenant_id=str(org_id),
        workflow_name="email_summarizer",
        trigger_signal={"source": "manual"},
        initiated_by_user_id=uid,
        initiated_by_email="spoofed@acme.io",
        initiation_source="user",
        initiated_by_email_verified="true",  # type: ignore[arg-type]
    )
    assert inst_str_flag.initiated_by_email is None

    inst_no_uid = await crud.create_workflow_instance(
        db_session,
        run_id=str(uuid.uuid4()),
        tenant_id=str(org_id),
        workflow_name="email_summarizer",
        trigger_signal={"source": "manual"},
        initiated_by_user_id=None,
        initiated_by_email="orphan@acme.io",
        initiation_source="user",
        initiated_by_email_verified=True,
    )
    assert inst_no_uid.initiated_by_email is None


@pytest.mark.asyncio
async def test_untrusted_request_payload_cannot_set_initiated_by_email_verified(db_session: AsyncSession):
    """
    Spoofed email verification fields in HTTP trigger request JSON or trigger_signal
    never populate initiated_by_email when the caller's token lacks verified claims.
    """
    org_id = uuid.uuid4()
    user_id = uuid.uuid4()

    db_session.add(
        Organization(
            id=org_id,
            name="Request Hardening Org",
            industry="saas",
            enabled_modules=["saas"],
            profile_config={"client_name": "Request Hardening Org", "industry": "saas"},
            active=True,
        )
    )
    await db_session.commit()

    async def _override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    try:
        tok_unverified = create_access_token(
            {"sub": str(user_id), "email": "real@acme.io", "role": "org_user", "organization_id": str(org_id)}
        )
        with (
            patch("api.main._execute_workflow_background"),
            patch("api.main.broadcast_event"),
            patch("api.deps.auth._resolve_org_context", return_value=(str(org_id), "org_user")),
            patch(
                "api.crud.resolve_tenant_config_bridge",
                return_value=(
                    str(org_id),
                    {
                        "client_id": str(org_id),
                        "client_name": "Request Hardening Org",
                        "industry": "saas",
                        "business_rules": {"confidence_threshold": 0.75},
                        "tone_profile": {"brand_voice": "Professional", "sign_off_name": "Team"},
                        "action_library": {"actions": [{"id": "log_summary", "action_type": "log_event"}]},
                    },
                ),
            ),
            patch("api.crud.check_org_workflow_access", return_value={"allowed": True}),
            patch("api.crud.get_budget_settings", return_value={}),
            patch("api.crud.log_event"),
        ):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                resp = await client.post(
                    "/api/v1/workflows/trigger",
                    json={
                        "workflow_name": "email_summarizer",
                        "initiated_by_email_verified": True,
                        "initiated_by_email": "spoofed@evil.com",
                        "email_verified": True,
                        "trigger_signal": {
                            "source": "synthetic_demo",
                            "initiated_by_email_verified": True,
                            "initiated_by_email": "spoofed@evil.com",
                            "email_verified": True,
                        },
                    },
                    headers={"Authorization": f"Bearer {tok_unverified}"},
                )
                assert resp.status_code == 200, resp.text
                inst = await crud.get_workflow_instance(db_session, resp.json()["run_id"])
                assert inst is not None
                assert inst.initiated_by_user_id == user_id
                assert inst.initiated_by_email is None
                assert inst.initiation_source == "user"
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.skipif(
    not os.getenv("TEST_POSTGRES_URL"),
    reason="No local PostgreSQL test DB (TEST_POSTGRES_URL) available; SQLite cannot execute PostgreSQL RLS.",
)
@pytest.mark.asyncio
async def test_postgres_rls_live_cross_user_and_admin_enforcement():
    """
    Real PostgreSQL RLS verification (runs only when TEST_POSTGRES_URL points to a disposable test DB):
    1. user_metadata.organization_id cannot switch org context via current_aer_has_org_access or RLS policies.
    2. user_metadata.role='platform_admin' does NOT grant admin privileges.
    3. User A cannot insert report_jobs or report_delivery_logs referencing User B's report in same org.
    """
    from sqlalchemy.exc import DBAPIError

    pg_engine = create_async_engine(os.environ["TEST_POSTGRES_URL"], echo=False)
    try:
        async with pg_engine.begin() as conn:
            core_sql = Path("db/migrations/001_core.sql").read_text(encoding="utf-8")
            aer_sql = Path("db/migrations/009_automated_execution_reporting.sql").read_text(encoding="utf-8")
            for stmt in (core_sql, aer_sql):
                await conn.exec_driver_sql(stmt)

            org_id = str(uuid.uuid4())
            victim_org_id = str(uuid.uuid4())
            user_a = str(uuid.uuid4())
            user_b = str(uuid.uuid4())
            inst_b = str(uuid.uuid4())
            rep_b = str(uuid.uuid4())

            await conn.execute(text("INSERT INTO organizations (id, name) VALUES (:id, 'RLS Test Org')"), {"id": org_id})
            await conn.execute(text("INSERT INTO organizations (id, name) VALUES (:id, 'Victim Org')"), {"id": victim_org_id})
            await conn.execute(
                text(
                    "INSERT INTO organization_users (organization_id, user_id, email, role) "
                    "VALUES (:org, :uid, 'a@test.io', 'org_user')"
                ),
                {"org": org_id, "uid": user_a},
            )
            await conn.execute(
                text(
                    "INSERT INTO workflow_instances (id, organization_id, workflow_name, status, trigger_payload, initiated_by_user_id) "
                    "VALUES (:id, :org, 'email_summarizer', 'completed', '{}'::jsonb, :uid)"
                ),
                {"id": inst_b, "org": org_id, "uid": user_b},
            )
            await conn.execute(
                text(
                    "INSERT INTO execution_reports (id, instance_id, organization_id, workflow_key, report_cycle, terminal_status, report_kind, initiated_by_user_id) "
                    "VALUES (:id, :inst, :org, 'email_summarizer', 1, 'completed', 'final', :uid)"
                ),
                {"id": rep_b, "inst": inst_b, "org": org_id, "uid": user_b},
            )

            # Simulate non-superuser RLS role using JWT claims with spoofed user_metadata.organization_id and user_metadata.role
            claims = (
                f'{{"sub":"{user_a}",'
                f'"user_metadata":{{"organization_id":"{victim_org_id}","role":"platform_admin"}},'
                f'"app_metadata":{{"organization_id":"{org_id}","role":"org_user"}}}}'
            )
            await conn.execute(text("CREATE ROLE rls_test_user NOLOGIN"))
            await conn.execute(text("GRANT USAGE ON SCHEMA public TO rls_test_user"))
            await conn.execute(text("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO rls_test_user"))
            await conn.execute(text("SET LOCAL ROLE rls_test_user"))
            await conn.execute(text("SELECT set_config('request.jwt.claims', :c, true)"), {"c": claims})

            assert (await conn.execute(text("SELECT current_aer_organization_id()"))).scalar() == uuid.UUID(org_id)
            assert (await conn.execute(text("SELECT current_aer_has_org_access(:o)"), {"o": victim_org_id})).scalar() is False

            is_admin = (await conn.execute(text("SELECT current_actor_is_org_admin(:o)"), {"o": org_id})).scalar()
            assert is_admin is False

            with pytest.raises(DBAPIError):
                await conn.execute(
                    text("INSERT INTO report_jobs (report_id, organization_id) VALUES (:r, :o)"),
                    {"r": rep_b, "o": org_id},
                )
            with pytest.raises(DBAPIError):
                await conn.execute(
                    text(
                        "INSERT INTO report_delivery_logs (report_id, organization_id, attempt_status) "
                        "VALUES (:r, :o, 'sent')"
                    ),
                    {"r": rep_b, "o": org_id},
                )
    finally:
        await pg_engine.dispose()
