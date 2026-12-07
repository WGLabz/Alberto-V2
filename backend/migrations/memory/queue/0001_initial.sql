-- ============================================================================
-- MEMORY OPS 2: data/memory/ops/memory_queue.db (Transient Durable Saga Outbox)
-- ============================================================================

CREATE TABLE memory_jobs (
    job_id              TEXT PRIMARY KEY,
    job_type            TEXT NOT NULL CHECK (job_type IN (
                            'capture_event', 'reconcile_markdown', 'reconcile_deleted_doc',
                            'update_memory', 'delete_memory', 'rebuild_vectors', 'retention_sweep'
                        )),
    idempotency_key     TEXT NOT NULL UNIQUE,
    ordering_key        TEXT NOT NULL,
    priority            INTEGER NOT NULL DEFAULT 50,
    status              TEXT NOT NULL DEFAULT 'queued' CHECK (status IN (
                            'queued', 'in_progress', 'retry_scheduled',
                            'completed', 'completed_noop', 'poison'
                        )),
    payload_json        TEXT NOT NULL,
    extract_step        TEXT NOT NULL DEFAULT 'pending',
    markdown_step       TEXT NOT NULL DEFAULT 'pending',
    graph_step          TEXT NOT NULL DEFAULT 'pending',
    vector_step         TEXT NOT NULL DEFAULT 'pending',
    extracted_plan_json TEXT,
    attempt_count       INTEGER NOT NULL DEFAULT 0,
    max_attempts        INTEGER NOT NULL DEFAULT 5,
    next_run_at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    lease_owner         TEXT,
    lease_expires_at    TEXT,
    last_error          TEXT,
    created_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_jobs_runnable ON memory_jobs(status, priority ASC, next_run_at ASC);
CREATE INDEX idx_jobs_ordering ON memory_jobs(ordering_key, created_at ASC);
