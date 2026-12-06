# Phase 1 Tracker — First-Class Memory Agent (`M0`–`M2`), Multi-Instance OAuth & OpenAPI Boundary

**Goal:** Ship the bi-temporal **Memory Agent** (LadybugDB + Markdown + derived Chroma), multi-account OAuth 2.1 integrations (e.g., Personal + Work Gmail), SSRF-guarded OpenAPI `http-tool-proxy`, prompt rollback, and opt-in Deep Agents.
**Spec References:** [memory-agent/README.md](../architecture/memory-agent/README.md) · [memory-agent/implementation-roadmap.md](../architecture/memory-agent/implementation-roadmap.md) · [integration-security-design.md](../architecture/integration-security-design.md)

---

## 1.1 Memory Phase `M0` Runtime Validation Gate (`scripts/pocs/`)
- [ ] **`P1-M0-01` LadybugDB Wheel & Parquet Export POC (`M0-1`):** Verify pinned `ladybug` wheel on Windows 11 + Linux Python 3.12, 4-Node / 7-Rel Cypher DDL, thread-safe reads, `CHECKPOINT`, and `EXPORT/IMPORT DATABASE` -> promote `MADR-001` to `Accepted`.
- [ ] **`P1-M0-02` Chroma `1.5.x` `PersistentClient` Lifecycle POC (`M0-2`):** Verify `anonymized_telemetry=False` (0 outbound calls), scalar `$and`/`$in` + integer epoch `where` filters, and clean NTFS handle release on retired collection drop -> promote `MADR-002` to `Accepted`.
- [ ] **`P1-M0-03` Remote oMLX `/v1/embeddings` & Extraction Benchmark (`M0-3`):** Measure batch-32 `BAAI/bge-m3` throughput and `ExtractionBatch` `json_schema` accuracy on Mac mini 16 GB.

## 1.2 Memory Phase `M1` — Authoritative Core Spine (`backend/src/alberto/agents/bots/memory/`)
- [ ] **`P1-M1-01` Domain-Split Memory Ops SQLite:** Migrations for `memory_meta.db` (`type_registry`, `document_sync_state`, `deletion_tombstones`, `index_generations`), `memory_queue.db` (`memory_jobs`), and `memory_audit.db` (`operation_journal`).
- [ ] **`P1-M1-02` Synchronous `SecretScrubber`:** Pre-DB / pre-LLM token, PEM, JWT, `.env`, and high-entropy credential blocker + fuzz tests.
- [ ] **`P1-M1-03` `GraphRepository` & `TemporalEngine`:** Parameterized LadybugDB Cypher adapter, `type_registry` enforcement, materialized `RELATED` summary edges, and `[valid_from, valid_to)` + `SUPERSEDES` / `retracted` / `CONFLICTS_WITH` transitions.
- [ ] **`P1-M1-04` `MarkdownManager`:** `/data/memory/markdown/` scope-jailed layout, tolerant YAML frontmatter parser, atomic temp+`fsync`+`os.replace` writer, and `if_match_hash` optimistic concurrency.
- [ ] **`P1-M1-05` `MemoryAPI` & Star-Topology Enforcement:** Hub HMAC `X-Butler-Memory-Context` verification (`403` on direct specialist calls), `CallerScopeToken` ACLs, and synchronous `update_memory` / tombstone-first `delete_memory` (including `Entity.summary` regeneration).

## 1.3 Memory Phase `M2` — Derived Chroma Index, Hybrid Retrieval & 5-Source Capture
- [ ] **`P1-M2-01` Decoupled `EmbeddingProvider` & `VectorRepository`:** `omlx` `/v1/embeddings` adapter + `FastEmbed` optional fallback, section-aware Markdown chunker, and blue/green `IndexManager` rebuild.
- [ ] **`P1-M2-02` `RetrievalEngine` (6 Intent Profiles):** Parallel Graph + Chroma + Markdown candidate fetch, RRF ($k=60$) + bounded trust/confidence/temporal multipliers, `CONFLICTS_WITH` pinning, `score_breakdown`, and hard token-budget packer.
- [ ] **`P1-M2-03` `DurableJobProcessor` & 5-Source Capture:** Single-writer FIFO-per-`ordering_key` saga with pre-assigned ULIDs (`extract -> markdown -> graph -> vector`), 3-tier Entity Resolution, and `/api/v1/memory/*` routes.

## 1.4 Multi-Instance OAuth, OpenAPI Boundary & Selective Deep Agents
- [ ] **`P1-01` OAuth 2.1 PKCE + Multi-Account Isolation:** `localhost` + `butler://oauth/callback` relay, encrypted refresh rotation in `vault.db`, and dual-instance verification (`gmail-personal` + `gmail-work`, Google Calendar).
- [ ] **`P1-02` OpenAPI Discovery & `mcps/http-tool-proxy`:** OpenAPI 3.x parser, `GET`/`POST`/`DELETE` classification (`write`/`destructive` quarantined by default), out-of-band credential injection, and SSRF guard (blocking loopback, RFC1918, and oMLX `:8000/admin`).
- [ ] **`P1-03` 3-Layer Prompt Versioning & Rollback:** `agent_prompt_versions` diffing, Layer 3 preservation, and 1-click `/api/v1/agents/{id}/prompts/{ver}/rollback`.
- [ ] **`P1-04` Deep Agents `POC-2` & Opt-In Adapter:** Validate `deepagents 0.7.45` `StateBackend` zero-disk + disabled subagent bypass; ship opt-in `deep_agent` runtime for `research-bot`.
