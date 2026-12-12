# Butler v2 — Frozen Product & Operational Decisions

**Authoritative Scope:** Record of all 15 resolved product, client, security, namespace, storage-partitioning, and operational decisions for Alberto / Butler v2 (`0` unresolved architectural decisions remaining).
**Related Documents:** [architecture-review.md](./architecture-review.md), [architecture-decisions.md](./architecture-decisions.md), [api-v1-design.md](./api-v1-design.md), [implementation-roadmap.md](./implementation-roadmap.md)

---

## Decision 1: Primary Production Host OS & OS-Level UID Isolation Mode — **APPROVED**
- **Decision:** **Develop locally on Windows; deploy in production on Linux (Docker or bare-metal home server) with distinct `butler-control` vs worker UIDs.**
- **Impact:** File-permission helpers use a cross-platform shim (no-op / owner ACL on Windows dev; strict `0600` on `data/control/*.db` / `master.key` and distinct UIDs on Linux prod — see [security-threat-model.md](./security-threat-model.md#4-mandatory-security-controls-summary)).
- **Status:** **Frozen.**

---

## Decision 2: LLM Inference Topology & Per-Agent LLM Selection — **APPROVED**
- **Decision:** **100% Local AI baseline via remote Apple Silicon Mac mini (16 GB) running oMLX (`openai_compatible` endpoint), with first-class per-agent LLM selection (`llm_endpoints` registry) for `master` and every child specialist.**
- **Details:**
  - All Phase 0 agents (`master` + specialists) connect to the remote Mac mini oMLX server (`http://<mac-mini-ip>:8000/v1`) via `langchain-openai` (`stream_usage=True`, `.with_structured_output(..., method="json_schema")`), imposing **0 GB LLM weight RAM** on the Butler host.
  - `registry.db` maintains a dedicated `llm_endpoints` table (`is_default_master`, `is_default_specialist`) + `/v1/models` live model discovery so `master` (or any individual child bot) can be independently pointed to a smarter cloud or local LLM later and hot-reloaded without restarting sibling bots.
- **Status:** **Frozen.**

---

## Decision 3: Project Workspace, Package Namespace & Env Prefix — **APPROVED**
- **Decision:**
  - **Repository Root:** Build directly inside `c:\Users\oksbw\OneDrive\Desktop\Workspace\Alberto V2` (keeping `Alberto` v1 untouched in its separate workspace).
  - **Canonical Package & Env Prefix:** Python root package **`alberto`** and single environment variable prefix **`ALBERTO_*`** (e.g., `ALBERTO_DATA_DIR`, `ALBERTO_PORT`, `ALBERTO_BACKUP_DIR`) — eliminating v1's dual `FORGE_` / `ALBERTO_` drift.
- **Status:** **Frozen.**

---

## Decision 4: Deep Agents (`deepagents 0.7.45`) Timing — **APPROVED**
- **Decision:** **Defer `deepagents` (both `POC-2` and production `deep_agent` adapter) to Phase 1+.** Phase 0 ships a lean LangGraph spine (`master_graph` + `langgraph_agent`) optimized for fast local inference and minimal token overhead.
- **Status:** **Frozen.**

---

## Decision 5: Deterministic JS Helper Sandbox Engine (Phase 4) — **APPROVED**
- **Decision:** **Deno subprocess (`deno run --allow-none --no-remote`)** behind `JSHelperRunner` in `mesh-hub`, enforcing OS-level process isolation, zero filesystem/network/env permissions, hard timeout, and memory cap.
- **Status:** **Frozen.**

---

## Decision 6: Telegram Direct-Child Interaction UX (Phase 2) — **APPROVED**
- **Decision:** **Single Telegram Bot with `/<alias>` slash prefixes** (default messages route to `master`; `/home <msg>`, `/memory <msg>`, `/ops <msg>` route directly to the target specialist via `mesh-hub` with 0 Master hops).
- **Status:** **Frozen.**

---

## Decision 7: Local OAuth 2.1 Callback & Mobile Client Strategy — **APPROVED**
- **Decision:**
  - **Connectivity:** Home Wi-Fi LAN + owner's existing **Home VPN** (zero public port exposure required for Web or Flutter Mobile).
  - **Mobile Client (`mobile/`):** Native **Flutter** (iOS/Android) consuming the **exact same `/api/v1` contract** as Web (`ui/`), scheduled in **Phase 6** (after Phase 5 ad-hoc buffer) with mobile-ready `/api/v1` primitives ([api-v1-design.md](./api-v1-design.md)) built in Phase 0. Background alerts when Flutter is closed use Telegram initially (optional FCM/ntfy later).
  - **OAuth 2.1 Redirects:** `http://localhost:8000/api/v1/oauth/callback` for local desktop browser onboarding + optional `butler://oauth/callback` deep-link / LAN-VPN callback relay when initiating OAuth from Flutter Custom Tabs / `ASWebAuthenticationSession`.
- **Status:** **Frozen.**

---

## Decision 8: Identity & Mobile Pairing Model — **APPROVED**
- **Decision:** **Household `.env` Owner + Person Accounts (`owner`, `adult`, `child`)** — primary owner credentials sourced from shared root `.env` (`ALBERTO_AUTH_USERNAME` + `ALBERTO_AUTH_PASSWORD`, synced as `usr_primary`), with owner-managed `adult` and `child` household accounts in `auth.db` (zero public self-registration, per [api-v1-design.md](./api-v1-design.md)), paired with **1-scan QR code onboarding** (`POST /api/v1/auth/pair/qr` -> `POST /api/v1/auth/pair/claim`, supporting `{target_user_id}`) that provisions an independently revocable `client_sessions` token in `auth.db` for the Flutter Mobile App.
- **Status:** **Frozen.**

---

## Decision 9: Conversational Reminders & Recurring Briefings — **APPROVED**
- **Decision:** **Built-in deterministic Scheduler (`scheduled_jobs` in `automation.db`)** supporting both one-shot (`once`) reminders and recurring (`cron`) briefings created either conversationally via `master` or via Web/Flutter `/api/v1/schedules`, executed at `0` idle LLM cost until trigger time.
- **Status:** **Frozen.**

---

## Decision 10: Multimodal File Attachments & Voice Strategy — **APPROVED**
- **Decision:** **Unified file/image attachment staging (`POST /api/v1/files`, `uploaded_files` table)** shared across Chat, VLM vision models on oMLX, and `memory-agent` document imports; **native phone OS voice dictation** used initially on Flutter (dedicated server `/api/v1/audio` STT/TTS optional later).
- **Status:** **Frozen.**

---

## Decision 11: Phase 0 Anchor Integration (Productivity-First, Smart-Home Optional) — **APPROVED**
- **Decision:** Anchor Phase 0 E2E acceptance on a **self-contained Productivity / Custom MCP server** (e.g., Tasks/Notes or Workspace MCP requiring zero smart-home hardware), keeping **Home Assistant** strictly optional in the Marketplace catalog.
- **Status:** **Frozen.**

---

## Decision 12: LAN / Home VPN Transport Mode for Web & Flutter — **APPROVED**
- **Decision:** **Plain HTTP (`http://<host-ip>:8000`) over private LAN and Home VPN** (VPN provides encrypted tunnel away from home), with explicit private-subnet cleartext permissions configured in Flutter's iOS `Info.plist` (`NSAllowsLocalNetworking`) and Android `network_security_config.xml` (avoiding self-signed certificate warnings in browsers/mobile).
- **Status:** **Frozen.**

---

## Decision 13: Unified Passphrase-Encrypted Whole-System Backup — **APPROVED**
- **Decision:** Single whole-system backup job (`POST /api/v1/system/backups` + scheduled auto-backup) bundling `data/control/{registry,vault,auth,automation}.db` (`VACUUM INTO`), Argon2id-passphrase-wrapped `master.key`, per-agent `sessions.db`, and `memory-agent`'s quiesced snapshot into a single encrypted archive written to a user-configurable local/NAS/synced directory (`ALBERTO_BACKUP_DIR`).
- **Status:** **Frozen.**

---

## Decision 14: Logical Multi-File Embedded SQLite Partitioning — **APPROVED**
- **Decision:** Partition embedded SQLite databases into small, purpose-scoped `.db` files wherever foreign-key boundaries allow (`registry.db`, `vault.db`, `auth.db`, `automation.db`, ephemeral `runtime_state.db`, rotatable `audit_logs.db`; per-bot `checkpoints.db` + `sessions.db`; and memory `memory_meta.db`, `memory_queue.db`, `memory_audit.db`) so logs, heartbeats, and transient queues never bloat core config or contend on a single WAL lock ([control-plane-design.md](./control-plane-design.md)).
- **Status:** **Frozen.**

---

## Decision 15: Out-of-the-Box (OOB) Browser Agent (`browser-agent`) — **APPROVED**
- **Decision:** Include a built-in OOB **`browser-agent`** (`builtin=1`, `trust_zone='untrusted_input'`, `allow_shell=0`, `allow_host_fs=0`) backed by headless **Playwright** (`backend/mcps/browser-mcp/`), delivering in **Phase 2** right after the HITL approval engine.
- **Details:**
  - **Accessibility-tree snapshots first** (minimal tokens for Mac mini 16 GB oMLX; optional screenshots when pointed at a VLM via `llm_endpoints`).
  - **Lazy-spawn / idle-reap Chromium** (`0 MB` browser RAM when idle).
  - **Persistent isolated profile** under `data/bots/browser-agent/profile/` (`0700`, stays logged in across tasks; 1-click session clear in UI; never shares host Chrome profile).
  - **Hard SSRF route interception** blocking `file://`, `chrome://`, loopback, cloud metadata, and private RFC1918 LAN IPs (protecting Butler `:8000` and Mac mini oMLX `:8000/admin`); interactive form submits/uploads/downloads gated by HITL `interrupt()`; CAPTCHAs pause in `input_required` for owner takeover.
- **Status:** **Frozen.**

---

## Summary Checklist for Architecture Freeze

| # | Decision | Status / Resolution | Blocking Phase 0? |
|---|---|---|---|
| 1 | Production Host OS / UID mode | **Approved:** Windows dev; Linux (Docker/bare-metal) prod | Resolved |
| 2 | Phase 0 LLM & per-agent selection | **Approved:** Remote Mac mini 16 GB oMLX (`openai_compatible`) + per-bot `llm_endpoints` | Resolved |
| 3 | Workspace, package & env prefix | **Approved:** `Workspace\Alberto V2`, package `alberto`, prefix `ALBERTO_*` | Resolved |
| 4 | Deep Agents timing | **Approved:** Deferred (both POC-2 & adapter) to Phase 1+ | Resolved |
| 5 | JS Helper sandbox runtime | **Approved:** Deno `--allow-none --no-remote` | Resolved |
| 6 | Telegram direct-child UX | **Approved:** Single bot + `/<alias>` slash prefix | Resolved |
| 7 | Network, Mobile (`Flutter`) & OAuth strategy | **Approved:** LAN + Home VPN; shared `/api/v1` ready in Phase 0, Web UI in Phase 3, Flutter app in Phase 6 | Resolved |
| 8 | Identity & mobile pairing | **Approved:** Household `.env` owner (`usr_primary`) + owner-managed `adult`/`child` accounts + 1-scan QR pairing (`client_sessions`) | Resolved |
| 9 | Reminders & recurring schedules | **Approved:** Built-in deterministic `scheduled_jobs` (`once` + `cron`) | Resolved |
| 10 | File/image uploads & voice | **Approved:** `POST /api/v1/files` (`uploaded_files`) + phone OS dictation first | Resolved |
| 11 | Phase 0 anchor integration | **Approved:** Productivity / Custom MCP in Phase 0 (Home Assistant optional) | Resolved |
| 12 | LAN / Home VPN transport | **Approved:** Plain HTTP on private LAN/VPN + iOS/Android local-network config | Resolved |
| 13 | Whole-system backup & target | **Approved:** Passphrase-encrypted unified bundle (`control` + `sessions` + `memory`) to configurable path/NAS | Resolved |
| 14 | Multi-file SQLite partitioning | **Approved:** 6 Control DBs + 2 Per-Bot DBs + 3 Memory Ops DBs (logs/heartbeats/queues isolated) | Resolved |
| 15 | OOB Browser Agent (`browser-agent`) | **Approved:** Phase 2 Playwright `browser-mcp`, persistent isolated profile, SSRF-blocked, HITL-gated | Resolved |
