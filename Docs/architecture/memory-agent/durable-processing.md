# Memory Agent — Durable Processing, Consistency & Crash Recovery

**Authoritative Scope:** Domain-partitioned SQLite WAL operational databases (`memory_meta.db`, `memory_queue.db`, `memory_audit.db`), consistency across SQLite + LadybugDB + Chroma + Markdown without distributed 2PC, idempotency keys, per-backend step tracking, retry/backoff, poison-job quarantine, and startup self-repair.
**Related Documents:** [README.md](./README.md), [capture-and-reconciliation.md](./capture-and-reconciliation.md), [backup-and-recovery.md](./backup-and-recovery.md)

---

## 1. Consistency Reality: No Distributed Two-Phase Commit (2PC)

LadybugDB, Chroma `PersistentClient`, SQLite (`ops/{memory_meta,memory_queue,memory_audit}.db`), and OS Markdown files are four distinct storage engines. Pretending a single ACID transaction spans all four causes subtle data corruption on `SIGKILL`, power loss, or disk-full errors.

**Architectural Solution — Persistent Saga / Outbox Across 3 Small Purpose-Scoped SQLite Files:**
To keep embedded SQLite files tiny and prevent transient job churn or append-only audit logs from bloating authoritative metadata, `/data/memory/ops/` splits into three focused WAL databases:
- **`memory_meta.db` (`< 5 MB`, Critical Backup):** Authoritative low-churn metadata — `type_registry`, `document_sync_state`, `deletion_tombstones`, `index_generations`.
- **`memory_queue.db` (Transient Outbox):** High-churn saga queue — `memory_jobs` (completed rows pruned every 7–30 days without touching `memory_meta.db`).
- **`memory_audit.db` (Append-Only Audit, Rotatable):** `operation_journal` (rotatable/archivable as `memory_audit_YYYY_MM.db` with zero `VACUUM` stalls).

1. **`memory_queue.db` is the single coordination outbox.** Every asynchronous or multi-store mutation writes a durable `memory_jobs` record **first**.
2. **Strict Single-Writer Discipline:** Inside `memory-agent`, one dedicated async `DurableJobProcessor` task owns mutations across SQLite, LadybugDB, Markdown, and Chroma sequentially (with batching for embeddings), while concurrent read requests execute lock-free/read-parallel connections. Zero multi-process `SQLITE_BUSY` or LadybugDB file-lock contention can occur.
3. **Every Backend Step Is Deterministically Idempotent:** Re-running a partially completed job after a crash converges to the exact same state without duplicating `Entity`s, `Fact`s, Markdown headers, or Chroma vectors.

---

## 2. Partitioned SQLite Schemas (`/data/memory/ops/*.db`)

Configured at connection open with `PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL; PRAGMA foreign_keys=ON; PRAGMA busy_timeout=5000;` (`PRAGMA synchronous=FULL` used specifically on `deletion_tombstones` commits in `memory_meta.db`):

```sql
-- ============================================================================
-- FILE 1: /data/memory/ops/memory_queue.db (Transient Durable Outbox)
-- ============================================================================
CREATE TABLE memory_jobs (
    job_id              TEXT PRIMARY KEY,              -- 'job_<ulid>'
    job_type            TEXT NOT NULL CHECK (job_type IN (
                            'capture_event', 'reconcile_markdown', 'reconcile_deleted_doc',
                            'update_memory', 'delete_memory', 'rebuild_vectors', 'retention_sweep'
                        )),
    idempotency_key     TEXT NOT NULL UNIQUE,          -- e.g. 'capture:<request_id>' or 'md:<doc_id>:<sha256>'
    ordering_key        TEXT NOT NULL,                 -- e.g. 'scope:project:butler-v2' or 'doc:<doc_id>' (FIFO per key!)
    priority            INTEGER NOT NULL DEFAULT 50,   -- 10=delete/correction, 50=capture/reconcile, 90=maintenance
    status              TEXT NOT NULL DEFAULT 'queued' CHECK (status IN (
                            'queued', 'in_progress', 'retry_scheduled', 'completed', 'completed_noop', 'poison'
                        )),
    payload_json        TEXT NOT NULL,                 -- Secret-scrubbed input + deterministic target IDs once assigned
    -- Per-backend step state machine ('pending' | 'done' | 'not_applicable' | 'failed')
    extract_step        TEXT NOT NULL DEFAULT 'pending',
    markdown_step       TEXT NOT NULL DEFAULT 'pending',
    graph_step          TEXT NOT NULL DEFAULT 'pending',
    vector_step         TEXT NOT NULL DEFAULT 'pending',
    extracted_plan_json TEXT,                          -- Persisted deterministic plan (pre-assigned ent_*/fct_* IDs!)
    attempt_count       INTEGER NOT NULL DEFAULT 0,
    max_attempts        INTEGER NOT NULL DEFAULT 5,
    next_run_at         TEXT NOT NULL,
    lease_owner         TEXT,
    lease_expires_at    TEXT,
    last_error          TEXT,
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL
);

CREATE INDEX idx_jobs_runnable ON memory_jobs(status, priority ASC, next_run_at ASC);
CREATE INDEX idx_jobs_ordering ON memory_jobs(ordering_key, created_at ASC);

-- ============================================================================
-- FILE 2: /data/memory/ops/memory_audit.db (Append-Only Rotatable Audit Log)
-- ============================================================================
CREATE TABLE operation_journal (
    op_id               INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id              TEXT,                          -- logical correlation ID to memory_queue.db
    op_type             TEXT NOT NULL,                 -- 'fact_inserted', 'fact_superseded', 'fact_retracted', 'entity_merged', 'doc_synced', 'record_deleted', 'secret_blocked'
    target_id           TEXT NOT NULL,                 -- 'fct_*', 'ent_*', 'doc_*', 'tmb_*'
    scope               TEXT NOT NULL,
    owner_id            TEXT NOT NULL,
    actor               TEXT NOT NULL,                 -- 'master', 'user:usr_primary', 'watcher', 'retention'
    before_hash         TEXT,
    after_hash          TEXT,
    metadata_json       TEXT NOT NULL DEFAULT '{}',    -- Never contains raw deleted text or secrets
    created_at          TEXT NOT NULL
);
CREATE INDEX idx_op_journal_target ON operation_journal(target_id, created_at DESC);
```

---

## 3. Idempotency & Partial-Write Recovery Mechanics

### The Critical Trick: Pre-Assign ULIDs Before Touching Authoritative Stores
Suppose `extract_step` calls the LLM to extract facts, writes to LadybugDB, and `SIGKILL` hits **before** Chroma updates. If recovery re-ran the LLM extraction from scratch, it would burn tokens and generate *different* `fct_<ulid>` IDs, duplicating facts in LadybugDB!

**How `DurableJobProcessor` Prevents This:**
1. **`extract_step`:** Runs LLM extraction + entity resolution once, assigns deterministic `ent_<ulid>` and `fct_<ulid>` IDs inside **`extracted_plan_json`**, commits `extract_step = 'done'` to `memory_queue.db`!
2. **`markdown_step`:** Applies atomic temp-file + `fsync` + `os.replace` using `extracted_plan_json` (skipping if `document_sync_state` already shows `content_hash`), commits `markdown_step = 'done'`.
3. **`graph_step`:** Executes Cypher `MERGE (f:Fact {id: $preassigned_fct_id}) SET ...` inside a LadybugDB transaction using the exact IDs from `extracted_plan_json`, commits `graph_step = 'done'`. Re-running `MERGE` on the same `fct_id` is 100% idempotent!
4. **`vector_step`:** Calls Chroma `collection.upsert(ids=["vec_fct_<id>", ...], ...)` (native idempotent upsert by deterministic `vec_id`), commits `vector_step = 'done'` and `status = 'completed'`.

### Diagram 6 — Durable Job Processing & Crash Recovery State Machine

```mermaid
stateDiagram-v2
    [*] --> queued: Enqueue (idempotency_key verified)
    queued --> in_progress: Single-Writer Claims Job (FIFO per ordering_key)

    state in_progress {
        [*] --> step_extract
        step_extract --> step_markdown: Save extracted_plan_json (ULIDs locked)
        step_markdown --> step_graph: Atomic .md write + sync hash saved
        step_graph --> step_vector: LadybugDB MERGE committed
        step_vector --> [*]: Chroma upsert committed
    }

    in_progress --> completed: All applicable steps = 'done'
    in_progress --> completed_noop: Nothing durable to store
    in_progress --> retry_scheduled: Transient error (LLM / Embedding timeout / IO lock)
    retry_scheduled --> in_progress: Backoff elapsed (attempt < max_attempts)
    in_progress --> poison: Validation bug or attempt >= max_attempts

    note right of in_progress
      On Process Crash / SIGKILL:
      Boot recovery resets stale 'in_progress'
      jobs back to runnable and resumes at the
      FIRST step != 'done' using saved ULIDs!
    end note
```

---

## 4. Ordering, Retries, Backoff & Poison Queue

1. **Per-Key Causal Ordering (`ordering_key`):**
   - Two rapid edits to the same Markdown file (`ordering_key = "doc:doc_01..."`) or sequential facts in the same project (`ordering_key = "scope:project:butler-v2"`) are claimed strictly in `created_at ASC` order. If an earlier job for `ordering_key` is in `retry_scheduled`, dependent later jobs for that same `ordering_key` wait behind it (unless superseded by a newer full-file Markdown snapshot, which coalesces and cancels the older unstarted Markdown job).
2. **Exponential Backoff with Jitter:**
   - Transient failures (e.g., remote Mac mini oMLX temporarily unreachable over LAN during reboot) schedule `next_run_at = now + min(300s, 2s * 2^attempt) + jitter(0..1s)` up to `max_attempts = 5` (~5 minutes total span; if oMLX is offline longer, `inference_unreachable` circuit breaker pauses LLM/embedding steps cleanly without incrementing poison counters!).
3. **Poison Job Quarantine (`status = 'poison'`):**
   - Non-retryable errors after `max_attempts` transition to `status = 'poison'` with sanitized `last_error`, emit an alert event to `mesh-hub` (`activity_log`), and **never block unrelated `ordering_key` queues**. Owner can inspect, replay (`POST /api/v1/memory/jobs/{id}/retry`), or discard poison jobs from Console.

---

## 5. Periodic Drift & Index Repair (`IndexManager.verify_and_repair`)

Even with durable sagas, bit-rot or manual OS file tweaks can happen. `memory-agent` runs a lightweight verification pass on startup (delta mode) and weekly (full checksum audit):
1. **Tombstone Sweep:** Ensures zero `target_id` in `deletion_tombstones` exists in LadybugDB, Chroma, or `markdown/`.
2. **Markdown <-> Graph `Document` Audit:** Any `.md` file whose SHA-256 differs from `Document.content_hash` enqueues `reconcile_markdown`.
3. **Graph <-> Chroma Count & Fingerprint Check:** Any `active`/`historical` `Fact` or `Document` chunk missing its `vec_*` entry in Chroma is re-embedded and upserted automatically.
