-- ============================================================================
-- MIGRATION 0002: data/control/auth.db (Household Multi-User Accounts)
-- ============================================================================

CREATE TABLE users (
    id                      TEXT PRIMARY KEY,
    username                TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name            TEXT NOT NULL,
    password_hash           TEXT NOT NULL,
    role                    TEXT NOT NULL CHECK (role IN ('owner', 'adult', 'child')),
    is_active               INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_users_role_active ON users(role, is_active);

ALTER TABLE client_sessions ADD COLUMN user_id TEXT NOT NULL DEFAULT 'usr_primary';
CREATE INDEX idx_client_sessions_user ON client_sessions(user_id, revoked_at);
