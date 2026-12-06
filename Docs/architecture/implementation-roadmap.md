# Butler v2 — Phased Implementation Roadmap & Test Strategy

**Authoritative Scope:** Dependency-ordered phased roadmap (Phase 0–4), mandatory Phase 0 POC validation experiments, concrete milestones, acceptance criteria, and verification strategy.
**Related Documents:** [architecture-review.md](./architecture-review.md), [framework-evaluation.md](./framework-evaluation.md), [control-plane-design.md](./control-plane-design.md), [security-threat-model.md](./security-threat-model.md)

---

## 1. Guiding Delivery Principles

1. **Every phase ships a working, independently testable system.**
2. **Phase 0 requires ZERO Phase 2–4 features:** No Telegram adapter, no Event Bridge, no 2D Village UI, no Deep Agents, no Vector/Graph memory, and no Remote A2A agents are needed to pass Phase 0 acceptance.
3. **Measure before scaling:** Run 4 tiny POC scripts at the start of Phase 0 to validate assumptions before writing production modules.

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

### Phase 0 — Working Core Spine & First Provisioned Integration
**Goal:** End-to-end integration onboarding (`Home Assistant` MCP instance → Capability Manifest → Master-proposed Layer 2 config → Provisioning validation → active `Home Agent`), Master → Mesh Hub → Home Agent → MCP → HA loop, direct Child chat, isolated restart, checkpoint recovery, and star-topology enforcement — driven via Control API / Swagger / CLI (zero frontend required yet).

- **Deliverables:**
  1. `control.db` SQLite schema (14 normalized tables including `llm_endpoints` for per-agent LLM selection + `GET /api/v1/llm-endpoints/{id}/models` discovery, separating `integration_instances` & `agents` with DB-enforced 1:1 unique index, WAL mode, numbered SQL migrations, `MultiFernet` `integration_credentials` encryption).
  2. `services/provisioning` (MVP): MCP discovery (`tools/list` + conservative read/write/destructive classification), immutable `integration_manifests` + `integration_tools`, Master structured-output proposal (`ProposedAgentConfig`), deterministic platform validation, 3-layer prompt assembly (`Layer 1 + Layer 2 + Layer 3`), and agent activation.
  3. `services/bot-worker` supporting `master_graph` (`StateGraph` + `Send`) and `langgraph_agent` (`langchain.agents.create_agent`), canonical `init_chat_model`, official `mcp 2.3.0` client + `agent_tool_permissions` allowlist wrapper, per-bot `AsyncSqliteSaver` (`checkpoints.db`) + `sessions.db`, and official `a2a-sdk 1.4.0` server.
  4. `services/launcher` (isolated env injection, ephemeral per-worker tokens, loopback port allocation, single-agent hot-reload, crash backoff).
  5. `services/mesh-hub` (A2A Hub & Registry, heartbeats, 4-state roster, Master-only `/internal/mcp/master`, direct `/api/v1/chat/{agent_id}` SSE proxy, Control CRUD API).
- **Phase 0 Acceptance Criteria:**
  - Connecting a Home Assistant MCP instance automatically generates Manifest v1, gets a Master-proposed Layer 2 prompt referencing only discovered HA tools, validates permissions, and activates `Home Agent`.
  - `User (API) → Master → Mesh Hub → Home Agent → ha-mcp → Home Assistant → Result → User` passes end-to-end.
  - Direct `User → Mesh Hub → Home Agent` SSE chat works with 0 Master LLM hops.
  - Stopping `Home Agent` causes Master to reply *"Home Agent is offline right now"* without affecting Master.
  - Disconnecting the HA integration cleanly revokes/wipes credentials, stops `Home Agent`, deregisters from `mesh-hub`, and marks the agent `detached` while preserving session history.
  - Restarting `Home Agent` preserves `sessions.db` and resumes a paused `interrupt()` checkpoint cleanly.
  - Security smoke tests pass: `Home Agent` receives `403` on `/internal/mcp/master`, `401` on sibling A2A ports, and `EACCES` on `control.db` (Linux deployment).

---

### Phase 1 — Multi-Instance Integrations, OpenAPI Boundary, Memory & Selective Deep Agents
**Goal:** Prove true multi-instance isolation (e.g., Personal Gmail + Work Gmail), add OpenAPI/HTTP integration discovery via `http-tool-proxy`, add built-in `memory-bot` (Markdown + FTS5), parallel briefings, and opt-in Deep Agents.

- **Deliverables:**
  1. **Multi-Instance Provisioning & OAuth 2.1 PKCE:** Connect two Gmail accounts (`gmail-personal`, `gmail-work`) + Google Calendar; verify separate credentials, separate prompts, and accurate Master disambiguation.
  2. **OpenAPI / HTTP Discovery & `mcps/http-tool-proxy`:** Import OpenAPI 3.x spec, classify endpoints (`GET` read vs `POST/PUT` write vs `DELETE` destructive), user endpoint selection, SSRF-guarded out-of-band auth injection.
  3. **`mcps/memory-mcp` + `memory-bot`:** Built-in active household memory (Markdown `.md` + SQLite FTS5 + `.trash/`).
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
  2. **HITL Approval Engine:** Full `LangGraph interrupt()` ↔ A2A `input-required` ↔ `control.db` `approvals` (with `tool_args_hash` anti-TOCTOU check) ↔ signed Resume flow.
  3. **Telegram Adapter (Non-LLM):** Long-polling, strict `chat_id` allowlist, <50ms non-LLM ack + `request_id` message edit, direct-child `/<alias>` shortcut, HMAC-signed inline Approve/Deny buttons.
  4. **`services/event-bridge`:** HA WebSocket + MQTT + HMAC-signed webhooks, deterministic `event_rules` (debounce, dedupe, quiet hours), escalating strictly through `mesh-hub` (`max_hops=1`).
  5. **Automated Security & Recovery Suite:** Prompt-injection cross-bot tests, SSRF tests, approval-bypass tests, crash-loop circuit breaker tests.
- **Phase 2 Acceptance Criteria:**
  - Upstream MCP adding a new `destructive` tool quarantines it (`enabled=0`) and surfaces a proposed Layer 2 prompt diff without overwriting Layer 3 user edits.
  - High-risk action (`unlock_door` or `gmail_send_message`) pauses in `input-required`, posts Telegram Approve/Deny buttons, verifies argument hash on resume, and aborts cleanly on Deny/expiry.
  - Malicious `child_report` from `gmail-work` attempting to invoke `home-main` is deterministically blocked by `mesh-hub` (`hop_count >= max_hops`).

---

### Phase 3 — Butler Console: Marketplace, Provisioning Wizard & 2D Bot Village
**Goal:** Ship the lightweight Vite + React web interface uniting Integration Marketplace, Automatic Agent Provisioning Review, and the live 2D SVG Bot Village.

- **Deliverables:**
  1. `mesh-hub` WebSocket telemetry stream (`WS /api/v1/ws/village`).
  2. Vite + React SPA (`console/`) with 5 compact views:
     - **2D SVG/CSS Bot Village** (Master in town square, 1 villager cottage per connected integration instance on star roads, Tool Shed, live `working` / `message_in_flight` / `input_required` amber `!` / `offline` `zzz` states, click-to-chat drawer).
     - **Integration Marketplace & Provisioning Review Wizard** (connect integration → live tool discovery → edit name/Layer 2/Layer 3/model/tool permissions → 1-click Activate drops new cottage live into the Village; Disconnect/Reconnect controls).
     - **Chat Workspace** (Master default + instant direct specialist switcher + SSE streaming).
     - **Approvals, Drift Diffs & Activity Feed** (1-click Approve/Deny + side-by-side Layer 2 regeneration diff approval).
     - **Memory & Prompt Inspector** (`memory-bot` `.md` viewer/editor + `agent_prompt_versions` rollback).
- **Phase 3 Acceptance Criteria:**
  - Connecting a second Gmail account in the Marketplace walks through discovery → Master-generated preview → user review → spawns a second Gmail cottage live in the 2D Village without restarting Master.
  - Telegram `"How many lights are on?"` visibly animates `Telegram Gate → Master → Home Agent → Master → Telegram` in real time.
  - Stopping `Home Agent` dims its cottage to `offline` and Master replies *"Home Agent is offline right now."*

---

### Phase 4 — Advanced Capabilities (Demand-Driven)
**Goal:** Add higher-order capabilities only once Phases 0–3 are stable in daily household use.

- **Deliverables:**
  1. **Deterministic JS Helpers (`kind=function`):** Zero-permission Deno/QuickJS sandbox + `helpers-mcp` shared with Master and Children + Tool Shed UI editor.
  2. **Remote A2A Agents (`kind=a2a_remote`):** SSRF-guarded external A2A onboarding (`/.well-known/agent-card.json`), periodic health polling, remote untrusted zone enforcement.
  3. **Optional Vector Search (`memory-mcp`):** `sqlite-vec` + local FastEmbed hybrid RRF index over existing `.md` files (only if FTS5 misses justify it).
  4. **Gated Knowledge Graph (`memory-mcp`):** Lightweight SQLite `entities`/`relations` tables derived from Markdown (only if multi-hop queries justify it).
  5. **Additional Channels:** WhatsApp adapter / Voice ingress reusing `/api/v1/ingest`.

---

## 4. Test Strategy (Pyramid Across All Phases)

| Layer | Scope | Tooling | Gate |
|---|---|---|---|
| **Unit Tests** | SQLite schema/migrations, `MultiFernet` rotation, SSRF validator, hop-count/trust rules, tool allowlist/HITL wrapper, `event_rules` debounce, `memory-mcp` FTS5 | `pytest` (offline, mocked LLM) | Every commit |
| **Protocol Contract Tests** | Official `a2a-sdk` Agent Card validation, `tasks/sendSubscribe` streaming, `tasks/cancel`, `mcp` tool discovery | `pytest-asyncio` against local test workers | Every commit |
| **Security & Isolation Tests** | `403` on child calling Master MCP, `401` on cross-worker A2A, `child_report` hop-limit block, Deep Agents `StateBackend` zero-disk check, JS sandbox escape attempts | Dedicated `tests/security/` suite | Required to exit Phase 0 & Phase 2 |
| **Fault & Recovery Tests** | `SIGKILL` worker during idle / `working` / `input_required`, crash-loop circuit breaker, partial failure in parallel fan-out | Subprocess harness | Required to exit Phase 0 & Phase 2 |
| **Frontend Tests** | 2D Village WS state reducer, approval modal, onboarding wizard validation | Vitest + Playwright smoke (Phase 3) | Required to exit Phase 3 |
