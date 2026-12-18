-- =============================================================================
-- Migration 010: AER Execution Finalization Marker & Reconciliation Index
-- =============================================================================
-- Adds a durable `finalized_at` timestamp to `workflow_instances` so AER
-- reconciliation sweeps can distinguish:
--   1. Terminal status committed while post-loop finalization (final
--      AgentRunRecords, cost-gap reconciliation, evidence, usage) is still
--      in progress (`finalized_at IS NULL`), vs.
--   2. Execution fully finalized and eligible for durable report enqueuing
--      (`finalized_at IS NOT NULL`).
--
-- State transitions:
--   - pending / running / suspended          -> finalized_at IS NULL
--   - runner post-loop finalization complete -> status IN (completed, failed, stopped), finalized_at = now()
--   - stop_workflow with no active runner    -> status = 'stopped', finalized_at = now()
--   - stop_workflow with active runner       -> status = 'stopped', finalized_at = NULL until runner finishes (or startup crash recovery sets finalized_at = now())
--   - startup interrupted/crashed recovery   -> status preserved or 'failed' (if 'running'), finalized_at = now()
-- =============================================================================

ALTER TABLE workflow_instances
    ADD COLUMN IF NOT EXISTS finalized_at TIMESTAMPTZ NULL;

CREATE INDEX IF NOT EXISTS idx_workflow_instances_terminal_finalized
    ON workflow_instances (status, finalized_at)
    WHERE status IN ('completed', 'failed', 'stopped');
