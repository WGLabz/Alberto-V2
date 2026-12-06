-- ============================================================================
-- FILE 3: data/control/auth.db (chmod 0600 — Owner Auth & Device Sessions)
-- ============================================================================

CREATE TABLE system_settings (
    key                     TEXT PRIMARY KEY,
    value_json              TEXT NOT NULL,
    updated_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE client_sessions (
    id                      TEXT PRIMARY KEY,
    device_name             TEXT NOT NULL,
    platform                TEXT NOT NULL CHECK (platform IN ('web', 'ios', 'android', 'cli')),
    refresh_token_hash      TEXT NOT NULL UNIQUE,
    last_seen_at            TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    expires_at              TEXT NOT NULL,
    revoked_at              TEXT,
    created_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_client_sessions_active ON client_sessions(revoked_at, expires_at);
