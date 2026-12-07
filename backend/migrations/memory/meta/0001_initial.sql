-- ============================================================================
-- MEMORY OPS 1: data/memory/ops/memory_meta.db (Authoritative Metadata & Tombstones)
-- ============================================================================

CREATE TABLE type_registry (
    kind                TEXT NOT NULL CHECK (kind IN ('entity_type', 'predicate')),
    name                TEXT NOT NULL,
    description         TEXT NOT NULL DEFAULT '',
    cardinality_mode    TEXT NOT NULL DEFAULT 'multi_active'
                        CHECK (cardinality_mode IN ('single_active', 'multi_active')),
    schema_json         TEXT NOT NULL DEFAULT '{}',
    status              TEXT NOT NULL DEFAULT 'active'
                        CHECK (status IN ('active', 'proposed', 'deprecated')),
    version             INTEGER NOT NULL DEFAULT 1,
    created_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    PRIMARY KEY (kind, name)
);

CREATE TABLE document_sync_state (
    doc_id              TEXT PRIMARY KEY,
    rel_path            TEXT NOT NULL UNIQUE,
    scope               TEXT NOT NULL CHECK (scope IN ('global', 'user', 'project', 'agent_private')),
    owner_id            TEXT NOT NULL,
    content_hash        TEXT NOT NULL,
    version             INTEGER NOT NULL DEFAULT 1,
    sync_status         TEXT NOT NULL DEFAULT 'synced'
                        CHECK (sync_status IN ('synced', 'pending', 'conflict', 'parse_error', 'secret_quarantined')),
    last_synced_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_doc_sync_scope ON document_sync_state(scope, owner_id);

CREATE TABLE deletion_tombstones (
    tombstone_id        TEXT PRIMARY KEY,
    target_id           TEXT NOT NULL,
    target_kind         TEXT NOT NULL CHECK (target_kind IN ('fact', 'entity', 'document', 'scope')),
    content_fingerprint TEXT NOT NULL DEFAULT '',
    scope               TEXT NOT NULL,
    owner_id            TEXT NOT NULL,
    deleted_by          TEXT NOT NULL DEFAULT 'owner',
    deleted_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    backends_purged_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX idx_tombstones_target ON deletion_tombstones(target_id);
CREATE INDEX idx_tombstones_fingerprint ON deletion_tombstones(content_fingerprint);

CREATE TABLE index_generations (
    generation_id       TEXT PRIMARY KEY,
    collection_name     TEXT NOT NULL UNIQUE,
    embedding_model     TEXT NOT NULL,
    embedding_dimensions INTEGER NOT NULL,
    status              TEXT NOT NULL CHECK (status IN ('building', 'active', 'retired')),
    vector_count        INTEGER NOT NULL DEFAULT 0,
    created_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    activated_at        TEXT
);

CREATE TABLE retention_policies (
    record_class        TEXT PRIMARY KEY,
    retention_days      INTEGER NOT NULL CHECK (retention_days >= 0),
    updated_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
