# Butler v2 — Memory Agent Architecture

**Status:** Conditionally Frozen (see [ARCHITECTURE_FREEZE.md](./ARCHITECTURE_FREEZE.md))
**Authoritative Scope:** End-to-end architecture for Butler v2's first-class **Memory Agent (`memory-agent`)**, covering component boundaries, storage authority across LadybugDB, Markdown, Chroma, and SQLite, Master-mediated star-topology security, bi-temporal knowledge lifecycle, operational durability, and phased delivery.
**Parent System Architecture:** [../system-architecture.md](../system-architecture.md) · [../a2a-mesh-design.md](../a2a-mesh-design.md) · [../bot-worker-design.md](../bot-worker-design.md) · [../control-plane-design.md](../control-plane-design.md)

---

## 1. Document Index

| Document | Authoritative Scope |
|---|---|
| [README.md](./README.md) *(this file)* | System overview, principles, topology, storage authority, lifecycle & operations |
| [runtime-flows-and-graph-minion.md](./runtime-flows-and-graph-minion.md) | **Live runtime guide:** Pre-turn recall, `AgentEventBus` observer flow, `graph-minion` E-R extraction & `/internal/memory/*` Hub proxy |
| [data-model.md](./data-model.md) | Canonical entities, explicit `Fact` nodes, `Document` & `Episode` anchors, entity resolution & deduplication |
| [temporal-model.md](./temporal-model.md) | Bi-temporal (`valid_from`/`valid_to` + `recorded_at`/`superseded_at`) semantics, corrections vs history & Cypher queries |
| [graph-schema.md](./graph-schema.md) | Physical LadybugDB Cypher DDL, hybrid `Fact` + `RELATED` topology & SQLite-backed Flexible Type Registry |
| [markdown-architecture.md](./markdown-architecture.md) | `/data/memory/` filesystem layout, YAML frontmatter, atomic writes & optimistic concurrency |
| [vector-and-embeddings.md](./vector-and-embeddings.md) | Chroma `1.5.x` `PersistentClient` design, decoupled `EmbeddingProvider`, chunking & blue/green re-indexing |
| [retrieval-and-ranking.md](./retrieval-and-ranking.md) | Scope authorization, hybrid Graph + Vector + Markdown retrieval & 6 intent-specific explainable ranking profiles |
| [capture-and-reconciliation.md](./capture-and-reconciliation.md) | 5-source selective capture, source reliability tiers, conflict handling & 8-step Markdown reconciliation |
| [privacy-and-retention.md](./privacy-and-retention.md) | Deterministic secret filtering, 4-scope ACLs, retention policies & tombstone-backed irreversible deletion |
| [durable-processing.md](./durable-processing.md) | Domain-split SQLite WAL (`memory_meta.db`, `memory_queue.db`, `memory_audit.db`), per-backend step state machine, idempotency, retries & crash recovery |
| [backup-and-recovery.md](./backup-and-recovery.md) | Quiesced multi-store backup protocol, tombstone replay on restore & derived-index rebuild |
| [api-and-tool-contracts.md](./api-and-tool-contracts.md) | Internal 13-module layout, Master-exposed vs internal tools, Console endpoints & 12 canonical data/API examples |
| [technology-decisions.md](./technology-decisions.md) | Evidence-based validation of LadybugDB, Chroma, LangGraph, Deep Agents, SQLite & Pydantic v2 |
| [adrs.md](./adrs.md) | Formal Memory Architecture Decision Records (`MADR-001` through `MADR-012`) |
| [implementation-roadmap.md](./implementation-roadmap.md) | Phased delivery (`M0`–`M4`), benchmark acceptance targets & verification strategy |
| [ARCHITECTURE_FREEZE.md](./ARCHITECTURE_FREEZE.md) | Independent consistency/security review and formal **CONDITIONALLY FROZEN** sign-off |

---

## 2. Purpose & Responsibilities

Butler v2 is a clean-slate, local-first personal AI Butler and multi-agent orchestration platform spanning personal assistance, research, communication, project/knowledge management, workflow scheduling, and optional smart-home/homelab automation.

Within Butler v2, the **Memory Agent (`memory-agent`)** is a **first-class system agent** — not a passive database wrapper or shared library. It runs as its own isolated `bot-worker` process under a dedicated OS UID (`butler-memory`), owns its own protected 3-layer system instructions, independent reasoning and embedding model configurations, LangGraph state machines, durable SQLite job processor, and exclusive filesystem access to `/data/memory/`.

### Core Responsibilities
1. **Selective Knowledge Capture:** Evaluate candidate observations forwarded from 5 distinct sources (user conversations, Master decisions, specialist outcomes, integration data, uploaded files) for durability, sensitivity, provenance, duplication, and scope before persisting.
2. **Authoritative Dual-Store Stewardship:** Maintain structured entities, relationships, and bi-temporal facts in an embedded **Graph DB (LadybugDB)** and human-readable narrative notes/decisions in **Markdown**, keeping both synchronized without silent overwrites.
3. **Derived Semantic Indexing:** Maintain and rebuild embeddings inside an embedded **Vector DB (Chroma)** strictly as a disposable, rebuildable index.
4. **Deep Contextual & Historical Retrieval:** Return scoped facts together with rationale, connected entities, provenance, conflict flags, and historical supersession chains — bounded to token budgets.
5. **User Transparency & Governance:** Support direct user inspection, Markdown editing with file-watcher reconciliation, provenance inspection, conflict resolution, and irreversible tombstone-enforced deletion.

---

## 3. Core Architectural Principles

1. **Agent Stewardship Over Passive Storage:** Deterministic CRUD, secret redaction, schema validation, ACL filtering, and outbox recovery execute in deterministic Python code inside `memory-agent`; LLM reasoning is invoked strictly where semantic judgement is required (entity/fact extraction, disambiguation, contradiction judgement, narrative synthesis).
2. **Dual Authoritative Sources of Truth, One Derived Index:**
   - **Graph DB (LadybugDB):** Sole source of truth for **structured entities, typed relationships, and bi-temporal facts**.
   - **Markdown (`.md`):** Sole source of truth for **human-readable narrative knowledge, architectural/personal decisions, and long-form notes**.
   - **Vector DB (Chroma):** **Derived index only** — deleting `/data/memory/index/chroma/` loses zero authoritative knowledge.
3. **Strict Star-Topology Access (`Master → Mesh Hub → Memory Agent`):** Specialist agents (`gmail-*`, `home-*`, `calendar-*`, `research-*`) **never** call `memory-agent` directly and never mount `/data/memory/`. Master mediates and scopes all specialist memory reads and outcome captures.
4. **Bi-Temporal Immutability:** Facts track both **valid time** (`valid_from`, `valid_to` — when true in reality) and **transaction time** (`recorded_at`, `superseded_at` — when Butler recorded/replaced the claim). Newer facts supersede prior facts via `[:SUPERSEDES]` edges rather than destructive in-place overwrites.
5. **Prompts Are Never Security Boundaries:** Caller identity, scope ACLs (`global`, `user`, `project`, `agent_private`), secret blocking, and type-registry constraints are enforced deterministically in the Memory API and repository layers.
6. **Single-Process Embedded Persistence, Zero Infrastructure Sprawl:** LadybugDB, Chroma `PersistentClient`, and domain-split SQLite WAL (`memory_meta.db`, `memory_queue.db`, `memory_audit.db`) all run embedded inside the single `memory-agent` worker process — zero external database containers, zero Redis/RabbitMQ, and zero single-file lock contention across processes.

---

## 4. High-Level Architecture & Component Boundaries

### Diagram 1 — High-Level Memory Agent Internal & Storage Architecture

```mermaid
flowchart TD
    subgraph HubBoundary["Trusted Mesh Hub Boundary"]
        HUB["Mesh Hub (A2A v1.0 + Control Proxy + Signed Caller Context)"]
    end

    subgraph MemWorker["Memory Agent Worker Process (butler-memory UID · 127.0.0.1:8101)"]
        API["Memory API & Auth/Scope Enforcer"]
        ORCH["Memory Orchestrator (LangGraph StateGraph)"]

        subgraph Engines["Core Domain Engines (In-Process Modules)"]
            CAP["Capture & Secret-Scrub Engine"]
            EXT["Knowledge Extraction & Entity Resolution Engine"]
            TMP["Bi-Temporal & Conflict Engine"]
            REC["Markdown Reconciliation Engine + File Watcher"]
            RET["Hybrid Retrieval & Explainable Ranking Engine"]
            PRV["Retention, Tombstone & Backup Manager"]
        end

        subgraph RuntimeInfra["Deterministic Durability & Model Adapters"]
            JOB["Durable Job & Outbox Processor"]
            LLM["Reasoning Model Adapter (init_chat_model)"]
            EMB["Decoupled Embedding Provider Adapter"]
        end

        subgraph Repos["Repository Layer (Strict Scope & Schema Guards)"]
            GREPO["GraphRepository"]
            MREPO["MarkdownManager"]
            VREPO["VectorRepository"]
            OREPO["OpsSQLiteRepository"]
        end
    end

    subgraph Storage["Exclusive Persistent Volume (/data/memory/ · 0700 butler-memory)"]
        LDB[("LadybugDB (knowledge.lbdb — Structured & Temporal SoT)")]
        MD[("Markdown Tree (markdown/*.md — Narrative SoT)")]
        CHR[("Chroma PersistentClient (index/chroma — Derived Vector Index)")]
        OPS[("ops/{memory_meta.db, memory_queue.db, memory_audit.db} (Domain-Split SQLite WAL)")]
        TMB[("journal/tombstones.jsonl (Append-Only Anti-Resurrection Log)")]
    end

    HUB <== "A2A v1.0 / Internal Control RPC" ==> API
    API --> ORCH
    API --> RET
    API --> PRV
    API --> OREPO

    ORCH --> CAP
    CAP --> OREPO
    JOB <--> OREPO
    JOB --> EXT
    JOB --> REC
    EXT --> LLM
    EXT --> TMP
    REC --> EXT
    REC --> TMP

    TMP --> GREPO
    REC <--> MREPO
    JOB --> VREPO
    VREPO --> EMB

    RET --> GREPO
    RET --> VREPO
    RET --> MREPO

    PRV --> GREPO
    PRV --> MREPO
    PRV --> VREPO
    PRV --> TMB

    GREPO --> LDB
    MREPO <--> MD
    VREPO --> CHR
    MD -. "Filesystem Events (watchfiles)" .-> REC
```

---

## 5. Integration with Master Agent & Mesh Hub

Memory access strictly obeys Butler v2's star topology ([../a2a-mesh-design.md](../a2a-mesh-design.md)).

1. **Specialist Context Hydration:** When a user request requires specialist execution (e.g., drafting an email to a client or checking project milestones), `master` first requests scoped context from `memory-agent` via `mesh-hub`, receives a compact authorized context bundle, and injects only the relevant subset into its A2A delegation call to the specialist.
2. **Post-Execution Capture:** After a specialist completes work (or during direct Master conversation), `master` evaluates whether durable facts, decisions, or outcomes emerged and submits an asynchronous `capture_memory` request to `memory-agent` via `mesh-hub`.
3. **Direct User / Console Governance:** Users inspecting memories, resolving conflicts, browsing the graph, editing Markdown in the Console Memory Inspector, or deleting records interact through authenticated `mesh-hub` `/api/v1/memory/*` endpoints, which proxy to `memory-agent` with verified `caller_principal = user:<id>` headers. Direct edits to `.md` files on disk are detected asynchronously by `memory-agent`'s file watcher.
4. **Trusted Caller Context:** `mesh-hub` strips any client-supplied identity headers and injects an HMAC-signed `X-Butler-Memory-Context` envelope (`request_id`, `caller_id`, `caller_role`, `user_id`, `authorized_scopes`, `trust_level`). `memory-agent` rejects any request missing a valid Hub signature (`401`/`403`).

### Diagram 2 — Butler Master, Mesh Hub, Specialist & Memory Agent Interaction

```mermaid
sequenceDiagram
    participant U as User (Console / Telegram)
    participant H as Mesh Hub (Policy & Auth)
    participant M as Master Agent
    participant MEM as Memory Agent
    participant SP as Specialist Agent (e.g. gmail-work)

    U->>H: "Reply to Sarah confirming the new Q1 launch date"
    H->>M: A2A message/send (trust=user_command)
    M->>H: ask_bot("memory-agent", get_memory_context: Sarah + Q1 launch, scopes=[user, project:q1])
    H->>H: Verify Master identity + sign X-Butler-Memory-Context
    H->>MEM: A2A task (signed caller=master, authorized_scopes)
    MEM->>MEM: Enforce scope ACL -> Hybrid Graph + Vector + Markdown lookup
    MEM-->>H: Scoped Context (Sarah=VP Product, Q1 launch=2027-02-15, superseded 2027-02-01)
    H-->>M: Context bundle (provenance + temporal history)
    M->>H: ask_bot("gmail-work", "Create draft to sarah@... confirming Feb 15 launch")
    H->>SP: A2A task (scoped instructions ONLY; zero direct Memory access)
    SP-->>H: Draft created (draft_id=d_892)
    H-->>M: Specialist result
    M->>H: ask_bot("memory-agent", capture_memory: outcome summary, async)
    H->>MEM: Enqueue capture job in memory_queue.db -> immediate ack
    M-->>H: Final synthesized answer
    H-->>U: "Created draft reply to Sarah confirming Feb 15 (updated from Feb 1)."
```

---

## 6. Storage Authority & Data Ownership

No piece of knowledge has ambiguous ownership across the four local stores:

| Store | Engine | Authority Level | What Lives Here | If Lost / Corrupted |
|---|---|---|---|---|
| **Structured & Temporal Store** | **LadybugDB** (`/data/memory/graph/knowledge.lbdb`) | **Authoritative** for entities, relationships, temporal facts, supersession & conflict links | `Entity`, `Fact`, `Document` metadata stubs, `Episode` provenance nodes, typed Cypher edges | Restore from latest quiesced backup + replay `operation_journal` & `tombstones.jsonl`, then reconcile newer Markdown files |
| **Narrative Store** | **Filesystem Markdown** (`/data/memory/markdown/**/*.md`) | **Authoritative** for long-form notes, architectural/personal decisions, project narratives & user-edited prose | Human-readable `.md` documents with YAML frontmatter (`doc_id`, `scope`, `version`, `entity_refs`) | Restore from Git / backup archive; structured facts purely sourced from chat remain in Graph |
| **Operational & Durability Store** | **Domain-Split SQLite WAL** (`/data/memory/ops/{memory_meta.db, memory_queue.db, memory_audit.db}` + `tombstones.jsonl`) | **Authoritative** for `type_registry`, sync hashes & tombstones (`memory_meta.db`), durable outbox (`memory_queue.db`), and rotatable audit log (`memory_audit.db`) | `memory_meta.db`, `memory_queue.db`, `memory_audit.db` | Restore `memory_meta.db` + `tombstones.jsonl`; run startup reconciliation scan |
| **Semantic Vector Store** | **Chroma `1.5.x`** (`/data/memory/index/chroma/`) | **Derived Index Only (Never Authoritative)** | Chunk embeddings of Markdown sections, active/historical `Fact` statements & `Entity` summaries + scalar filter metadata | **100% rebuildable** in place via `manage_indexes(action="rebuild")` from Markdown + LadybugDB filtered through `deletion_tombstones` |

### Diagram 7 — Data Ownership & Source-of-Truth Relationships

```mermaid
flowchart LR
    subgraph AuthSources["Authoritative Sources of Truth"]
        MD["Markdown Files (.md + Frontmatter) — Narrative & Decision Authority"]
        LDB["LadybugDB Property Graph — Entity, Relationship & Bi-Temporal Fact Authority"]
        OPS["ops/{memory_meta.db, memory_queue.db, memory_audit.db} + tombstones.jsonl — Metadata, Outbox & Deletion Authority"]
    end

    subgraph Derived["Strictly Derived & Disposable"]
        CHR["Chroma Vector Store — Semantic Similarity Index"]
    end

    MD -- "Watcher -> Reconciliation Job (Extracts Document-Backed Facts)" --> OPS
    OPS -- "Validated Graph Writes & Type Checks" --> LDB
    LDB -- "Entity/Fact Links (doc_id)" --> MD
    MD -- "Chunking + Embedding" --> CHR
    LDB -- "Fact & Entity Summary Embedding" --> CHR
    OPS -- "Tombstone Filter (Blocks Resurrection)" --> CHR
    OPS -- "Tombstone Filter" --> LDB
```

---

## 7. Lifecycle & Operational Model

1. **Boot & Self-Check:** `launcher` spawns `memory-agent` (`127.0.0.1:8101`) with scoped env (`MEMORY_DATA_DIR=/data/memory`, resolved reasoning `llm_endpoint` and embedding `llm_endpoint` configs, ephemeral `WORKER_BEARER_TOKEN`). On startup, `memory-agent`:
   - Opens `ops/{memory_meta,memory_queue,memory_audit}.db` (`WAL`, `busy_timeout=5000`, `foreign_keys=ON`), single `ladybug.Database` instance, and single `chromadb.PersistentClient(settings=Settings(anonymized_telemetry=False))`.
   - Reclaims any orphaned `in_progress` jobs left by an unclean shutdown (see [durable-processing.md](./durable-processing.md)).
   - Runs a fast mtime/SHA-256 delta scan over `/data/memory/markdown/` to catch offline file edits made while Butler was stopped, then starts the `watchfiles` async watcher.
   - Registers its A2A `AgentCard` with `mesh-hub`.
2. **Steady-State Execution:**
   - **Read Path (Synchronous, Low-Latency):** `get_memory_context`, `search_memory`, `query_graph`, and `read_knowledge` execute read-only against LadybugDB, Chroma, and Markdown (0 LLM calls required for structured/hybrid lookup unless synthesis compression is explicitly requested).
   - **Write Path (Durable Asynchronous Outbox):** `capture_memory` and Markdown file-change events run deterministic secret scrubbing first, persist an immutable job row in `memory_queue.db`, acknowledge immediately to keep user chat snappy, and execute extraction, entity resolution, temporal supersession, and vector indexing sequentially through the single-writer `DurableJobProcessor`.
   - **Explicit User Mutations (Synchronous Commit + Async Index):** User corrections (`update_memory`) and deletions (`delete_memory`) commit synchronously to `memory_meta.db` + authoritative store(s) before returning `200 OK`, ensuring immediate read-after-write consistency.
3. **Graceful Shutdown (`SIGTERM`):** Stops accepting new A2A tasks, pauses `DurableJobProcessor` at the current step boundary, executes LadybugDB `CHECKPOINT`, closes Chroma and SQLite cleanly, and deregisters from `mesh-hub`.

---

## 8. Phased Implementation Summary

Detailed milestones, POCs, and benchmark targets are specified in [implementation-roadmap.md](./implementation-roadmap.md):

- **Phase M0 — Runtime Validation Gate (1–2 Days):** Validate LadybugDB wheel/concurrency/export, Chroma `1.5.x` `PersistentClient` filter/rebuild on Windows + Linux, and remote oMLX `/v1/embeddings` throughput.
- **Phase M1 — Authoritative Spine (SQLite Ops + LadybugDB + Markdown + Master Access):** Ship `memory_meta.db` + `memory_queue.db` + `memory_audit.db`, baseline `type_registry`, LadybugDB bi-temporal schema, Markdown manager, deterministic secret filter, and Master A2A tools.
- **Phase M2 — Chroma Derived Index, Hybrid Retrieval & Automatic Capture:** Ship decoupled `EmbeddingProvider`, Chroma indexing, 6 intent-specific hybrid ranking profiles, and 5-source selective capture + entity resolution.
- **Phase M3 — Live Markdown Watcher, Reconciliation, Conflict UI & Tombstone Deletion:** Ship `watchfiles` daemon, 8-step non-destructive Markdown-to-Graph reconciliation, conflict surfacing, retention sweeps, and irreversible tombstone deletion + quiesced backup/restore.
- **Phase M4 — Selective Deep Synthesis & Console Knowledge Explorer:** Optional Deep Agents synthesis mode (`StateBackend` only) for cross-project research compaction and interactive Console Graph/Timeline/Markdown browser.
