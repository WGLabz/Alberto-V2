# Memory Agent — Implementation Roadmap, Performance Targets & Test Strategy

**Authoritative Scope:** Dependency-ordered delivery phases (`M0`–`M4`), realistic measurable performance & operational acceptance criteria (no fabricated claims), benchmark methodology, and security/recovery test suites.
**Related Documents:** [README.md](./README.md), [technology-decisions.md](./technology-decisions.md), [ARCHITECTURE_FREEZE.md](./ARCHITECTURE_FREEZE.md), [../implementation-roadmap.md](../implementation-roadmap.md)

---

## 1. Phased Implementation Plan

### Phase M0 — Runtime & Compatibility Validation Gate (1–2 Days · Prerequisite to Full ADR Acceptance)
Resolve the three explicit validation items in [technology-decisions.md](./technology-decisions.md#4-explicit-open-validation-items-phase-m0-gate) before writing production repositories:
1. **`M0-POC-1` (LadybugDB Wheel, DDL & Backup Round-Trip):** Install exact pinned `LadybugDB` wheel on Windows 11 dev + Linux Python 3.12 container; create the 4 Node + 7 Rel tables from [graph-schema.md](./graph-schema.md); insert `10,000` synthetic `Fact`s; verify multi-thread read + single-writer transaction, `CHECKPOINT`, and `EXPORT DATABASE` / `IMPORT DATABASE` Parquet round-trip.
2. **`M0-POC-2` (Chroma `1.5.x` `PersistentClient` Lifecycle on Windows & Linux):** Verify `anonymized_telemetry=False` makes zero outbound sockets, validate `$and` + `$in` + epoch integer `where` pre-filtering, and confirm blue/green collection creation + old-collection drop releases NTFS handles cleanly on Windows.
3. **`M0-POC-3` (Remote Mac mini 16 GB oMLX `/v1/embeddings` + Extraction `json_schema`):** Measure batch-32 embedding latency and `ExtractionBatch` grammar-constrained JSON output accuracy on the LAN oMLX server.

### Phase M1 — Authoritative Core Spine (SQLite Ops + LadybugDB + Markdown + Star Access)
- Deliver `ops/{memory_meta,memory_queue,memory_audit}.db` migrations (`memory_jobs`, `operation_journal`, baseline `type_registry`, `document_sync_state`, `deletion_tombstones`), `SecretScrubber`, `GraphRepository`, `MarkdownManager` (atomic writes + tolerant YAML frontmatter), `MemoryAPI` (Hub HMAC verification + scope ACLs), and Master-exposed `get_memory_context` (Graph + Markdown path), `read_knowledge`, `update_memory`, and `delete_memory`.
- **Exit Gate:** Specialist direct call returns `403`; secret strings deterministically blocked before DB write; bi-temporal `active` / `historical` / `superseded` / `retracted` Cypher queries pass unit & integration suites.

### Phase M2 — Chroma Derived Index, Hybrid Ranking & 5-Source Selective Capture
- Deliver decoupled `EmbeddingProvider` (`omlx` `openai_compatible` + local fallback), `VectorRepository`, `IndexManager` blue/green rebuild, `RetrievalEngine` (6 intent profiles + RRF + explainable `score_breakdown` + token-budget packer), `KnowledgeExtractionEngine` + 3-tier Entity Resolution, and async 5-source `capture_memory` via `DurableJobProcessor`.
- **Exit Gate:** Deleting `/data/memory/index/chroma/` and running `manage_indexes(action="rebuild")` restores identical semantic recall with zero authoritative loss; `SIGKILL` mid-capture recovers without duplicate `Fact` nodes.

### Phase M3 — Live Markdown Watcher, Conflict Resolution, Retention & Quiesced Backup
- Deliver `watchfiles` daemon + boot SHA-256 delta scanner, 8-step non-destructive `ReconciliationEngine` (`parse_error` & `CONFLICTS_WITH` preservation without overwriting user `.md` files), `RetentionManager` scheduled TTL sweeps, and `BackupManager` (quiesced write-barrier snapshot + restore-time `tombstones.jsonl` replay).
- **Exit Gate:** Editing `.md` in external editor reconciles to Graph + Chroma; deleting a memory, taking/restoring an earlier snapshot, and verifying the deleted memory **does not resurrect** passes end-to-end.

### Phase M4 — Console Knowledge Explorer & Opt-In Deep Synthesis
- Deliver Console UI Memory & Graph Inspector (timeline history viewer, side-by-side conflict resolver, Markdown sync status badges, poison-job viewer) via `mesh-hub` `/api/v1/memory/*`, plus optional `deep_agent` (`StateBackend`-only) mode for cross-project research synthesis.

---

## 2. Performance & Operational Targets (Proposed Acceptance Criteria — Not Fabricated Claims)

No synthetic numbers are claimed as measured prior to Phase `M0`/`M2` benchmarking. The targets below are **proposed engineering acceptance criteria** calibrated for a local household/personal workload (`1,000`–`50,000` `Fact`s, `100`–`5,000` Markdown files, split-host Butler + LAN 16 GB Mac mini oMLX):

| Metric | Proposed Acceptance Target (p95) | Benchmark / Validation Method |
|---|---|---|
| **`capture_memory` Enqueue Ack Latency** | **`<= 25 ms`** (synchronous secret scrub + SQLite `INSERT`) | `pytest-benchmark` / `locust` 50 sequential Master capture calls |
| **Async Capture End-to-End Lag (Queue -> Indexed)** | **`<= 4.0 s`** on LAN 8B–14B oMLX (`worth_storing=true`, 1 LLM extraction + 1 embedding batch) | End-to-end timestamp delta (`completed_at - created_at`) over 100 mixed-source captures |
| **Hybrid Retrieval Latency (`get_memory_context`, 0 LLM calls)** | **`<= 180 ms`** at `10k` facts / `1k` docs (`<= 40 ms` local Graph+Chroma + `<= 80 ms` LAN query embedding) | Seed `10,000` facts + `1,000` `.md` docs (`~5,000` chunks); run 200 mixed-intent queries |
| **LadybugDB 2-Hop Neighborhood + Lineage Query** | **`<= 25 ms`** at `50k` facts / `10k` entities | Isolated `GraphRepository` Cypher benchmark with fan-out cap `25` |
| **Embedding Throughput (Rebuild Batch = 32)** | **`>= 80 chunks/sec`** on Mac mini M-series oMLX (`bge-m3` / `Qwen3-Embedding`) | Benchmark during `M0-POC-3` over `5,000` 400-token chunks |
| **Markdown File Edit -> Reconciled Lag** | **`<= 5.0 s`** (including `500ms` watcher debounce + LLM extraction + Graph/Chroma update) | Automated file-edit harness modifying 20 `.md` files sequentially |
| **Full Chroma Derived Index Rebuild (`5,000` chunks + `10k` facts)** | **`<= 3 minutes`** online blue/green without blocking active reads | Trigger `manage_indexes("rebuild")` while running concurrent read load |
| **`memory-agent` Worker Idle / Active RSS** | **`<= 280 MB` idle RSS / `<= 550 MB` active RSS** (Python + LadybugDB + Chroma `PersistentClient`) | Measure in `M0` & `M2` on Windows + Linux container (`psutil` / `docker stats`) |
| **Hot Quiesced Backup Write-Pause & Total Duration (`10k` facts)** | **`<= 3 s` write pause**; **`<= 15 s` total archive creation** | Run `create_backup` under continuous background capture load |
| **Full Restore + Tombstone Replay (`10k` facts, pre-built Chroma)** | **`<= 30 s`** (`<= 3.5 min` if rebuilding Chroma from scratch) | Automated disaster-recovery integration test |

---

## 3. Mandatory Verification & Security Test Matrix

1. **Topology & ACL Enforcement Tests:** Verify specialist bearer tokens receive `403`; verify `master` requesting `project:alpha` receives `0` rows/vectors from `project:beta` and `agent_private:other_bot` across Graph, Chroma, and Markdown.
2. **Secret Non-Persistence Fuzzing:** Feed realistic API keys (`sk-proj-...`, `ghp_...`, PEM keys, `.env` files, JWTs) across all 5 capture sources and Markdown edits; assert `0` occurrences across `knowledge.lbdb`, `chroma.sqlite3`, `ops/*.db`, and logs.
3. **Bi-Temporal & Conflict Truth Table Tests:** Automated matrix covering active, natural historical transition, late-arriving past fact, Tier 1 error retraction (verifying retracted fact never appears in historical `"as-of"` queries), Tier 7 inference rejection against Tier 2 fact, and equal-tier `CONFLICTS_WITH` surfacing.
4. **Crash & Chaos Saga Tests:** Inject `SIGKILL` after each of `extract_step`, `markdown_step`, and `graph_step`; restart worker and assert exact 1x convergence with zero duplicate nodes or orphaned vectors.
5. **Anti-Resurrection Restore Test:** Create memory -> take backup -> delete memory -> restore backup -> rebuild Chroma -> assert deleted memory returns `0` matches across Graph, Markdown, and Chroma.
