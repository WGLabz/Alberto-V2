# Scouts & Scout Town Architecture

## Overview
**Scouts** are non-chat, Hub-hosted, cron-triggered background agents (`category='scout'`, `avatar_style='scout'`, zero extra worker subprocesses) that periodically query configured integration bots, analyze results with their own `prompt.md` and optional per-Scout LLM model (`agent_runtime_configs`), alert **Master Butler** when actionable, and publish durable personal facts to **Memory Agent** (`scout.memory_candidate` on `AgentEventBus`).

## Star Topology, Attention Hub & Memory Decoupling
- **First-Class Autonomous Scouts & Auto Multi-Bot Routing:** `DeterministicScheduler` (`automation.db`) dispatches `scout_*` jobs to `ScoutService` inside the Hub. Scouts default to **Auto (from prompt)** — running a fast (`enable_thinking=False`) roster planner to select 1–3 matching specialist bots (or querying optional pinned bot(s)) via `hub.ask_bot(caller_agent_id="master")` without touching Master Butler's chat session.
- **Thinking Mode Policy (`BKL-05`):** Every Scout & Scheduled Job stores `thinking_mode` (`fast` | `butler` | `deep`, default `fast` = `enable_thinking=False` for both bot fetch & analysis; `butler` = analysis only; `deep` = bot + analysis).
- **OOB `briefing-minion` & Attention Hub:** Scouts publish rich briefings (`title`, `severity`, `summary`, `details_md`) via `agent.alert` -> `briefing-minion` (`agents/minions/briefing/`, OOB tools: `format_briefing_html`, `publish_attention_item`, `send_push_alert`, `analyze_scout_prompt`). `briefing-minion` converts content to sanitized semantic HTML (`details_html`), persists to `attention_items` (`0005_attention_hub.sql`, 30-day auto-prune of unpinned read/archived rows), broadcasts `attention.created`, and relays Mobile Push (`ntfy`/`FCM`) with `attention_id`. Quiet Hours save `info`/`warning` silently to Attention Hub while muting push (`urgent` breaks through).
- **Single Memory Gatekeeper:** Scouts never write directly to LadybugDB, Markdown, or Chroma. They emit `scout.memory_candidate` on `AgentEventBus`, and `memory-agent` (`enable_thinking=False`) decides whether to call `extract_to_graph`, `save_note`, or ignore.
- **Idle-safe, Diff-only & Anti-Spam:** Scouts wait for `chat_idle_event`, skip analysis when `diff_only=true` and SHA-256 is unchanged, receive their last 3 published Attention titles/summaries to avoid repeat spam, and emit a single alert after 3 consecutive failures.

## Storage & API
- `backend/migrations/control/automation/0003_scouts.sql`, `0004_thinking_mode.sql`, `0005_attention_hub.sql`: `scouts`, `scout_runs`, `attention_items`.
- `backend/src/alberto/api/v1/scouts.py`:
  - `GET/POST /api/v1/scouts`, `GET/PUT/DELETE /api/v1/scouts/{id}`
  - `POST /api/v1/scouts/analyze-prompt` (`briefing-minion` prompt audit & 1-click rectification)
  - `GET/PUT /api/v1/scouts/{id}/soul` and `POST /api/v1/scouts/generate-soul`
  - `POST /api/v1/scouts/{id}/test` (`dry_run: true|false`, includes live `details_html` preview)
  - `GET /api/v1/scouts/{id}/runs`
- `backend/src/alberto/api/v1/attention.py`: `GET /api/v1/attention`, `GET /api/v1/attention/{id}`, `POST /api/v1/attention/{id}/{read,archive,pin}`, `POST /api/v1/attention/read-all`, `DELETE /api/v1/attention/{id}`.
- UI orchestration: `ui/src/views/SchedulesView.vue` (Scouts + Cron Jobs), `ui/src/views/AttentionView.vue` (`/attention`), and `mobile/lib/features/attention/attention_screen.dart` (full-page Attention Hub + themed HTML reader).

## Scout Town (3D Cyber City)
- Located in the **East Gate District** (`x ≈ 155..187, z ≥ 8.5`), reached via Scout Gate Road off Main Boulevard (`x = 171`), with the East Highway Tunnel relocated to `x = 224` and Main Boulevard + Elevated Metro extended to `x = 284`.
- Supports up to 4 blocks (48 Scout houses, 12 per block stacked southward every `13.5` units), full `buildRoadRoute` navigation, `SoulDirector` participation (`scout_town` venue), floating HUD **Scouts** nav jump, minimap indicator, and clickable house/avatar inspector actions (**Test (Dry-Run)**, **Run Live**, **Manage in Schedules**).
