# Memory Agent — Markdown Memory Architecture

**Authoritative Scope:** Physical `/data/memory/` directory structure, logical Markdown scopes, YAML frontmatter specification, stable document identity across renames, atomic write protocol, optimistic concurrency control, and archival/deletion rules.
**Related Documents:** [README.md](./README.md), [data-model.md](./data-model.md), [capture-and-reconciliation.md](./capture-and-reconciliation.md), [privacy-and-retention.md](./privacy-and-retention.md)

---

## 1. Design Principles for Narrative Markdown

1. **Zero Proprietary Lock-In:** Every Markdown file is clean UTF-8 CommonMark / GitHub-Flavored Markdown with flat YAML frontmatter. A user can browse, search, edit, or Git-version `/data/memory/markdown/` in VS Code, Obsidian, Neovim, or Notepad with Butler completely stopped.
2. **Narrative Authority, Not Raw Log Dumping:** Markdown holds synthesized decisions, durable user profiles/preferences, project context, curated domain guides, and concise agent operational Playbooks — never raw chat transcripts or JSON API dumps.
3. **Directory Implies Default Scope, Frontmatter Locks Identity:** If a user creates a plain `.md` file in `projects/butler-v2/notes/caching.md` with *zero* frontmatter, `MarkdownManager` infers `scope: project`, `owner_id: butler-v2`, assigns a stable `id: doc_<ulid>`, and non-destructively prepends normalized frontmatter on reconciliation without altering the user's Markdown body.

---

## 2. Physical `/data/memory/` Directory Layout

```text
/data/memory/                                  # chmod 0700, owned solely by butler-memory UID
├── markdown/                                  # AUTHORITATIVE Narrative Knowledge (Git-friendly)
│   ├── global/                                # scope='global', owner_id='system'
│   │   ├── household-conventions.md
│   │   └── infrastructure-overview.md
│   ├── users/                                 # scope='user', owner_id='<user_id>'
│   │   └── usr_primary/
│   │       ├── profile.md
│   │       ├── preferences/
│   │       │   ├── communication-style.md
│   │       │   └── scheduling-rules.md
│   │       └── notes/
│   │           └── 2026-health-equipment.md
│   ├── projects/                              # scope='project', owner_id='<project_slug>'
│   │   └── butler-v2/
│   │       ├── overview.md
│   │       ├── decisions/
│   │       │   └── DEC-20261206-split-host-omlx.md
│   │       └── notes/
│   │           └── a2a-mesh-notes.md
│   ├── agents/                                # scope='agent_private', owner_id='<agent_id>'
│   │   ├── agent_gmail_work/
│   │   │   └── triage-heuristics.md
│   │   └── agent_ha_main/
│   │       └── entity-quirks.md
│   ├── knowledge/                             # scope='user' or 'global' reference topics
│   │   ├── homelab/
│   │   │   └── vlan-routing.md
│   │   └── finance/
│   │       └── tax-filing-checklist.md
│   ├── decisions/                             # Cross-cutting personal/household decisions
│   │   └── DEC-20261120-backup-policy.md
│   └── archive/                               # Superseded or retired documents (read-only history)
│       └── 2026/
│           └── DEC-20261110-fts5-draft.md
│
├── graph/                                     # AUTHORITATIVE Structured & Temporal Store
│   └── knowledge.lbdb/                        # Embedded LadybugDB files
│
├── ops/                                       # AUTHORITATIVE Operational & Durability SQLite (Domain-Split)
│   ├── memory_meta.db                         # Authoritative low-churn: type_registry, document_sync_state, deletion_tombstones, index_generations
│   ├── memory_queue.db                        # High-churn transient saga queue: memory_jobs (pruned 7-30d)
│   └── memory_audit.db                        # Append-only rotatable log: operation_journal (rotatable YYYY_MM)
│
├── journal/                                   # Durable Append-Only Anti-Resurrection Log
│   └── tombstones.jsonl                       # Retained across restores
│
├── index/                                     # DERIVED & DISPOSABLE Semantic Index
│   └── chroma/                                # Chroma 1.5.x PersistentClient directory
│
├── staging/                                   # Ephemeral Quarantined Processing Workspace
│   ├── uploads/                               # Bounded file-upload extraction staging (auto-purged)
│   └── tmp_writes/                            # Atomic Markdown temp files on same filesystem
│
└── backups/                                   # Quiesced Point-in-Time Recovery Bundles
    └── backup-20261206T210000Z/
```

---

## 3. Canonical YAML Frontmatter Specification

```yaml
---
id: doc_01JEF908DEC0MLX00000000001
title: "Split-Host Local Inference on Mac mini 16GB via oMLX"
doc_type: decision                     # profile | preference | project_overview | decision | note | reference | agent_note | archive
scope: project                         # global | user | project | agent_private
owner_id: butler-v2                    # 'system' | <user_id> | <project_slug> | <agent_id>
sensitivity: standard                  # standard | personal | restricted
status: active                         # active | superseded | archived | conflict_review
version: 3                             # Monotonic integer incremented on each reconciled edit
valid_from: "2026-12-06T15:50:00Z"     # Optional ISO-8601 UTC start of applicability
valid_to: null                         # Optional ISO-8601 UTC end of applicability
supersedes_doc_id: doc_01JEE100OLD000000000000001
provenance:
  origin: user_edited                  # user_authored | user_edited | memory_agent_synthesized | uploaded_import
  created_at: "2026-12-06T15:50:00Z"
  updated_at: "2026-12-06T16:10:00Z"
  last_editor: "user:usr_primary"
  source_refs:
    - ep_01JEF901CHAT00000000000001
entity_refs:                           # Linked LadybugDB Entity IDs (maintained on reconciliation)
  - ent_01JEF900A1B2C3D4E5F6G7H8J9
  - ent_01JEF905K1L2M3N4P5Q6R7S8T9
fact_refs:                             # Structured Facts anchored in this document
  - fct_01JEF910V1W2X3Y4Z5A6B7C8D9
tags:
  - architecture
  - local-llm
  - omlx
---

## Context

Butler v2 runs multi-process Python agent workers on a primary host while delegating local MLX inference over LAN to a dedicated 16 GB Apple Silicon Mac mini running **oMLX**.

## Decision & Rationale

- Register `omlx-mini` inside `llm_endpoints` (`openai_compatible`, `http://<mac-mini>:8000/v1`).
- Keep per-agent model bindings independent so `master` can switch to a frontier cloud model later while child specialists remain on local oMLX.
```

### Frontmatter Tolerance Rules (Human-Editor Friendly)
- **Minimal user-created file:** A user may write **zero** frontmatter or just `title:` and `tags:`. On file-watcher pickup, `MarkdownManager` derives `scope`/`owner_id` from folder path, generates `id: doc_<ulid>`, populates `provenance.origin: user_authored`, and writes back the enriched header only if the file has not changed since read.
- **Invalid YAML frontmatter:** Never crashes the watcher and never deletes user text. `document_sync_state.sync_status` is set to `'parse_error'` with exact line/column diagnostic surfaced in the Console Memory Inspector; previous valid graph/vector state remains intact until fixed.
- **Path vs Frontmatter Scope Mismatch:** Folder path under `/data/memory/markdown/` is authoritative for filesystem containment (e.g., a file under `agents/agent_gmail_work/` cannot declare `scope: global` in frontmatter to escalate visibility; mismatched `scope` is flagged as `'parse_error'` and quarantined).

---

## 4. Atomic Writes & Concurrent-Edit Protection

Because both the user (via local editor or Console UI) and `memory-agent` (during synthesis or frontmatter enrichment) may touch Markdown files, `MarkdownManager` enforces strict atomic and optimistic-concurrency guarantees:

### 4.1 Atomic Write Protocol (POSIX & Windows NTFS Safe)
1. Compute `body_sha256` and full `content_hash` (`SHA-256` of normalized UTF-8 bytes).
2. Write complete bytes to `/data/memory/staging/tmp_writes/<doc_id>.<uuid>.tmp` (located on the **same mounted `/data/memory` filesystem** to guarantee atomic rename).
3. Flush buffers and call `os.fsync(fd)` before closing.
4. Execute `os.replace(tmp_path, target_path)` (atomic on POSIX and atomic overwrite via `MoveFileExW(MOVEFILE_REPLACE_EXISTING)` in Python 3.12+ on Windows; retry up to 3 times with `50ms` backoff on Windows if an external editor/antivirus momentarily holds a read handle).
5. Record `(doc_id, rel_path, content_hash, mtime_ns)` in `document_sync_state` **before** releasing the in-process per-doc asyncio lock so the file watcher recognizes `memory-agent`'s own write hash and suppresses self-trigger loops!

### 4.2 Optimistic Concurrency (`expected_hash` Guard)
- **Console UI Edits:** `PUT /api/v1/memory/documents/{doc_id}` requires `if_match_hash: "<sha256>"`. If the file changed on disk since the user opened it, the API returns **`409 Conflict`** with both versions so the UI shows a clean merge view — **zero lost updates**.
- **Agent Background Writes vs Live User Disk Edits:** Before `memory-agent` writes any automated synthesis or frontmatter update to `target_path`, it re-stats and hashes `target_path` on disk. If `disk_hash != expected_synced_hash` (meaning the user just edited the file in VS Code/Obsidian!), `memory-agent` **aborts its write immediately**, leaves the user's file 100% untouched on disk, and enqueues a user-edit reconciliation job instead. **User edits always win on disk.**

---

## 5. Rename, Archival & Deletion Semantics

1. **File Rename / Move Detection:** If a file disappears from `notes/old-name.md` and appears at `notes/new-name.md` carrying the same frontmatter `id: doc_<ulid>` (or identical `body_sha256` within a `5s` debounce window), `MarkdownManager` updates `Document.rel_path` in place — preserving `doc_id`, `version`, and all `DOCUMENTED_IN` graph edges without re-extracting LLM facts.
2. **Archival (`markdown/archive/`):** Moving a file to `markdown/archive/` (or setting `status: archived`) transitions linked `Document`-only facts to `status = 'historical'` / `'superseded'` and marks Chroma chunks `is_archived = True` (excluded from default active context, included in historical queries).
3. **Hard Deletion (File Deleted on Disk vs Explicit `delete_memory`):**
   - **Explicit `delete_memory(doc_id)` API/UI:** Deletes `.md` file, writes `deletion_tombstones` + `tombstones.jsonl`, purges Chroma chunks, and retracts/purges facts sourced *solely* from `doc_id` (facts corroborated by an independent episode keep their other provenance edge).
   - **File Deleted Directly in OS File Explorer/Editor:** Watcher detects missing path after `2s` settle delay (distinguishing editor save-by-recreate from genuine delete), creates a durable `reconcile_deleted_doc` job, records tombstone, purges Chroma chunks for `doc_id`, and marks exclusively `doc_id`-backed facts `retracted` (logged in `operation_journal`).
