-- Alberto v2 Control Plane: clock.db (Alarms, Timers & Reminders)
-- Strictly separated from automation.db (scheduled workflows & Scouts).

CREATE TABLE IF NOT EXISTS clock_items (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('alarm', 'timer', 'reminder')),
    title TEXT NOT NULL,
    spoken_message TEXT NOT NULL DEFAULT '',
    schedule_kind TEXT NOT NULL CHECK (schedule_kind IN ('once', 'cron')),
    run_at TEXT,
    cron_expr TEXT,
    timezone TEXT NOT NULL DEFAULT 'Asia/Kolkata',
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'paused', 'completed', 'cancelled')),
    next_run_at TEXT,
    last_run_at TEXT,
    owner_user_id TEXT NOT NULL DEFAULT 'usr_primary',
    visibility TEXT NOT NULL DEFAULT 'shared'
        CHECK (visibility IN ('shared', 'adults', 'owner_only')),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_clock_due ON clock_items(status, next_run_at);
CREATE INDEX IF NOT EXISTS idx_clock_kind ON clock_items(kind, status);
