# Butler v2 — System Architecture

**Authoritative Scope:** Overall system topology, component responsibilities, deployment model, sequence diagrams, data flows, Channels, Event Bridge, and Frontend (Vite + Vue 3 2D Bot Village) architecture.
**Related Documents:** [api-v1-design.md](./api-v1-design.md), [integration-agent-architecture.md](./integration-agent-architecture.md), [agent-provisioning-design.md](./agent-provisioning-design.md), [prompt-management-design.md](./prompt-management-design.md), [integration-security-design.md](./integration-security-design.md), [framework-evaluation.md](./framework-evaluation.md), [bot-worker-design.md](./bot-worker-design.md), [a2a-mesh-design.md](./a2a-mesh-design.md), [security-threat-model.md](./security-threat-model.md), [control-plane-design.md](./control-plane-design.md)

---

## 1. Architectural Overview

Butler v2 is an **integration-centric, single-deployment, multi-process personal AI system** organized as a **strict Master–Child star topology**. Every connected integration instance automatically provisions **one dedicated specialist agent** through the **Agent Provisioning Service** (supporting multiple instances such as Personal Gmail and Work Gmail). All external integrations terminate at a **Trusted Integration Execution Boundary** (scoped MCP servers or Butler's validated `http-tool-proxy`), all inter-agent calls pass through **Mesh Hub** over **A2A v1.0**, and deterministic automation stays strictly outside LLM reasoning.

### Component Architecture Diagram

```mermaid
flowchart TD
    subgraph Clients["Thin User & External Surfaces"]
        UI["Butler Web App (Vite + Vue 3: Marketplace, Provisioning, 2D Village)"]
        MOB["Butler Mobile App (Flutter iOS/Android — Same /api/v1 + WS)"]
        TG["Telegram Adapter (Non-LLM)"]
        WA["Future WhatsApp Adapter (Non-LLM)"]
        EXT["External Systems (HA / MQTT / Webhooks)"]
    end

    subgraph ControlPlane["Control Plane (butler-control UID)"]
        HUB["Mesh Hub & Control API (FastAPI + A2A Hub + WS + helpers-mcp)"]
        PROV["Agent Provisioning Service (Discovery -> Manifest -> Validation -> Lifecycle)"]
        LAUNCH["Process Launcher & Supervisor"]
        EVB["Event Bridge & Deterministic Scheduler (Rules + Reminders/Cron)"]
        JS["Sandboxed JS Helper Runner (Deno / QuickJS)"]
        CDB[("data/control/*.db (6 Domain-Split SQLite WAL DBs)")]
        KEY["data/control/master.key (0600 MultiFernet Key Ring)"]
    end

    subgraph Workers["Isolated Agent Workers (1 Integration Instance = 1 Dedicated Specialist)"]
        MASTER["Master Agent (LangGraph StateGraph — 0 external creds)"]
        MEM["memory-agent (First-Class LangGraph System Agent)"]
        BROW["browser-agent (OOB Playwright — untrusted_input)"]
        ADMIN["admin-agent (OOB System & Infra Introspection — trusted_local)"]
        HOME["Home Agent (LangGraph — optional)"]
        GMAILP["Gmail Agent — Personal (LangGraph)"]
        GMAILW["Gmail Agent — Work (LangGraph)"]
        RES["Research Agent (Deep Agents — opt-in)"]
    end

    subgraph ExecBoundary["Trusted Integration Execution Boundary (Scoped Creds, SSRF & Allowlists)"]
        MMEM["Embedded Memory Stores (LadybugDB + Markdown + Chroma + 3 Ops SQLite DBs)"]
        MBROW["browser-mcp (Playwright · SSRF Guard · Isolated Profile)"]
        MADMIN["admin-mcp (Read-only Hub /internal/admin/inventory Proxy)"]
        MHA["ha-mcp (Home Assistant)"]
        MMAILP["Gmail MCP (Personal Token)"]
        MMAILW["Gmail MCP (Work Token)"]
        HPROXY["http-tool-proxy MCP (Validated OpenAPI / REST)"]
        MWEB["Search / Fetch MCP"]
    end

    subgraph Remote["Optional External A2A"]
        REMA["Remote A2A Agent (LAN / Pi / NAS)"]
    end

    UI -- "HTTPS / SSE / WS (/api/v1)" --> HUB
    UI -- "Onboard / Review / Activate" --> PROV
    MOB -- "HTTPS / SSE / WS (/api/v1 over LAN / Home VPN)" --> HUB
    MOB -- "Onboard / Review / Activate" --> PROV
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
    LAUNCH -. "spawns / hot-reloads" .-> BROW
    LAUNCH -. "spawns / hot-reloads" .-> HOME
    LAUNCH -. "spawns / hot-reloads" .-> GMAILP
    LAUNCH -. "spawns / hot-reloads" .-> GMAILW
    LAUNCH -. "spawns / hot-reloads" .-> RES

    HUB <== "A2A v1.0 (Bearer Auth)" ==> MASTER
    HUB <== "A2A v1.0 (Per-Worker Token)" ==> MEM
    HUB <== "A2A v1.0 (Per-Worker Token)" ==> BROW
    HUB <== "A2A v1.0 (Per-Worker Token)" ==> HOME
    HUB <== "A2A v1.0 (Per-Worker Token)" ==> GMAILP
    HUB <== "A2A v1.0 (Per-Worker Token)" ==> GMAILW
    HUB <== "A2A v1.0 (Per-Worker Token)" ==> RES
    HUB <== "A2A v1.0 (SSRF-Guarded)" ==> REMA

    EVB -- "Filtered Domain Events (via Hub Auth)" --> HUB

    MEM -- "In-Process Repositories" --> MMEM
    BROW -- "MCP" --> MBROW
    HOME -- "MCP" --> MHA
    GMAILP -- "MCP" --> MMAILP
    GMAILW -- "MCP" --> MMAILW
    GMAILW -. "or OpenAPI" .-> HPROXY
    RES -- "MCP" --> MWEB
```

### 1.1 Agent Types & Star Topology

All agent types communicate strictly through the **Mesh Hub** (`max_hops=1`, zero direct bot-to-bot sockets).

```mermaid
flowchart TB
    User["User (Web / Mobile / Telegram)"] -->|"chat / approvals"| Butler["Butler (master) - role=master, warm, LangGraph"]
    Cron["Cron / Manual Run"] -->|"trigger"| Scout["Scout - role=specialist, category=scout, Hub-hosted"]

    Butler <-->|"A2A (sync)"| Hub["Mesh Hub + EventBus (strict star topology, max_hops=1)"]
    Scout <-->|"plan -> fetch 1-3 bots -> summarize"| Hub

    Hub <-->|"lazy worker (zzz -> wake)"| Bots["Specialist Bots - role=specialist, own process"]
    Hub -->|"sync / async event"| Minions["Minions - role=specialist, category=minion, Hub-hosted"]
    Hub -.->|"MCP (Deno 2s sandbox)"| Helpers["Helpers - role=helper, non-LLM JS"]
    Hub -->|"soul/config planning"| Soul["Town Planner (soul-agent) - category=soul_planner"]
    Scout -->|"publish briefing"| Attn["Attention Hub"]
```

| Type | `role` / `category` | Where it runs | LLM | Direct Chat | Examples |
|---|---|---|---|---|---|
| **Butler** | `master` / `orchestrator` | Own warm worker (`:8100`) | Yes | Yes | `master` |
| **Bot** | `specialist` / `memory`, `research`, `system`, `utility`, `smart_home`, `homelab` | Lazy worker process (auto-sleeps 5 min idle) | Yes | Yes (via Butler / direct) | `memory-agent`, `browser-agent`, `admin-agent`, `clock-agent`, integration bots (Calendar, Gmail, Home Assistant, GitHub, Maps) |
| **Scout** | `specialist` / `scout` | Inside Hub (no extra process) | Yes | No | `scout_morning-briefing` (scheduled mini-orchestrator; skips `master`) |
| **Minion** | `specialist` / `minion` | Inside Hub (no extra process) | Yes | No | `graph-minion`, `synthesis-minion`, `compaction-minion`, `briefing-minion` |
| **Town Planner** | `specialist` / `soul_planner` | Inside Hub | Yes | No (UI wizard) | `soul-agent` |
| **Helper** | `helper` / `helper` | Zero-permission Deno sandbox (`2s` cap) | No | No | `json_to_md_table`, `unit_convert`, `cron_describe` |

---

## 2. Deployment Architecture (Single Host / Single Container)

Butler v2 explicitly avoids running one Docker container per bot to keep memory footprint and operations lightweight on a personal home server, Mini PC, or NAS.

```mermaid
flowchart LR
    subgraph Host["Home Server / Single Deployment Container"]
        subgraph Net["Loopback Interface (127.0.0.1)"]
            P8000[":8000 Mesh Hub + Control API + Static Console"]
            P8100[":8100 Master Worker (A2A)"]
            P8101[":8101 memory-agent (A2A)"]
            P8102[":8102 home-bot (A2A)"]
            P8103[":8103 gmail-bot (A2A)"]
            P8104[":8104 research-bot (A2A)"]
        end

        subgraph Storage["Mounted Persistent Volume (/data)"]
            D1["control/{registry,vault,auth,automation,runtime_state,audit_logs}.db (uid: control)"]
            D2["control/master.key (uid: control, 0600)"]
            D3["bots/master/{checkpoints.db, sessions.db}"]
            D4["bots/tasks-bot/{checkpoints.db, sessions.db}"]
            D5["memory/{markdown/, graph/knowledge.lbdb, ops/{memory_meta,memory_queue,memory_audit}.db, index/chroma} (uid: butler-memory)"]
        end
    end

    Browser["Web Browser & Flutter Mobile App (Private LAN / Home VPN)"] -- "HTTP :8000 (/api/v1)" --> P8000
    Telegram["Telegram Bot API"] <-- "Outbound Long-Poll / Webhook" --> P8000
    P8100 & P8101 & P8102 & P8103 & P8104 -- "Per-Bot LLM Selection (LAN oMLX :8000/v1 or Cloud)" --> OMLX["Dedicated Inference Host (Mac mini 16GB · oMLX) / Cloud APIs"]
```

- **Split-Host Local Inference + Per-Bot LLM Selection:** Local LLM inference runs on a dedicated LAN **Apple Silicon Mac mini (16 GB) running oMLX** (`http://<mac-mini-ip>:8000/v1`, registered in `llm_endpoints`), keeping **0 GB of model weights** on the Butler host. Every agent (`master` and each specialist) selects its own `llm_endpoint_id` + `model_name`, so `master` can be switched to a frontier cloud LLM later while child specialists stay on local oMLX.
- **External exposure:** Only the Mesh Hub / `/api/v1` port (`:8000` over private LAN / encrypted Home VPN) is exposed on the Butler host. All worker A2A ports bind strictly to `127.0.0.1` (`loopback`).
- **Process layout:** Control Plane (`mesh-hub` + `launcher` + `event-bridge` + `telegram-adapter`) runs under a dedicated `butler-control` UID; active `bot-worker` processes run under non-privileged bot UID(s) with no read access to `data/control/*.db` or `master.key` (see [security-threat-model.md](./security-threat-model.md)).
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
    T->>H: POST /internal/channels/telegram/ingest (request_id, trust=user_command)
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
    participant DB as automation.db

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
- **Telegram Adapter (`channels/telegram.py`, single shared household bot):** Outbound long-polling (`TelegramPollingRunner` started in `mesh-hub` lifespan when `ALBERTO_TELEGRAM_BOT_TOKEN` is configured; no public inbound port required on home LAN). Authorizes inbound messages via `ALBERTO_TELEGRAM_ALLOWED_CHAT_IDS` or active household accounts mapped by `users.telegram_user_id` (`auth.db`, self-editable in Settings → My Profile or by Owner in Settings → People). Supports:
  - Default messages → routed to `master` with per-user session isolation (`tg_<user_id>_<chat_id>`) and `hub.set_active_speaker(...)`.
  - Optional direct-child prefix (e.g., `/home ...`, `/ops ...`) → routed directly to an authorized specialist via `mesh-hub` (0 Master hops; child visibility rules enforced).
  - Inline keyboard callbacks (`apr:<id>:<decision>:<hash>:<sig>`) verified with HMAC-SHA256 to resolve HITL approvals (`child` accounts blocked).
- **Web App (`ui/` — Phase 3) & Flutter Mobile App (`mobile/` — Phase 6) over Phase 0 `/api/v1`:** Both clients consume the **exact same `/api/v1/*` REST, SSE, and WebSocket contract** over home Wi-Fi LAN or the owner's Home VPN (zero public port exposure). Authenticate via unified Bearer access token + revocable per-device refresh token (`client_sessions`). Background HITL approvals when the mobile app is closed route via Telegram initially (with optional FCM/ntfy plug-in later).
- **Future WhatsApp Adapter (Phase 4):** Plugs into `/internal/channels/whatsapp/ingest` + outbound notification interface with zero changes to Master, Children, or `/api/v1`.

### 4.2 Event Bridge & Deterministic Scheduler (`services/event-bridge`)
- **Inputs:** Home Assistant WebSocket event subscription, MQTT broker topics, signed inbound HTTP webhooks (HMAC-SHA256 verified), and due **`scheduled_jobs`** (`once` conversational reminders & `cron` recurring briefings created via `master` or `/api/v1/schedules`).
- **Deterministic Processing First (0 LLM tokens):** Evaluates `event_rules` and due `scheduled_jobs` from `automation.db`:
  - Topic/entity filter matching & cron/timestamp trigger check.
  - Per-rule debounce & deduplication window (`debounce_sec`) to prevent alert storms.
  - Quiet hours enforcement (suppress or downgrade non-critical events).
  - Deterministic actions (log to `activity_log`, push reminder notification straight to Console/Flutter WS & Telegram) execute with **zero LLM invocation**.
- **Escalation into Agent Reasoning:** Only events/schedules explicitly configured with `action_mode='dispatch_agent'` (`target_agent_id`) are submitted **through `mesh-hub`** (`POST /internal/events/dispatch` with `trust=system_event`). The Event Bridge **never** calls child worker ports directly, guaranteeing all Mesh Hub auth, rate limits, hop limits, and Village telemetry apply uniformly.

---

## 5. Client Architecture (Vite + Vue 3 Web App & Flutter Mobile App)

Both the Web App (`ui/`, **Vite + Vue 3 + TypeScript**, using global CSS custom properties in `src/styles/` and reusable base components in `src/components/base/`) and the Mobile App (`mobile/`, **Flutter** for iOS & Android) are **thin, stateless clients** sharing the **exact same `/api/v1/*` OpenAPI 3.1, SSE, and WebSocket contract** served by `mesh-hub` (specified in full in [api-v1-design.md](./api-v1-design.md)). Neither client holds business logic, permission authority, or direct connections to bot workers or SQLite.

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

### 5.2 UI Surface Area (6 Compact Views — Integration-Centric UX)
1. **Alberto HQ — Unified Chat & 2D Bot Village Split Pane (`/`):** Pure **2D SVG + CSS animations** (`@vue-flow/core`, zero 3D/WebGL). Left pane: Chat Workspace (defaulting to `master`, instant specialist switcher excluding non-chat Minions, SSE streaming). Right pane: Center Town Square (`master`), specialist cottages on calm `Master ↔ Child` roads, **background Minion nodes** (e.g. `graph-minion`: no chat button, configurable LLM, **ephemeral on-the-fly glowing edge** only while invoked by Butler or a Bot), and bottom-right **Tool Shed** HUD (sparks on `helper.invoked`). Clicking any node opens the slide-over Villager Drawer for 0-hop chat (bots only), per-bot/minion LLM endpoint & model switcher, and `prompt.md`/`skills.md` editor.
2. **Marketplace (`/marketplace`):** Dedicated to specialist bot onboarding — connect external MCP servers (one connected instance = one isolated specialist Bot), review discovered tools, **Activate** into the Village, or **Disconnect**.
3. **Approvals & Schedules (`/approvals`):** Pending HITL approval queue (1-click Approve / Deny with anti-TOCTOU `tool_args_hash`) + conversational `scheduled_jobs` manager + activity log.
4. **Memory Vault & Knowledge Graph (`/memory`):** Obsidian-style 3-pane workspace — **Left:** instant hybrid search + clickable Markdown Notes tree + Entities tree; **Center:** mode switcher (`Graph` with custom color-coded entity nodes, type filter chips & bottom bi-temporal timeline scrubber | `Note` optimistic-locked Markdown editor | `Facts` filterable ledger with Remember Fact & Forget/Tombstone); **Right:** context-sensitive Entity timeline inspector / Vault overview & Rebuild Vector Index.
5. **Tool Shed (`/helpers`):** Editor and live sandbox test runner for zero-permission Deno JS helpers (`kind='function'`) exposed via `helpers-mcp`.
6. **Settings (`/settings`, pinned bottom of sidebar):** Infrastructure configuration — manage reusable `llm_endpoints` (LAN Mac mini oMLX + cloud providers, encrypted keys in `vault.db`) and live `/v1/models` discovery.

### 5.3 Client Authority Invariant & Mobile-Ready `/api/v1` Contract (Enforced from Phase 0)
Client buttons on both Web and Flutter (Approve, Restart Bot, Save Config, Direct Chat) strictly call authenticated `mesh-hub` `/api/v1/*` endpoints. To guarantee `mobile/` (Flutter) requires **zero backend refactoring** when built in Phase 6, `mesh-hub` enforces five mobile-ready `/api/v1` primitives starting in Phase 0:

1. **Unified Device-Scoped Bearer Auth (No Browser-Only Cookie Lock-In):**
   - `POST /api/v1/auth/login` & `POST /api/v1/auth/refresh` issue short-lived `Authorization: Bearer <access_token>` + revocable device refresh tokens tracked in `auth.db` (`client_sessions` with `platform IN ('web', 'ios', 'android')`). Flutter stores tokens in OS Keychain / Keystore (`flutter_secure_storage`); lost phones can be revoked individually from Web Console.
2. **Cross-Client Single-Use WebSocket Tickets (`POST /api/v1/auth/ws-ticket`):**
   - Exchanges Bearer auth for a 30-second single-use ticket (`WS /api/v1/ws/village?ticket=<t>&since_event_id=<n>`), working identically across Browser `WebSocket` (which cannot set custom headers) and Flutter `web_socket_channel` without exposing long-lived tokens in query logs.
3. **Disconnect-Safe Agent Execution & Cursor Catch-Up (Mobile Lock-Screen Resilience):**
   - Locking a phone mid-response drops the client SSE stream (`POST /api/v1/chat/{agent_id}`). `mesh-hub` treats SSE disconnect strictly as **viewer detach** — the worker finishes execution in the background and persists messages to `sessions.db` + `activity_log`. Only an explicit `POST /api/v1/tasks/{task_id}/cancel` cancels a run.
   - On foreground resume (`AppLifecycleState.resumed`), Flutter fetches missed deltas via `GET /api/v1/sessions/{id}/messages?after_id=<last_id>` and reconnects `WS /api/v1/ws/village?since_event_id=<last_seq>`.
4. **Shared OpenAPI 3.1 Contract (`/api/v1/openapi.json`):**
   - FastAPI's strict Pydantic v2 schemas drive typed client generation for both TypeScript (`ui/`) and Dart (`mobile/` `dio` models).
5. **In-App Live Approvals + Telegram Background Continuity:**
   - While Flutter is open over LAN / Home VPN, `WS /api/v1/ws/village` pushes live HITL Approval Cards (`POST /api/v1/approvals/{id}/decision`). When the app is closed/suspended by mobile OS, Telegram handles background push & inline approvals with zero third-party push cloud lock-in (optional FCM/ntfy webhook channel can subscribe to the same `approval.created` event later).

### 5.4 3D Cyber City Districts, Household Residents & Live World Telemetry
The Web Village view (`/`) renders an interactive 3D Cyber City (`ui/src/village3d/`) with Eco/Hide-3D fallback and live telemetry bindings:
1. **Homevale Family City (East of East River Bridge):** Separate residential township hosting the 2-story glass-front **Family Residence** (Living/Dining Room, physical East-side staircase, 2nd-floor Home Office PC desks, and bedrooms), **Fresh Veggie Market**, **Homevale Café**, and **Homevale Park**. Each active household member in `auth.db` spawns a 3D avatar respecting their chosen `avatar_style` (`neutral`, `male`, `female`), walks to a Home Office PC desk when actively chatting, performs daily family routines (meals, veggie shopping, strolling), and receives at least one daily visit from **Master Butler** (`owner_house` venue).
2. **Grand Memory Library (Far-West Outer Meadow):** Outer-city archive campus with a **Graph DB Rotunda** (LadybugDB constellation pulsing on `memory.graph_updated`), **Vector DB Atrium** (Chroma animated bars), **Markdown Vault** (growing 3D book stacks), and a live LED stats board (`BOOKS / FACTS / VECS`).
3. **Telegram Post Office & Bidirectional Courier (South-West Boulevard):** Displays live `IN / OUT` chat & Telegram volume and physical 3D mailbag stacks. Inbound Telegram messages (`mesh.message_routed` from `telegram-post` → `master`) dispatch a live Telegram Messenger courier to Master Butler; outbound replies (`master` → `telegram-post`) animate the courier carrying the reply envelope back to the Post Office.
4. **SoulDirector Household Awareness & Nighttime Sleep (`hub/soul_director.py`, `agents/bots/soul/town_registry.py`):** Loads active household accounts (`auth.db`) alongside `data/users/<id>/personality.md` snippets and supports **25 visitable venues** across Downtown and spacious outer districts (`SoulVenuesProp.ts`: `zen_garden`, `rooftop_observatory`, `cyber_gym`, `music_plaza`, `river_pier`, `tech_coffee_lab`, plus unlocked `central_park`, `memory_library`, `art_gallery`, `artisan_quarter`), with auto-refreshing `town_registry.json` (`version: 2`) and enriched OOB `soul.md` routines. At `night`, `SoulDirector` skips sleeping `early_bird`/`day_walker` agents (unless `working`) and sleeping household residents so local oMLX tokens focus on `night_owl` stories (`memory-agent`, `graph-minion`).
5. **Dedicated Footpaths, Zero-Overlap Layout & Evening/Night Lighting (`TerrainBuilder.ts`, `LayoutPlanner.ts`, `LightingTheme.ts`):** Twin Main Boulevard cobblestone footpaths (`z = ±2.12`, stepping onto East River Bridge edges `z = ±1.25`) keep all walking agents, household residents, helper commuters, and couriers strictly off the asphalt lanes reserved for bikes, scooters, and cars. Evening (`dusk`) is the peak warm-lit period (shops, cafés, Family Residence, Office HQ, and homes glowing); at `night`, daytime shops, sleeping homes (with `Zzz`), and empty Office HQ dim while streetlamps stay bright and road traffic thins by half. Single-clicking any agent or household user avatar (including inside glass buildings) smoothly follows them in 3D without opening a side drawer.
