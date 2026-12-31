-- ============================================================================
-- MIGRATION 0006: data/control/automation.db (Memory Harvest)
-- ============================================================================

CREATE TABLE harvest_recipes (
    recipe_id     TEXT PRIMARY KEY,
    agent_id      TEXT NOT NULL,
    tool_name     TEXT NOT NULL,
    source        TEXT NOT NULL CHECK (source IN ('template', 'schema', 'minion')),
    spec_json     TEXT NOT NULL,
    interval_sec  INTEGER NOT NULL DEFAULT 1800 CHECK (interval_sec BETWEEN 300 AND 86400),
    volatility    TEXT NOT NULL DEFAULT 'slow' CHECK (volatility IN ('static', 'slow', 'fast')),
    wake_policy   TEXT NOT NULL DEFAULT 'wake' CHECK (wake_policy IN ('wake', 'skip_if_sleeping')),
    scope         TEXT NOT NULL DEFAULT 'user' CHECK (scope IN ('user', 'global')),
    owner_id      TEXT,
    enabled       INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    status        TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'disabled', 'unsweepable', 'auth_required')),
    fail_count    INTEGER NOT NULL DEFAULT 0,
    last_error    TEXT,
    schema_hash   TEXT NOT NULL DEFAULT '',
    last_run_at   TEXT,
    next_run_at   TEXT,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE (agent_id, tool_name)
);
CREATE INDEX idx_harvest_recipes_due ON harvest_recipes(enabled, status, next_run_at);
CREATE INDEX idx_harvest_recipes_agent ON harvest_recipes(agent_id);

CREATE TABLE harvest_items (
    recipe_id     TEXT NOT NULL REFERENCES harvest_recipes(recipe_id) ON DELETE CASCADE,
    item_key      TEXT NOT NULL,
    content_sha   TEXT NOT NULL,
    payload_json  TEXT NOT NULL,
    first_seen    TEXT NOT NULL,
    last_seen     TEXT NOT NULL,
    PRIMARY KEY (recipe_id, item_key)
);
CREATE INDEX idx_harvest_items_seen ON harvest_items(recipe_id, last_seen);

CREATE TABLE harvest_runs (
    run_id            TEXT PRIMARY KEY,
    trigger           TEXT NOT NULL CHECK (trigger IN ('schedule', 'manual', 'dry_run', 'admin')),
    started_at        TEXT NOT NULL,
    finished_at       TEXT,
    duration_ms       INTEGER,
    status            TEXT NOT NULL
        CHECK (status IN ('running', 'ok', 'no_delta', 'partial', 'failed', 'interrupted')),
    recipes           INTEGER NOT NULL DEFAULT 0,
    calls             INTEGER NOT NULL DEFAULT 0,
    workers_woken     INTEGER NOT NULL DEFAULT 0,
    items_seen        INTEGER NOT NULL DEFAULT 0,
    added             INTEGER NOT NULL DEFAULT 0,
    changed           INTEGER NOT NULL DEFAULT 0,
    removed           INTEGER NOT NULL DEFAULT 0,
    skipped_fast      INTEGER NOT NULL DEFAULT 0,
    clusters          INTEGER NOT NULL DEFAULT 0,
    minion_calls      INTEGER NOT NULL DEFAULT 0,
    entities_saved    INTEGER NOT NULL DEFAULT 0,
    facts_saved       INTEGER NOT NULL DEFAULT 0,
    conflicts         INTEGER NOT NULL DEFAULT 0,
    backlog_clusters  INTEGER NOT NULL DEFAULT 0,
    memory_decision   TEXT,
    error             TEXT
);
CREATE INDEX idx_harvest_runs_started ON harvest_runs(started_at DESC);
CREATE INDEX idx_harvest_runs_status ON harvest_runs(status, started_at DESC);

CREATE TABLE harvest_run_steps (
    run_id        TEXT NOT NULL REFERENCES harvest_runs(run_id) ON DELETE CASCADE,
    seq           INTEGER NOT NULL,
    parent_seq    INTEGER,
    stage         TEXT NOT NULL,
    recipe_id     TEXT,
    agent_id      TEXT,
    tool_name     TEXT,
    args_json     TEXT,
    status        TEXT NOT NULL
        CHECK (status IN ('ok', 'skipped', 'error', 'blocked', 'cached', 'conflict')),
    started_at    TEXT NOT NULL,
    duration_ms   INTEGER,
    counts_json   TEXT,
    sample_json   TEXT,
    error         TEXT,
    PRIMARY KEY (run_id, seq)
);
CREATE INDEX idx_harvest_steps_stage ON harvest_run_steps(run_id, stage);

CREATE TABLE harvest_settings (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);

INSERT OR IGNORE INTO harvest_settings(key, value) VALUES
    ('enabled', 'false'),
    ('paused_hours', '01:00-06:00'),
    ('max_pages', '15'),
    ('run_timeout_sec', '300'),
    ('fail_disable_after', '3'),
    ('telemetry_retention_days', '14'),
    ('telemetry_max_runs', '500'),
    ('telemetry_sample_bytes', '4096');
