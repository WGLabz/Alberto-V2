-- ============================================================================
-- MIGRATION 0005: data/control/automation.db (Attention Hub Persistent Briefings)
-- ============================================================================

CREATE TABLE attention_items (
    id              TEXT PRIMARY KEY,
    source_type     TEXT NOT NULL CHECK (source_type IN ('scout', 'schedule', 'agent', 'system')),
    source_id       TEXT NOT NULL,
    source_name     TEXT NOT NULL,
    title           TEXT NOT NULL,
    summary         TEXT NOT NULL,
    details_md      TEXT NOT NULL DEFAULT '',
    details_html    TEXT NOT NULL DEFAULT '',
    severity        TEXT NOT NULL DEFAULT 'info' CHECK (severity IN ('info', 'warning', 'urgent')),
    status          TEXT NOT NULL DEFAULT 'unread' CHECK (status IN ('unread', 'read', 'archived')),
    pinned          INTEGER NOT NULL DEFAULT 0 CHECK (pinned IN (0, 1)),
    owner_user_id   TEXT,
    visibility      TEXT NOT NULL DEFAULT 'shared'
        CHECK (visibility IN ('shared', 'adults', 'owner_only')),
    metadata_json   TEXT NOT NULL DEFAULT '{}',
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    read_at         TEXT
);
CREATE INDEX idx_attention_status_time ON attention_items(status, pinned DESC, created_at DESC);
CREATE INDEX idx_attention_source_time ON attention_items(source_id, created_at DESC);
