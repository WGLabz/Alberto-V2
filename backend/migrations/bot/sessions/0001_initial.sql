-- ============================================================================
-- PER-BOT: data/bots/<id>/sessions.db (Conversations, Messages & Usage Ledger)
-- ============================================================================

CREATE TABLE sessions (
    id                      TEXT PRIMARY KEY,
    title                   TEXT NOT NULL DEFAULT '',
    status                  TEXT NOT NULL DEFAULT 'idle' CHECK (status IN ('idle', 'running', 'input_required', 'completed', 'failed', 'canceled', 'interrupted_by_restart')),
    last_a2a_task_id        TEXT,
    unread_count            INTEGER NOT NULL DEFAULT 0 CHECK (unread_count >= 0),
    created_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_sessions_updated ON sessions(updated_at DESC);

CREATE TABLE messages (
    id                      TEXT PRIMARY KEY,
    session_id              TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    role                    TEXT NOT NULL CHECK (role IN ('user', 'assistant', 'tool', 'system')),
    content                 TEXT NOT NULL DEFAULT '',
    attachments_json        TEXT NOT NULL DEFAULT '[]',
    tool_calls_json         TEXT,
    a2a_task_id             TEXT,
    status                  TEXT NOT NULL DEFAULT 'completed' CHECK (status IN ('streaming', 'completed', 'failed', 'canceled', 'interrupted_by_restart')),
    created_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_messages_session_id ON messages(session_id, id ASC);

CREATE TABLE usage_ledger (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id              TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    message_id              TEXT REFERENCES messages(id) ON DELETE SET NULL,
    llm_endpoint_id         TEXT NOT NULL,
    model_name              TEXT NOT NULL,
    input_tokens            INTEGER NOT NULL DEFAULT 0,
    output_tokens           INTEGER NOT NULL DEFAULT 0,
    total_tokens            INTEGER NOT NULL DEFAULT 0,
    ttft_ms                 INTEGER,
    tokens_per_sec          REAL,
    duration_ms             INTEGER,
    estimated_cost_usd      REAL NOT NULL DEFAULT 0.0,
    created_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_usage_ledger_session ON usage_ledger(session_id, created_at DESC);
