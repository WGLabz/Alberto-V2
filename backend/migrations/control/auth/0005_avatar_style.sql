-- ============================================================================
-- MIGRATION 0005: data/control/auth.db (Resident Avatar Style: neutral/male/female)
-- ============================================================================

ALTER TABLE users ADD COLUMN avatar_style TEXT NOT NULL DEFAULT 'neutral';
