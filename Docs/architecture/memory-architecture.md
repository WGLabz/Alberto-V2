# Butler v2 — Memory Architecture

**Authoritative Scope:** Critical challenge of the initial 3-engine memory proposal, clear 5-layer memory taxonomy (separating checkpoints, Deep Agents scratchpad, sessions, skills, and household knowledge), Markdown + SQLite FTS5 baseline, staged Vector/Graph adoption gates, ownership, permissions, and retention.
**Related Documents:** [architecture-review.md](./architecture-review.md), [framework-evaluation.md](./framework-evaluation.md), [control-plane-design.md](./control-plane-design.md), [implementation-roadmap.md](./implementation-roadmap.md)

---

## 1. Challenge to the Initial Proposal

The initial Butler v2 draft proposed an out-of-the-box `memory-bot` internally running **three storage engines** (Markdown `.md` files + Vector DB + Knowledge Graph) in Phase 0–1.

**Architectural Pushback:**
1. **Unjustified Day-1 Complexity:** Running ChromaDB/embeddings + a Graph DB + entity extraction LLM pipelines in Phase 0–1 recreates Alberto v1's heaviest maintenance burden (embedding model downloads, vector index drift, ontology extraction errors, extra RAM on a home server).
2. **Real Household Memory Volume:** A personal home butler typically accumulates hundreds to low thousands of durable facts/notes over years (preferences, house maintenance notes, contacts, routines, recipes, warranty details). At this scale, **plain Markdown files + SQLite FTS5 (BM25 full-text search)** delivers sub-10ms retrieval, 100% transparency, zero external binaries, and zero embedding drift.
3. **Clean Decoupling Still Preserves Future Upgrades:** Because all household memory sits behind **`memory-bot` (A2A) → `memory-mcp` (MCP)**, starting with Markdown + FTS5 and adding Vector or Graph *later* as optional secondary indexes requires **zero changes** to Master, other bots, or the Console!

---

## 2. Five Distinct "Memory" Layers (No Conflation)

Alberto v1 and many agent frameworks blur very different concepts under the single word "memory." Butler v2 strictly separates all five:

| Layer | What It Stores | Physical Storage | Owner | Scope / Lifetime | Cross-Bot Access? |
|---|---|---|---|---|---|
| **1. Graph Execution State (LangGraph Checkpoints)** | Serialized graph super-steps, pending `interrupt()` payloads | `data/bots/<id>/checkpoints.db` | Each bot's `AsyncSqliteSaver` | Single thread; prunable (30-day TTL) | **Never** |
| **2. Task Working Scratchpad (Deep Agents `StateBackend`)** | Intermediate research drafts, large tool output offloads, `write_todos` | Inside `checkpoints.db` (`StateBackend` — in-memory/checkpointed) | Opt-in `deep_agent` bot only | Single task/thread; discarded on prune | **Never** |
| **3. Bot Application Sessions** | Human-readable chat transcripts, timestamps, token/cost ledger | `data/bots/<id>/sessions.db` | Each bot's `SessionManager` | Per bot; user-deletable | **Never** (only Owner views via Console) |
| **4. Bot Procedural Skills** | Reusable domain playbooks & instructions (e.g., how to debug an HA automation) | `data/bots/<id>/skills/*.md` | Specific bot | Per bot; curated by owner | **Never** |
| **5. Shared Household Knowledge (Persistent Memory)** | Durable personal/home facts, preferences, maintenance logs, contacts, notes | `data/memory/notes/*.md` + `data/memory/memory_fts.db` | **`memory-bot` / `memory-mcp` ONLY** | Long-term durable; explicit edit/delete | **Via A2A to `memory-bot` (through Master / User only)** |

> [!IMPORTANT]
> **Deep Agents `/memories/` policy:** Butler disables Deep Agents' built-in cross-thread `/memories/` store convention so Deep Agents bots do not create hidden, uninspectable memory silos outside `memory-bot`. Any durable household fact discovered by a Research Bot is returned to Master, which explicitly stores it via `memory-bot`.

---

## 3. Recommended Staged Memory Architecture

```mermaid
flowchart LR
    M["Master / User (via Mesh Hub A2A)"] --> MB["memory-bot (Thin LangGraph Agent)"]
    MB -- "MCP" --> MMCP["memory-mcp (Deterministic Server)"]

    subgraph Storage["data/memory/ (Owned Solely by memory-mcp)"]
        MD["Source of Truth: Markdown (.md + YAML frontmatter)"]
        FTS["Phase 0–1 Index: SQLite FTS5 (BM25 keyword + tag filter)"]
        VEC["Phase 4 Optional Index: sqlite-vec + Local Embeddings"]
        KG["Phase 4+ Gated Index: Lightweight SQLite Entity-Relation Graph"]
    end

    MMCP --> MD
    MD -- "deterministic rebuildable index" --> FTS
    MD -. "optional Phase 4" .-> VEC
    MD -. "gated Phase 4+" .-> KG
```

### Stage 1 — Phase 0 & 1 (Mandatory Baseline): Markdown + SQLite FTS5
- **Source of truth:** Plain `.md` files with minimal YAML frontmatter under `data/memory/notes/<category>/<slug>.md`:
  ```markdown
  ---
  id: mem_boiler_filter
  category: home_maintenance
  tags: [boiler, hvac, maintenance]
  updated_at: 2026-12-06T12:00:00Z
  source: user_command
  ---
  The boiler filter is a 16x25x1 MERV-11 and should be replaced every 6 months. Last replaced Nov 2026.
  ```
- **Retrieval (`memory_fts.db`):** SQLite FTS5 virtual table (`porter unicode61` tokenizer) indexing `title`, `category`, `tags`, and `body`.
- **Why this is rock-solid:**
  - Owner can open, edit, Git-backup, or delete any memory file in any text editor or via the Console Memory Inspector.
  - Deleting `memory_fts.db` and restarting `memory-mcp` rebuilds the entire index deterministically from the `.md` files in milliseconds.
  - Zero GPU/embedding model downloads in Phase 0–1.

### Stage 2 — Phase 4 (Optional Enhancement): Local Vector Search
- **Trigger criteria (do NOT build until observed):** Build only if real usage shows frequent semantic misses where FTS5 keyword/tag search fails (e.g., searching *"that guy who fixed our roof"* when the note says *"Apex Contractors — shingle repair"*).
- **Recommended implementation:** `sqlite-vec` extension inside `memory_fts.db` (single SQLite file!) + embeddings via either the LAN **oMLX** `/v1/embeddings` endpoint (zero local model/ONNX weight on Butler host) or local FastEmbed (`BAAI/bge-small-en-v1.5`), combined with FTS5 via Reciprocal Rank Fusion (RRF). Markdown `.md` remains the sole source of truth; vectors remain a rebuildable derived index.

### Stage 3 — Phase 4+ (Strictly Gated): Knowledge Graph
- **Trigger criteria:** Do **not** implement unless demonstrated use cases require multi-hop relational traversal (e.g., *"which devices depend on Breaker 4 and were installed by Vendor X?"*) that flat Markdown + hybrid search cannot answer cleanly.
- **Anti-bloat rule:** If ever added, store edges in two plain SQLite tables (`entities`, `relations`) derived from Markdown frontmatter/links rather than introducing an extra graph database engine (no Ladybug/Neo4j).

---

## 4. `memory-mcp` Tool Contract

| Tool | Behaviour | Side Effect |
|---|---|---|
| `memory_search(query, category?, tags?, limit=10)` | BM25 FTS5 search (+ RRF vector in Phase 4) returning ranked snippets + note IDs | Read-only |
| `memory_read(note_id)` | Returns full Markdown content & frontmatter | Read-only |
| `memory_list(category?, limit=50)` | Lists note titles, categories, tags, and updated timestamps | Read-only |
| `memory_write(title, category, tags, content, note_id?)` | Creates or updates `.md` file atomically and updates FTS5 index | Write (audited) |
| `memory_delete(note_id)` | Soft-deletes to `data/memory/.trash/` (30-day recovery) and removes from FTS5 index | Write (audited; HITL optional for bulk delete) |

---

## 5. Ownership, Permissions, Retention & Privacy

1. **Ownership & Write Access:**
   - Only `memory-bot` connects to `memory-mcp`.
   - `untrusted_input` bots (like `gmail-bot`) **cannot** write directly to household memory (blocks persistent prompt-injection poisoning!). Only `user_command` requests (via Master or direct User → `memory-bot` chat) can write or delete household memories.
2. **Retention & Deletion:**
   - **Household memory (`data/memory/`):** Indefinite until explicitly deleted by the owner; soft-deleted to `.trash/` for 30 days before permanent purge.
   - **LangGraph checkpoints (`checkpoints.db`):** Automated daily prune of completed threads older than 30 days (configurable); active/pending HITL threads are never pruned.
   - **Bot sessions (`sessions.db`):** Owner-controlled retention (default 90 days or unlimited) with 1-click delete thread in Console.
   - **Audit log (`control.db` `activity_log`):** Rolling 90-day retention (configurable).
3. **Backup & Portability:** Backing up `data/control.db`, `data/master.key`, and `data/memory/notes/` preserves 100% of configuration and household knowledge in standard SQLite + plain Markdown.
