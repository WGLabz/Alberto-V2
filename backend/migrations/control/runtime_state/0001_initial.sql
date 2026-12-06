-- ============================================================================
-- FILE 5: data/control/runtime_state.db (Ephemeral Worker Heartbeats — Never Backed Up)
-- ============================================================================

CREATE TABLE worker_instances (
    agent_id                TEXT PRIMARY KEY,
    worker_instance_id      TEXT NOT NULL,
    pid                     INTEGER,
    port                    INTEGER UNIQUE,
    loaded_runtime_version  INTEGER NOT NULL,
    loaded_prompt_version   INTEGER,
    loaded_manifest_version INTEGER,
    status                  TEXT NOT NULL CHECK (status IN ('starting', 'online', 'working', 'input_required', 'degraded', 'stopping', 'offline', 'crashed')),
    restart_count           INTEGER NOT NULL DEFAULT 0,
    last_heartbeat_at       TEXT,
    last_error              TEXT,
    started_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
