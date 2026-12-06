-- ============================================================================
-- FILE 4: data/control/automation.db (Runtime Schedules, Rules, Approvals & Uploads)
-- ============================================================================

CREATE TABLE event_rules (
    id                      TEXT PRIMARY KEY,
    name                    TEXT NOT NULL,
    integration_instance_id TEXT,
    source                  TEXT NOT NULL CHECK (source IN ('home_assistant', 'mqtt', 'webhook')),
    match_json              TEXT NOT NULL,
    action_mode             TEXT NOT NULL CHECK (action_mode IN ('deterministic_notify', 'dispatch_agent')),
    target_agent_id         TEXT,
    prompt_template         TEXT,
    debounce_sec            INTEGER NOT NULL DEFAULT 30 CHECK (debounce_sec >= 0),
    quiet_hours_json        TEXT,
    enabled                 INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    updated_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_event_rules_source ON event_rules(source, enabled);

CREATE TABLE scheduled_jobs (
    id                      TEXT PRIMARY KEY,
    title                   TEXT NOT NULL,
    schedule_kind           TEXT NOT NULL CHECK (schedule_kind IN ('once', 'cron')),
    run_at                  TEXT,
    cron_expr               TEXT,
    timezone                TEXT NOT NULL DEFAULT 'UTC',
    action_mode             TEXT NOT NULL CHECK (action_mode IN ('deterministic_notify', 'dispatch_agent')),
    target_agent_id         TEXT,
    prompt_or_message       TEXT NOT NULL,
    created_by              TEXT NOT NULL CHECK (created_by IN ('owner', 'master')),
    status                  TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'paused', 'completed', 'cancelled')),
    next_run_at             TEXT,
    last_run_at             TEXT,
    created_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_scheduled_jobs_due ON scheduled_jobs(status, next_run_at);

CREATE TABLE approvals (
    id                      TEXT PRIMARY KEY,
    request_id              TEXT NOT NULL,
    agent_id                TEXT NOT NULL,
    thread_id               TEXT NOT NULL,
    a2a_task_id             TEXT NOT NULL,
    manifest_version        INTEGER,
    tool_name               TEXT NOT NULL,
    tool_args_json          TEXT NOT NULL,
    tool_args_hash          TEXT NOT NULL,
    reason                  TEXT,
    status                  TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'denied', 'expired', 'schema_changed')),
    decided_by              TEXT,
    expires_at              TEXT NOT NULL,
    created_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    resolved_at             TEXT
);
CREATE INDEX idx_approvals_pending ON approvals(status, expires_at);
CREATE INDEX idx_approvals_agent ON approvals(agent_id, status);

CREATE TABLE uploaded_files (
    id                      TEXT PRIMARY KEY,
    filename                TEXT NOT NULL,
    mime_type               TEXT NOT NULL,
    byte_size               INTEGER NOT NULL CHECK (byte_size >= 0),
    sha256                  TEXT NOT NULL,
    storage_rel_path        TEXT NOT NULL,
    purpose                 TEXT NOT NULL CHECK (purpose IN ('chat_attachment', 'memory_import')),
    expires_at              TEXT,
    created_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_uploaded_files_expiry ON uploaded_files(expires_at);
