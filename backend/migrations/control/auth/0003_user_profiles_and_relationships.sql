-- ============================================================================
-- MIGRATION 0003: data/control/auth.db (Curated Profiles & Relationships)
-- ============================================================================

ALTER TABLE users ADD COLUMN email TEXT NOT NULL DEFAULT '';
ALTER TABLE users ADD COLUMN dob TEXT NOT NULL DEFAULT '';
ALTER TABLE users ADD COLUMN relationship_label TEXT NOT NULL DEFAULT '';
ALTER TABLE users ADD COLUMN school_or_work TEXT NOT NULL DEFAULT '';
ALTER TABLE users ADD COLUMN notes TEXT NOT NULL DEFAULT '';
ALTER TABLE users ADD COLUMN avatar_color TEXT NOT NULL DEFAULT '#38bdf8';

CREATE TABLE user_relationships (
    id                      TEXT PRIMARY KEY,
    user_id                 TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    related_user_id         TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    relation_type           TEXT NOT NULL,
    created_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE(user_id, related_user_id, relation_type)
);
CREATE INDEX idx_user_relationships_user ON user_relationships(user_id);
CREATE INDEX idx_user_relationships_related ON user_relationships(related_user_id);
