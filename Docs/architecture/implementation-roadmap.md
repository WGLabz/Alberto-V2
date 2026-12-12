# Butler v2 — Phased Implementation Roadmap & Test Strategy

**Authoritative Scope:** Dependency-ordered phased roadmap (Phase 0–4), mandatory Phase 0 POC validation experiments, concrete milestones, acceptance criteria, and verification strategy.
**Related Documents:** [architecture-review.md](./architecture-review.md), [framework-evaluation.md](./framework-evaluation.md), [control-plane-design.md](./control-plane-design.md), [security-threat-model.md](./security-threat-model.md)

---

## 1. Guiding Delivery Principles

1. **Every phase ships a working, independently testable system.**
2. **Phase 0 requires ZERO Phase 2–4 features:** No Telegram adapter, no Event Bridge, no 2D Village UI, no Deep Agents, no Vector/Graph memory, and no Remote A2A agents are needed to pass Phase 0 acceptance.
3. **Measure before scaling:** Run focused POC scripts at the start of Phase 0 / `M0` to validate assumptions before writing production modules.

### 1.1 Canonical Repository & Monorepo Layout (`alberto` · `ALBERTO_*`)

```text
Alberto V2/
├── butler.sh                           # Root interactive menu & CLI entrypoint (./butler.sh dev | setup | test...)
├── .env.example                        # Shared root env template across backend/, ui/, mobile/ & scripts/
├── .gitignore                          # Tracks data/**/.gitkeep skeleton; ignores all runtime DBs & secrets
├── .gitattributes                      # Enforces LF line endings on scripts/butler.sh & cross-OS sources
├── Docs/
│   ├── README.md                       # Project & stack overview
│   └── architecture/                   # Frozen system & memory-agent architecture specs (32 docs)
├── backend/                            # Self-contained Python 3.12+ backend
│   ├── pyproject.toml                  # Canonical 'alberto' package & optional [cloud,deepagents] extras
│   ├── requirements.txt                # Runtime dependencies
│   ├── requirements-dev.txt            # Test, benchmark & lint dependencies
│   ├── src/alberto/
│   │   ├── api/{v1,internal}/          # FastAPI routers: shared /api/v1 (Web+Flutter) & /internal (Hub/Adapters)
│   │   ├── models/{api,domain,llm}/    # Pydantic v2 schemas: /api/v1 DTOs, domain models & LLM json_schema outputs
│   │   ├── core/                       # Config (ALBERTO_*), MultiFernet vault, SQLite runner, SSRF, ULIDs
│   │   ├── hub/                        # A2A mesh routing, heartbeat tracker, Village WS broker
│   │   ├── provisioning/               # MCP/OpenAPI discovery, Capability Manifests, drift & validation
│   │   ├── launcher/                   # Process supervisor, loopback port pool, scoped env & UID drop
│   │   ├── worker/                     # Reusable bot-worker shell (A2A server, ModelFactory, MCP guard)
│   │   ├── agents/                     # 3 Agent Types: Butler (Master), Bots (OOB/Blueprints), Helpers (JS)
│   │   │   ├── butler/                 # Butler — OOB Master Agent StateGraph + Layer 1 prompt
│   │   │   ├── bots/{memory,browser,blueprints}/ # OOB Memory & Browser bots + dormant provider blueprints
│   │   │   └── helpers/{runner,builtin}/ # Non-LLM deterministic JS Deno sandbox + helpers-mcp + OOB helpers
│   │   ├── events/                     # Deterministic Event Bridge & scheduled_jobs runner
│   │   └── channels/                   # Deterministic Telegram & future WhatsApp adapters
│   ├── migrations/{control,bot,memory}/
│   └── mcps/{tasks-mcp,http-tool-proxy,browser-mcp}/
├── ui/                                 # Self-contained Vite + Vue 3 + TS Web App (Global CSS Variables & 2D Village)
│   ├── package.json
│   ├── tsconfig.json
│   └── src/{api,styles,components/base,composables,views,village,stores}/
├── mobile/                             # Self-contained Flutter iOS/Android App (consumes identical /api/v1)
│   ├── pubspec.yaml
│   └── lib/{api,features,shared}/
├── tests/                              # Unified test suites across the entire stack
│   ├── backend/{unit,protocol,security,fault}/
│   ├── ui/{unit,e2e}/
│   ├── mobile/
│   └── integration/
├── infra/                              # Container & deployment definitions
│   ├── Dockerfile                      # Multi-stage build (ui/ static dist + Python 3.12 + 3 Linux UIDs)
│   └── docker-compose.yml              # Single-container deployment mounting ../data & ../.env
├── scripts/                            # Helper POC, DB & operational scripts invoked by ./butler.sh
│   └── {pocs,db,ops}/
└── data/                               # Runtime persistent volume skeleton (.gitkeep tracked; data gitignored)
    ├── control/                        # registry.db, vault.db, auth.db, automation.db, runtime_state.db, audit_logs.db
    ├── bots/                           # <bot_id>/{checkpoints.db, sessions.db, *.md user/config bot prompts}
    ├── helpers/                        # User-authored deterministic JS helper scripts (.js)
    ├── files/                          # /api/v1/files staged attachments
    ├── backups/                        # Default ALBERTO_BACKUP_DIR encrypted whole-system archives
    └── memory/{markdown,graph,ops,journal,index/chroma,staging,backups}/
```

---

## 2. Phase 0 Validation Experiments (POCs)

Before scaffolding the application codebase, run 3 focused Phase 0 validation experiments to convert estimates into measured facts (`POC-2` for Deep Agents is deferred to the Phase 1 entry gate):

| POC | Phase Gate | Question Validated | Method | Pass Criterion |
|---|---|---|---|---|
| **POC-1: Worker Footprint** | **Phase 0** | Actual cold-start latency & idle/active RSS of `bot-worker` (`langgraph 1.2.25` + `a2a-sdk 1.4.0` + `mcp 2.3.0`) | Spawn 1 Master + 3 Child workers on Butler host; measure RSS at idle and during concurrent queries | Idle RSS ≤ 180 MB/worker; cold start ≤ 3s; 0 GB LLM weight RAM on Butler host |
| **POC-3: oMLX Streaming, `json_schema` & Tool Calling** | **Phase 0** | Does `init_chat_model` (`langchain-openai` + `stream_usage=True`) against remote Mac mini 16 GB **oMLX** emit accurate `usage_metadata`, enforce `method="json_schema"`, and execute MCP tool calls? | Run async streaming tool-call + `RoutingPlan` `json_schema` test against `http://<mac-mini>:8000/v1` | Non-null `input_tokens` / `output_tokens`, valid schema output, clean tool round-trip |
| **POC-4: A2A Cancel & Crash Recovery** | **Phase 0** | Behavior of `a2a-sdk 1.4.0` `tasks/cancel` and `AsyncSqliteSaver` state after `SIGKILL` | Trigger mid-stream cancel + `SIGKILL` during `interrupt()` pause; restart worker and inspect `checkpoints.db` & `sessions.db` | Paused `interrupt()` resumes via `Command(resume=...)`; mid-flight crash marked `interrupted_by_restart` without duplicate tool execution |
| **POC-2: Deep Agents Lockdown** | **Phase 1 Entry** | Exact `deepagents 0.7.45` API to disable default general-purpose subagent & lock `FilesystemMiddleware` to `StateBackend` (zero host disk) | Construct `create_deep_agent` with `StateBackend`, attempt file write & subagent call, inspect host filesystem and tool list | Zero host disk files touched; subagent tool disabled when `subagents_enabled=false` |

---

## 3. Dependency-Ordered Phases

### Phase 0 — Working Core Spine & First Provisioned Productivity Integration
**Goal:** End-to-end integration onboarding (`Productivity / Tasks-Notes` local MCP instance → Capability Manifest → Master-proposed Layer 2 config → Provisioning validation → active Specialist Agent; keeping Home Assistant strictly optional), `Master → Mesh Hub → Specialist Agent → MCP → Result` loop, direct Child chat, isolated restart, checkpoint recovery, and star-topology enforcement — driven via `/api/v1` / Swagger / CLI (`alberto` package, `ALBERTO_*` env prefix).

- **Deliverables:**
  1. `data/control/*.db` domain-split SQLite WAL schemas (18 tables across 6 small `.db` files: `registry.db` [9 FK-linked config tables], `vault.db` [`MultiFernet` secrets], `auth.db` [Argon2id + `client_sessions`], `automation.db` [schedules, rules, approvals, files], `runtime_state.db` [ephemeral heartbeats], `audit_logs.db` [rotatable `activity_log`], with numbered SQL migrations per DB).
  2. `services/provisioning` (MVP): MCP discovery (`tools/list` + conservative read/write/destructive classification), immutable `integration_manifests` + `integration_tools`, Master structured-output proposal (`ProposedAgentConfig`), deterministic platform validation, 3-layer prompt assembly (`Layer 1 + Layer 2 + Layer 3`), and agent activation.
  3. `services/bot-worker` supporting `master_graph` (`StateGraph` + `Send`) and `langgraph_agent` (`langchain.agents.create_agent`), canonical `init_chat_model`, official `mcp 2.3.0` client + `agent_tool_permissions` allowlist wrapper, per-bot `AsyncSqliteSaver` (`checkpoints.db`) + `sessions.db`, and official `a2a-sdk 1.4.0` server.
  4. `services/launcher` (isolated env injection, ephemeral per-worker tokens, loopback port allocation, single-agent hot-reload, crash backoff).
  5. `services/mesh-hub` (A2A Hub & Registry, heartbeats, 4-state roster, Master-only `/internal/mcp/master`, and **mobile-ready `/api/v1` contract** per [api-v1-design.md](./api-v1-design.md): household `.env` owner + `adult`/`child` accounts + QR pairing, `Idempotency-Key`, `/api/v1/bootstrap`, `/api/v1/files`, `/api/v1/schedules`, `ws-ticket`, disconnect-safe SSE proxy, `?after_id=` cursor catch-up, and OpenAPI 3.1 schema).
- **Phase 0 Acceptance Criteria:**
  - Connecting a Productivity / Custom MCP instance automatically generates Manifest v1, gets a Master-proposed Layer 2 prompt referencing only discovered MCP tools, validates permissions, and activates the specialist agent (`Tasks Agent`).
  - `User (/api/v1) → Master → Mesh Hub → Tasks Agent → tasks-mcp → Result → User` passes end-to-end.
  - Direct `User → Mesh Hub → Tasks Agent` SSE chat works with 0 Master LLM hops (and continues cleanly in background if client SSE disconnects).
  - Stopping `Tasks Agent` causes Master to reply *"Tasks Agent is offline right now"* without affecting Master.
  - Disconnecting the integration cleanly revokes/wipes credentials, stops `Tasks Agent`, deregisters from `mesh-hub`, and marks the agent `detached` while preserving session history.
  - Restarting `Tasks Agent` preserves `sessions.db` and resumes a paused `interrupt()` checkpoint cleanly.
  - Security smoke tests pass: `Tasks Agent` receives `403` on `/internal/mcp/master`, `401` on sibling A2A ports, and `EACCES` on `data/control/*.db` (Linux deployment).

---

### Phase 1 — Multi-Instance Integrations, OpenAPI Boundary, First-Class Memory Agent & Selective Deep Agents
**Goal:** Prove true multi-instance isolation (e.g., Personal Gmail + Work Gmail), add OpenAPI/HTTP integration discovery via `http-tool-proxy`, ship the first-class **`memory-agent`** ([memory-agent/README.md](./memory-agent/README.md) Phases `M0`–`M2`: LadybugDB + Markdown + derived Chroma + SQLite outbox), parallel briefings, and opt-in Deep Agents.

- **Deliverables:**
  1. **Multi-Instance Provisioning & OAuth 2.1 PKCE:** Connect two Gmail accounts (`gmail-personal`, `gmail-work`) + Google Calendar; verify separate credentials, separate prompts, and accurate Master disambiguation.
  2. **OpenAPI / HTTP Discovery & `mcps/http-tool-proxy`:** Import OpenAPI 3.x spec, classify endpoints (`GET` read vs `POST/PUT` write vs `DELETE` destructive), user endpoint selection, SSRF-guarded out-of-band auth injection.
  3. **First-Class `memory-agent` (Phases `M0`–`M2`):** Embedded LadybugDB structured/bi-temporal graph + Markdown narrative store + derived Chroma `1.5.x` vector index + domain-split `ops/{memory_meta,memory_queue,memory_audit}.db`, accessed strictly via `Master -> Mesh Hub -> memory-agent` (see [memory-agent/implementation-roadmap.md](./memory-agent/implementation-roadmap.md)).
  4. **3-Layer Prompt Versioning & Rollback:** `agent_prompt_versions` history tracking `master_generated` vs `user_edited`, Layer 3 preservation, and 1-click rollback.
  5. **Master Parallel Fan-Out & Opt-In Deep Agents:** Master `Send` concurrent A2A briefings with partial-failure resilience; opt-in `deep_agent` adapter (`deepagents 0.7.45`, locked to `StateBackend`) for `research-bot`.
- **Phase 1 Acceptance Criteria:**
  - Personal Gmail and Work Gmail run as two independent specialist agents with zero cross-account credential/tool access.
  - Imported OpenAPI spec does NOT auto-expose `DELETE`/admin endpoints; SSRF attempts to `127.0.0.1` / `169.254.169.254` are deterministically blocked.
  - "Morning briefing" fans out concurrently across Home, Calendar, and Gmail agents and degrades gracefully if one is offline.
  - `research-bot` executes multi-step Deep Agents planning using `StateBackend` with zero host disk writes and zero Mesh Hub bypass.

---

### Phase 2 — Drift Regeneration, HITL Approvals, Telegram & Event Bridge
**Goal:** Add safe schema-drift regeneration, full HITL approval flows, mobile Telegram access, and proactive deterministic event routing.

- **Deliverables:**
  1. **10-Step Integration Change & Drift Pipeline:** Periodic/manual rediscovery, manifest `vN → vN+1` diff, automatic quarantine (`enabled=0`) of newly added `write`/`destructive` tools, non-destructive Master Layer 2 regeneration (`status='proposed'`, Layer 3 untouched), and stale-checkpoint `schema_changed` invalidation.
  2. **HITL Approval Engine:** Full `LangGraph interrupt()` ↔ A2A `input-required` ↔ `automation.db` `approvals` (with `tool_args_hash` anti-TOCTOU check) ↔ signed Resume flow.
  3. **Telegram Adapter (Non-LLM):** Long-polling, strict `chat_id` allowlist, <50ms non-LLM ack + `request_id` message edit, direct-child `/<alias>` shortcut, HMAC-signed inline Approve/Deny buttons.
  4. **`services/event-bridge` & Deterministic Scheduler:** HA WebSocket + MQTT + HMAC-signed webhooks + due `scheduled_jobs` (`once` conversational reminders & `cron` briefings created via `master` or `/api/v1/schedules`), deterministic `event_rules` (debounce, dedupe, quiet hours), escalating strictly through `mesh-hub` (`/internal/events/dispatch`, `max_hops=1`).
  5. **Out-of-the-Box `browser-agent` (`mcps/browser-mcp`):** Headless Playwright MCP using accessibility-tree snapshots first (optional VLM screenshots), lazy-spawn/idle-reap Chromium, persistent isolated profile (`data/bots/browser-agent/profile/`), hard SSRF route blocking (loopback + RFC1918 LAN), HITL `interrupt()` gates on form submits/uploads/downloads, and CAPTCHA `input_required` pause.
  6. **Automated Security, Whole-System Backup & Recovery Suite:** Unified passphrase-encrypted system backup/restore (`POST /api/v1/system/backups` to `ALBERTO_BACKUP_DIR`), prompt-injection cross-bot tests (including malicious web page -> `browser-agent` containment), SSRF tests, approval-bypass tests, crash-loop circuit breaker tests.
- **Phase 2 Acceptance Criteria:**
  - Upstream MCP adding a new `destructive` tool quarantines it (`enabled=0`) and surfaces a proposed Layer 2 prompt diff without overwriting Layer 3 user edits.
  - High-risk action (`unlock_door` or `gmail_send_message`) pauses in `input-required`, posts Telegram Approve/Deny buttons, verifies argument hash on resume, and aborts cleanly on Deny/expiry.
  - Malicious `child_report` from `gmail-work` attempting to invoke `home-main` is deterministically blocked by `mesh-hub` (`hop_count >= max_hops`).

---

### Phase 3 — Butler Web App (`ui/` — Vite + Vue 3)
**Goal:** Ship the lightweight, compact **Vite + Vue 3** web app (reusable base components, global CSS custom properties, 48px top bar, collapsed/expandable sidebar, light/dark theme, `.env` login) over `/api/v1` and `WS /api/v1/ws/village`.

- **Deliverables:**
  1. `mesh-hub` WebSocket telemetry stream (`WS /api/v1/ws/village?ticket=...&since_event_id=...`).
  2. **Vite + Vue 3 SPA (`ui/`)** built on global CSS variables (`src/styles/`), reusable primitives (`src/components/base/`), and composables (`src/composables/`) with 5 compact views:
     - **2D SVG/CSS Bot Village** (Master in town square, 1 villager cottage per connected integration instance on star roads, Tool Shed, live `working` / `message_in_flight` / `input_required` amber `!` / `offline` `zzz` states, click-to-chat drawer).
     - **Integration Marketplace & Provisioning Review Wizard** (connect integration → live tool discovery → edit name/Layer 2/Layer 3/model/tool permissions → 1-click Activate drops new cottage live into the Village; Disconnect/Reconnect controls).
     - **Chat Workspace** (Master default + instant direct specialist switcher + SSE streaming).
     - **Approvals, Drift Diffs & Activity Feed** (1-click Approve/Deny + side-by-side Layer 2 regeneration diff approval).
     - **Memory & Prompt Inspector** (`memory-agent` Graph/Timeline/Markdown browser, conflict resolver & sync status via `mesh-hub`, plus `agent_prompt_versions` rollback).
- **Phase 3 Acceptance Criteria:**
  - Connecting a second Gmail account in the Marketplace walks through discovery → Master-generated preview → user review → spawns a second Gmail cottage live in the 2D Village without restarting Master.
  - Telegram `"How many lights are on?"` visibly animates `Telegram Gate → Master → Specialist → Master → Telegram` in real time.
  - Stopping a specialist dims its cottage to `offline` and Master replies cleanly without crashing.

---

### Phase 4 — Advanced Capabilities (Demand-Driven)
**Goal:** Add higher-order capabilities only once Phases 0–3 are stable in daily household use.

- **Deliverables:**
  1. **Deterministic JS Helpers (`kind=function`):** Zero-permission Deno (`--allow-none --no-remote`) sandbox + `helpers-mcp` shared with Butler and Bots + Tool Shed UI editor.
  2. **Remote A2A Agents (`kind=a2a_remote`):** SSRF-guarded external A2A onboarding (`/.well-known/agent-card.json`), periodic health polling, remote untrusted zone enforcement.
  3. **`memory-agent` Phase `M4` Deep Synthesis:** Opt-in `StateBackend`-locked synthesis across large cross-project knowledge bases ([memory-agent/implementation-roadmap.md](./memory-agent/implementation-roadmap.md)).
  4. **Additional Channels & Server Voice:** WhatsApp adapter (`/internal/channels/whatsapp/ingest`) and optional server-side `/api/v1/audio` STT/TTS complementing phone OS voice dictation.

---

### Phase 5 — Ad-Hoc & Intermediate Enhancements (Placeholder)
**Goal:** Reserved buffer phase for ad-hoc features, integrations, performance tuning, or hardening (`infra/` multi-UID supervisor, backlog promotions) planned prior to mobile rollout.

---

### Phase 6 — Flutter Mobile App (`mobile/` — iOS & Android)
**Goal:** Ship the native cross-platform **Flutter Mobile App** consuming the exact same `/api/v1` REST, SSE, and `WS /api/v1/ws/village` contract as `ui/` over private LAN and Home VPN (zero separate mobile BFF).

- **Deliverables:**
  1. Typed Dart `dio` client (`mobile/lib/api/` via `swagger_parser` from `/api/v1/openapi.json`) + dark/light theme parity with [ui-ux-design-system.md](./ui-ux-design-system.md).
  2. iOS `NSAllowsLocalNetworking` / Android private-subnet config, 1-scan QR pairing (`mobile_scanner` -> `flutter_secure_storage`), `Idempotency-Key` interceptor, and 1-call `/api/v1/bootstrap` on wake.
  3. Compact 2D SVG Village / Roster, Butler + direct-bot SSE chat with lock-screen `?after_id=` catch-up, native OS dictation, Share Sheet `/api/v1/files` upload, 1-tap HITL approvals, schedules, per-bot LLM picker, and Memory Inspector.

---

## 4. Test Strategy (Pyramid Across All Phases)

| Layer | Scope | Tooling | Gate |
|---|---|---|---|
| **Unit Tests** | SQLite schema/migrations, `MultiFernet` rotation, SSRF validator, hop-count/trust rules, tool allowlist/HITL wrapper, `event_rules` debounce, `memory-agent` bi-temporal/secret/tombstone engines | `pytest` (offline, mocked LLM) | Every commit |
| **Protocol Contract Tests** | Official `a2a-sdk` Agent Card validation, `tasks/sendSubscribe` streaming, `tasks/cancel`, `mcp` tool discovery | `pytest-asyncio` against local test workers | Every commit |
| **Security & Isolation Tests** | `403` on child calling Master MCP, `401` on cross-worker A2A, `child_report` hop-limit block, Deep Agents `StateBackend` zero-disk check, JS sandbox escape attempts | Dedicated `tests/backend/security/` suite | Required to exit Phase 0 & Phase 2 |
| **Fault & Recovery Tests** | `SIGKILL` worker during idle / `working` / `input_required`, crash-loop circuit breaker, partial failure in parallel fan-out | Subprocess harness | Required to exit Phase 0 & Phase 2 |
| **Web UI Tests** | 2D Village WS state reducer, approval modal, compact shell, onboarding wizard validation (`tests/ui/`) | Vitest + Playwright (Phase 3) | Required to exit Phase 3 |
| **Mobile Client Tests** | Dart `/api/v1` OpenAPI contract, `Idempotency-Key` & lock-screen SSE catch-up widget tests (`tests/mobile/`) | `flutter test` (Phase 6) | Required to exit Phase 6 |
