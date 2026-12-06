-- ============================================================================
-- FILE 6: data/control/audit_logs.db (Append-Only Telemetry — Monthly Rotatable)
-- ============================================================================

CREATE TABLE activity_log (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id              TEXT,
    source                  TEXT NOT NULL,
    from_agent_id           TEXT,
    to_agent_id             TEXT,
    event_type              TEXT NOT NULL,
    summary                 TEXT NOT NULL,
    metadata_json           TEXT NOT NULL DEFAULT '{}',
    tokens_in               INTEGER DEFAULT 0,
    tokens_out              INTEGER DEFAULT 0,
    estimated_cost_usd      REAL DEFAULT 0.0,
    duration_ms             INTEGER,
    created_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_activity_created ON activity_log(created_at DESC);
CREATE INDEX idx_activity_request ON activity_log(request_id);
