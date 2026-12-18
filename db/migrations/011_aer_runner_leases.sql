-- =============================================================================
-- Migration 011: Multi-Worker Execution Runner Leases (AER Startup Recovery)
-- =============================================================================
-- Distinguishes genuinely active workflow executions running in another live
-- API worker from abandoned `status='running'` executions left behind by a
-- crashed process during `run_startup_aer_recovery()`, without modifying
-- Migration 009/010 or using arbitrary wall-clock age heuristics.
-- =============================================================================

CREATE TABLE IF NOT EXISTS workflow_runner_leases (
    instance_id      UUID PRIMARY KEY REFERENCES workflow_instances(id) ON DELETE CASCADE,
    worker_id        VARCHAR(120) NOT NULL,
    acquired_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    heartbeat_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    lease_expires_at TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_workflow_runner_leases_expiry
    ON workflow_runner_leases (lease_expires_at);

CREATE INDEX IF NOT EXISTS idx_workflow_runner_leases_worker
    ON workflow_runner_leases (worker_id);

ALTER TABLE workflow_runner_leases ENABLE ROW LEVEL SECURITY;

-- Internal backend/service_role execution lease table only: allow only service_role
-- (PostgreSQL table owners / service_role bypass or satisfy this policy; client JWTs cannot access).
DROP POLICY IF EXISTS workflow_runner_leases_service_only ON workflow_runner_leases;
CREATE POLICY workflow_runner_leases_service_only ON workflow_runner_leases
    FOR ALL
    USING (current_setting('role', true) = 'service_role')
    WITH CHECK (current_setting('role', true) = 'service_role');
