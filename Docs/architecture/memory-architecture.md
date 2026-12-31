# Butler v2 — Memory Architecture Overview & Layer Taxonomy

**Authoritative Scope:** Five-layer separation between transient execution state, sessions, prompts/skills, and persistent Butler knowledge; executive summary of the finalized first-class **Memory Agent (`memory-agent`)**; and pointer to the complete specification in [`./memory-agent/README.md`](./memory-agent/README.md).
**Detailed Specification Suite:** [memory-agent/README.md](./memory-agent/README.md) · [memory-agent/ARCHITECTURE_FREEZE.md](./memory-agent/ARCHITECTURE_FREEZE.md) · [memory-agent/adrs.md](./memory-agent/adrs.md)

---

## 1. Five Distinct "Memory" Layers (Zero Conflation)

Many agent systems fail because they conflate execution checkpoints, chat transcripts, prompt instructions, and long-term factual/narrative knowledge into one bucket. Butler v2 separates all five layers strictly:

| Layer | What It Is | Physical Storage | Sole Owner | Lifecycle | Accessible by Sibling Specialists? |
|---|---|---|---|---|---|
| **1. Execution Checkpoints** | Transient LangGraph super-step snapshots & HITL `interrupt()` state | `/data/bots/<id>/checkpoints.db` (`AsyncSqliteSaver`) | Individual `bot-worker` | Short-lived (pruned after 30 days) | **Never** |
| **2. Ephemeral Working Scratchpad** | Thread-scoped virtual files (`StateBackend`) on opt-in Deep Agents bots | Inside thread checkpoint state (zero host disk) | Opt-in `deep_agent` worker | Thread-scoped | **Never** |
| **3. Conversation Sessions & Usage Ledger** | Human-readable chat transcripts, task status, token/latency/cost logs | `/data/bots/<id>/sessions.db` | Individual `bot-worker` (proxied to Console via Hub) | User-managed | **Never** |
| **4. Agent Instructions & Skills** | 3-layer system prompts (`Layer 1` code + `Layer 2/3` in `registry.db`) | `data/control/registry.db` (`agent_prompt_versions`) | Control Plane (`provisioning` / `mesh-hub`) | Versioned with 1-click rollback | **Never** |
| **5. Persistent Butler Knowledge & Temporal Memory** | Structured entities, bi-temporal facts, narrative Markdown decisions/notes & derived semantic vectors across `global`, `user`, `project`, and `agent_private` scopes | `/data/memory/` (`knowledge.lbdb` + `markdown/*.md` + `ops/{memory_meta,memory_queue,memory_audit}.db` + derived `chroma/`) | **First-Class `memory-agent` ONLY** (`uid: butler-memory`) | Long-term bi-temporal + tombstone deletion | **Never directly — strictly via `Specialist -> Master -> Mesh Hub -> memory-agent`** |

> **Deep Agents `/memories/` Policy:** Butler disables Deep Agents' built-in cross-thread `/memories/` convention so no worker creates uninspectable memory silos outside `memory-agent`.

---

## 2. Finalized First-Class Memory Agent Summary

The earlier FTS5-only placeholder draft is **superseded** by the finalized Memory Agent architecture in [`./memory-agent/README.md`](./memory-agent/README.md):

1. **First-Class System Agent (`memory-agent`):** Runs as its own isolated `bot-worker` with protected instructions, independent reasoning and embedding model configs (`llm_endpoints`), LangGraph orchestration, deterministic `SecretScrubber`, and domain-split SQLite WAL stores (`memory_meta.db`, `memory_queue.db`, `memory_audit.db`).
2. **Complementary Storage Authority (Zero Source-of-Truth Ambiguity):**
   - **LadybugDB (`knowledge.lbdb`):** **Authoritative** for structured `Entity` nodes, `RELATED` summary edges, and explicit bi-temporal `Fact` nodes (`valid_from`, `valid_to`, `recorded_at`, `superseded_at`, `SUPERSEDES`, `CONFLICTS_WITH`).
   - **Markdown (`markdown/**/*.md`):** **Authoritative** for human-readable narrative notes, architectural/personal decisions, and user-edited documents. UI saves (`PUT /api/v1/memory/documents/{doc_id}`) and `memory-agent` (`save_note`) index immediately into `VectorRepository`, while Hub's periodic `MarkdownReconciler.reconcile_all()` catches direct on-disk edits non-destructively (replacing stale doc vectors before re-indexing sections).
   - **Chroma (`1.5.x` `PersistentClient`):** **Derived semantic index only** (`anonymized_telemetry=False`) — 100% disposable and rebuildable via blue/green collection generations ([memory-agent/vector-and-embeddings.md](./memory-agent/vector-and-embeddings.md)). Indexes `fact`, `entity` (compact 1-line canonical property cards from Harvest & UI edits), and `markdown` chunks; `RetrievalEngine` filters low-relevance noise (`min_rerank_score=0.25`) when the neural reranker is enabled.
3. **Strict Star-Topology Access & Scopes:** Specialists never call `memory-agent` directly. `Master` mediates and scopes all context hydration and selective 5-source capture across `global`, `user`, `project`, and `agent_private` boundaries, enforced server-side via Hub-signed `X-Butler-Memory-Context` ([memory-agent/privacy-and-retention.md](./memory-agent/privacy-and-retention.md)).
4. **Irreversible Tombstone Deletion & Quiesced Backups:** Deletions record hashed tombstones in `memory_meta.db` and append-only `tombstones.jsonl` **before** purging Chroma, Markdown, and LadybugDB, replaying tombstones during index rebuilds and backup restores so forgotten memories never resurrect ([memory-agent/backup-and-recovery.md](./memory-agent/backup-and-recovery.md)).
