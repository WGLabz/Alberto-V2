-- ============================================================================
-- MIGRATION 0003: data/control/registry.db (Memory Harvest per-tool opt-in)
-- ============================================================================

ALTER TABLE agent_tool_permissions
    ADD COLUMN harvest_enabled INTEGER NOT NULL DEFAULT 1 CHECK (harvest_enabled IN (0, 1));
