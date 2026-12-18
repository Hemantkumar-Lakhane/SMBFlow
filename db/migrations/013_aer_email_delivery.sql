-- =============================================================================
-- Migration 013: AER Asynchronous Email Delivery & Outbox Lease Fencing
-- =============================================================================
-- Extends `report_jobs` and `report_delivery_logs` for Phase 7 durable SMTP
-- delivery without modifying Migrations 009, 010, 011, or 012:
--   report_jobs:
--     - owner_token     (unique per-claim ownership token for fenced updates/heartbeats)
--     - idempotency_key (deterministic `{report_id}:{job_type}` delivery key)
--     - message_id      (stable RFC-5322 Message-ID reused across retries)
--     - started_at      (TIMESTAMPTZ when processing first started)
--     - completed_at    (TIMESTAMPTZ when delivery reached a terminal state)
--     - UNIQUE(report_id, job_type) preventing duplicate delivery jobs per report
--     - CHECK constraint over valid job lifecycle statuses
--   report_delivery_logs:
--     - attempt_number, worker_id, owner_token, error_category,
--       smtp_response_code, completed_at
-- =============================================================================

ALTER TABLE report_jobs
    ADD COLUMN IF NOT EXISTS owner_token     VARCHAR(128) NULL,
    ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR(255) NULL,
    ADD COLUMN IF NOT EXISTS message_id      VARCHAR(255) NULL,
    ADD COLUMN IF NOT EXISTS started_at      TIMESTAMPTZ  NULL,
    ADD COLUMN IF NOT EXISTS completed_at    TIMESTAMPTZ  NULL;

UPDATE report_jobs
SET idempotency_key = report_id::text || ':' || job_type
WHERE idempotency_key IS NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'uq_report_jobs_report_job_type'
          AND conrelid = 'report_jobs'::regclass
    ) THEN
        ALTER TABLE report_jobs
            ADD CONSTRAINT uq_report_jobs_report_job_type
            UNIQUE (report_id, job_type);
    END IF;
END $$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'chk_report_jobs_status'
          AND conrelid = 'report_jobs'::regclass
    ) THEN
        ALTER TABLE report_jobs
            ADD CONSTRAINT chk_report_jobs_status
            CHECK (status IN (
                'queued',
                'processing',
                'retry_scheduled',
                'completed',
                'failed',
                'suppressed',
                'cancelled'
            ));
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_report_jobs_owner_token
    ON report_jobs(id, owner_token);

CREATE INDEX IF NOT EXISTS idx_report_jobs_idempotency_key
    ON report_jobs(idempotency_key);

ALTER TABLE report_delivery_logs
    ADD COLUMN IF NOT EXISTS attempt_number     INTEGER      NOT NULL DEFAULT 1,
    ADD COLUMN IF NOT EXISTS worker_id          VARCHAR(120) NULL,
    ADD COLUMN IF NOT EXISTS owner_token        VARCHAR(128) NULL,
    ADD COLUMN IF NOT EXISTS error_category     VARCHAR(100) NULL,
    ADD COLUMN IF NOT EXISTS smtp_response_code INTEGER      NULL,
    ADD COLUMN IF NOT EXISTS completed_at       TIMESTAMPTZ  NULL;

CREATE INDEX IF NOT EXISTS idx_report_delivery_logs_status
    ON report_delivery_logs(attempt_status, attempted_at DESC);
