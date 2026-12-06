# Butler v2 — A2A v1.0 & Mesh Hub Design

**Authoritative Scope:** Official A2A v1.0 protocol adoption (`a2a-sdk 1.4.0`), standard A2A fields vs custom Mesh Hub registry extensions, discovery, registration, heartbeats, authentication, one-hop enforcement, parallel delegation, remote A2A agents, and failure handling.
**Related Documents:** [system-architecture.md](./system-architecture.md), [bot-worker-design.md](./bot-worker-design.md), [security-threat-model.md](./security-threat-model.md), [control-plane-design.md](./control-plane-design.md)

---

## 1. Protocol Boundary: Where A2A Applies (and Where It Does Not)

Use the **official `a2a-sdk` (`1.4.0`)** strictly for independently running AI agents — do **not** wrap trivial deterministic functions or chat relays in A2A server ceremony:

| Communication Path | Protocol | Justification |
|---|---|---|
| **Mesh Hub ↔ Local LLM Bot Workers** (`master`, `memory-agent`, `home-bot`, `research-bot`, etc.) | **A2A v1.0 (`a2a-sdk 1.4.0`)** | Official `AgentCard`, `AgentExecutor`, `DefaultRequestHandler`, `TaskState`, SSE streaming (`tasks/sendSubscribe`), and cancellation (`tasks/cancel`) |
| **Mesh Hub ↔ External / Remote Agents** (LAN Pi, NAS, ADK/LangGraph agent) | **A2A v1.0 (`a2a-sdk 1.4.0`)** | Native cross-framework interoperability via standard `/.well-known/agent-card.json` |
| **Master / Child → Tools & Deterministic JS Helpers** | **MCP (`mcp 2.3.0`)** | Zero A2A overhead for 5ms pure functions (`json-to-md-table`) or external tool integrations (`ha-mcp`, Gmail, Docker) |
| **Channels (`telegram`, `console`) ↔ Mesh Hub** | **FastAPI HTTP / SSE / WebSocket** | Thin non-LLM ingestion, instant acks, and real-time 2D Village telemetry |

---

## 2. Standard A2A v1.0 Fields vs Custom Butler Extensions

`a2a-sdk 1.4.0` uses Protobuf-first (ProtoJSON) definitions per the [A2A v1.0 specification](https://a2a-protocol.org/). Butler keeps standard A2A payloads strictly compliant and separates internal Mesh Hub metadata cleanly:

### 2.1 Standard A2A v1.0 Fields (Served at `/.well-known/agent-card.json`)
- `name`, `description`, `version`, `supportedInterfaces` (JSON-RPC 2.0 HTTP endpoint on `127.0.0.1:<port>`)
- `capabilities`: `{"streaming": true, "pushNotifications": false, "stateTransitionHistory": true}`
- `defaultInputModes` / `defaultOutputModes`: `["text/plain", "application/json"]`
- `securitySchemes`: OpenAPI-aligned HTTP Bearer scheme (`{"bearerAuth": {"type": "http", "scheme": "bearer"}}`)
- `security`: `[{"bearerAuth": []}]`
- `skills` (`AgentSkill[]`): Each skill defines standard `id`, `name`, `description`, **`tags`** (used directly for fast Master routing!), and **`examples`**

### 2.2 First-Class Agent Metadata & Registry Directory (Metadata-Driven Routing)

Every registered agent maintains a structured, lightweight **Registry Metadata Record** combining standard A2A `AgentCard` fields (`name`, `description`, `skills[].tags`) with Control Plane metadata in `registry.db` / `mesh-hub`:

```json
{
  "agent_id": "agent_gmail_personal",
  "name": "Gmail Assistant (Personal)",
  "category": "communication",
  "tags": ["gmail", "email", "inbox", "search", "attachments", "drafts"],
  "capabilities": [
    "search_emails",
    "read_emails",
    "summarise_threads",
    "create_drafts"
  ],
  "description": "Searches, reads, summarises, and drafts emails for the Personal Gmail account.",
  "integration_type": "mcp_http",
  "integration_instance_id": "int_gmail_personal",
  "lifecycle_status": "active",
  "availability_status": "online"
}
```

| Field | Authority / Source | Purpose |
|---|---|---|
| `category` | Master-proposed, validated, user-editable | Primary functional classification (`communication`, `smart_home`, `calendar`, `memory`, `homelab`, `research`, `productivity`, `utility`) |
| `tags` | Master-proposed, validated, user-editable | Flexible semantic routing labels for fast candidate filtering |
| `capabilities` | Derived strictly from active manifest tools | Explicit list of supported operations (never advertises tools absent from `integration_tools`) |
| `description` | Master-proposed, user-editable | Human-readable purpose (distinguishes multi-instance accounts like Personal vs Work Gmail) |
| `integration_type` | Control Plane (`integration_instances`) | Connected integration kind (`mcp_stdio`, `mcp_http`, `http_openapi`, `builtin`, `none`) |
| `integration_instance_id` | Control Plane (`agents` 1:1 FK) | Exact owned integration instance (nullable for Master / pure-purpose / remote) |
| `status` | Live Hub + DB composite | Current lifecycle & availability (`online`, `working`, `input_required`, `degraded`, `offline`, `pending_review`, `disabled`, `detached`, `unconfigured`) |

Additional internal Mesh Hub operational fields: `role` (`master` | `specialist` | `helper`), `runtime_type`, `avatar_style`, `requires_approval_tools`, and `trust_zone` (`orchestrator` | `trusted_local` | `untrusted_input` | `remote_untrusted`).

> [!IMPORTANT]
> **Mandatory Separation — Routing Metadata vs Execution Permissions:**
> - `category` and `tags` **only** help discover candidate agents.
> - `capabilities` **only** describe supported operations for routing.
> - `agent_tool_permissions` (inside `registry.db` / worker guard) solely governs what tools an agent can execute.
> - `mesh-hub` solely enforces inter-agent communication permissions and hop limits.
> - **A tag, category, or capability string NEVER acts as an authorisation grant.** Adding `"admin"` or `"unlock_doors"` to a bot's tags grants zero additional execution permissions.

---

## 3. Discovery, Registration, Heartbeats & Deregistration

1. **Worker Startup:** `launcher` spawns a worker with an ephemeral `WORKER_BEARER_TOKEN`, a `HUB_REGISTRATION_TOKEN`, and its assigned loopback port.
2. **Registration:** Once FastAPI + MCP clients initialize, the worker calls `POST http://127.0.0.1:8000/internal/registry/register` with its `bot_id`, `worker_instance_id`, and loopback URL. `mesh-hub` immediately fetches and validates `GET http://127.0.0.1:<port>/.well-known/agent-card.json` using the official A2A card parser and transitions the bot to `online`.
3. **Heartbeats:** Every **15 seconds**, the worker posts a lightweight heartbeat (`{worker_instance_id, active_tasks, mcp_health}`). `mesh-hub` also tracks active A2A call health.
4. **Offline Detection:** If no heartbeat is received within **45 seconds** (3 missed beats) or an A2A call gets `ConnectionRefused`, `mesh-hub` transitions the bot to `offline`, updates `worker_instances` in `runtime_state.db`, and broadcasts `bot.status_changed(offline)` to the 2D Village WebSocket.
5. **Graceful Deregistration:** On `SIGTERM` (UI disable, delete, or config reload), the worker calls `POST /internal/registry/deregister` so Master stops routing immediately with zero stale-heartbeat window.

---

## 4. Strict Star Topology Enforcement & Authentication

### 4.1 Authentication (Hub ↔ Workers)
- Every worker process receives a unique 256-bit cryptographically random **ephemeral bearer token** (`WORKER_TOKEN_<id>`) generated by `launcher` on spawn and registered with `mesh-hub`.
- Every inbound A2A request to a worker **must** carry `Authorization: Bearer <WORKER_TOKEN_<id>>`.
- Every upward call from a worker to `mesh-hub` (heartbeat, `notify_master`) **must** carry a distinct per-worker **inbound hub token** (`HUB_TOKEN_<id>`) so `mesh-hub` cryptographically verifies the caller's exact `bot_id` (preventing identity spoofing).

### 4.2 Authorising Strictly Star Traffic (Zero Child-to-Child)
- **Master → Child:** `mesh-hub` exposes the delegation MCP endpoint (`/internal/mcp/master`) carrying `discover_agents(...)` and `ask_bot(agent_id, task)` **exclusively** to the `master` identity token. Any child attempting to connect to `/internal/mcp/master` receives `403 Forbidden`.
- **Child → Master:** Children only receive `/internal/mcp/child` carrying `notify_master(severity, summary, suggested_action)` (plus `helpers-mcp` for shared deterministic JS helpers). Children never receive sibling URLs or sibling bearer tokens.
- **Framework Subagent Containment:** If a `deep_agent` child spawns an internal LangGraph/Deep Agents subagent, that subagent runs in-process with the parent child's tool list — it has zero access to `/internal/mcp/master`, zero sibling tokens, and zero ability to invoke another Butler bot.

### 4.3 One-Hop Limit & Trust Provenance Enforcement
Every request entering `mesh-hub` carries an immutable **Hub-managed envelope** (never trusted from LLM text):

```json
{
  "request_id": "req_01J...",
  "origin_type": "user_command | system_event | child_report",
  "origin_actor": "telegram:123456 | web:owner | bot:gmail-bot",
  "hop_count": 0,
  "max_hops": 1
}
```

- **Master → Child delegation:** `mesh-hub` increments `hop_count` (`0 → 1`) and attaches `X-Butler-Request-Id`. Because children have no delegation tool, further child hops are impossible.
- **Child → Master escalation (`notify_master`):** `mesh-hub` enforces `origin_type = "child_report"` and `hop_count = 1`. Master is permitted to **summarize, notify the user, or create a pending HITL approval card**, and **blocked by `mesh-hub`** from automatically invoking another child when `hop_count >= max_hops` unless an explicit human approval resolves the escalation. This neutralizes cross-bot prompt injection chains (e.g., malicious email in `gmail-bot` attempting to trigger `home-bot`).

---

## 5. Task Lifecycle, Streaming, Cancellation & Parallel Delegation

### 5.1 Task Lifecycle Mapping (`a2a-sdk 1.4.0` `TaskState`)

| A2A `TaskState` | Mesh Hub Action | 2D Village Status |
|---|---|---|
| `submitted` | Log delegation start in `activity_log` | Packet launches along `Master → Child` road |
| `working` | Stream `TaskStatusUpdateEvent` / `TaskArtifactUpdateEvent` to caller | Villager shows animated speech bubble |
| `input-required` | Create pending row in `automation.db` `approvals`, notify Telegram + Console/Flutter | Villager raises amber `!` flag |
| `completed` | Return final artifact to Master/User, emit return packet | Return packet animates; villager returns to `idle` |
| `failed` | Sanitize error, log failure, return graceful error to Master/User | Brief error indicator; check worker health |
| `canceled` | Forward `tasks/cancel` to worker, close SSE stream cleanly | Villager returns to `idle` |

### 5.2 Metadata-Driven Master Routing Strategy & Multi-Agent Coordination

**Lightweight Discovery Interface (No Full Tool Schema Exposure to Master):**
`mesh-hub` exposes a lean discovery interface exclusively to `master` (`/internal/mcp/master`):
- `discover_agents(category?, tags?, capability?, integration_instance_id?, include_unavailable=true)` — returns compact metadata records (`agent_id`, `name`, `category`, `tags`, `capabilities`, `description`, `integration_type`, `integration_instance_id`, `status`) **without** exposing specialists' raw MCP tool JSON schemas. Detailed tool schemas stay exclusively inside each authorised specialist worker.
- `ask_bot(agent_id, task, context?)` — delegates a scoped A2A task through `mesh-hub`.

**7-Step Master Routing Sequence:**
1. **Understand user intent** (including disambiguating multi-instance accounts like Personal vs Work Gmail, or asking the user to clarify when ambiguous).
2. **Identify relevant categories** (`communication`, `smart_home`, `calendar`, etc.).
3. **Match agent tags** via `discover_agents(category=..., tags=...)`.
4. **Inspect registered capabilities** to confirm the candidate supports the required operation (e.g., `create_drafts` vs `send_emails`).
5. **Filter by availability, authorisation & permissions** (checking live `status`: `online` vs `offline` vs `unconfigured` vs `detached`).
6. **Select execution pattern (Master-only coordination):**
   - **Single specialist:** Direct 1-agent delegation.
   - **Parallel fan-out (independent subtasks):** LangGraph `Send` dispatches concurrent A2A calls (`asyncio.gather(..., return_exceptions=True)` with per-agent timeouts and partial-failure resilience — e.g., 3-agent morning briefing).
   - **Sequential delegation (dependent subtasks):** Master invokes Agent A → inspects result → invokes Agent B (strictly via Master; **never** `Agent A → Agent B`).
   - **Master-side aggregation:** Master synthesizes all returned specialist outputs into one coherent user response.
7. **Delegate via `mesh-hub` over A2A v1.0** and emit a structured **routing decision trace** to `activity_log` (`event_type='routing_decision'`, recording matched categories/tags, candidates considered, excluded unavailable agents, selected agent(s), execution pattern, and selection rationale).

> [!NOTE]
> **No Vector / Embedding Agent Router in MVP:** Master routing uses structured SQLite/in-memory metadata filtering (`category`, `tags`, `capabilities`) combined with Master LLM reasoning. Do **not** add an embedding index or vector DB for agent selection in MVP; revisit semantic agent retrieval only if the personal registry grows past ~50+ active agents and structured filtering degrades.

### 5.3 Four-State Routing Responses
When Master queries `discover_agents(include_unavailable=true)` from `mesh-hub`, it inspects every matching agent's composite status:
- **`online`:** Delegate via A2A.
- **`offline` / `degraded`:** Reply *"Home Agent is offline right now."*
- **`unconfigured` / `pending_review`:** Reply *"Gmail Agent isn't configured yet — set it up in the Console."*
- **`detached` / `disabled` / `missing`:** Reply clearly that the integration is disconnected or no agent handles that capability yet.

---

## 6. Remote A2A Agents (`kind=a2a_remote`, Phase 4)

External A2A v1.0 servers (e.g., an agent on another LAN host or Raspberry Pi) plug into the exact same Mesh Hub star topology with strict safeguards:
1. **Onboarding:** User enters remote A2A base URL + auth credential (Bearer/API key) in Control API.
2. **SSRF Validation:** Before fetching `/.well-known/agent-card.json` or sending tasks, `mesh-hub` validates DNS resolution against a strict egress policy (blocking cloud metadata IPs `169.254.169.254`, loopback `127.0.0.0/8`, and unapproved private ranges unless explicitly allowlisted in LAN policy).
3. **Trust Zone:** Remote agents are always tagged `trust_zone = remote_untrusted`. They cannot call `notify_master` unless explicitly granted a scoped webhook token, and their responses are treated as untrusted data by Master.
4. **Health Polling:** `mesh-hub` polls the remote Agent Card / health endpoint periodically (e.g., every 60s) to maintain accurate `online`/`offline` Village state.
