-- =============================================================================
-- Migration 012: AER Document Rendering, Ownership Leases & Secure Artifacts
-- =============================================================================
-- Extends `execution_reports` with Phase 6 rendering metadata & atomic fencing:
--   - rendering_status          (`pending | rendering | completed | partial | failed`)
--   - rendered_formats          (JSONB array of formats currently stored & valid)
--   - rendering_error           (sanitized error text; never exposes secrets or OS paths)
--   - rendered_at               (TIMESTAMPTZ timestamp of latest completed/partial render)
--   - rendering_owner_token     (unique claim token preventing concurrent overwrites/stale writes)
--   - rendering_started_at      (TIMESTAMPTZ when current/latest render claim started)
--   - rendering_lease_expires_at(TIMESTAMPTZ lease expiry enabling crash recovery)
--
-- Leaves Migrations 009, 010, and 011 untouched; preserves existing RLS policies
-- on `execution_reports` and `(instance_id, report_cycle)` uniqueness.
-- =============================================================================

ALTER TABLE execution_reports
    ADD COLUMN IF NOT EXISTS rendering_status           VARCHAR(50)  NOT NULL DEFAULT 'pending',
    ADD COLUMN IF NOT EXISTS rendered_formats           JSONB        NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS rendering_error            TEXT         NULL,
    ADD COLUMN IF NOT EXISTS rendered_at                TIMESTAMPTZ  NULL,
    ADD COLUMN IF NOT EXISTS rendering_owner_token      VARCHAR(128) NULL,
    ADD COLUMN IF NOT EXISTS rendering_started_at       TIMESTAMPTZ  NULL,
    ADD COLUMN IF NOT EXISTS rendering_lease_expires_at TIMESTAMPTZ  NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'chk_execution_reports_rendering_status'
          AND conrelid = 'execution_reports'::regclass
    ) THEN
        ALTER TABLE execution_reports
            ADD CONSTRAINT chk_execution_reports_rendering_status
            CHECK (rendering_status IN ('pending', 'rendering', 'completed', 'partial', 'failed'));
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_execution_reports_rendering_status
    ON execution_reports(rendering_status);

CREATE INDEX IF NOT EXISTS idx_execution_reports_rendering_lease
    ON execution_reports(rendering_status, rendering_lease_expires_at);
