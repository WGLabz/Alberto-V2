# Butler v2 — System Architecture

**Authoritative Scope:** Overall system topology, component responsibilities, deployment model, sequence diagrams, data flows, Channels, Event Bridge, and Frontend (Vite + React 2D Bot Village) architecture.
**Related Documents:** [integration-agent-architecture.md](./integration-agent-architecture.md), [agent-provisioning-design.md](./agent-provisioning-design.md), [prompt-management-design.md](./prompt-management-design.md), [integration-security-design.md](./integration-security-design.md), [framework-evaluation.md](./framework-evaluation.md), [bot-worker-design.md](./bot-worker-design.md), [a2a-mesh-design.md](./a2a-mesh-design.md), [security-threat-model.md](./security-threat-model.md), [control-plane-design.md](./control-plane-design.md)

---

## 1. Architectural Overview

Butler v2 is an **integration-centric, single-deployment, multi-process personal AI system** organized as a **strict Master–Child star topology**. Every connected integration instance automatically provisions **one dedicated specialist agent** through the **Agent Provisioning Service** (supporting multiple instances such as Personal Gmail and Work Gmail). All external integrations terminate at a **Trusted Integration Execution Boundary** (scoped MCP servers or Butler's validated `http-tool-proxy`), all inter-agent calls pass through **Mesh Hub** over **A2A v1.0**, and deterministic automation stays strictly outside LLM reasoning.

### Component Architecture Diagram

```mermaid
flowchart TD
    subgraph Clients["Thin User & External Surfaces"]
        UI["Butler Console (Vite + React: Marketplace, Provisioning, 2D Village)"]
        TG["Telegram Adapter (Non-LLM)"]
        WA["Future WhatsApp Adapter (Non-LLM)"]
        EXT["External Systems (HA / MQTT / Webhooks)"]
    end

    subgraph ControlPlane["Control Plane (butler-control UID)"]
        HUB["Mesh Hub & Control API (FastAPI + A2A Hub + WS + helpers-mcp)"]
        PROV["Agent Provisioning Service (Discovery -> Manifest -> Validation -> Lifecycle)"]
        LAUNCH["Process Launcher & Supervisor"]
        EVB["Event Bridge (Deterministic Rules + Dedupe)"]
        JS["Sandboxed JS Helper Runner (Deno / QuickJS)"]
        CDB[("control.db (SQLite WAL — Integrations, Manifests, Agents, Prompts, Approvals)")]
        KEY["master.key (0600 MultiFernet Key Ring)"]
    end

    subgraph Workers["Isolated Agent Workers (1 Integration Instance = 1 Dedicated Specialist)"]
        MASTER["Master Agent (LangGraph StateGraph — 0 external creds)"]
        MEM["memory-bot (Built-in LangGraph)"]
        HOME["Home Agent (LangGraph — home.lan)"]
        GMAILP["Gmail Agent — Personal (LangGraph)"]
        GMAILW["Gmail Agent — Work (LangGraph)"]
        RES["Research Agent (Deep Agents — opt-in)"]
    end

    subgraph ExecBoundary["Trusted Integration Execution Boundary (Scoped Creds, SSRF & Allowlists)"]
        MMEM["memory-mcp (Markdown + FTS5)"]
        MHA["ha-mcp (Home Assistant)"]
        MMAILP["Gmail MCP (Personal Token)"]
        MMAILW["Gmail MCP (Work Token)"]
        HPROXY["http-tool-proxy MCP (Validated OpenAPI / REST)"]
        MWEB["Search / Fetch MCP"]
    end

    subgraph Remote["Optional External A2A"]
        REMA["Remote A2A Agent (LAN / Pi / NAS)"]
    end

    UI -- "HTTPS / SSE / WS" --> HUB
    UI -- "Onboard / Review / Activate" --> PROV
    TG -- "Internal API + Request Correlation" --> HUB
    WA -. "Future" .-> HUB
    EXT -- "MQTT / HA WS / Signed Webhooks" --> EVB

    HUB <--> CDB
    PROV <--> CDB
    PROV --> KEY
    LAUNCH <--> CDB
    LAUNCH --> KEY
    EVB --> CDB
    PROV <--> HUB
    PROV --> LAUNCH
    HUB --> JS

    LAUNCH -. "spawns / hot-reloads" .-> MASTER
    LAUNCH -. "spawns / hot-reloads" .-> MEM
    LAUNCH -. "spawns / hot-reloads" .-> HOME
    LAUNCH -. "spawns / hot-reloads" .-> GMAILP
    LAUNCH -. "spawns / hot-reloads" .-> GMAILW
    LAUNCH -. "spawns / hot-reloads" .-> RES

    HUB <== "A2A v1.0 (Bearer Auth)" ==> MASTER
    HUB <== "A2A v1.0 (Per-Worker Token)" ==> MEM
    HUB <== "A2A v1.0 (Per-Worker Token)" ==> HOME
    HUB <== "A2A v1.0 (Per-Worker Token)" ==> GMAILP
    HUB <== "A2A v1.0 (Per-Worker Token)" ==> GMAILW
    HUB <== "A2A v1.0 (Per-Worker Token)" ==> RES
    HUB <== "A2A v1.0 (SSRF-Guarded)" ==> REMA

    EVB -- "Filtered Domain Events (via Hub Auth)" --> HUB

    MEM -- "MCP" --> MMEM
    HOME -- "MCP" --> MHA
    GMAILP -- "MCP" --> MMAILP
    GMAILW -- "MCP" --> MMAILW
    GMAILW -. "or OpenAPI" .-> HPROXY
    RES -- "MCP" --> MWEB
```

---

## 2. Deployment Architecture (Single Host / Single Container)

Butler v2 explicitly avoids running one Docker container per bot to keep memory footprint and operations lightweight on a personal home server, Mini PC, or NAS.

```mermaid
flowchart LR
    subgraph Host["Home Server / Single Deployment Container"]
        subgraph Net["Loopback Interface (127.0.0.1)"]
            P8000[":8000 Mesh Hub + Control API + Static Console"]
            P8100[":8100 Master Worker (A2A)"]
            P8101[":8101 memory-bot (A2A)"]
            P8102[":8102 home-bot (A2A)"]
            P8103[":8103 gmail-bot (A2A)"]
            P8104[":8104 research-bot (A2A)"]
        end

        subgraph Storage["Mounted Persistent Volume (/data)"]
            D1["control.db (uid: control, 0600)"]
            D2["master.key (uid: control, 0600)"]
            D3["bots/master/{checkpoints.db, sessions.db}"]
            D4["bots/home-bot/{checkpoints.db, sessions.db}"]
            D5["memory/{notes/*.md, memory_fts.db} (uid: memory-bot)"]
        end
    end

    Browser["User Browser (LAN / Tailscale)"] -- "HTTPS :8000" --> P8000
    Telegram["Telegram Bot API"] <-- "Outbound Long-Poll / Webhook" --> P8000
    P8100 & P8101 & P8102 & P8103 & P8104 -- "Per-Bot LLM Selection (LAN oMLX :8000/v1 or Cloud)" --> OMLX["Dedicated Inference Host (Mac mini 16GB · oMLX) / Cloud APIs"]
```

- **Split-Host Local Inference + Per-Bot LLM Selection:** Local LLM inference runs on a dedicated LAN **Apple Silicon Mac mini (16 GB) running oMLX** (`http://<mac-mini-ip>:8000/v1`, registered in `llm_endpoints`), keeping **0 GB of model weights** on the Butler host. Every agent (`master` and each specialist) selects its own `llm_endpoint_id` + `model_name`, so `master` can be switched to a frontier cloud LLM later while child specialists stay on local oMLX.
- **External exposure:** Only the Mesh Hub / Console reverse proxy port (`:8000` behind LAN TLS / Tailscale) is exposed on the Butler host. All worker A2A ports bind strictly to `127.0.0.1` (`loopback`).
- **Process layout:** Control Plane (`mesh-hub` + `launcher` + `event-bridge` + `telegram-adapter`) runs under a dedicated `butler-control` UID; active `bot-worker` processes run under non-privileged bot UID(s) with no read access to `control.db` or `master.key` (see [security-threat-model.md](./security-threat-model.md)).
- **Dormant blueprints:** Unconfigured built-in bots (`gmail-bot`, `ops-bot`, etc.) consume **0 processes and 0 MB RAM** until credentials are supplied.

---

## 3. Core Sequence Diagrams

### 3.1 Single-Domain Query via Telegram ("How many lights are on?")

```mermaid
sequenceDiagram
    participant U as User (Telegram)
    participant T as Telegram Adapter (Non-LLM)
    participant H as Mesh Hub
    participant M as Master Bot (LangGraph)
    participant HB as home-bot (LangGraph)
    participant MCP as ha-mcp

    U->>T: "How many lights are on?"
    T->>T: Verify allowlisted chat_id
    T-->>U: Instant ack ("Checking with Master...") [<50ms, 0 tokens]
    T->>H: POST /api/v1/ingest (request_id, trust=user_command)
    H->>M: A2A message/send (request_id, live roster summary)
    M->>H: MCP discover_agents(category="smart_home", tags=["lights"])
    alt home-bot is unconfigured
        M-->>H: "Home Bot isn't configured yet — configure it in the Console."
        H-->>T: Final response (request_id)
        T-->>U: Edit ack message with setup hint
    else home-bot is configured but offline
        M-->>H: "Home Bot is offline right now."
        H-->>T: Final response (request_id)
        T-->>U: Edit ack message: "Home Bot is offline right now."
    else home-bot is online
        M->>H: MCP ask_bot("home-bot", "How many lights are on?")
        H->>H: Verify auth, hop=1, emit WS Village packet (Master -> Home)
        H->>HB: A2A tasks/sendSubscribe (Bearer: home_token)
        HB->>MCP: MCP call get_states(domain="light")
        MCP-->>HB: Light entity states
        HB-->>H: A2A TaskCompleted ("3 lights on: Kitchen, Living Room, Porch")
        H->>H: Emit WS Village packet (Home -> Master) + write activity_log
        H-->>M: Tool result
        M-->>H: Synthesized response
        H-->>T: Final response (request_id)
        T-->>U: Edit ack message with final answer
    end
```

### 3.2 Direct User-to-Child Chat (Zero Extra Hops)

```mermaid
sequenceDiagram
    participant U as User (Web Console)
    participant H as Mesh Hub
    participant HB as home-bot (LangGraph)
    participant MCP as ha-mcp

    U->>H: POST /api/v1/chat/home-bot (SSE stream, session_id)
    H->>H: Verify user auth + home-bot online + emit WS (home-bot=working)
    H->>HB: A2A tasks/sendSubscribe (direct thread_id, Bearer: home_token)
    HB->>MCP: MCP tool call
    MCP-->>HB: Tool result
    HB-->>H: Streaming A2A status & artifact chunks
    H-->>U: SSE token stream (0 Master LLM hops)
    H->>H: Emit WS (home-bot=idle)
```

### 3.3 High-Risk Action Requiring HITL Approval

```mermaid
sequenceDiagram
    participant U as User (Telegram / Web)
    participant H as Mesh Hub
    participant HB as home-bot
    participant DB as control.db

    H->>HB: A2A task ("Unlock front door")
    HB->>HB: Permission middleware matches requires_approval("unlock_door")
    HB->>HB: LangGraph interrupt(approval_request) -> checkpoint saved
    HB-->>H: A2A TaskState = input-required (approval_payload)
    H->>DB: INSERT INTO approvals (status='pending', thread_id, bot_id)
    H-->>U: Push Approval Card (Telegram inline buttons + 2D Village amber '!' flag)
    U->>H: POST /api/v1/approvals/{id}/decision (decision='approved')
    H->>DB: UPDATE approvals SET status='approved'
    H->>HB: A2A resume (Command(resume={'approved': True}))
    HB->>HB: Execute MCP unlock_door
    HB-->>H: A2A TaskState = completed
    H-->>U: "Front door unlocked." + clear Village flag
```

---

## 4. Channels & Event Bridge Architecture

Messaging adapters and event listeners are **strictly non-LLM deterministic services** — never LLM bots.

### 4.1 Messaging Channels
- **Telegram Adapter (Phase 2):** Outbound long-polling (no public inbound port required on home LAN). Validates `chat_id` against an explicit allowlist in `control.db`. Supports:
  - Default messages → `POST /api/v1/ingest` routed to `master` (`trust=user_command`).
  - Optional direct-child prefix (e.g., `/home ...`, `/ops ...`) → routed directly to authorized child via `mesh-hub` (0 Master hops).
  - Instant non-LLM ack message + `request_id` correlation, editing the ack in place on completion.
  - Inline keyboard callbacks (`approve:<id>` / `deny:<id>`) signed with HMAC to resolve HITL approvals.
- **Web Console (Phase 0 API / Phase 3 UI):** Authenticates via local session cookie / bearer token; streams SSE from `mesh-hub` for Master or direct Child threads.
- **Future WhatsApp Adapter (Phase 4):** Plugs into the exact same `/api/v1/ingest` + outbound notification interface with zero changes to Master or Children.

### 4.2 Event Bridge (`services/event-bridge`)
- **Inputs:** Home Assistant WebSocket event subscription, MQTT broker topics, and signed inbound HTTP webhooks (HMAC-SHA256 verified).
- **Deterministic Processing First (0 LLM tokens):** Evaluates `event_rules` from `control.db`:
  - Topic/entity filter matching.
  - Per-rule debounce & deduplication window (`debounce_sec`) to prevent alert storms.
  - Quiet hours enforcement (suppress or downgrade non-critical events).
  - Deterministic actions (log to `activity_log`, push straight to Console/Telegram) execute with **zero LLM invocation**.
- **Escalation into Agent Reasoning:** Only events explicitly mapped to a `target_bot_id` are submitted **through `mesh-hub`** (`POST /api/v1/events/dispatch` with `trust=system_event`). The Event Bridge **never** calls child worker ports directly, guaranteeing all Mesh Hub auth, rate limits, hop limits, and Village telemetry apply uniformly.

---

## 5. Frontend Architecture (Vite + React & 2D Bot Village)

The frontend (`console/`) is a **thin, stateless SPA client** built with Vite + React + TypeScript. It holds zero business logic, zero permission authority, and zero direct connections to bot workers or SQLite.

### 5.1 Single Real-Time Telemetry Contract (`WS /api/v1/ws/village`)
All 2D Village animations and live feed updates are driven by a small, versioned JSON event stream emitted exclusively by `mesh-hub`:

| Event Type | Payload | Visual Effect on 2D Village |
|---|---|---|
| `village.snapshot` | Full list of bots (active, offline, unconfigured), pending approvals, recent activity | Hydrates initial map on connect/reconnect |
| `bot.status_changed` | `{bot_id, status: online\|working\|input_required\|offline\|unconfigured, detail}` | Cottage glow, speech bubble, amber `!` flag, or dark/`zzz` |
| `mesh.message_routed` | `{request_id, from_bot, to_bot, direction, summary}` | Animates glowing packet along the `Master ↔ Child` road |
| `helper.invoked` | `{caller_bot, helper_id, duration_ms, ok}` | Sparks the Village Tool Shed icon |
| `approval.created` / `approval.resolved` | `{approval_id, bot_id, action, status}` | Raises / clears amber `!` badge + opens approval card |
| `activity.appended` | `{id, timestamp, source, bot_id, summary}` | Prepends row to live activity ticker |

### 5.2 UI Surface Area (5 Compact Views — Integration-Centric UX)
1. **2D Bot Village Map (Default Home):** Pure **2D SVG + CSS animations** (zero 3D/WebGL/game-engine dependencies). Center Town Square (`master`), ring of specialist cottages — **one villager per connected integration instance** (e.g., `Gmail — Personal` and `Gmail — Work` appear as two distinct cottages!) — connected solely via `Master ↔ Child` roads, plus the Tool Shed (deterministic JS helpers). Clicking any villager (or `master`) opens a slide-over drawer for **direct chat (0 hops)**, per-bot LLM endpoint & model switcher (populated live from `llm_endpoints` `/v1/models`), tool/permission inspection, 3-layer prompt viewer, activity history, restart, or integration reconfigure.
2. **Integration Marketplace, Connections & LLM Endpoints:** Manage reusable `llm_endpoints` (e.g., LAN Mac mini oMLX + optional Cloud providers) and browse built-in integration providers (Gmail, Google Calendar, Home Assistant, GitHub, Notion, Custom OpenAPI, Custom MCP, Telegram), connect multiple accounts of the same provider, view health/expiry badges, disconnect or reconnect. Connecting launches the **Automatic Provisioning Review Wizard**:
   - Displays discovered tools grouped by `read` / `write` / `destructive`.
   - Shows Master-generated name, description, and Layer 2 specialist instructions (editable), plus Layer 3 user custom instructions box (Layer 1 shown read-only).
   - Allows LLM endpoint + model/runtime selection (defaulting to the `is_default_specialist` endpoint, e.g. local oMLX) and per-tool enable/approval toggles within platform security ceilings → 1-click **Activate** drops the cottage live into the Village.
3. **Chat Workspace:** Full-screen chat defaulting to `master`, with an instant sidebar switcher to chat directly with any active specialist agent (SSE streaming + tool-call progress pills).
4. **Approvals & Activity Feed:** Pending HITL approval queue (1-click Approve / Deny with exact tool arguments) + schema-drift / prompt-regeneration review diffs + chronological audit log.
5. **Memory & Prompt Inspector:** Read/edit `memory-bot` Markdown files (via `mesh-hub` → `memory-mcp`) and inspect/rollback `agent_prompt_versions` (Layer 2 vs Layer 3 diff history).

### 5.3 Frontend Authority Invariant
Frontend buttons (Approve, Restart Bot, Save Config, Direct Chat) strictly call authenticated `mesh-hub` Control API endpoints. Every state transition is validated server-side against `control.db` and broadcast back over WebSocket; the UI never trusts client-side state for permissions or task execution.
