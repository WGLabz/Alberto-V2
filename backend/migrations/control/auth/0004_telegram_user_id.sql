-- ============================================================================
-- MIGRATION 0004: data/control/auth.db (Telegram User Mapping)
-- ============================================================================

ALTER TABLE users ADD COLUMN telegram_user_id TEXT NOT NULL DEFAULT '';
CREATE INDEX idx_users_telegram ON users(telegram_user_id);
