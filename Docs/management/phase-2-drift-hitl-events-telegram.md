# Phase 2 Tracker — Schema Drift, HITL Approvals, Scheduler, Telegram & Memory `M3`

**Goal:** Deliver safe upstream integration drift handling, full HITL approval resumes, deterministic reminders/event automation, Telegram mobile channel, live Markdown watcher reconciliation, and unified encrypted whole-system backups.
**Spec References:** [agent-provisioning-design.md](../architecture/agent-provisioning-design.md) · [capture-and-reconciliation.md](../architecture/memory-agent/capture-and-reconciliation.md) · [backup-and-recovery.md](../architecture/memory-agent/backup-and-recovery.md)

---

## 2.1 Integration Drift & HITL Approval Engine
- [x] **`P2-01` 10-Step Integration Drift Pipeline:** Periodic/manual rediscovery, manifest `vN -> vN+1` diff, automatic quarantine (`enabled=0`) of new `write`/`destructive` tools, non-destructive Master Layer 2 `proposed` draft (Layer 3 untouched), and `schema_changed` stale-approval invalidation.
- [x] **`P2-02` End-to-End HITL Approval Engine (`automation.db`):** `LangGraph interrupt()` <-> A2A `input-required` <-> `approvals` queue (with `tool_args_hash` anti-TOCTOU verification & expiry TTL) <-> Hub-signed `Command(resume=...)`.

## 2.2 Deterministic Scheduler, Event Bridge & Telegram (`events/`, `channels/`)
- [x] **`P2-03` Deterministic Scheduler (`scheduled_jobs`):** Cron + one-shot due loop (`0` idle LLM tokens), timezone-aware `croniter` `next_run_at`, Master conversational schedule tool + `/api/v1/schedules` integration.
- [x] **`P2-04` Event Bridge (`event_rules`):** Signed HTTP webhooks + MQTT + optional Home Assistant WS listener, debounce/dedupe windows, quiet-hours suppression, escalating strictly via `/internal/events/dispatch` (`max_hops=1`).
- [x] **`P2-05` Telegram Non-LLM Adapter:** Outbound long-polling, `chat_id` allowlist in `registry.db`, `<50ms` instant ack + in-place edit, `/<alias>` direct-child shortcut, and HMAC-signed inline Approve/Deny buttons.

## 2.3 Memory Phase `M3` & Unified Encrypted Backups
- [x] **`P2-M3-01` Live `watchfiles` Daemon & 8-Step Markdown Reconciliation:** `500ms` debounce, self-write hash filter, boot SHA-256 delta scan, `parse_error` & `CONFLICTS_WITH` preservation without overwriting user `.md` files, and `pending_doc_review` reverse-drift flag.
- [x] **`P2-M3-02` `RetentionManager` Sweeps:** Scheduled TTL cleanup of expired `agent_private` notes, orphaned `Episode`s, completed `memory_jobs`, and transient `uploaded_files`.
- [x] **`P2-06` Unified Passphrase-Encrypted System Backup & Restore (`ALBERTO_BACKUP_DIR`):** Quiesced snapshot bundling `VACUUM INTO` of `registry.db`, `vault.db`, `auth.db`, `automation.db`, `sessions.db`, Argon2id-wrapped `master.key`, and `memory-agent` Parquet/Markdown/`tombstones.jsonl` archive + anti-resurrection tombstone replay on restore.
- [x] **`P2-07` Security & Chaos Verification Suite:** Cross-bot `child_report` hop-limit block tests, SSRF suite, approval-hash tamper tests, crash-loop circuit breaker tests, and backup-delete-restore non-resurrection test.

## 2.4 Out-of-the-Box Browser Agent (`browser-agent` & `backend/mcps/browser-mcp/`)
- [x] **`P2-08` `browser-mcp` (Playwright SSRF & Profile Boundary):** Headless Chromium MCP with accessibility-tree snapshots first (optional VLM screenshots), lazy-spawn + `5m` idle-reap, persistent isolated `data/bots/browser-agent/profile/` (`0700` + UI session-clear action), hard SSRF interception (`file://`, `chrome://`, loopback, RFC1918 LAN), and CAPTCHA `input_required` pause.
- [x] **`P2-09` OOB `browser-agent` Registration & Security Tests:** Built-in `untrusted_input` specialist with HITL `interrupt()` on form submits/uploads/downloads, prompt-injected webpage containment test (`max_hops=1`), and LAN SSRF block tests (`:8000` & oMLX `/admin`).
