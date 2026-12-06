# Butler v2 — Integration-Driven Agent Architecture

**Authoritative Scope:** Core **One Connected Integration Instance = One Dedicated Specialist Agent** principle, separation of Integration vs Agent entities, multi-instance isolation, integration disconnection lifecycle, and explicit answers to all 15 architectural questions (recommended answers, alternatives, and trade-offs).
**Related Documents:** [agent-provisioning-design.md](./agent-provisioning-design.md), [prompt-management-design.md](./prompt-management-design.md), [integration-security-design.md](./integration-security-design.md), [control-plane-design.md](./control-plane-design.md), [framework-evaluation.md](./framework-evaluation.md), [system-architecture.md](./system-architecture.md)

---

## 1. Core Architectural Principle

> **ONE CONNECTED INTEGRATION INSTANCE = ONE DEDICATED SPECIALIST AGENT.**

Instead of binding every connected external account into one sprawling agent, Butler v2 models **Integration Instances** and **Specialist Agents** as distinct, loosely coupled entities linked by a strict **1:1 primary mapping** (`UNIQUE(integration_instance_id)` for integration-backed agents).

| Connected Integration Instance | Auto-Provisioned Specialist Agent | Isolated Scope |
|---|---|---|
| Gmail (`personal@gmail.com`) | `Gmail Agent (Personal)` (`gmail-personal`) | Personal Gmail OAuth token + Gmail MCP tools only |
| Gmail (`me@company.com`) | `Gmail Agent (Work)` (`gmail-work`) | Work Gmail OAuth token + Gmail MCP tools only |
| Google Calendar (`personal`) | `Calendar Agent (Personal)` (`calendar-personal`) | Personal Calendar token + Calendar MCP tools only |
| Home Assistant (`home.lan`) | `Home Agent` (`home-main`) | HA Long-Lived Token + `ha-mcp` tools only |
| GitHub (`oksbwn`) | `GitHub Agent` (`github-oksbwn`) | GitHub PAT/OAuth + GitHub MCP tools only |
| Notion (`Personal Wiki`) | `Notion Agent` (`notion-personal`) | Notion OAuth + Notion MCP tools only |
| Custom REST/OpenAPI API | `Custom API Agent` (`api-<slug>`) | Scoped API key + validated OpenAPI tools only |
| Custom MCP Server | `MCP Agent` (`mcp-<slug>`) | Scoped MCP creds + discovered MCP tools only |

**Non-integration / Deterministic Exceptions (No Unnecessary LLM Agents):**
- **Master Agent (`master`):** Pure orchestrator with zero integration instances and zero external credentials.
- **First-Class Memory Agent (`memory-agent`):** Built-in system agent owning embedded LadybugDB (structured/temporal SoT), Markdown (narrative SoT), derived Chroma vector index, and `ops/{memory_meta,memory_queue,memory_audit}.db` — active without external integration credentials ([memory-agent/README.md](./memory-agent/README.md)).
- **Out-of-the-Box Browser Agent (`browser-agent`):** Built-in web automation specialist (`builtin=1`, `trust_zone='untrusted_input'`, Phase 2) backed by headless Playwright (`browser-mcp`) with accessibility-tree snapshots, persistent isolated profile (`data/bots/browser-agent/profile/`), SSRF private-network blocking, and HITL form/action gates.
- **Pure-Purpose LLM Bots** (optional): User-created zero-integration specialists (e.g., `summarizer-bot`, `translator-bot`).
- **Deterministic Non-Agent Components:** Messaging channels (`telegram-adapter`, future `whatsapp-adapter`), `event-bridge` (MQTT/HA/webhook rules), and sandboxed JS Helpers (`json-to-md-table`) do **not** spawn an LLM agent unless the user explicitly enables an AI-driven specialist for them.

---

## 2. Separation of Integration and Agent Entities

An **Integration Instance** represents a connected external capability (auth, endpoint, discovered capability manifest, health). An **Agent** represents an AI persona/worker that operates that integration (prompt layers, model choice, runtime adapter, session history, approval policy).

```mermaid
erDiagram
    INTEGRATION_INSTANCES ||--o{ INTEGRATION_CREDENTIALS : "holds encrypted"
    INTEGRATION_INSTANCES ||--o{ INTEGRATION_MANIFESTS : "discovers versions"
    INTEGRATION_MANIFESTS ||--o{ INTEGRATION_TOOLS : "declares"
    INTEGRATION_INSTANCES ||--o| AGENTS : "1:1 primary specialist"
    AGENTS ||--o{ AGENT_PROMPT_VERSIONS : "tracks 3-layer history"
    AGENTS ||--o{ AGENT_RUNTIME_CONFIGS : "versions runtime/model"
    AGENTS ||--o{ AGENT_TOOL_PERMISSIONS : "scopes allowed tools"
    INTEGRATION_TOOLS ||--o{ AGENT_TOOL_PERMISSIONS : "authorizes"
```

### Independent Lifecycles Supported
- **Agent disabled / restarted** → Integration remains connected and healthy; credentials remain intact; reactivating rebinds immediately.
- **Integration credentials expire / rotate** → Agent transitions to `degraded` or `paused` (never crashes Master); credential refresh restores `online` without losing prompt customisations or session history.
- **Integration disconnected** → Agent cleanly drains, deregisters from `mesh-hub`, wipes credentials, and moves to `archived` or `detached` while preserving audit & session transcripts (see Section 3).
- **Future explicit sharing path (not Phase 0–1 default):** The schema can later introduce an explicit `agent_secondary_integrations` join table with mandatory approval gates if a future multi-integration specialist is ever justified — without polluting the default 1:1 model.

---

## 3. Integration Disconnection Lifecycle

```mermaid
stateDiagram-v2
    [*] --> connected: Integration onboarded
    connected --> active_agent: User reviews & activates agent
    active_agent --> cred_expired: OAuth/API auth failure (401/403)
    cred_expired --> active_agent: User re-authenticates (preserves prompt & sessions)
    active_agent --> agent_disabled: User disables agent (integration stays connected)
    agent_disabled --> active_agent: User re-enables agent
    active_agent --> disconnecting: User clicks Disconnect Integration
    cred_expired --> disconnecting: User clicks Disconnect Integration
    agent_disabled --> disconnecting: User clicks Disconnect Integration

    state disconnecting {
        [*] --> revoke_tokens: Revoke OAuth token (best-effort) & wipe integration_credentials
        revoke_tokens --> drain_worker: SIGTERM worker (15s drain) + cancel/fail pending tasks
        drain_worker --> deregister: Deregister A2A card from Mesh Hub + expire pending approvals
        deregister --> archive_state: Mark integration=disconnected, agent=detached/archived
    }

    disconnecting --> disconnected
    disconnected --> connected: User reconnects (triggers fresh discovery + manifest diff)
```

---

## 4. Explicit Answers to the 15 Core Architectural Questions

| # | Question | Recommended Answer | Alternatives & Trade-Offs |
|---|---|---|---|
| **1** | **Should one integration instance always create exactly one primary specialist agent?** | **Yes, for AI-operated integrations** (enforced via `UNIQUE(integration_instance_id)` partial index on `agents`). Exception: pure deterministic channels/webhooks/event feeds (see Q15). | *Alt:* Many-to-one (pack Gmail + Calendar + Slack into one Comms Agent). *Trade-off:* Slightly fewer workers, but blurs credential isolation, degrades tool selection, and complicates prompt regeneration when one API changes. |
| **2** | **How should multiple accounts of the same integration type be represented?** | Separate `integration_instances` rows (e.g., `gmail-personal`, `gmail-work`) with user-defined labels, independent `integration_credentials`, and dedicated agents (`Gmail Agent — Personal`, `Gmail Agent — Work`) whose A2A Agent Cards include account-distinguishing tags/descriptions so Master routes accurately or asks for clarification if ambiguous. | *Alt:* One multi-account Gmail Agent switching tokens per call. *Trade-off:* High risk of cross-account data leakage (work email sent from personal account) and larger blast radius on compromise. |
| **3** | **How should HTTP/OpenAPI integrations become validated tools?** | Import OpenAPI 3.0/3.1 spec → parse paths/methods/schemas → classify (`read` for `GET/HEAD`, `write` for `POST/PUT/PATCH`, `destructive` for `DELETE` or state-mutating keywords) → **present endpoint checklist to user (default: safe `GET` pre-selected, `POST/PUT/DELETE` unchecked or marked `requires_approval`)** → expose validated tools via Butler's trusted `http-tool-proxy` MCP server. Never auto-expose every raw endpoint! | *Alt:* Auto-generate tools for all endpoints with generic `http_request`. *Trade-off:* Massive SSRF and destructive-mutation risk. |
| **4** | **How should MCP integrations expose tools to their specialist agents?** | Each agent's `bot-worker` connects exclusively to its integration instance's configured MCP server(s) via the official `mcp 2.3.0` SDK. Tools are filtered through `agent_tool_permissions` (strict allowlist) and wrapped with the deterministic HITL approval gate **before** binding to the LangGraph model. | *Alt:* Shared central MCP proxy holding all tools for all bots. *Trade-off:* Centralizes credentials in one blast radius; per-worker scoped MCP clients keep isolation tighter (HTTP/OpenAPI proxy runs scoped per instance token). |
| **5** | **How does the Master generate a useful initial prompt from a capability manifest?** | The Provisioning Service invokes Master via a structured-output LangGraph call (`.with_structured_output(ProposedAgentConfig)`) passing ONLY the validated `integration_manifest` (actual discovered tool names, descriptions, input schemas, read/write/destructive classes, and scopes). Master must cite only manifest-present tools and is validated deterministically against the manifest before saving. | *Alt:* Static hardcoded prompt templates per provider. *Trade-off:* Breaks on custom MCPs, custom OpenAPI specs, or restricted OAuth scopes (e.g., read-only Gmail). |
| **6** | **How do we preserve user customisations when the Master regenerates instructions?** | Strict **3-layer prompt separation**: Layer 1 (Protected Platform — immutable), Layer 2 (Specialist Instructions — versioned with `origin='master_generated' | 'user_edited'`), Layer 3 (User Custom Instructions — never touched by Master). On integration drift, Master generates a **proposed Layer 2 draft** (`status='proposed'`) shown as a side-by-side diff; user accepts, edits, or rejects. Never silently overwrite! | *Alt:* Single monolithic prompt blob overwritten on sync. *Trade-off:* Destroys user tuning and breaks trust. |
| **7** | **Should simple integrations use LangGraph rather than Deep Agents?** | **Yes.** Standard/simple integrations (Calendar, Home Assistant, read-only monitors, simple API lookups, Gmail) default to **`langgraph_agent`** (`langchain.agents.create_agent` on LangGraph). Reserve **`deep_agent`** (`deepagents`) strictly for complex, long-horizon multi-step specialists (e.g., Research, deep multi-repo GitHub analysis, complex multi-doc Notion synthesis). | *Alt:* Deep Agents for all integrations. *Trade-off:* Wastes 2–4k prompt tokens per turn, adds `FilesystemMiddleware`/subagent attack surface, and slows simple 1-tool queries. |
| **8** | **How do we prevent Deep Agents' subagent mechanism from bypassing the Mesh Hub?** | Three hard barriers: (1) Default general-purpose subagent disabled unless opted in (`subagents=[]` + profile config, verified in POC-2); (2) Even when internal subagents are enabled for local context isolation, they inherit ONLY that worker's scoped MCP tools — **never** `/internal/mcp/master`, `ask_bot`, sibling URLs, or sibling bearer tokens; (3) `mesh-hub` rejects any non-Master identity calling delegation endpoints (`403`). | *Alt:* Prompt instruction telling Deep Agents not to call other bots. *Trade-off:* Prompts are not a security boundary; enforcement must be structural at the tool-binding and Hub auth layers. |
| **9** | **How should credentials be isolated?** | Stored encrypted (`MultiFernet`) in `integration_credentials` inside `vault.db` (`0600`, `butler-control` UID only). Resolved ONLY at the trusted boundary (`launcher` injects scoped env into that integration's worker/MCP subprocess, or `http-tool-proxy` injects auth headers out-of-band). **Never** placed in prompts, checkpoints, `sessions.db`, Master, or sibling workers. | *Alt:* Passing API keys as tool arguments from the LLM. *Trade-off:* Catastrophic credential leakage into LLM logs and prompt injection exfiltration. |
| **10** | **How should new tools be introduced safely?** | Rediscovery diffs the new manifest against the active manifest. Newly discovered **`write` or `destructive` tools default to `enabled=false` (quarantined)** until explicitly enabled by the user during review; newly discovered `read` tools on trusted MCPs can be surfaced as pending suggestions. Never silently grant new destructive tools to a running agent! | *Alt:* Auto-enable every newly discovered MCP tool on restart. *Trade-off:* Supply-chain rug-pull risk if an upstream MCP server silently adds a destructive tool. |
| **11** | **How should integration disconnection affect the associated agent?** | Disconnecting revokes/wipes credentials, gracefully drains & stops the worker (15s timeout), deregisters its A2A Card from `mesh-hub`, expires any pending HITL approvals, and marks the agent `detached` (preserving session transcripts, prompt history, and audit log). Master immediately knows the agent is disconnected/unavailable rather than timing out. | *Alt:* Hard-deleting the agent and all history immediately. *Trade-off:* Destroys audit trail and user prompt customisations if the user was only rotating/reconnecting an account. |
| **12** | **How do we handle integration schema changes during active sessions?** | Active tasks continue running against the currently loaded `manifest_version` & `runtime_config_version` (immutable snapshot). New manifest versions are staged and validated first; on user confirmation, `launcher` performs a controlled graceful drain (15s) before restarting **only** that agent with the new schema. Incompatible tool-call checkpoints from interrupted tasks are flagged `schema_changed_reconfirm` rather than blindly replaying stale tool arguments. | *Alt:* Hot-mutating tool schemas mid-turn inside a running LangGraph thread. *Trade-off:* Causes validation crashes or mismatched arguments on `Command(resume=...)`. |
| **13** | **How should a user directly invoke a specialist agent?** | Via `mesh-hub` authenticated proxy (`POST /api/v1/chat/{agent_id}` SSE from Web Console / Village villager drawer, or `/<alias> <msg>` prefix from Telegram). `mesh-hub` verifies owner auth, checks agent is `online`, opens an A2A `tasks/sendSubscribe` stream directly to that specialist worker — **0 Master LLM hops**, isolated thread in that specialist's `sessions.db`. | *Alt:* Force every user message through Master. *Trade-off:* Adds latency and token cost during focused domain work (e.g., debugging Home Assistant or triaging Work Gmail). |
| **14** | **How should the Master discover the available capabilities of all registered agents?** | Every active specialist worker serves a standard **A2A v1.0 Agent Card** (`/.well-known/agent-card.json`) with `skills`, `tags`, and `examples`. `mesh-hub` aggregates live cards + `registry.db`/`runtime_state.db` status (`online`, `offline`, `degraded`, `unconfigured`, `detached`) into a compact Registry Directory exposed via Master's `discover_agents(category?, tags?, capability?, integration_instance_id?)` MCP tool — never exposing specialists' full tool JSON schemas to Master. | *Alt:* Stuffing every specialist's full MCP tool JSON schemas into Master's system prompt or running a vector-DB agent router in MVP. *Trade-off:* Recreates context bloat or adds unnecessary MVP infrastructure. |
| **15** | **How should we avoid unnecessary agents for integrations that only require deterministic execution?** | Classify integrations by **execution mode** at connection time: (a) **Channel Adapters** (Telegram, WhatsApp — non-LLM message relays unless user explicitly opts into an AI Telegram persona); (b) **Event Sources** (MQTT, raw webhooks — handled by `event-bridge` deterministic rules); (c) **Pure Utility Functions** (sandboxed JS helpers). Only integrations requiring natural-language reasoning/tool orchestration spawn an LLM Specialist Agent. | *Alt:* Provision an LLM agent for every webhook/MQTT/Telegram connection. *Trade-off:* Wastes RAM, latency, and LLM tokens on deterministic plumbing. |
