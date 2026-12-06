# Memory Agent — Privacy, Scopes, Retention & Irreversible Deletion

**Authoritative Scope:** Memory scope boundaries (`global`, `user`, `project`, `agent_private`), server-side access enforcement, pre-persistence secret and sensitive-data filtering, retention policies, and tombstone-guaranteed irreversible deletion across Graph, Markdown, Chroma, and backups.
**Related Documents:** [README.md](./README.md), [data-model.md](./data-model.md), [backup-and-recovery.md](./backup-and-recovery.md), [api-and-tool-contracts.md](./api-and-tool-contracts.md)

---

## 1. Memory Scopes & Server-Side Access Matrix

Every `Entity`, `Fact`, `Document`, `Episode`, and Chroma vector carries mandatory `(scope, owner_id, sensitivity)` fields. Access control is enforced deterministically in `MemoryAPI` and every `Repository` query — **never delegated to prompt instructions**.

| Scope | `owner_id` Format | Intended Contents | Who Can Read (via `mesh-hub` + Master) | Who Can Trigger Capture / Write |
|---|---|---|---|---|
| **`global`** | `"system"` | Shared household/platform topology, non-personal system facts (e.g., *"oMLX runs on Mac mini"*) | `master`, `user` (and passed by Master to specialists as needed) | `user`, `master` |
| **`user`** | `"<user_id>"` (`usr_primary`) | Personal profile, preferences, contacts, personal decisions, health/finance notes (`sensitivity='restricted'` supported) | `user`, `master` on behalf of that `user_id` (specialists receive only Master-filtered task snippets; `restricted` blocked from `untrusted_input` bots) | `user`, `master` |
| **`project`** | `"<project_slug>"` | Project architecture, milestones, stakeholders, repo decisions | `user`, `master` when `project:<slug>` is in turn's `authorized_scopes` | `user`, `master` |
| **`agent_private`** | `"<agent_id>"` | Operational quirks & domain heuristics learned by one specialist (e.g., `agent_ha_main` entity mapping notes) | `user` (owner audit), `master` **solely** when hydrating/updating that exact `<agent_id>` — **strictly isolated from all sibling specialists!** | `user`, `master` (attributed to `<agent_id>`) |

### Hard Isolation Invariants
1. **Zero Specialist-to-Memory Bypass:** `memory-agent` rejects any A2A or HTTP call whose `X-Butler-Memory-Context` signature is invalid or whose `caller_role` is a child specialist (`403 Forbidden`).
2. **Zero Cross-Agent Private Bleed:** Repository methods require an explicit `CallerScopeToken` object constructed by `MemoryAPI`. `agent_private` queries enforce `owner_id == authorized_agent_id` in SQL, Cypher, Chroma `where`, and Markdown path resolution (`os.path.commonpath` jail check).
3. **Sensitivity Gate:** Records marked `sensitivity = 'restricted'` (e.g., medical, tax IDs, legal notes) are excluded whenever `destination_trust_zone IN ('untrusted_input', 'remote_untrusted')` (such as an email or web-research specialist) unless the user explicitly confirmed inclusion in that turn.

---

## 2. Deterministic Secret & Sensitive Data Filtering

**Absolute Rule:** Credentials, passwords, API keys, OAuth tokens, SSH/TLS private keys, seed phrases, and session cookies must **never** be persisted in LadybugDB, Markdown, Chroma, or `ops/*.db`.

`SecretScrubber` runs **synchronously in Python before any disk write or LLM extraction call**:

1. **Pattern & Prefix Detectors:** Blocks/redacts OpenAI/Anthropic/Google/GitHub/Slack/Telegram/AWS tokens (`sk-...`, `ghp_...`, `xoxb-...`, `AKIA...`), JWTs (`eyJ...` three-segment base64url), PEM blocks (`-----BEGIN .* PRIVATE KEY-----`), URL basic-auth (`https://user:pass@host`), `.env` key assignments (`*_KEY=`, `*_SECRET=`, `*_TOKEN=`, `PASSWORD=`), and BIP-39 12/24-word mnemonic patterns.
2. **High-Entropy Value Guard:** Flags long (`>= 24` char) high-Shannon-entropy (`> 4.3` bits/char) base64/hex strings paired with auth-related context keywords (`bearer`, `token`, `secret`, `api_key`, `passwd`).
3. **Disposition:**
   - Automated `capture_memory`: spans matching secret signatures are replaced with `[REDACTED_SECRET]` prior to `memory_jobs` persistence; if the entire candidate is a credential paste, the job is dropped immediately and logged as `secret_blocked` in `operation_journal` (with zero secret bytes logged!).
   - User Markdown edit on disk: `ReconciliationEngine` **refuses** to copy or embed any secret span into LadybugDB or Chroma (`sync_status = 'secret_quarantined'`) and alerts the user in Console so they can remove the accidentally pasted key from their `.md` file.
4. **Private Communication Handling:** Raw email/chat bodies are never persisted verbatim via automated capture; only bounded, attributed factual summaries (`<= 500` chars) with `external_ref` pointers (e.g., `gmail://msg_id`) are stored.

---

## 3. Scope-Aware Retention Policies

Configured in `memory_meta.db` (`retention_policies`) and enforced by a daily low-priority `RetentionManager` sweep:

| Record Class / Scope | Default Retention | Action on Expiry |
|---|---|---|
| **Authoritative Active & Historical `Fact`s / `Entity`s / `Document`s (`global`, `user`, `project`)** | **Indefinite** (user-owned lifelong knowledge) | Retained until user archives or deletes |
| **`agent_private` Operational Notes & Facts** | `180 days` without reference/update (configurable) | Auto-archived; purged automatically if owning `agent_id` is permanently deleted (`archived` in `registry.db`) |
| **`Episode` Provenance Stubs (with zero remaining linked `Fact`s)** | `90 days` | Pruned during orphan GC |
| **Completed `memory_jobs` Rows** | `30 days` | Pruned from `memory_queue.db` |
| **Quarantined Staging Uploads (`/data/memory/staging/uploads/`)** | `24 hours` (or immediately on job completion) | Unlinked from disk |
| **`retracted` Mistaken Facts** | `90 days` in Graph -> compacted to `operation_journal` summary | Keeps active graph lean |
| **`deletion_tombstones` & `tombstones.jsonl`** | **Permanent** (tiny ~180 bytes/delete) | Never pruned automatically — guarantees deleted memories cannot resurrect on rebuild or backup restore |

---

## 4. Irreversible Deletion & Anti-Resurrection Guarantees

When a user requests deletion (`delete_memory` by `fact_id`, `entity_id`, `doc_id`, or `scope`), deletion must be **complete, verifiable, and immune to index rebuilds or backup restores**.

### Diagram 8 — Irreversible Deletion & Anti-Resurrection Lifecycle

```mermaid
sequenceDiagram
    participant U as User (Console / Chat)
    participant H as Mesh Hub
    participant API as Memory Agent (RetentionManager)
    participant TMB as memory_meta.db + tombstones.jsonl
    participant MD as Markdown Filesystem
    participant LDB as LadybugDB
    participant CHR as Chroma Vector Store

    U->>H: DELETE /api/v1/memory/records/{target_id}
    H->>API: Verified user deletion request
    API->>TMB: 1. Write durable Tombstone FIRST (target_id, content_fingerprint, deleted_at) + fsync tombstones.jsonl
    API->>CHR: 2. Delete matching vectors (by vec_id & source_id where filter)
    API->>MD: 3. Delete .md file (if doc_id) OR strip fact_ref from frontmatter
    API->>LDB: 4. DETACH DELETE Fact / Document / Entity + Recompute Affected Entity.summary + CHECKPOINT
    API->>CHR: 5. Re-upsert Affected Entity Summary Vector (Purges Any Residual Summary Bleed) & Invalidate Caches
    API-->>H: 200 OK (DeletionReceipt with tombstone_id & purged backend counts)
    H-->>U: Confirmed deleted
```

### How Anti-Resurrection Works Across Every Threat Vector
1. **Tombstone-First Ordering:** `deletion_tombstones` (SQLite) and `/data/memory/journal/tombstones.jsonl` (`O_APPEND` + `fsync`) are written **before** backend deletes begin. If the process crashes mid-delete, startup recovery replays pending tombstones until Chroma, Markdown, and LadybugDB all confirm zero matching records.
2. **No Resurrection on Vector/Graph Rebuild:** `IndexManager` and `ReconciliationEngine` filter every candidate `target_id` and `content_fingerprint` against `deletion_tombstones`. Even if an external Git checkout or stray file re-introduces a deleted `doc_id`, reconciliation blocks silent re-ingestion and flags it as tombstoned.
3. **No Resurrection on Re-Capture:** `CaptureEngine` checks `fact_fingerprint` against `deletion_tombstones`. Automated specialist/chat captures (`source_tier >= 3`) matching a user-deleted fingerprint are **dropped automatically**. Only an explicit new Tier 1/2 user command (*"Remember X again"*) clears a tombstone.
4. **No Resurrection on Backup Restore:** As detailed in [backup-and-recovery.md](./backup-and-recovery.md), restoring an older snapshot preserves the host's latest `tombstones.jsonl` and **replays all tombstones with `deleted_at > snapshot_timestamp`** before opening `memory-agent` to traffic!
5. **No Residual Summary Bleed:** Deleting a `Fact` deterministically regenerates the subject/object `Entity.summary` strictly from remaining non-deleted active facts and re-embeds `vec_ent_<id>` in Chroma so deleted claims never persist inside derived entity summaries.

### Honest Physical Storage Caveats (Documented Transparently)
- **SSD Wear-Leveling / WAL Blocks:** Standard OS file deletion (`unlink`), SQLite `DELETE`, LadybugDB page reclamation, and Chroma HNSW tombstone compaction mark storage pages free/deleted immediately at the application and query layers (`0` query visibility), while physical flash block erasure occurs on SQLite `VACUUM`, LadybugDB `CHECKPOINT`/export compaction, Chroma segment compaction, and OS `TRIM`.
- **Encrypted Off-Host Backups:** Historical backup archives stored prior to deletion retain encrypted copies until those backup archives age out under backup rotation (`default 30 days`), which is why **Restore-Time Tombstone Replay** is mandatory.
- **Audit Log Privacy:** `operation_journal` and `tombstones.jsonl` store **only opaque ULIDs (`fct_*`, `doc_*`) and salted SHA-256 `content_fingerprint` hashes** — never the deleted plaintext statement!
