-- =============================================================================
-- Migration 009: Automated Execution Reporting (AER) — Schema & Initiator Identity
-- Adds initiator & lineage columns to workflow_instances and creates:
--   - execution_reports
--   - report_jobs (durable PostgreSQL outbox with lease renewal)
--   - report_delivery_logs
-- Includes indexes, uniqueness constraints, and organization/user-scoped RLS.
-- =============================================================================

-- -----------------------------------------------------------------------------
-- 1. Workflow Instance Initiator & Fork Lineage Fields
-- -----------------------------------------------------------------------------
ALTER TABLE workflow_instances
    ADD COLUMN IF NOT EXISTS initiated_by_user_id UUID NULL,
    ADD COLUMN IF NOT EXISTS initiated_by_email   VARCHAR(255) NULL,
    ADD COLUMN IF NOT EXISTS initiation_source    VARCHAR(50) NOT NULL DEFAULT 'system',
    ADD COLUMN IF NOT EXISTS parent_instance_id   UUID NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'fk_workflow_instances_parent_instance'
          AND conrelid = 'workflow_instances'::regclass
    ) THEN
        ALTER TABLE workflow_instances
            ADD CONSTRAINT fk_workflow_instances_parent_instance
            FOREIGN KEY (parent_instance_id)
            REFERENCES workflow_instances(id)
            ON DELETE SET NULL;
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_workflow_instances_initiated_by_user
    ON workflow_instances(initiated_by_user_id);

CREATE INDEX IF NOT EXISTS idx_workflow_instances_initiation_source
    ON workflow_instances(initiation_source);

CREATE INDEX IF NOT EXISTS idx_workflow_instances_parent_instance
    ON workflow_instances(parent_instance_id);

-- -----------------------------------------------------------------------------
-- 2. Execution Reports Metadata & Status Table
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS execution_reports (
    id                   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    instance_id          UUID NOT NULL REFERENCES workflow_instances(id) ON DELETE CASCADE,
    organization_id      UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    workflow_key         VARCHAR(255) NOT NULL,
    report_cycle         INTEGER NOT NULL DEFAULT 1,
    terminal_status      VARCHAR(50) NOT NULL,
    report_kind          VARCHAR(50) NOT NULL,
    template_id          VARCHAR(100) NOT NULL DEFAULT 'generic',
    initiated_by_user_id UUID NULL,
    initiated_by_email   VARCHAR(255) NULL,
    recipient_email      VARCHAR(255) NULL,
    generation_status    VARCHAR(50) NOT NULL DEFAULT 'pending',
    delivery_status      VARCHAR(50) NOT NULL DEFAULT 'pending',
    generation_attempts  INTEGER NOT NULL DEFAULT 0,
    delivery_attempts    INTEGER NOT NULL DEFAULT 0,
    last_error           TEXT NULL,
    artifacts            JSONB NOT NULL DEFAULT '{}'::jsonb,
    summary_json         JSONB NOT NULL DEFAULT '{}'::jsonb,
    epi_artifact_path    VARCHAR(500) NULL,
    generated_at         TIMESTAMPTZ NULL,
    delivered_at         TIMESTAMPTZ NULL,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_execution_reports_instance_cycle UNIQUE (instance_id, report_cycle)
);

CREATE INDEX IF NOT EXISTS idx_execution_reports_org
    ON execution_reports(organization_id);

CREATE INDEX IF NOT EXISTS idx_execution_reports_instance
    ON execution_reports(instance_id);

CREATE INDEX IF NOT EXISTS idx_execution_reports_initiator
    ON execution_reports(initiated_by_user_id);

CREATE INDEX IF NOT EXISTS idx_execution_reports_gen_status
    ON execution_reports(generation_status);

CREATE INDEX IF NOT EXISTS idx_execution_reports_del_status
    ON execution_reports(delivery_status);

CREATE INDEX IF NOT EXISTS idx_execution_reports_org_created
    ON execution_reports(organization_id, created_at DESC);

-- -----------------------------------------------------------------------------
-- 3. Durable PostgreSQL Outbox Table: report_jobs
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS report_jobs (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    report_id        UUID NOT NULL REFERENCES execution_reports(id) ON DELETE CASCADE,
    organization_id  UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    job_type         VARCHAR(50) NOT NULL DEFAULT 'generate_and_deliver',
    status           VARCHAR(50) NOT NULL DEFAULT 'queued',
    attempts         INTEGER NOT NULL DEFAULT 0,
    max_attempts     INTEGER NOT NULL DEFAULT 5,
    next_run_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    locked_by        VARCHAR(120) NULL,
    locked_at        TIMESTAMPTZ NULL,
    heartbeat_at     TIMESTAMPTZ NULL,
    lease_expires_at TIMESTAMPTZ NULL,
    last_error       TEXT NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_report_jobs_claimable
    ON report_jobs(next_run_at, status)
    WHERE status IN ('queued', 'retry_scheduled');

CREATE INDEX IF NOT EXISTS idx_report_jobs_lease_expiry
    ON report_jobs(lease_expires_at)
    WHERE status = 'processing';

CREATE INDEX IF NOT EXISTS idx_report_jobs_status_next_run
    ON report_jobs(status, next_run_at);

CREATE INDEX IF NOT EXISTS idx_report_jobs_report
    ON report_jobs(report_id);

CREATE INDEX IF NOT EXISTS idx_report_jobs_org
    ON report_jobs(organization_id);

-- -----------------------------------------------------------------------------
-- 4. Delivery Audit Log Table: report_delivery_logs
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS report_delivery_logs (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    report_id           UUID NOT NULL REFERENCES execution_reports(id) ON DELETE CASCADE,
    job_id              UUID NULL REFERENCES report_jobs(id) ON DELETE SET NULL,
    organization_id     UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    recipient           VARCHAR(255) NULL,
    delivery_channel    VARCHAR(50) NOT NULL DEFAULT 'smtp',
    attempt_status      VARCHAR(50) NOT NULL,
    error_details       TEXT NULL,
    provider_message_id VARCHAR(255) NULL,
    attempted_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    metadata            JSONB NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX IF NOT EXISTS idx_report_delivery_logs_report
    ON report_delivery_logs(report_id);

CREATE INDEX IF NOT EXISTS idx_report_delivery_logs_job
    ON report_delivery_logs(job_id);

CREATE INDEX IF NOT EXISTS idx_report_delivery_logs_org
    ON report_delivery_logs(organization_id);

CREATE INDEX IF NOT EXISTS idx_report_delivery_logs_attempted
    ON report_delivery_logs(attempted_at DESC);

-- -----------------------------------------------------------------------------
-- 5. Row-Level Security (RLS) Helpers & Tenant/User Isolation Policies
-- -----------------------------------------------------------------------------
-- SECURITY NOTE: Pre-existing current_organization_id() in db/migrations/001_core.sql
-- inspects user-editable user_metadata->>'organization_id' ahead of app_metadata.
-- Rather than mutating 001_core.sql and altering unrelated platform tables, all
-- AER policies below use dedicated trusted helpers (current_aer_organization_id
-- and current_aer_has_org_access) that strictly ignore user_metadata and verify
-- authoritative organization_users membership or server-managed app_metadata claims.
CREATE OR REPLACE FUNCTION current_actor_user_id() RETURNS UUID AS $$
DECLARE
    raw_sub TEXT;
BEGIN
    raw_sub := NULLIF(current_setting('request.jwt.claims', true)::json->>'sub', '');
    IF raw_sub IS NULL THEN
        RETURN NULL;
    END IF;
    RETURN raw_sub::UUID;
EXCEPTION WHEN OTHERS THEN
    RETURN NULL;
END;
$$ LANGUAGE plpgsql STABLE;

CREATE OR REPLACE FUNCTION current_aer_organization_id() RETURNS UUID AS $$
DECLARE
    actor_uid     UUID;
    app_org_raw   TEXT;
    app_org_id    UUID;
    jwt_role      TEXT;
    member_org_id UUID;
BEGIN
    actor_uid := current_actor_user_id();
    IF actor_uid IS NULL THEN
        RETURN NULL;
    END IF;

    -- Read ONLY server-managed app_metadata claims; never trust user_metadata.
    app_org_raw := NULLIF(
        current_setting('request.jwt.claims', true)::json->'app_metadata'->>'organization_id',
        ''
    );
    jwt_role := COALESCE(
        NULLIF(current_setting('request.jwt.claims', true)::json->'app_metadata'->>'role', ''),
        ''
    );

    IF app_org_raw IS NOT NULL THEN
        app_org_id := app_org_raw::UUID;
        IF jwt_role IN ('platform_admin', 'super_admin') OR EXISTS (
            SELECT 1
            FROM organization_users ou
            WHERE ou.organization_id = app_org_id
              AND ou.user_id = actor_uid
        ) THEN
            RETURN app_org_id;
        END IF;
        RETURN NULL;
    END IF;

    -- Fallback: deterministic lookup from authoritative membership table.
    SELECT ou.organization_id
    INTO member_org_id
    FROM organization_users ou
    WHERE ou.user_id = actor_uid
    ORDER BY ou.created_at ASC, ou.organization_id ASC
    LIMIT 1;

    RETURN member_org_id;
EXCEPTION WHEN OTHERS THEN
    RETURN NULL;
END;
$$ LANGUAGE plpgsql STABLE;

CREATE OR REPLACE FUNCTION current_aer_has_org_access(target_org_id UUID) RETURNS BOOLEAN AS $$
DECLARE
    actor_uid   UUID;
    app_org_raw TEXT;
    app_org_id  UUID;
    jwt_role    TEXT;
BEGIN
    actor_uid := current_actor_user_id();
    IF actor_uid IS NULL OR target_org_id IS NULL THEN
        RETURN FALSE;
    END IF;

    -- Read ONLY server-managed app_metadata claims; never trust user_metadata.
    app_org_raw := NULLIF(
        current_setting('request.jwt.claims', true)::json->'app_metadata'->>'organization_id',
        ''
    );
    jwt_role := COALESCE(
        NULLIF(current_setting('request.jwt.claims', true)::json->'app_metadata'->>'role', ''),
        ''
    );

    IF app_org_raw IS NOT NULL THEN
        app_org_id := app_org_raw::UUID;
        IF app_org_id <> target_org_id THEN
            RETURN FALSE;
        END IF;
        IF jwt_role IN ('platform_admin', 'super_admin') THEN
            RETURN TRUE;
        END IF;
    ELSIF jwt_role IN ('platform_admin', 'super_admin') THEN
        RETURN TRUE;
    END IF;

    RETURN EXISTS (
        SELECT 1
        FROM organization_users ou
        WHERE ou.organization_id = target_org_id
          AND ou.user_id = actor_uid
    );
EXCEPTION WHEN OTHERS THEN
    RETURN FALSE;
END;
$$ LANGUAGE plpgsql STABLE;

CREATE OR REPLACE FUNCTION current_actor_is_org_admin(target_org_id UUID) RETURNS BOOLEAN AS $$
DECLARE
    actor_uid UUID;
    jwt_role  TEXT;
BEGIN
    actor_uid := current_actor_user_id();
    IF actor_uid IS NULL OR target_org_id IS NULL THEN
        RETURN FALSE;
    END IF;

    -- Only read server-managed app_metadata; never trust user-editable user_metadata.
    jwt_role := COALESCE(
        NULLIF(current_setting('request.jwt.claims', true)::json->'app_metadata'->>'role', ''),
        ''
    );
    IF jwt_role IN ('platform_admin', 'super_admin') THEN
        RETURN TRUE;
    END IF;

    RETURN EXISTS (
        SELECT 1
        FROM organization_users ou
        WHERE ou.organization_id = target_org_id
          AND ou.user_id = actor_uid
          AND ou.role IN ('org_admin', 'platform_admin', 'super_admin')
    );
EXCEPTION WHEN OTHERS THEN
    RETURN FALSE;
END;
$$ LANGUAGE plpgsql STABLE;

ALTER TABLE execution_reports    ENABLE ROW LEVEL SECURITY;
ALTER TABLE report_jobs          ENABLE ROW LEVEL SECURITY;
ALTER TABLE report_delivery_logs ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS execution_reports_isolation_policy ON execution_reports;
CREATE POLICY execution_reports_isolation_policy ON execution_reports
    FOR ALL
    USING (
        current_aer_has_org_access(organization_id)
        AND (
            initiated_by_user_id = current_actor_user_id()
            OR current_actor_is_org_admin(organization_id)
        )
    )
    WITH CHECK (
        current_aer_has_org_access(organization_id)
        AND (
            initiated_by_user_id = current_actor_user_id()
            OR current_actor_is_org_admin(organization_id)
        )
    );

DROP POLICY IF EXISTS report_jobs_isolation_policy ON report_jobs;
CREATE POLICY report_jobs_isolation_policy ON report_jobs
    FOR ALL
    USING (
        current_aer_has_org_access(organization_id)
        AND EXISTS (
            SELECT 1
            FROM execution_reports er
            WHERE er.id = report_jobs.report_id
              AND er.organization_id = report_jobs.organization_id
              AND current_aer_has_org_access(er.organization_id)
              AND (
                  er.initiated_by_user_id = current_actor_user_id()
                  OR current_actor_is_org_admin(er.organization_id)
              )
        )
    )
    WITH CHECK (
        current_aer_has_org_access(organization_id)
        AND EXISTS (
            SELECT 1
            FROM execution_reports er
            WHERE er.id = report_jobs.report_id
              AND er.organization_id = report_jobs.organization_id
              AND current_aer_has_org_access(er.organization_id)
              AND (
                  er.initiated_by_user_id = current_actor_user_id()
                  OR current_actor_is_org_admin(er.organization_id)
              )
        )
    );

DROP POLICY IF EXISTS report_delivery_logs_isolation_policy ON report_delivery_logs;
CREATE POLICY report_delivery_logs_isolation_policy ON report_delivery_logs
    FOR ALL
    USING (
        current_aer_has_org_access(organization_id)
        AND EXISTS (
            SELECT 1
            FROM execution_reports er
            WHERE er.id = report_delivery_logs.report_id
              AND er.organization_id = report_delivery_logs.organization_id
              AND current_aer_has_org_access(er.organization_id)
              AND (
                  er.initiated_by_user_id = current_actor_user_id()
                  OR current_actor_is_org_admin(er.organization_id)
              )
        )
        AND (
            report_delivery_logs.job_id IS NULL
            OR EXISTS (
                SELECT 1
                FROM report_jobs rj
                WHERE rj.id = report_delivery_logs.job_id
                  AND rj.report_id = report_delivery_logs.report_id
                  AND rj.organization_id = report_delivery_logs.organization_id
            )
        )
    )
    WITH CHECK (
        current_aer_has_org_access(organization_id)
        AND EXISTS (
            SELECT 1
            FROM execution_reports er
            WHERE er.id = report_delivery_logs.report_id
              AND er.organization_id = report_delivery_logs.organization_id
              AND current_aer_has_org_access(er.organization_id)
              AND (
                  er.initiated_by_user_id = current_actor_user_id()
                  OR current_actor_is_org_admin(er.organization_id)
              )
        )
        AND (
            report_delivery_logs.job_id IS NULL
            OR EXISTS (
                SELECT 1
                FROM report_jobs rj
                WHERE rj.id = report_delivery_logs.job_id
                  AND rj.report_id = report_delivery_logs.report_id
                  AND rj.organization_id = report_delivery_logs.organization_id
            )
        )
    );
