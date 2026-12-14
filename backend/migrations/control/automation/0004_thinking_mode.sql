-- ============================================================================
-- MIGRATION 0004: data/control/automation.db (BKL-05 Thinking Mode & Multi-Bot Scouts)
-- ============================================================================

ALTER TABLE scouts
    ADD COLUMN thinking_mode TEXT NOT NULL DEFAULT 'fast'
    CHECK (thinking_mode IN ('fast', 'butler', 'deep'));

ALTER TABLE scouts
    ADD COLUMN target_bot_ids_json TEXT NOT NULL DEFAULT '[]';

ALTER TABLE scheduled_jobs
    ADD COLUMN thinking_mode TEXT NOT NULL DEFAULT 'fast'
    CHECK (thinking_mode IN ('fast', 'butler', 'deep'));
