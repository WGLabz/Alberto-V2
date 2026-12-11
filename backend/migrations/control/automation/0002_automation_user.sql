-- ============================================================================
-- MIGRATION 0002: data/control/automation.db (Person Ownership & Visibility)
-- ============================================================================

ALTER TABLE event_rules ADD COLUMN owner_user_id TEXT;
ALTER TABLE event_rules ADD COLUMN visibility TEXT NOT NULL DEFAULT 'shared'
    CHECK (visibility IN ('shared', 'adults', 'owner_only'));

ALTER TABLE scheduled_jobs ADD COLUMN owner_user_id TEXT;
ALTER TABLE scheduled_jobs ADD COLUMN visibility TEXT NOT NULL DEFAULT 'shared'
    CHECK (visibility IN ('shared', 'adults', 'owner_only'));

ALTER TABLE approvals ADD COLUMN owner_user_id TEXT;
ALTER TABLE approvals ADD COLUMN visibility TEXT NOT NULL DEFAULT 'adults'
    CHECK (visibility IN ('shared', 'adults', 'owner_only'));

ALTER TABLE uploaded_files ADD COLUMN owner_user_id TEXT;
ALTER TABLE uploaded_files ADD COLUMN visibility TEXT NOT NULL DEFAULT 'shared'
    CHECK (visibility IN ('shared', 'adults', 'owner_only'));
