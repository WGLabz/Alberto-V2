-- Self-learning loop (reflect, ruminate, meditate): settings and owner-gated proposals.
CREATE TABLE IF NOT EXISTS learning_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

INSERT OR IGNORE INTO learning_settings(key, value) VALUES ('enabled', 'true');
INSERT OR IGNORE INTO learning_settings(key, value) VALUES ('last_learning_date', '');
INSERT OR IGNORE INTO learning_settings(key, value) VALUES ('last_run_at', '');
INSERT OR IGNORE INTO learning_settings(key, value) VALUES ('last_run_summary', '');
INSERT OR IGNORE INTO learning_settings(key, value) VALUES ('last_error', '');

CREATE TABLE IF NOT EXISTS learning_proposals (
    id TEXT PRIMARY KEY,
    dedup_key TEXT NOT NULL,
    source TEXT NOT NULL CHECK (source IN ('reflect', 'ruminate', 'meditate')),
    target_kind TEXT NOT NULL CHECK (
        target_kind IN (
            'bot_prompt',
            'bot_skills',
            'bot_soul',
            'person_personality',
            'structural_gap',
            'memory_prune'
        )
    ),
    target_id TEXT,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    evidence_count INTEGER NOT NULL DEFAULT 1,
    evidence_quotes_json TEXT NOT NULL DEFAULT '[]',
    proposed_diff TEXT,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (
        status IN ('pending', 'approved', 'dismissed', 'applied')
    ),
    scope TEXT NOT NULL DEFAULT 'household',
    owner_user_id TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    resolved_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_learning_proposals_status_target
    ON learning_proposals(status, target_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_learning_proposals_dedup_pending
    ON learning_proposals(dedup_key, scope, status);
