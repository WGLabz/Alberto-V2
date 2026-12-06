# Butler v2 — Memory Agent Architecture Freeze Sign-Off

**Freeze Status:** **`CONDITIONALLY FROZEN`**
**Effective Date:** 2026-12-06
**Scope:** Complete architecture specification for Butler v2's first-class **Memory Agent (`memory-agent`)** (`Docs/architecture/memory-agent/`).

> **Why `CONDITIONALLY FROZEN` (and Not Unconditionally `ARCHITECTURE FROZEN`):**
> All architectural boundaries, source-of-truth contracts, bi-temporal semantics, security controls, reconciliation flows, durability sagas, and anti-resurrection backup/restore protocols are **fully resolved and internally consistent** (`10` of `12` MADRs `Accepted`). Two technology-selection ADRs ([`MADR-001`](./adrs.md#madr-001-embedded-ladybugdb-as-structured-graph-engine-behind-graphrepository) LadybugDB `0.22.x` and [`MADR-002`](./adrs.md#madr-002-embedded-chroma-15x-persistentclient-as-semantic-vector-store-behind-vectorrepository) Chroma `1.5.x`) carry **three explicit, non-blocking Phase `M0` runtime validation items** (`M0-1`, `M0-2`, `M0-3` in §10 below) that must be executed as a 1–2 day POC before writing production Phase `M1` repositories. Both stores are isolated behind narrow `GraphRepository` and `VectorRepository` protocols with documented embedded fallbacks.

---

## 1. Final Architecture Summary

`memory-agent` is a first-class, isolated Butler system agent (`services/bot-worker` running `memory_graph` under dedicated Linux UID `butler-memory` in production, owning `/data/memory/` `0700`). It stewards Butler's long-term structured, temporal, and narrative knowledge across **four local embedded files/stores**:
- **LadybugDB (`knowledge.lbdb`):** Authoritative structured entities, materialized `RELATED` summary edges, and explicit bi-temporal `Fact` nodes.
- **Filesystem Markdown (`markdown/**/*.md`):** Authoritative human-readable narrative notes, personal/project profiles, and decision documents.
- **Chroma (`1.5.x` `PersistentClient`):** Strictly disposable, derived semantic vector index (`anonymized_telemetry=False`).
- **Domain-Split SQLite WAL (`ops/{memory_meta.db, memory_queue.db, memory_audit.db}` + `tombstones.jsonl`):** Isolates authoritative `type_registry`/sync-hashes/tombstones (`memory_meta.db`) from high-churn `memory_jobs` (`memory_queue.db`) and rotatable append-only `operation_journal` (`memory_audit.db`).

---

## 2. Confirmed Product & Architectural Decisions

1. **First-Class Agent Identity:** Dedicated protected 3-layer prompt, independent reasoning LLM & embedding model configs (`llm_endpoints`), LangGraph runtime, and lifecycle/observability — never a thin DB wrapper.
2. **Selective 5-Source Capture:** Evaluates candidates forwarded by `master` across user chat, Master decisions, specialist summaries, integration records, and uploaded files (`SourceEvent -> Candidate -> Validated Memory`), blocking secrets and bulk payload dumps.
3. **Strict Star-Topology Mediation:** `Specialist -> Master -> Mesh Hub -> memory-agent`. Zero direct specialist-to-memory paths.
4. **Bi-Temporal History from Day 1:** Every `Fact` tracks `[valid_from, valid_to)` and `(recorded_at, superseded_at)` plus `status` (`active`, `historical`, `superseded`, `retracted`, `disputed`, `deleted_tombstone`).
5. **Contextual & Historical Retrieval:** 6 intent-specific hybrid ranking profiles (`RRF` + bounded trust/confidence/temporal multipliers) return active truth + narrative rationale + supersession lineage + conflict alerts within hard token caps.
6. **Full User Governance:** Direct Markdown editing in any text editor with non-destructive 8-step reconciliation, explicit Tier 1 corrections, provenance/sync inspection, and tombstone-enforced permanent deletion.

---

## 3. Selected Technologies & Validation Summary

| Layer | Selected Technology | License | Status | Evidence Reference |
|---|---|---|---|---|
| **Graph DB (SoT)** | **LadybugDB** (`LadybugDB/ladybug` `v0.22.x`) | MIT | Conditional (`M0-1`) | Embedded Cypher, ACID, Parquet `EXPORT DATABASE`, Windows/Linux wheels ([technology-decisions.md](./technology-decisions.md)) |
| **Vector DB (Derived)** | **Chroma** (`chromadb 1.5.x` `PersistentClient`) | Apache 2.0 | Conditional (`M0-2`) | Embedded local segments, scalar `$and`/`$in` `where` filters, telemetry disabled ([vector-and-embeddings.md](./vector-and-embeddings.md)) |
| **Durability / Ops DB** | **SQLite 3 WAL** (`aiosqlite` / Python 3.12+ stdlib `3.45+`) | Public Domain | Verified / Accepted | Single-writer outbox, `VACUUM INTO` hot snapshots ([durable-processing.md](./durable-processing.md)) |
| **Orchestration** | **LangGraph `1.2.25`** (+ opt-in `deepagents 0.7.45` in `M4`) | MIT | Verified / Accepted | Deterministic read fast-paths + `StateGraph` extraction/reconciliation ([api-and-tool-contracts.md](./api-and-tool-contracts.md)) |
| **Validation & Watcher** | **Pydantic `v2.14.x`** + **`watchfiles`** | MIT | Verified / Accepted | `json_schema` structured outputs + cross-platform Win32/inotify file events |
| **Local Inference & Embeddings** | Remote Mac mini 16 GB **oMLX** (`openai_compatible`) | Open Source | Conditional (`M0-3`) | Zero LLM/embedding weight RAM on Butler host; per-agent `llm_endpoints` ([README.md](./README.md)) |

---

## 4. Component Responsibilities

- **`MemoryAPI`:** Verifies `mesh-hub` HMAC-signed `X-Butler-Memory-Context`, mints `CallerScopeToken`, enforces tool boundaries.
- **`CaptureEngine` & `SecretScrubber`:** Synchronous pre-LLM credential blocking, deduplication, outbox enqueueing (`<= 25ms`).
- **`KnowledgeExtractionEngine`:** Grammar-constrained extraction + 3-tier deterministic-first Entity Resolution.
- **`TemporalEngine`:** Source-tier dominance, domain overrides, `[:SUPERSEDES]` lineage, `'retracted'` error isolation, and `[:CONFLICTS_WITH]` preservation.
- **`ReconciliationEngine`:** `watchfiles` watcher + boot SHA-256 delta scanner + 8-step Markdown-to-Graph sync.
- **`RetrievalEngine`:** Parallel Graph/Chroma/Markdown candidate fetch, intent-profile RRF ranking, conflict pinning, token packing.
- **`DurableJobProcessor`:** Single-writer FIFO-per-`ordering_key` saga with pre-assigned ULIDs, exponential backoff, and poison quarantine.
- **`RetentionManager` & `IndexManager`:** Tombstone-first deletes, summary regeneration, blue/green Chroma rebuilds, and quiesced backups.

---

## 5. Data Ownership & Consistency Rules

1. **Structured/Temporal Authority:** LadybugDB (`Entity`, `Fact`, `RELATED`).
2. **Narrative/Decision Authority:** Filesystem Markdown (`markdown/**/*.md`). User disk edits **always** win over concurrent background agent writes.
3. **Vector Index Authority:** **Zero.** Chroma is 100% rebuildable from LadybugDB + Markdown filtered through `deletion_tombstones`.
4. **Cross-Store Convergence:** Enforced via `memory_queue.db` (`extract_step -> markdown_step -> graph_step -> vector_step`) with pre-locked ULIDs — never assuming distributed 2PC.

---

## 6. Security Boundaries

- **Network & Topology:** `memory-agent` binds strictly to `127.0.0.1:8101`, accepts only `mesh-hub` bearer auth + signed caller context, and rejects specialist callers (`403`).
- **Scope Enforcement:** `(scope, owner_id, sensitivity)` enforced in SQL, parameterized Cypher, Chroma `where`, and `os.path.commonpath` path jails (`agent_private` isolated per specialist; `restricted` blocked from `untrusted_input` bots).
- **Zero Raw DB Tool Exposure:** No LLM prompt can invoke raw Cypher, SQL, or shell commands; dynamic types proposed by LLMs enter `type_registry` strictly as `status='proposed'`.
- **Secret Exclusion:** `SecretScrubber` runs before `memory_jobs` disk persistence and before LLM/embedding calls.

---

## 7. Operational & Recovery Model

- **Crash Recovery:** Unclean shutdown leaves uncommitted work in `memory_jobs` (`in_progress`); startup recovery resumes from the first incomplete backend step using saved deterministic ULIDs without duplicate facts or re-paid LLM tokens.
- **Hot Backups & Safe Restore:** `BackupManager` pauses the single writer for `1–5s` (`SQLite VACUUM INTO` + `LadybugDB CHECKPOINT & EXPORT DATABASE` + `markdown/` copy + `backup_manifest.json`). Restore merges live `tombstones.jsonl` and replays all post-snapshot deletions **before** serving queries.

---

## 8. Independent Consistency & Security Review Findings (Applied Before Freeze)

During final independent review (§9), the following issues were identified and resolved directly in the specification:
1. **Eliminated Parent-Doc Contradictions:** Retired the legacy `memory-mcp` / FTS5-only placeholder across all parent Butler v2 docs ([../memory-architecture.md](../memory-architecture.md), [../architecture-decisions.md](../architecture-decisions.md) `ADR-008`, [../system-architecture.md](../system-architecture.md), [../control-plane-design.md](../control-plane-design.md), [../implementation-roadmap.md](../implementation-roadmap.md)).
2. **Prevented LadybugDB Dynamic-DDL Explosion:** Replaced dynamic `CREATE NODE/REL TABLE` per LLM type with a fixed 4-Node / 7-Rel physical schema + SQLite `type_registry` ([graph-schema.md](./graph-schema.md)).
3. **Closed Residual Entity-Summary Deletion Leak:** Mandated deterministic regeneration of `Entity.summary` and `vec_ent_<id>` upon `delete_memory(fact_id)` so deleted sensitive claims cannot linger in entity summaries ([privacy-and-retention.md](./privacy-and-retention.md)).
4. **Closed Reverse Drift (`update_memory` vs Linked Markdown):** Specified `sync_status = 'pending_doc_review'` when a structured Tier 1 correction updates a `DOCUMENTED_IN` fact, preserving user Markdown prose from silent background overwrites ([capture-and-reconciliation.md](./capture-and-reconciliation.md)).
5. **Avoided Premature Infrastructure:** Rejected Redis, Celery, Neo4j/Qdrant containers, and mandatory per-read LLM re-ranking.

---

## 9. Implementation Phases & Remaining Limitations

- **Phases:** `M0` (1–2 day runtime POC gate) -> `M1` (SQLite Ops + LadybugDB + Markdown + Star API) -> `M2` (Chroma derived index + 6-profile hybrid ranking + 5-source capture) -> `M3` (`watchfiles` reconciliation + tombstone backup/restore) -> `M4` (Console Graph/Timeline UI + opt-in `StateBackend` deep synthesis).
- **Honest Limitations:**
  1. Embedded LadybugDB and Chroma require single-process ownership (`memory-agent` cannot be horizontally scaled to `>1` replica on a shared disk without switching to client/server backends via `GraphRepository`/`VectorRepository`).
  2. Background `capture_memory` is eventually consistent (`~1–4s` queue lag), whereas explicit user `update_memory` and `delete_memory` commit synchronously.
  3. Physical SSD flash block erasure after logical deletion depends on SQLite `VACUUM`, LadybugDB `CHECKPOINT`/export compaction, and OS `TRIM`.

---

## 10. Explicit Open Validation Items (Required to Upgrade `CONDITIONALLY FROZEN` -> `ARCHITECTURE FROZEN`)

1. **`M0-1` (LadybugDB Wheel & Export Verification):** Confirm exact pinned PyPI/GitHub wheel artifact (`LadybugDB/ladybug`), Windows 11 + Linux Python 3.12 compatibility, and `EXPORT DATABASE` / `IMPORT DATABASE` Parquet round-trip ([technology-decisions.md](./technology-decisions.md)).
2. **`M0-2` (Chroma `1.5.x` Windows NTFS Collection Lifecycle):** Confirm `PersistentClient(anonymized_telemetry=False)` emits zero network telemetry and releases Windows file handles cleanly when dropping retired blue/green collections.
3. **`M0-3` (LAN Mac mini 16 GB oMLX Embedding & Extraction Benchmark):** Measure real batch-32 `/v1/embeddings` throughput and `ExtractionBatch` `json_schema` latency against the target oMLX model to lock `M2` timeout constants.
