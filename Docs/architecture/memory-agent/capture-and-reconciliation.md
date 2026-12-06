# Memory Agent — Capture, Source Reliability & Markdown Reconciliation

**Authoritative Scope:** Selective 5-source memory capture, 3-stage ingestion separation (`SourceEvent -> MemoryCandidate -> PersistedMemory`), source reliability hierarchy with domain overrides, contradiction/supersession rules, and the 8-step non-destructive Markdown-to-Graph reconciliation pipeline.
**Related Documents:** [data-model.md](./data-model.md), [temporal-model.md](./temporal-model.md), [markdown-architecture.md](./markdown-architecture.md), [durable-processing.md](./durable-processing.md)

---

## 1. Selective 5-Source Capture Policy

Memory capture is automatic by default but **strictly selective and source-aware**. Neither Master nor `memory-agent` ever dumps bulk external payloads into storage.

| # | Capture Source | What Master Forwards | What Is Deterministically Rejected / Excluded | Default Target Store(s) |
|---|---|---|---|---|
| **1** | **User Conversations** | User statements containing durable facts, personal preferences, plans, relationships, or explicit corrections | Small talk, transient one-off questions (*"What's 42 * 19?"*), ephemeral debugging paste, raw credentials | Graph (`Fact`/`Entity`) + `users/<id>/preferences/*.md` when narrative |
| **2** | **Master Agent Decisions & Interactions** | Architectural choices, cross-domain plans, user-approved workflow rules, resolved ambiguity decisions | Routine routing traces (already in `audit_logs.db` `activity_log`), intermediate retries | Graph (`Decision` + `Fact`) + `decisions/*.md` or `projects/<slug>/decisions/*.md` |
| **3** | **Specialist Execution Summaries** | High-signal outcome summaries (`<= 1 KB`) forwarded by Master (e.g., *"Sent contract v2 to Sarah; awaiting sign-off by Friday"*) | Raw MCP tool JSON payloads, verbose HTTP bodies, polling ticks | Graph (`Episode` + `Fact`); `agents/<id>/*.md` only for reusable agent operational lessons |
| **4** | **Integration Data Retrieved by Agents** | Specific user-relevant entities/events surfaced during an active task (e.g., confirmed flight/meeting milestone or project repo metadata) | **Entire email inboxes**, bulk calendar dumps, unread newsletter streams, raw webhook floods | Graph (`Entity` + `Fact` with `source_tier=3` & external URI `source_ref`) |
| **5** | **User-Uploaded Documents & Files** | Relevant extracted decisions, entities, and structured facts + optional curated Markdown summary after relevance assessment (`<= 10 MB` text/PDF/MD/DOCX via quarantined staging) | Irrelevant boilerplate pages, binary blobs, files containing private keys/env secrets | Curated note in `markdown/knowledge/` or `projects/` + linked Graph `Document`/`Fact`s |

---

## 2. Three-Stage Capture Separation

Every ingested observation progresses through three distinct representations so unverified extractions never pollute authoritative stores:

1. **Stage A — Original `SourceEvent` (`Episode` / Staging Payload):**
   - Scrubbed synchronously by `SecretScrubber` **before** touching disk or LLM prompts. If high-confidence credentials/private keys are detected (`sk-...`, `BEGIN PRIVATE KEY`, OAuth bearer tokens, `.env` assignments), the secret span is redacted (`[REDACTED_SECRET]`) or the capture is rejected with an audit warning.
   - Persisted inside `memory_jobs.payload_json` + lightweight `Episode` (`ep_*`) metadata.
2. **Stage B — Extracted `MemoryCandidate` (Ephemeral Structured Proposal):**
   - `KnowledgeExtractionEngine` invokes `memory-agent`'s reasoning model with `.with_structured_output(ExtractionBatch, method="json_schema")` to produce zero or more `MemoryCandidate` items (`worth_storing: bool`, `candidate_entities`, `candidate_facts`, `narrative_markdown_delta`, `temporal_hints`, `extracted_confidence`).
   - Ephemeral noise (`worth_storing == False` or `extracted_confidence < 0.45`) stops here — zero Graph/Markdown churn.
3. **Stage C — Validated & Persisted Memory (`Entity` / `Fact` / `Document`):**
   - Deterministic validators check `type_registry`, `deletion_tombstones` (preventing re-capture of forgotten facts unless `source_tier <= 2` explicit user re-addition!), entity resolution, source-tier ceiling, and temporal conflict rules before committing to LadybugDB, Markdown, and Chroma.

### Diagram 3 — Memory Capture Lifecycle

```mermaid
sequenceDiagram
    participant M as Master Agent
    participant H as Mesh Hub
    participant API as Memory API + SecretScrubber
    participant OPS as memory_queue.db (Durable Outbox)
    participant WORK as DurableJobProcessor + ExtractionEngine
    participant LDB as LadybugDB + Markdown
    participant CHR as Chroma Index

    M->>H: capture_memory(source_kind, summary_payload, target_scope)
    H->>API: Signed A2A task (verified caller=master, authorized_scopes)
    API->>API: Deterministic SecretScrubber + size/rate guard
    alt Contains raw credential / secret block
        API-->>H: Reject or redact secret span + log security warning
    end
    API->>OPS: INSERT memory_jobs (type='capture', status='queued', payload)
    API-->>H: Accepted (job_id, status='queued') [<20ms]
    WORK->>OPS: Claim job -> Step 1: Extract MemoryCandidates (json_schema)
    alt worth_storing == false (ephemeral noise)
        WORK->>OPS: Mark job status='completed_noop'
    else Durable candidates extracted
        WORK->>WORK: Entity Resolution + Type Registry Check + Tombstone Check
        WORK->>WORK: Source Reliability & Bi-Temporal Conflict Evaluation
        WORK->>LDB: Commit Episode + Entities + Facts (+ supersession/conflict edges) & optional Markdown
        WORK->>OPS: Mark graph_step='done', markdown_step='done'
        WORK->>CHR: Embed & upsert Fact/Entity/Markdown chunks
        WORK->>OPS: Mark vector_step='done', job status='completed'
    end
```

---

## 3. Source Reliability Hierarchy & Domain Overrides

### 3.1 Baseline Reliability Tiers

| Tier | `source_type` | Base Prior | Confidence Ceiling | Auto-Supersede Power |
|---|---|---|---|---|
| **1 (Highest)** | `user_explicit_correction` | `0.98` | `1.00` | Can supersede or retract **any** prior tier (`1..7`) |
| **2** | `user_approved_markdown` | `0.95` | `0.98` | Can supersede Tiers `2..7` (flags conflict against recent Tier 1 correction if contradictory) |
| **3** | `verified_integration_fact` | `0.92` | `0.96` | Can supersede Tiers `3..7` on structured external state |
| **4** | `user_explicit_statement` | `0.88` | `0.95` | Can supersede Tiers `4..7` for personal/project intent |
| **5** | `specialist_summary` | `0.75` | `0.85` | Can supersede Tiers `5..7`; marks `'disputed'` against Tiers `1..4` |
| **6** | `uploaded_file` | `0.65` | `0.85` | Cannot silently overwrite Tiers `1..4`; creates `'disputed'` link if contradictory |
| **7 (Lowest)** | `llm_inference` | `0.50` | `0.70` | **Never** supersedes Tiers `1..6`; stored only if non-contradictory (or discarded) |

### 3.2 Domain-Specific Precedence Overrides
A single rigid global ordering fails on certain domains. `TemporalAndConflictEngine` applies two deterministic domain overrides:
1. **Personal Preferences, Identity & Goals (`predicate == 'PREFERS'` or `scope == 'user'` profile):** User's own explicit voice (`Tier 1`, `Tier 2`, `Tier 4`) **always beats** `Tier 3` (`verified_integration_fact`). An external app setting never overrides what the user says they prefer.
2. **Live External System State (`Event.scheduled_start`, Git commit SHA, invoice amount from authoritative API):** Fresh `Tier 3` (`verified_integration_fact` with newer timestamp) **outweighs** an older casual `Tier 4` conversational mention (*"I think the meeting was at 3pm"* vs Google Calendar's verified `3:30pm` invite), closing the older statement cleanly or flagging if the user stated an intent to reschedule.

### 3.3 Contradiction & Supersession Decision Matrix (For `single_active` Predicates)

When incoming candidate `Fact_new` (`tier_new`, `conf_new`, `valid_from_new`) collides with active `Fact_old` (`tier_old`, `conf_old`):
- **Exact Duplicate (`fact_fingerprint` match):** Boost `Fact_old.confidence = min(ceiling, max(conf_old, conf_new) + 0.02)`, link new `Episode` via `[:EXTRACTED_FROM]` — **zero duplicate `Fact` node created**.
- **Genuine State Evolution (`tier_new <= tier_old + 1` AND temporal shift / explicit update cue):** Close `Fact_old` (`valid_to = valid_from_new`, `superseded_at = now`, `status = 'historical'` or `'superseded'`), insert `Fact_new` (`status = 'active'`), link `(Fact_new)-[:SUPERSEDES]->(Fact_old)`.
- **Explicit Error Correction (`tier_new == 1`):** Mark `Fact_old.status = 'retracted'`, insert `Fact_new` (`status = 'active'`), link `[:SUPERSEDES {reason: 'error_correction'}]`.
- **Ambiguous Contradiction (`tier_new` within 1 tier of `tier_old`, overlapping `valid_from..valid_to`, no temporal evolution cue):** Keep `Fact_old` (`status = 'active'`), insert `Fact_new` (`status = 'disputed'`), write `(Fact_new)-[:CONFLICTS_WITH]->(Fact_old)`, and surface conflict badge in Console / next Master retrieval.
- **Weak Contradiction (`tier_new >= 6` vs `tier_old <= 4`, e.g., LLM inference contradicting verified fact):** **Reject** `Fact_new` from active graph (`operation_journal` logs `rejected_low_tier_contradiction`); `Fact_old` remains untouched.

---

## 4. Eight-Step Markdown-to-Graph Synchronisation & Reconciliation

Editing any `.md` file under `/data/memory/markdown/` triggers a controlled, idempotent reconciliation flow that **never silently overwrites user prose or corrupts conflicting graph data**.

### Diagram 5 — Markdown-to-Graph Reconciliation Flow

```mermaid
flowchart TD
    EDIT["1. User Edits / Saves or Deletes .md File"] --> WATCH["2. watchfiles Watcher (500ms Debounce + Self-Write Hash Filter)"]
    WATCH --> ENQ["3. Upsert Coalesced Job in memory_queue.db (idempotency: doc_path + content_hash)"]
    ENQ --> PARSE["4. Parse UTF-8 & YAML Frontmatter + SecretScrubber"]

    PARSE -- "Invalid YAML / Scope Mismatch" --> ERR["Set sync_status='parse_error' (Keep User File Intact & Alert Console)"]
    PARSE -- "Valid Markdown" --> EXTRACT["5. Diff Against Previous Synced Snapshot & Extract Structured Facts"]

    EXTRACT --> VALIDATE["6. Validate Against Type Registry & Existing Graph Facts"]
    VALIDATE -- "Clean Evolution / Document-Owned Facts" --> APPLY["Apply Graph Updates: Insert New Facts & Supersede Removed Doc-Owned Facts"]
    VALIDATE -- "Conflicts with Higher-Tier External/Correction Fact" --> CONFLICT["Keep User Markdown Untouched; Insert Disputed Fact + CONFLICTS_WITH; sync_status='conflict'"]

    APPLY --> VEC["7. Re-Chunk Changed Sections & Upsert/Prune Chroma Vectors"]
    CONFLICT --> VEC
    VEC --> SYNCED["8. Update document_sync_state (last_synced_hash, version, sync_status)"]
```

### Failure & Edge-Case Guarantees
1. **Invalid Markdown / Broken YAML Frontmatter:** File on disk is **never reverted or overwritten**. `document_sync_state.sync_status = 'parse_error'` stores the exact YAML error message; prior synced Graph facts and Chroma chunks remain queryable until user saves valid YAML.
2. **Rapid Saves / Duplicate File Events:** `watchfiles` batches filesystem bursts over a `500ms` settle window, and `memory_jobs` coalesces any `queued` reconciliation job for the same `rel_path` — typing `Ctrl+S` ten times runs extraction **once** on the latest bytes.
3. **Removed Paragraphs Inside an Edited Note:** `ReconciliationEngine` compares newly extracted `fact_fingerprint`s for `doc_id` against existing Graph facts linked via `(f:Fact)-[:DOCUMENTED_IN]->(d:Document {id: doc_id})`:
   - If a previously extracted fact is no longer present in the Markdown **and** has no other independent provenance (`EXTRACTED_FROM` another episode), it transitions cleanly to `status = 'superseded'` (`superseded_at = now`).
   - If the fact also has independent Tier 1/3 provenance outside `doc_id`, only the `DOCUMENTED_IN` edge to `doc_id` is removed!
4. **Conflicting Edits vs Tier 1 User Correction in Graph:** If user edits a note in a way that contradicts a newer Tier 1 correction on another entity, neither the Markdown file nor the Tier 1 fact is destroyed — the new claim is linked via `CONFLICTS_WITH` (`sync_status = 'conflict'`) for 1-click resolution in Console.
5. **Restart Recovery:** On boot, `ReconciliationEngine` compares `(rel_path, mtime_ns, sha256)` on disk against `document_sync_state` in `memory_meta.db` and automatically enqueues reconciliation jobs for any files added, modified, or deleted while Butler was offline.
6. **Reverse Drift Guard (`update_memory` on a Markdown-Linked Fact):** If a user submits a direct Tier 1 `update_memory` correction via chat/API on a `Fact` that also carries a `DOCUMENTED_IN` link to an existing `.md` file, `memory-agent` updates the Graph `Fact` immediately, updates `document_sync_state.sync_status = 'pending_doc_review'`, and surfaces a 1-click diff suggestion in Console rather than silently rewriting user prose on disk.
