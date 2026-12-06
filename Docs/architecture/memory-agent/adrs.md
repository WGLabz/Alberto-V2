# Memory Agent — Architecture Decision Records (MADRs)

**Authoritative Scope:** Formal Architecture Decision Records (`MADR-001` through `MADR-012`) governing Butler v2's Memory Agent. ADRs with outstanding Phase `M0` runtime validation items are explicitly marked **`Proposed (Pending Phase M0 Validation)`** rather than prematurely marked `Accepted`.
**Related Documents:** [README.md](./README.md), [technology-decisions.md](./technology-decisions.md), [ARCHITECTURE_FREEZE.md](./ARCHITECTURE_FREEZE.md), [../architecture-decisions.md](../architecture-decisions.md)

---

## MADR-001: Embedded LadybugDB as Structured Graph Engine Behind `GraphRepository`
- **Validation Status:** **Proposed (Pending Phase `M0-1` Wheel & Export POC)**
- **Context:** Butler v2 requires an embedded, local-first graph database supporting multi-hop relationship traversal, temporal filtering, and ACID persistence on Windows (dev) and Linux (prod) without deploying an external Neo4j/JVM container.
- **Decision:** Adopt **LadybugDB** (`LadybugDB/ladybug`, MIT license) accessed exclusively via a single `lb.Database` handle inside the `memory-agent` process behind a storage-agnostic `GraphRepository` protocol, with SQLite recursive-CTE graph documented as contingency fallback.
- **Alternatives Considered:** (a) Neo4j / Memgraph external server; (b) NetworkX in-memory graph; (c) SQLite recursive CTE tables as primary.
- **Trade-offs:** Fast vectorized Cypher traversals and native Parquet `EXPORT DATABASE`, traded against single-process file locking and pre-1.0 (`0.22.x`) version churn.
- **Consequences:** Only `memory-agent` opens `knowledge.lbdb`; exact wheel hashes must be pinned in `uv.lock` during Phase `M0`.

---

## MADR-002: Embedded Chroma (`1.5.x` `PersistentClient`) as Semantic Vector Store Behind `VectorRepository`
- **Validation Status:** **Proposed (Pending Phase `M0-2` Windows NTFS Handle & Filter POC)**
- **Context:** Hybrid retrieval requires local semantic similarity search with pre-filtering over scopes and temporal epoch bounds, running embedded without a standalone vector database daemon.
- **Decision:** Adopt **Chroma `1.5.x`** (`chromadb.PersistentClient`, Apache 2.0) with `Settings(anonymized_telemetry=False)` behind `VectorRepository`, using blue/green versioned collection names (`butler_mem__<model>__<dim>__g<N>`).
- **Alternatives Considered:** (a) External Qdrant/Milvus container; (b) LanceDB embedded; (c) `sqlite-vec` brute-force/KNN.
- **Trade-offs:** Mature Python ergonomics and rich scalar `$and`/`$in`/`$gte` pre-filters, traded against single-writer constraint, flat-scalar-only metadata, and collection dimension lock-in (mitigated via blue/green collection generations).
- **Consequences:** Telemetry is hard-disabled; all temporal bounds in Chroma metadata use non-null integer UTC epochs.

---

## MADR-003: Static Columnar Envelope Graph + SQLite Flexible Type Registry
- **Validation Status:** **Accepted**
- **Context:** LadybugDB enforces statically typed `NODE TABLE` and `REL TABLE (FROM A TO B)` schemas, whereas Butler v2 requires both a standard baseline ontology and dynamic introduction of new entity/relationship types without uncontrolled LLM DDL creation.
- **Decision:** Keep LadybugDB physical DDL fixed to **4 Node Tables** (`Entity`, `Fact`, `Document`, `Episode`) and **7 Relationship Tables**, while enforcing semantic `entity_type`, `predicate`, JSON Schema properties, and endpoint constraints via `type_registry` in `memory_meta.db`. LLM-discovered unknown types register as `status='proposed'` while data persists immediately under safe fallback types.
- **Alternatives Considered:** (a) Executing `CREATE NODE/REL TABLE` dynamically per new type; (b) Unvalidated free-text type strings.
- **Trade-offs:** Properties specific to custom types serialize as validated `properties_json` rather than dedicated columnar columns, eliminating $O(N^2 \times M)$ DDL explosion and LLM schema-corruption risks.
- **Consequences:** Infinite semantic type extensibility with zero runtime Cypher DDL migrations and strict Pydantic/JSON-Schema validation on every write.

---

## MADR-004: Hybrid Explicit `Fact` Nodes + Materialized `RELATED` Edges as Structured Source of Truth
- **Validation Status:** **Accepted**
- **Context:** Representing facts purely as graph edges fails unary/attribute history and prevents `SUPERSEDES` / `CONFLICTS_WITH` edges between facts; representing facts purely as reified nodes doubles hop counts on neighborhood queries.
- **Decision:** Make explicit **`Fact` nodes** in LadybugDB the authoritative unit of structured/temporal knowledge (supporting both relational and unary attribute facts plus fact-to-fact `SUPERSEDES` and `CONFLICTS_WITH` edges), paired with transactionally maintained `(Entity)-[:RELATED]->(Entity)` summary edges for fast 1–2 hop traversal.
- **Alternatives Considered:** (a) Edge-properties only; (b) Reified `Fact` nodes without summary edges; (c) Storing structured facts in SQLite instead of Graph.
- **Trade-offs:** Slight write amplification to maintain `RELATED` `active_fact_count`, yielding fast neighborhood queries and expressive temporal/conflict lineage.
- **Consequences:** Multiple historical, active, and disputed facts between the same entities coexist cleanly without overwriting prior records.

---

## MADR-005: Plain Filesystem Markdown with Tolerant YAML Frontmatter as Narrative Source of Truth
- **Validation Status:** **Accepted**
- **Context:** Long-form decisions, project context, and personal notes must remain human-readable, portable, and directly editable in standard text editors without Butler-proprietary lock-in.
- **Decision:** Store authoritative narrative knowledge as UTF-8 `.md` files organized by scope under `/data/memory/markdown/` with flat YAML frontmatter (`id: doc_<ulid>`, `scope`, `version`, `entity_refs`, `fact_refs`), written via atomic temp-file + `fsync` + `os.replace` and optimistic hash checks.
- **Alternatives Considered:** (a) Storing narrative blobs inside SQLite/Graph only; (b) Proprietary JSON document format; (c) Rigid frontmatter that rejects plain user-created `.md` files.
- **Trade-offs:** Requires a file watcher (`watchfiles`) and reconciliation state machine, in exchange for complete user transparency, Git backup friendliness, and zero vendor lock-in.
- **Consequences:** User edits on disk always win over concurrent background agent writes; broken YAML flags `parse_error` without touching user text.

---

## MADR-006: Vector Database Strictly as Disposable Derived Index
- **Validation Status:** **Accepted**
- **Context:** Allowing embeddings or vector metadata to hold unique unbacked facts creates silent data loss on embedding model upgrades and impossible dual-source conflict resolution.
- **Decision:** Chroma stores **derived embeddings only**, keyed deterministically (`vec_doc_*`, `vec_fct_*`, `vec_ent_*`) to authoritative Markdown and LadybugDB records. Embedding configuration (`EmbeddingProvider`) is completely decoupled from reasoning LLM configuration.
- **Alternatives Considered:** (a) Vector-only memory store; (b) Storing raw conversational chunks directly in Chroma with no Graph/Markdown backing.
- **Trade-offs:** Every vector write follows an authoritative Graph or Markdown write, guaranteeing `100%` rebuildability across model changes or index corruption.
- **Consequences:** Switching from `bge-m3` (`1024`-d) to any future local/cloud embedding model requires zero authoritative migration — only a background `IndexManager` rebuild.

---

## MADR-007: Bi-Temporal Knowledge Model Separating History, Late Arrival, Retraction & Dispute
- **Validation Status:** **Accepted**
- **Context:** Personal and project facts evolve over time, arrive out of order, occasionally contain errors requiring correction, and sometimes conflict across sources.
- **Decision:** Track `valid_from`, `valid_to` (real-world validity `[valid_from, valid_to)`) alongside `recorded_at`, `superseded_at` (system transaction time) and explicit `status` (`active`, `historical`, `superseded`, `retracted`, `disputed`, `deleted_tombstone`).
- **Alternatives Considered:** (a) Overwriting current values in place; (b) Single `updated_at` timestamp; (c) Treating error corrections identically to past historical truth.
- **Trade-offs:** Slightly richer query predicates (`WHERE status = 'active' ...`), preventing retracted mistakes from polluting historical `"as-of"` queries while preserving complete auditability.
- **Consequences:** Butler accurately answers current, point-in-time historical, decision-evolution, and system-audit queries from Day 1.

---

## MADR-008: Intent-Specific Hybrid Retrieval with Explainable RRF + Bounded Multipliers
- **Validation Status:** **Accepted**
- **Context:** Uncalibrated linear combinations of cosine similarity and hop counts break across embedding models and fail when different question types (`direct_factual` vs `historical_timeline` vs `research_synthesis`) need different backend emphasis.
- **Decision:** Pre-filter all candidates by server-enforced `scope_key`, fuse Graph + Vector + Markdown ranks via Reciprocal Rank Fusion ($\text{RRF}, k=60$) using 6 intent-specific channel weight profiles, apply bounded epistemic multipliers ($\Phi_{\text{trust}}, \Phi_{\text{conf}}, \Phi_{\text{temp}}$), pin unresolved `CONFLICTS_WITH` pairs, and pack into a hard token budget.
- **Alternatives Considered:** (a) Vector-only top-k; (b) Arbitrary weighted sum of raw scores; (c) LLM re-ranking on every retrieval call.
- **Trade-offs:** Sub-second deterministic ranking with per-item `score_breakdown` explainability and zero mandatory LLM latency on read path; optional neural `/v1/rerank` can plug in later if needed.
- **Consequences:** Predictable token budgets and explainable ranking behavior across all 6 query intents.

---

## MADR-009: Single-Process Embedded Storage Inside Dedicated `memory-agent` Worker
- **Validation Status:** **Accepted**
- **Context:** Both LadybugDB and Chroma `PersistentClient` disallow concurrent multi-process writers on the same local directory, while Butler v2 runs on personal hardware without container-per-database sprawl.
- **Decision:** Run `memory-agent` as **one dedicated `bot-worker` OS process** (`butler-memory` UID, `/data/memory/` `0700`) hosting embedded LadybugDB, Chroma `PersistentClient`, and domain-split SQLite (`ops/{memory_meta,memory_queue,memory_audit}.db`) in-process. Neither `mesh-hub` nor any other worker touches `/data/memory/` directly.
- **Alternatives Considered:** (a) Separate Docker containers for Graph DB, Vector DB, and Redis; (b) Shared library imported directly into Master and Specialist processes.
- **Trade-offs:** All memory traffic traverses loopback HTTP/A2A (`~1–3ms` local overhead), completely eliminating multi-process file-lock corruption and isolating `/data/memory/` filesystem permissions.
- **Consequences:** Clean repository interfaces allow lifting Graph or Vector out to client/server mode in future scale-out without changing Master or `MemoryOrchestrator`.

---

## MADR-010: Domain-Split SQLite WAL (`memory_meta.db`, `memory_queue.db`, `memory_audit.db`) & Pre-Assigned ULID Saga
- **Validation Status:** **Accepted**
- **Context:** Mutations span Markdown, LadybugDB, and Chroma without a cross-engine distributed transaction manager, introducing Redis/RabbitMQ violates local-first simplicity, and mixing transient queues + append-only logs into one SQLite file bloats authoritative metadata.
- **Decision:** Split operational SQLite into `memory_meta.db` (type registry, sync hashes, tombstones, index generations), `memory_queue.db` (`memory_jobs` saga outbox), and `memory_audit.db` (`operation_journal` rotatable audit log); pre-assign deterministic `ent_*`/`fct_*` ULIDs in `extracted_plan_json` after extraction; and execute idempotent `markdown_step -> graph_step -> vector_step` transitions via a single async writer loop.
- **Alternatives Considered:** (a) Fire-and-forget `asyncio.create_task` in memory; (b) External Redis/Celery queue; (c) Synchronous blocking writes across all stores on user chat turn.
- **Trade-offs:** Eventual consistency (`~1–5s` async lag) on background `capture_memory` (while explicit user `update_memory`/`delete_memory` commit synchronously), achieving crash-safe convergence with zero external broker infrastructure.
- **Consequences:** `SIGKILL` at any line of code recovers cleanly on restart without duplicate LLM calls or duplicate graph nodes.

---

## MADR-011: Strict Star-Topology Memory Access Mediated by Master & Mesh Hub
- **Validation Status:** **Accepted**
- **Context:** Allowing email, web, or third-party integration specialists to query or mutate `memory-agent` directly enables cross-domain prompt-injection exfiltration and memory poisoning.
- **Decision:** Enforce `Specialist -> Master -> Mesh Hub -> Memory Agent`. `mesh-hub` attaches an HMAC-signed `X-Butler-Memory-Context` header; `memory-agent` rejects direct specialist calls (`403`) and enforces `(scope, owner_id, sensitivity)` filters in SQL, Cypher, Chroma `where`, and Markdown path checks.
- **Alternatives Considered:** (a) Direct specialist-to-memory MCP connection; (b) Prompt-only scope rules.
- **Trade-offs:** Master performs one lightweight context-hydration call (`get_memory_context`) before delegating stateful tasks to a specialist, buying hard containment against cross-agent data exfiltration.
- **Consequences:** Untrusted external content processed by a specialist can never silently read personal/other-project memories or poison global facts without passing Master selection + source-tier ceilings.

---

## MADR-012: Selective Automatic Capture, Non-Destructive Reconciliation & Tombstone Deletion
- **Validation Status:** **Accepted**
- **Context:** Automatic capture must learn seamlessly across all 5 sources without ingesting inbox/API noise or secrets, while user Markdown edits and deletions must never be undone by background jobs, index rebuilds, or backup restores.
- **Decision:** Combine synchronous pre-LLM `SecretScrubber`, 3-stage `SourceEvent -> Candidate -> Persisted` filtering, 7-tier source reliability with domain overrides, non-destructive Markdown conflict preservation, and **Tombstone-First deletion** (`deletion_tombstones` + append-only `tombstones.jsonl` replayed on index rebuild and backup restore).
- **Alternatives Considered:** (a) Manual-only `"save memory"` commands; (b) Bulk RAG ingestion of raw tool outputs; (c) Soft-delete flags without restore-time tombstone replay.
- **Trade-offs:** Permanent retention of tiny (~180-byte hashed) tombstones in `tombstones.jsonl`, guaranteeing forgotten memories never resurrect after index rebuilds or backup restores.
- **Consequences:** High signal-to-noise memory growth with full user authority to inspect, edit, correct, and permanently delete any record.
