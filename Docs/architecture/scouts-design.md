# Scouts & Scout Town Architecture

## Overview
**Scouts** are non-chat, Hub-hosted, cron-triggered background agents (`category='scout'`, `avatar_style='scout'`, zero extra worker subprocesses) that periodically query configured integration bots, analyze results with their own `prompt.md` and optional per-Scout LLM model (`agent_runtime_configs`), alert **Master Butler** when actionable, and publish durable personal facts to **Memory Agent** (`scout.memory_candidate` on `AgentEventBus`).

## Star Topology & Memory Decoupling
- **Zero direct Bot-to-Bot sockets:** `DeterministicScheduler` (`automation.db`) dispatches `scout_*` jobs to `ScoutService` inside the Hub, which calls the target integration bot via `hub.ask_bot()`.
- **Single Memory Gatekeeper:** Scouts never write directly to LadybugDB, Markdown, or Chroma. They emit `scout.memory_candidate` on `AgentEventBus`, and `memory-agent` decides whether to call `extract_to_graph`, `save_note`, or ignore.
- **Idle-safe & Diff-only:** Scouts wait for `chat_idle_event` before calling the LLM, skip analysis when `diff_only=true` and the SHA-256 payload hash is unchanged, respect per-Scout quiet hours for non-urgent alerts, and emit a single `agent.alert` after 3 consecutive failures.

## Storage & API
- `backend/migrations/control/automation/0003_scouts.sql`: `scouts` and `scout_runs` (pruned to last 20 runs per Scout).
- `backend/src/alberto/api/v1/scouts.py`:
  - `GET/POST /api/v1/scouts`, `GET/PUT/DELETE /api/v1/scouts/{id}`
  - `GET/PUT /api/v1/scouts/{id}/soul` and `POST /api/v1/scouts/generate-soul` (Master Butler personality drafting)
  - `POST /api/v1/scouts/{id}/test` (`dry_run: true|false`)
  - `GET /api/v1/scouts/{id}/runs`
- UI orchestration: `ui/src/views/SchedulesView.vue` (Scouts tab + Cron Jobs tab).

## Scout Town (3D Cyber City)
- Located in the **East Gate District** (`x ≈ 155..187, z ≥ 8.5`), reached via Scout Gate Road off Main Boulevard (`x = 171`), with the East Highway Tunnel relocated to `x = 224` and Main Boulevard + Elevated Metro extended to `x = 284`.
- Supports up to 4 blocks (48 Scout houses, 12 per block stacked southward every `13.5` units), full `buildRoadRoute` navigation, `SoulDirector` participation (`scout_town` venue), floating HUD **Scouts** nav jump, minimap indicator, and clickable house/avatar inspector actions (**Test (Dry-Run)**, **Run Live**, **Manage in Schedules**).
