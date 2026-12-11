-- ============================================================================
-- MIGRATION 0002: data/bots/<id>/sessions.db (Person Attribution)
-- ============================================================================

ALTER TABLE sessions ADD COLUMN user_id TEXT NOT NULL DEFAULT 'usr_primary';
CREATE INDEX idx_sessions_user ON sessions(user_id, updated_at DESC);
