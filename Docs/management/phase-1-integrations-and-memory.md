# Phase 1 Tracker — First-Class Memory Agent (`M0`–`M2`), Multi-Instance OAuth & OpenAPI Boundary

**Goal:** Ship the bi-temporal **Memory Agent** (LadybugDB + Markdown + derived Chroma), multi-account OAuth 2.1 integrations (e.g., Personal + Work Gmail), SSRF-guarded OpenAPI `http-tool-proxy`, prompt rollback, and opt-in Deep Agents.
**Spec References:** [memory-agent/README.md](../architecture/memory-agent/README.md) · [memory-agent/implementation-roadmap.md](../architecture/memory-agent/implementation-roadmap.md) · [integration-security-design.md](../architecture/integration-security-design.md)

---

## 1.1 Memory Phase `M0` Runtime Validation Gate (`scripts/pocs/`)
- [x] **`P1-M0-01` LadybugDB Wheel & Parquet Export POC (`M0-1`):** Verified `ladybug 0.23.1` on Win11 Py 3.13 hits missing `_lbug` C API DLL -> activated documented `R-02` SQLite WAL 4-Node/7-Rel fallback behind `GraphRepository` (LadybugDB kept for Linux prod).
- [x] **`P1-M0-02` Chroma `1.5.x` `PersistentClient` Lifecycle POC (`M0-2`):** Verified `chromadb 1.5.9` on Win11 Py 3.13 hits native `0xC0000005` crash -> activated documented `R-03` SQLite WAL blue/green vector store behind `VectorRepository` (Chroma kept for Linux prod).
- [x] **`P1-M0-03` Remote oMLX `/v1/embeddings` & Extraction Benchmark (`M0-3`):** Verified live `ExtractionBatch` `json_schema` on Mac mini `gemma-4-12B-it-qat-4bit` (`16.18s`, 2 facts); `OmlxEmbeddingProvider` wired with `LocalHashEmbeddingProvider` fallback when `BAAI/bge-m3` is not loaded.

## 1.2 Memory Phase `M1` — Authoritative Core Spine (`backend/src/alberto/agents/bots/memory/`)
- [x] **`P1-M1-01` Domain-Split Memory Ops SQLite:** Migrations for `memory_meta.db` (`type_registry`, `document_sync_state`, `deletion_tombstones`, `index_generations`), `memory_queue.db` (`memory_jobs`), and `memory_audit.db` (`operation_journal`).
- [x] **`P1-M1-02` Synchronous `SecretScrubber`:** Pre-DB / pre-LLM token, PEM, JWT, `.env`, and high-entropy credential blocker + fuzz tests.
- [x] **`P1-M1-03` `GraphRepository` & `TemporalEngine`:** Parameterized 4-Node/7-Rel adapter, `type_registry` enforcement, materialized `RELATED` summary edges, and `[valid_from, valid_to)` + `SUPERSEDES` / `retracted` / `CONFLICTS_WITH` transitions.
- [x] **`P1-M1-04` `MarkdownManager`:** `/data/memory/markdown/` scope-jailed layout, tolerant YAML frontmatter parser, atomic temp+`fsync`+`os.replace` writer, and `if_match_hash` optimistic concurrency.
- [x] **`P1-M1-05` `MemoryAPI` & Star-Topology Enforcement:** Hub HMAC `X-Butler-Memory-Context` verification (`403` on direct specialist calls), `CallerScopeToken` ACLs, and synchronous `update_memory` / tombstone-first `delete_memory` (including `Entity.summary` regeneration).

## 1.3 Memory Phase `M2` — Derived Chroma Index, Hybrid Retrieval & 5-Source Capture
- [x] **`P1-M2-01` Decoupled `EmbeddingProvider` & `VectorRepository`:** `omlx` `/v1/embeddings` adapter + local fallback, section-aware Markdown chunker, and blue/green `IndexManager` rebuild.
- [x] **`P1-M2-02` `RetrievalEngine` (6 Intent Profiles):** Parallel Graph + Vector + Markdown candidate fetch, RRF ($k=60$) + bounded trust/confidence/temporal multipliers, `CONFLICTS_WITH` pinning, `score_breakdown`, and hard token-budget packer.
- [x] **`P1-M2-03` `DurableJobProcessor` & 5-Source Capture:** Single-writer FIFO-per-`ordering_key` saga with pre-assigned ULIDs (`extract -> markdown -> graph -> vector`), Tier 1/2 Entity Resolution, and `/api/v1/memory/*` routes.

## 1.4 Multi-Instance OAuth, OpenAPI Boundary & Selective Deep Agents
- [x] **`P1-01` OAuth 2.1 PKCE + Multi-Account Isolation:** `localhost` + `butler://oauth/callback` relay, encrypted refresh rotation in `vault.db`, and dual-instance verification (`gmail-personal` + `gmail-work`).
- [x] **`P1-02` OpenAPI Discovery & `mcps/http-tool-proxy`:** OpenAPI 3.x parser, `GET`/`POST`/`DELETE` classification (`write`/`destructive` quarantined by default), out-of-band credential injection, and SSRF guard (blocking loopback, RFC1918, and oMLX `:8000/admin`).
- [x] **`P1-03` 3-Layer Prompt Versioning & Rollback:** `agent_prompt_versions` diffing, Layer 3 preservation, and 1-click rollback.
- [x] **`P1-04` Deep Agents `POC-2` & Opt-In Adapter:** Validated `deepagents 0.7.46` `StateBackend` zero-disk + disabled subagents; shipped opt-in `deep_agent` runtime for `research-bot`.
