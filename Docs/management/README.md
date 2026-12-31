# Alberto v2 — Project Management & Execution Hub

**Current Milestone:** `Post-Phase 6 — Hardening, Release Readiness & Ad-Hoc Enhancements` (`Phases 0–4` & `6` complete)
**Architecture Baseline:** Frozen (`fcdc0e1` + domain-split SQLite & `/api/v1` specs in [`../architecture/`](../architecture/))

---

## 1. Trackers & Artifacts

| Tracker | Scope | Status | Exit Gate |
|---|---|---|---|
| [phase-0-core-spine.md](./phase-0-core-spine.md) | POCs (`1,3,4`), 6 Control SQLite DBs, Vault, Provisioning, Worker, Launcher, Mesh Hub (`/api/v1`), `tasks-mcp` | **Complete (`18/18`)** | E2E `Tasks Agent` loop + Linux/Auth security smoke tests |
| [phase-1-integrations-and-memory.md](./phase-1-integrations-and-memory.md) | Memory `M0`–`M2` (LadybugDB + Markdown + Chroma), Multi-Instance OAuth, `http-tool-proxy`, Deep Agents (`POC-2`) | **Complete (`15/15`)** | Dual-Gmail isolation + Chroma rebuild + `SIGKILL` saga recovery |
| [phase-2-drift-hitl-events-telegram.md](./phase-2-drift-hitl-events-telegram.md) | 10-step Schema Drift, HITL Approvals, Telegram `/alias`, Event Bridge + Scheduler, Memory `M3` Watcher & Encrypted Backups | **Complete (`11/11`)** | TOCTOU approval check + tombstone restore non-resurrection |
| [phase-3-web-ui.md](./phase-3-web-ui.md) | `ui/` Web App (Vite + Vue 3, Global CSS Variables, Compact Shell, 2D Bot Village) over `/api/v1` | **Complete (`9/9`)** | Live Village WS + Vitest/Playwright smoke tests |
| [phase-4-advanced-and-demand-driven.md](./phase-4-advanced-and-demand-driven.md) | Deno `--allow-none` JS Helpers, Memory `M4` Graph Explorer/Deep Synthesis, `ntfy`/FCM Push & `/api/v1/audio` STT/TTS (`P4-02` Remote A2A deferred post-Phase 8) | **Complete (`4/4` active)** | Demand-driven post-Phase 3 stability |
| [phase-5-adhoc-buffer.md](./phase-5-adhoc-buffer.md) | Ad-hoc enhancements: 3D Agents Village (`P5-01`), Memory observer cold-wake (`P5-02`), Integrations & oMLX hardening (`P5-03`), Cybercity Overhaul (`P5-04`), & buffer | **In Progress (`4/5`)** | Populated on demand |
| [phase-6-flutter-mobile.md](./phase-6-flutter-mobile.md) | `mobile/` Flutter App (iOS & Android) over identical `/api/v1` + 1-scan QR pairing + lock-screen SSE resume | **Complete (`5/5`)** | `flutter test` contract & reconnect suite |
| [phase-7-memory-harvest.md](./phase-7-memory-harvest.md) | OOB **Memory Harvest** (`alberto/harvest/`): LLM-free MCP sweep, digests, cross-integration merge, `harvest-minion`, user locks, recall/freshness, Town Planner, Observability Harvest tab | **Complete (`18/18`)** | Sliced A->B->C E2E + UI Harvest tab smoke |
| [backlog.md](./backlog.md) | Prioritized feature backlog, technical debt queue, deferred ideas & active risk/POC register | Living | Reviewed at each phase boundary |

---

## 2. Tracking Conventions

- **Checkboxes (Standard GitHub Markdown Only):** `[ ]` Open · `[x]` Closed
- **Task IDs:** `P<Phase>-<Seq>` (e.g., `P0-01`, `P1-M0-01`) so commits can reference exact tracker items (`feat(hub): implement QR pairing [P0-15]`).
- **Done Rule:** Mark `[x]` only after the task's runnable check/test passes via `./butler.sh test`.

## 3. Completed Pre-Phase Foundation
- [x] **`PRE-01` System, Security & Shared `/api/v1` Architecture Freeze:** Locked 16 root architecture specs, 14 product/ops decisions, and 6 domain-split Control SQLite schemas (`fcdc0e1`).
- [x] **`PRE-02` First-Class Memory Agent Architecture Freeze:** Locked 16 `memory-agent/` specs (`LadybugDB` + `Markdown` + derived `Chroma` + 3-DB SQLite ops + `MADR-001`..`012`).
- [x] **`PRE-03` Self-Contained Monorepo Scaffold:** Created `backend/`, `ui/`, `mobile/`, root `butler.sh`, `scripts/`, `infra/`, `tests/`, `data/`, shared root `.env.example`, `.gitignore`, and `.gitattributes`.
- [x] **`PRE-04` Management Trackers & Backlog:** Created phase trackers (`Phase 0`–`Phase 4`) and `backlog.md` under `docs/management/`.
