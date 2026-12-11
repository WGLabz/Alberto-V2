-- ============================================================================
-- MIGRATION 0002: data/control/registry.db (Person Ownership & Visibility)
-- ============================================================================

ALTER TABLE integration_instances ADD COLUMN owner_user_id TEXT;
ALTER TABLE integration_instances ADD COLUMN visibility TEXT NOT NULL DEFAULT 'shared'
    CHECK (visibility IN ('shared', 'adults', 'owner_only'));

ALTER TABLE agents ADD COLUMN owner_user_id TEXT;
ALTER TABLE agents ADD COLUMN visibility TEXT NOT NULL DEFAULT 'shared'
    CHECK (visibility IN ('shared', 'adults', 'owner_only'));

CREATE INDEX idx_integrations_owner_vis ON integration_instances(owner_user_id, visibility);
CREATE INDEX idx_agents_owner_vis ON agents(owner_user_id, visibility);
