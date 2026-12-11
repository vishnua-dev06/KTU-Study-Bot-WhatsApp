-- 001_initial_schema.sql
-- Initial PostgreSQL schema for KTU Study Bot (WhatsApp-only edition)

CREATE TABLE IF NOT EXISTS platform_users (
    id BIGSERIAL PRIMARY KEY,
    platform_user_id TEXT UNIQUE NOT NULL,
    display_name TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    last_seen_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS resource_categories (
    code TEXT PRIMARY KEY,
    display_name TEXT NOT NULL
);

INSERT INTO resource_categories (code, display_name) VALUES
    ('notes', 'Notes'),
    ('pyq', 'Previous Year Questions'),
    ('model', 'Model Papers'),
    ('video', 'Videos')
ON CONFLICT (code) DO NOTHING;

CREATE TABLE IF NOT EXISTS resources (
    id BIGSERIAL PRIMARY KEY,
    category TEXT NOT NULL REFERENCES resource_categories(code),
    year TEXT NOT NULL,
    branch TEXT NOT NULL,
    semester TEXT NOT NULL,
    subject TEXT NOT NULL,
    storage_path TEXT,
    file_name TEXT,
    mime_type TEXT,
    file_size BIGINT,
    file_sha256 TEXT,
    video_url TEXT,
    uploaded_by TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

ALTER TABLE resources ADD COLUMN IF NOT EXISTS storage_path TEXT;
ALTER TABLE resources ADD COLUMN IF NOT EXISTS file_name TEXT;
ALTER TABLE resources ADD COLUMN IF NOT EXISTS mime_type TEXT;
ALTER TABLE resources ADD COLUMN IF NOT EXISTS file_size BIGINT;
ALTER TABLE resources ADD COLUMN IF NOT EXISTS file_sha256 TEXT;
ALTER TABLE resources ADD COLUMN IF NOT EXISTS video_url TEXT;
ALTER TABLE resources ADD COLUMN IF NOT EXISTS uploaded_by TEXT;

CREATE INDEX IF NOT EXISTS resources_lookup_idx
    ON resources(category, year, branch, semester, subject);

CREATE UNIQUE INDEX IF NOT EXISTS resources_unique_file_idx
    ON resources(category, year, branch, semester, subject, file_sha256)
    WHERE file_sha256 IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS resources_unique_video_idx
    ON resources(category, year, branch, semester, subject, video_url)
    WHERE video_url IS NOT NULL;

CREATE TABLE IF NOT EXISTS resource_requests (
    id BIGSERIAL PRIMARY KEY,
    platform_user_id TEXT NOT NULL,
    category TEXT NOT NULL,
    year TEXT NOT NULL,
    branch TEXT NOT NULL,
    semester TEXT NOT NULL,
    subject TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    created_at TIMESTAMPTZ DEFAULT NOW()
);

ALTER TABLE resource_requests ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'open';

CREATE INDEX IF NOT EXISTS resource_requests_subject_idx
    ON resource_requests(subject, status);

CREATE TABLE IF NOT EXISTS conversations (
    platform_user_id TEXT PRIMARY KEY,
    state JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS processed_messages (
    message_id TEXT PRIMARY KEY,
    platform_user_id TEXT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS processed_messages_created_idx
    ON processed_messages(created_at);

CREATE TABLE IF NOT EXISTS admin_users (
    phone_number TEXT PRIMARY KEY,
    display_name TEXT,
    added_by TEXT,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id BIGSERIAL PRIMARY KEY,
    actor_id TEXT NOT NULL,
    action TEXT NOT NULL,
    target_type TEXT,
    target_id TEXT,
    details JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS audit_logs_created_idx
    ON audit_logs(created_at DESC);
