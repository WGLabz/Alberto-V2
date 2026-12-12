-- ============================================================================
-- MIGRATION 0003: data/control/automation.db (Scouts & Scout Run History)
-- ============================================================================

CREATE TABLE scouts (
    id                        TEXT PRIMARY KEY,
    name                      TEXT NOT NULL UNIQUE,
    schedule_job_id           TEXT NOT NULL REFERENCES scheduled_jobs(id) ON DELETE CASCADE,
    target_integration_bot_id TEXT NOT NULL,
    fetch_prompt              TEXT NOT NULL DEFAULT '',
    diff_only                 INTEGER NOT NULL DEFAULT 1 CHECK (diff_only IN (0, 1)),
    quiet_hours_json          TEXT,
    last_payload_hash         TEXT,
    last_run_at               TEXT,
    last_run_status           TEXT,
    last_run_summary          TEXT,
    consecutive_failures      INTEGER NOT NULL DEFAULT 0 CHECK (consecutive_failures >= 0),
    enabled                   INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    owner_user_id             TEXT,
    visibility                TEXT NOT NULL DEFAULT 'shared'
        CHECK (visibility IN ('shared', 'adults', 'owner_only')),
    created_at                TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at                TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_scouts_schedule ON scouts(schedule_job_id);
CREATE INDEX idx_scouts_enabled ON scouts(enabled);

CREATE TABLE scout_runs (
    id                TEXT PRIMARY KEY,
    scout_id          TEXT NOT NULL REFERENCES scouts(id) ON DELETE CASCADE,
    started_at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    duration_ms       INTEGER NOT NULL DEFAULT 0 CHECK (duration_ms >= 0),
    status            TEXT NOT NULL CHECK (status IN ('ok', 'unchanged', 'error', 'dry_run')),
    diff_changed      INTEGER NOT NULL DEFAULT 1 CHECK (diff_changed IN (0, 1)),
    butler_notified   INTEGER NOT NULL DEFAULT 0 CHECK (butler_notified IN (0, 1)),
    memory_submitted  INTEGER NOT NULL DEFAULT 0 CHECK (memory_submitted IN (0, 1)),
    summary           TEXT NOT NULL DEFAULT '',
    error             TEXT
);
CREATE INDEX idx_scout_runs_scout_time ON scout_runs(scout_id, started_at DESC);
