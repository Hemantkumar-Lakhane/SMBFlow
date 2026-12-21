CREATE TABLE IF NOT EXISTS campaign_video_jobs (
    id UUID PRIMARY KEY,
    organization_id UUID NOT NULL,
    instance_id UUID NOT NULL,
    post_id VARCHAR(255) NOT NULL,
    video_format VARCHAR(16) NOT NULL,
    requested_by_email VARCHAR(255) NOT NULL,
    status VARCHAR(24) NOT NULL DEFAULT 'queued',
    progress_percent INTEGER NOT NULL DEFAULT 0,
    video_id VARCHAR(32) NOT NULL UNIQUE,
    object_key TEXT,
    error TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    lease_expires_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS ix_campaign_video_jobs_org ON campaign_video_jobs (organization_id);
CREATE INDEX IF NOT EXISTS ix_campaign_video_jobs_instance ON campaign_video_jobs (instance_id);
CREATE INDEX IF NOT EXISTS ix_campaign_video_jobs_status ON campaign_video_jobs (status);
CREATE INDEX IF NOT EXISTS ix_campaign_video_jobs_lease ON campaign_video_jobs (lease_expires_at);

CREATE TABLE IF NOT EXISTS user_notifications (
    id UUID PRIMARY KEY,
    organization_id UUID NOT NULL,
    user_email VARCHAR(255) NOT NULL,
    notification_type VARCHAR(64) NOT NULL DEFAULT 'system',
    title VARCHAR(255) NOT NULL,
    message TEXT NOT NULL,
    meta JSONB NOT NULL DEFAULT '{}'::jsonb,
    read BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS ix_user_notifications_org ON user_notifications (organization_id);
CREATE INDEX IF NOT EXISTS ix_user_notifications_email ON user_notifications (user_email);
CREATE INDEX IF NOT EXISTS ix_user_notifications_created ON user_notifications (created_at);

