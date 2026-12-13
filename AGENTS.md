---
description: Core architectural invariants, folder boundaries, and workflow rules for Alberto v2 across all sessions.
---

# Alberto v2 — Global Project Invariants

Authoritative specs live in `docs/architecture/`. Task trackers live in `docs/management/`.
Scoped coding rules auto-load from `backend/AGENTS.md`, `ui/AGENTS.md`, and `mobile/AGENTS.md`.

## 1. Self-Contained Monorepo Layout
- `backend/` — Self-contained Python `3.12+` package (`alberto`, env prefix `ALBERTO_*`).
- `ui/` — Self-contained **Vite + Vue 3 + TypeScript** Web App (global CSS variables + reusable components; **never** React or Tailwind).
- `mobile/` — Self-contained **Flutter** (iOS/Android) Mobile App consuming the identical `/api/v1` contract.
- `tests/` — Unified test suites for the entire stack (`tests/{backend,ui,mobile,integration}/`).
- `infra/` — Single-container `Dockerfile`, `docker-compose.yml`, and `/data` bind-mount `entrypoint.sh`.
- `scripts/` — Helper operational/POC/DB scripts invoked by root `./butler.sh`.
- `data/` — Runtime Docker-mounted volume ONLY (`../data:/data`). **Never** place code, migrations, or static assets inside `data/`.
- Root holds only `./butler.sh`, shared `.env` / `.env.example`, `.gitignore`, `.gitattributes`, `.dockerignore`, `AGENTS.md`, and `README.md`.

## 2. Agent Types (Butler, Bot, Minion, Helper) & Strict Star Topology
1. **Butler (`agents/butler/`):** OOB Master Agent (`master_graph` LangGraph `StateGraph`). Zero external credentials. Editable `prompt.md` + `skills.md` live directly in `agents/butler/`.
2. **Bot (`agents/bots/` + `data/bots/`):** Integration-specific & user-defined conversational specialists (`1` connected integration instance = `1` dedicated Bot). OOB Bots: `memory` (`agents/bots/memory/{prompt.md,skills.md}` + `mcps/memory-mcp/` + pre-turn recall), `browser` (`agents/bots/browser/{prompt.md,skills.md}` + `mcps/browser-mcp/`), and `admin` (`agents/bots/admin/{prompt.md,skills.md}` + `mcps/admin-mcp/` + `GET /internal/admin/inventory` for live bots/minions/helpers/LLM/memory introspection). User/integration bot `prompt.md` + `skills.md` live in `data/bots/<bot_id>/`.
3. **Minion (`agents/minions/<name>/`):** Non-chat, Hub-hosted specialized LLM workers (`category='minion'`, `avatar_style='minion'`), one folder per minion with editable `prompt.md` + `skills.md` + per-minion configurable LLM endpoints/models (`agent_runtime_configs`) and zero extra worker subprocesses. OOB Minion: `graph-minion` (`agents/minions/graph/{prompt.md,skills.md,service.py}` — structured `GraphExtractionBatch` E-R extractor with dynamic entity types, idempotent fact deduplication, post-turn Conversation Observer, and `POST /internal/minions/graph/extract`). Shown in Village with ephemeral on-the-fly edges only when invoked (zero direct chat).
4. **Helper (`agents/helpers/` + `mcps/helpers-mcp/`):** Non-LLM deterministic JS functions in zero-permission Deno (`deno run --no-prompt --no-remote --no-npm --v8-flags=--max-old-space-size=64 -`, `2s` hard timeout), exposed to Butler & Bots via `helpers-mcp` and managed in Tool Shed (`/helpers`).

- **Topology & Shared Hub EventBus:** Strict `Butler <-> Mesh Hub <-> Bot` (A2A for sync user tasks; Hub-mediated `Caller -> Mesh Hub -> Minion`). Async reactive workflows (`chat.turn_completed` -> `memory-agent`, `memory.graph_requested` -> `graph-minion` -> `memory.graph_updated`, `agent.alert`) flow through the ACL-guarded in-Hub `AgentEventBus` (`hub/event_bus.py`, `POST /internal/events/publish`). **Zero** direct Bot-to-Bot sockets, **zero** sibling tokens, `max_hops=1` on `child_report`.
- **Idle Auto-Sleep (`BKL-03`):** `ALBERTO_LAZY_BOOT_SPECIALISTS=true` boots only `master` warm; specialist bots & minions start `sleeping` (`zzz`, `0 MB` RAM), wake transparently on demand, and auto-sleep after `ALBERTO_WORKER_IDLE_REAP_SEC=300` (5 min idle).
- **Shipped Provider Templates & Update Flow (`agents/templates/<provider_id>/`):** OOB integration bots (`google_calendar`, `gmail`, `google_drive`, `openrouteservice`, etc.) ship IDE-editable `prompt.md`, `skills.md`, and `soul.md` under `backend/src/alberto/agents/templates/<provider_id>/` (never hardcode provider prompt text inline in `provisioning/service.py`). Provisioning renders templates into `data/bots/<id>/` and records SHA-256 hashes in `.template_meta.json`; **Agents & Souls** (`/agents`, `GET /api/v1/souls`, `POST /api/v1/souls/{id}/apply-template`) surfaces an **Update from Template** button whenever shipped templates change without overwriting user edits automatically.
- **Official Google Workspace MCPs & Deferred Tool Search:** `google_calendar` (`calendarmcp.googleapis.com/mcp/v1`), `gmail` (`gmailmcp.googleapis.com/mcp/v1`), and `google_drive` (`drivemcp.googleapis.com/mcp/v1`) share a single household `.env` OAuth client (`ALBERTO_GOOGLE_OAUTH_CLIENT_ID` / `ALBERTO_GOOGLE_OAUTH_CLIENT_SECRET`) via `/api/v1/oauth/{start,callback}` with automatic `rotate_refresh_token()` in `launcher/supervisor.py`. Built-in local stdio MCPs live in `backend/src/alberto/mcps/` (e.g. `openrouteservice_mcp.py`). For large MCPs (`> 10` enabled tools), `worker/mcp_manager.py` automatically switches to 2-tool **Deferred Tool Search** (`search_tools` + `invoke_tool`) and caps MCP tool responses at `12,000` chars to stay safe on 16 GB oMLX. All discovered MCP tools are centrally governed in **Tool Shed → MCP Tools** (`GET/PATCH /api/v1/tools/mcp`).
- **HITL Inline Chat Approvals & Worker Resume:** Worker LangGraph `interrupt()` persists approvals to `automation.db` via `ApprovalService.create_approval()`, injects live local date/time + `ALBERTO_HOUSE_TIMEZONE` per turn, renders inline **Approve / Deny** buttons in Chat, and `POST /api/v1/approvals/{id}/resolve` automatically resumes the paused worker checkpoint via `POST /internal/resume/{thread_id}`.
- **Prompts are NEVER security boundaries:** Enforce scope ACLs, tool allowlists, SSRF blocks, and HITL `interrupt()` gates in Python/OS code.

## 3. Storage & Inference Invariants
- **Domain-Partitioned SQLite WAL (No SQLAlchemy, No Alembic):** Use `aiosqlite` + Pydantic v2 + forward-only numbered `.sql` files (`PRAGMA user_version`) across:
  - `data/control/{registry,vault,auth,automation,runtime_state,audit_logs}.db`
  - `data/bots/<id>/{checkpoints,sessions}.db`
  - `data/memory/ops/{memory_meta,memory_queue,memory_audit}.db`
- **Strict `stores/` SQL Boundary:** Never inline raw SQL (`open_sqlite`) in `api/`, `hub/`, `events/`, `provisioning/`, `launcher/`, `worker/`, or `core/vault.py`. All Control Plane & per-bot SQLite access lives exclusively in typed modules under `backend/src/alberto/stores/{registry,provisioning,auth,vault,automation,control,worker}.py`. Only `core/db.py` (migration runner) and the self-contained Memory Agent module (`agents/bots/memory/`) manage their own SQLite access. Keep `models/` pure Pydantic (zero DB/IO).
- **Memory Authority:** LadybugDB (structured/bi-temporal SoT) + Markdown (narrative SoT) + Chroma `1.5+` (`anonymized_telemetry=False`, **disposable derived index only**) + `tombstones.jsonl` (anti-resurrection).
- **Inference:** Default local inference runs on remote 16 GB Mac mini **oMLX** (`openai_compatible`) via `llm_endpoints`, with independent per-bot LLM selection (`init_chat_model`).

## 4. Shared `/api/v1`, UI/UX & Management Conventions
- Web (`ui/`) and Flutter (`mobile/`) share one `/api/v1` contract (`docs/architecture/api-v1-design.md`: `.env`-sourced primary `owner` + household `adult`/`child` person accounts in `auth.db` with `data/users/<id>/personality.md`, shared-by-default visibility for adults & Python-enforced isolation for children, `Bearer` + revocable `client_sessions`, per-person 1-scan QR pairing, `ws-ticket`, `Idempotency-Key`, disconnect-safe SSE + `?after_id=` catch-up). Internal adapters stay under `/internal/*`.
- UI/UX parity (`docs/architecture/ui-ux-design-system.md`): compact modern sans-serif layout (`Plus Jakarta Sans` — never serif headings), `48px` frosted top app bar, collapsed-by-default (`56px`) expandable sidebar, zero-flash Light/Dark `[data-theme]` tokens (`alberto_theme`), alpha hairline borders, dot-free neutral badges, inline chat approvals + message queueing + copy + hover telemetry, and Flutter Mobile full-screen **Voice City** (`CityVoiceScreen`) with streaming sentence-by-sentence TTS.
- **Trackers (`docs/management/`):** Use strictly `[ ]` (open) and `[x]` (closed). Mark `[x]` only after runnable tests pass.
- **New Session Kickoff:** Check `docs/management/README.md` and the active phase tracker for the next `[ ]` task, follow the relevant `docs/architecture/` spec, and verify via `./butler.sh test` before marking `[x]`.

## 5. Git Commit Discipline
- **Never commit automatically.** Only run `git add` / `git commit` when the user explicitly asks to commit.
- **Categorical, Human-Readable Commits:** When asked to commit, group changed files by logical category (e.g., `docs(architecture)`, `docs(management)`, `chore(scaffold)`, `feat(backend)`, `feat(ui)`, `feat(mobile)`, `chore(infra)`) into separate clean commits with concise, human-readable commit messages — never bundle unrelated changes into one commit.
- **Stop After Committing:** Once the requested commit batch completes, do not commit any further changes until explicitly instructed again.
