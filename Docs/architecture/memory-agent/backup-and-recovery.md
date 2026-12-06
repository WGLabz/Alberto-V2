# Memory Agent — Backup, Restore & Disaster Recovery

**Authoritative Scope:** Point-in-time consistent backup protocol across domain-split SQLite (`ops/{memory_meta,memory_queue,memory_audit}.db`), LadybugDB, Markdown, `tombstones.jsonl`, and Chroma; anti-resurrection restore workflow; partial store recovery; and verification checksums.
**Related Documents:** [README.md](./README.md), [durable-processing.md](./durable-processing.md), [privacy-and-retention.md](./privacy-and-retention.md)

---

## 1. Cross-Store Consistency Problem

Copying `/data/memory/` with a naive `cp -r` or `tar` while `memory-agent` is mid-write captures torn SQLite WAL frames, an uncheckpointed LadybugDB WAL, half-flushed Chroma HNSW segments, and mismatched Markdown/Graph generations.

### Quiesced Write-Barrier Snapshot Protocol (`BackupManager.create_backup`)
Because `DurableJobProcessor` inside `memory-agent` is the **sole writer** to all four backends, taking a 100% consistent hot backup requires pausing writes for only **1–5 seconds** while read queries continue uninterrupted:

1. **Acquire Write Barrier:** `DurableJobProcessor` finishes its current backend step and pauses claiming new jobs (`read` queries remain live).
2. **Flush & Export Authoritative Stores into Staging Dir (`/data/memory/backups/.staging-<ts>/`):**
   - **SQLite Ops & Tombstones:** Run `VACUUM INTO` for `memory_meta.db` and `memory_queue.db` (plus optional `memory_audit.db` when full audit history is requested) and copy `journal/tombstones.jsonl` after `fsync`.
   - **LadybugDB Graph:** Execute `CHECKPOINT;` followed by `EXPORT DATABASE '/.../graph_export' (format='parquet')` (portable schema + Parquet files immune to minor engine binary changes) **plus** optional physical directory copy for instant restore.
   - **Markdown Tree:** Copy `/data/memory/markdown/` (all `.md` writes are paused under the write barrier, guaranteeing exact hash alignment with `document_sync_state` in `memory_meta.db`).
   - **Chroma Vector Index *(Optional Fast-Restore Snapshot)*:** Copy `/data/memory/index/chroma/` when `include_derived_vectors=True` (default `True` for fast local daily backups; `False` for compact off-site archives since Chroma is 100% rebuildable).
3. **Release Write Barrier:** `DurableJobProcessor` resumes immediately.
4. **Write `backup_manifest.json` & Atomic Finalize:** Compute SHA-256 digests of every archived artifact, record `snapshot_created_at`, `active_embedding_profile`, `fact_count`, `doc_count`, `tombstone_seq_highwatermark`, rename `.staging-<ts>` -> `backup-<ts>`, and optionally encrypt with age/Fernet for off-host NAS/cloud sync.

---

## 2. Restore Protocol (Zero Loss, Zero Duplicates, Zero Deletion Resurrection)

Restoring a backup naively can **resurrect memories the user explicitly deleted after the backup was taken**! Butler v2 prevents this via mandatory **Tombstone Log Preservation & Replay**.

### Diagram 9 — Quiesced Backup & Anti-Resurrection Restore Flow

```mermaid
flowchart TD
    subgraph BackupFlow["Hot Consistent Backup (1-5s Write Pause)"]
        B1["1. Pause DurableJobProcessor at Step Boundary"] --> B2["2. SQLite VACUUM INTO (memory_meta + memory_queue) + Copy tombstones.jsonl"]
        B2 --> B3["3. LadybugDB CHECKPOINT + EXPORT DATABASE (Parquet)"]
        B3 --> B4["4. Snapshot markdown/ (+ Optional chroma/)"]
        B4 --> B5["5. Resume Writes -> Write SHA-256 backup_manifest.json"]
    end

    subgraph RestoreFlow["Safe Restore (No Duplicates · No Resurrected Deletions)"]
        R1["1. Stop memory-agent Traffic (Maintenance Mode)"] --> R2["2. Verify backup_manifest.json SHA-256 Checksums"]
        R2 --> R3["3. Preserve Current Host tombstones.jsonl -> Merge with Backup Tombstones"]
        R3 --> R4["4. Restore markdown/ + memory_meta.db + IMPORT DATABASE into Fresh LadybugDB"]
        R4 --> R5["5. REPLAY Merged Tombstones (Purge Any Record Deleted After Snapshot!)"]
        R5 --> R6["6. Restore Chroma (if Valid & Tombstone-Filtered) OR Rebuild Cleanly from Graph + Markdown"]
        R6 --> R7["7. Run Markdown <-> Graph Hash Audit & Resume Traffic"]
    end
```

### How Each Restore Hazard Is Eliminated
1. **Preventing Deleted-Memory Resurrection:**
   - Before replacing `/data/memory/`, the restore tool copies the live host's `/data/memory/journal/tombstones.jsonl` aside and unions it (deduplicated by `tombstone_id` + `target_id`) with the backup's `tombstones.jsonl`.
   - Step 5 replays every tombstone against the restored Markdown tree, LadybugDB (`DETACH DELETE`), and `memory_meta.db` (`deletion_tombstones`) **before** rebuilding/opening Chroma or serving traffic.
   - *(Escape hatch:* Only an explicit CLI flag `--raw-point-in-time-without-tombstone-replay` by the system owner skips Step 5 for accidental-deletion disaster recovery.)
2. **Preventing Duplicate Records:**
   - Restore never merges raw database files on top of a populated live directory; it initializes clean staging directories (`knowledge.lbdb.restoring`, `ops.restoring`), imports deterministically keyed records (`ent_*`, `fct_*`, `doc_*`), verifies row/node counts against `backup_manifest.json`, and swaps directories atomically.
3. **Preventing Stale Derived Vector Indexes:**
   - If the backup omitted Chroma, if `backup_manifest.json` embedding profile differs from current config, or if any post-snapshot tombstones were replayed in Step 5, `IndexManager` either purges the replayed `vec_*` IDs from restored Chroma or runs a clean background rebuild (`g1`) from the freshly verified Markdown + LadybugDB stores.

---

## 3. Single-Backend Failure & Targeted Repair Scenarios

| Failure Scenario | Impact During Failure | Automated / Guided Recovery |
|---|---|---|
| **Chroma directory corrupted or deleted** | Authoritative data `100%` intact; retrieval temporarily runs on Graph + Markdown keyword fallback (`degraded_no_vector`) | Run `manage_indexes(action="rebuild")` -> rebuilds fresh Chroma collection from LadybugDB + Markdown + `deletion_tombstones` with zero data loss |
| **Crash mid-Markdown reconciliation** | User `.md` file intact on disk; Graph/Chroma one step behind | Startup `memory_jobs` recovery + `document_sync_state` SHA-256 scan resumes from first incomplete step |
| **LadybugDB file corruption (disk/power fault without UPS)** | Graph queries fail; Markdown notes & `memory_audit.db`/`memory_queue.db` intact | Restore `graph_export` from latest daily backup -> replay `operation_journal` / `memory_jobs` since `snapshot_created_at` -> run full Markdown folder reconciliation + tombstone replay |
| **`ops/*.db` lost while Markdown + LadybugDB intact** | Outbox history lost; authoritative Markdown & Graph nodes intact | Re-initialize `memory_meta.db` baseline `type_registry`, reload `tombstones.jsonl` into `deletion_tombstones`, rebuild `document_sync_state` from `.md` frontmatter + Graph `Document` stubs, rebuild Chroma |
