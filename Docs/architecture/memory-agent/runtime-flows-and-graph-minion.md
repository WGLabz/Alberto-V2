# Memory Agent & Graph Minion — Live Runtime Flows (Current Implementation)

**Authoritative Scope:** End-to-end guide to how Alberto v2's Memory subsystem executes in production today — bridging the frozen `memory-agent` architecture with the Hub-hosted **Graph Minion (`graph-minion`)**, in-memory **`AgentEventBus`**, single-writer `/internal/memory/*` Hub proxy, and interactive `/memory` Graph Explorer.
**Related Documents:** [README.md](./README.md) · [graph-schema.md](./graph-schema.md) · [temporal-model.md](./temporal-model.md) · [retrieval-and-ranking.md](./retrieval-and-ranking.md)

---

## 1. End-to-End Runtime Topology

To prevent multi-process SQLite/LadybugDB/Chroma lock contention while keeping specialist workers isolated, **Mesh Hub hosts the single-writer Memory repositories** (`GraphRepository`, `MarkdownManager`, `VectorRepository`, `MemoryAPI`, `RetrievalEngine`) and **Graph Minion (`GraphMinionService`)** in-process, while `memory-agent` runs as an isolated A2A specialist bot calling Hub via `memory-mcp` over `/internal/memory/*`.

```mermaid
flowchart LR
    U["User Chat (Web / Mobile / Telegram)"] --> HUB["Mesh Hub (/api/v1/chat)"]
    HUB -- "1. Pre-turn Recall (400 tok)" --> RET["RetrievalEngine (Graph + Chroma + MD)"]
    HUB -- "2. A2A SendMessage" --> M["Butler Master"]
    HUB -- "3. chat.turn_completed (In-Memory AgentEventBus)" --> EB["AgentEventBus"]
    EB -- "4a. Online/Sleeping -> Wake & Observe" --> MEM["memory-agent (A2A Bot + memory-mcp)"]
    EB -- "4b. Fallback -> memory.graph_requested" --> GM["graph-minion (Hub-Hosted Minion)"]
    MEM -- "POST /internal/minions/graph/extract" --> GM
    MEM -- "POST /internal/memory/{search,facts,notes,forget}" --> HUB
    GM -- "Structured GraphExtractionBatch + Dedup" --> STORE["LadybugDB + Chroma + Ops SQLite"]
    GM -- "memory.graph_updated -> Projector" --> VWS["VillageEventBus (WS /api/v1/ws/village)"]
```

---

## 2. Four Core Memory Flows

### 2.1 Pre-Turn Recall (Synchronous, Low-Latency)
When the user sends a message to `master` via `POST /api/v1/chat/master`:
1. Hub invokes `RetrievalEngine.retrieve(default_owner_scope_token("master"), query=body.message, max_tokens=400)` directly in-process (zero extra LLM hop).
2. Top-4 relevant facts/snippets are prepended as `[Relevant Memory Context]` before `[User Message]` so Butler Master has instant recall without burning a delegation round-trip.

### 2.2 Post-Turn Conversation Observer (Async via `AgentEventBus`)
After any non-`memory-agent` chat turn finishes (and user input length `>= 15` chars):
1. Hub publishes `chat.turn_completed` onto the fast in-memory `AgentEventBus` (`hub/event_bus.py`) carrying `correlation_id`, `session_id`, `agent_id`, `user_msg`, and `bot_reply`.
2. Subscriber `memory-agent` checks `hub.resolve_agent_state("memory-agent")`:
   - If `online` or `sleeping`: transparently wakes `memory-agent` and delegates a `[Conversation Observer]` prompt via A2A (`context_id=f"obs_{session_id}"`). `memory-agent` decides whether to call `extract_to_graph(text)`, `save_note(...)`, or reply `NO_MEMORY`.
   - If `offline`: Hub falls back by publishing `memory.graph_requested` directly to `graph-minion`.
3. Any transient failure retries with exponential backoff; terminal failures or queue saturation write asynchronously to `event_bus_dlq` (`runtime_state.db`) for inspection/replay via `/api/v1/system/events/dlq`.

### 2.3 Structured E-R Extraction (`graph-minion`)
`GraphMinionService` (`agents/minions/graph/service.py`) is a non-chat, Hub-hosted Minion (`category="minion"`, `avatar_style="minion"`) with its own editable `prompt.md` + `skills.md` and per-minion LLM config (`agent_runtime_configs`):
1. Emits live ephemeral Village telemetry (`mesh.message_routed` from `caller -> graph-minion`, `phase: sent -> replied -> completed`).
2. Loads up to 50 existing entities (`list_entity_index`) to encourage canonical ID reuse and avoid duplicate nodes.
3. Calls `model.with_structured_output(GraphExtractionBatch, method="json_schema")`.
4. Normalizes IDs via shared `normalize_entity_id()` (`agents/bots/memory/scopes.py`, mapping `"user"/"me"/"i"/"owner"` -> `"owner"`).
5. Dynamically registers any new entity types & predicates in `memory_meta.db` (`ensure_entity_type_registered`, `ensure_predicate_registered`).
6. Persists entities (`upsert_entity`), unary attributes (`HAS_PROPERTY`), and relationships via `MemoryAPI.update_memory_fact()` (enforcing `SecretScrubber` + bi-temporal supersession + normalized statement dedupe) and updates derived Chroma vectors (`VectorRepository.upsert`).
7. Publishes `memory.graph_updated` onto `AgentEventBus`, which the Hub `village-projector` forwards to `VillageEventBus` (`activity.appended`).

### 2.4 Direct User Governance & Bi-Temporal Graph Explorer (`/memory`)
Owner APIs under `/api/v1/memory/*` (`api/v1/memory.py`) power the 3-pane `/memory` UI:
- **`GET /api/v1/memory/graph?as_of=&entity_id=&scope=&include_historical=`:** Returns typed `nodes`, `edges`, `facts`, and `timeline_points` for the interactive VueFlow Knowledge Graph & bi-temporal timeline scrubber.
- **`GET/PUT /api/v1/memory/documents`:** Path-jailed Markdown vault with SHA-256 `if_match_hash` optimistic concurrency (`409 CONFLICT_HASH_MISMATCH`).
- **`GET /api/v1/memory/vectors` & `PUT /api/v1/memory/embeddings/config`:** Inspects Chroma index counts, embedding model/dimensions, fallback status, and reconfigures/rebuilds vectors (`POST /api/v1/memory/admin/rebuild-vectors`).
- **`DELETE /api/v1/memory/records/{target_id}`:** Irreversible deletion writing `tombstones.jsonl` + deleting from LadybugDB, Markdown, and Chroma to guarantee anti-resurrection across backups/restores.
