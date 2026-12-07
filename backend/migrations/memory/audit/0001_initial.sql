-- ============================================================================
-- MEMORY OPS 3: data/memory/ops/memory_audit.db (Append-Only Rotatable Audit Log)
-- ============================================================================

CREATE TABLE operation_journal (
    op_id               INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id              TEXT,
    op_type             TEXT NOT NULL,
    target_id           TEXT NOT NULL,
    scope               TEXT NOT NULL,
    owner_id            TEXT NOT NULL,
    actor               TEXT NOT NULL,
    before_hash         TEXT,
    after_hash          TEXT,
    metadata_json       TEXT NOT NULL DEFAULT '{}',
    created_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_op_journal_target ON operation_journal(target_id, created_at DESC);
