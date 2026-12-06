# Butler v2 — Control Plane, SQLite & Worker Lifecycle Design

**Authoritative Scope:** Clean relational SQLite schema separating Integration and Agent entities (with DB-enforced 1:1 primary mapping), candidate-entity evaluation (avoiding over-normalisation), concurrency/WAL strategy, migrations, secret encryption & key rotation, checkpoint storage separation, and complete `launcher` + worker lifecycle management.
**Related Documents:** [integration-agent-architecture.md](./integration-agent-architecture.md), [agent-provisioning-design.md](./agent-provisioning-design.md), [prompt-management-design.md](./prompt-management-design.md), [integration-security-design.md](./integration-security-design.md), [system-architecture.md](./system-architecture.md)

---

## 1. Storage Separation Invariant

Control metadata, integration manifests, agent execution checkpoints, application session history, and household memory are **physically separated into distinct SQLite files** with strict single-owner boundaries:

| Store | Path | Sole Writer | Readers | Purpose |
|---|---|---|---|---|
| **Control Plane DB** | `data/control.db` | Control API (`mesh-hub` + `provisioning`) | Control Plane only (**NEVER bot workers**) | Integration instances, encrypted credentials, reusable LLM endpoints, manifests, tools, agents, 3-layer prompt versions, runtime configs, tool permissions, worker status, rules, approvals, activity audit |
| **Agent Checkpoints** | `data/bots/<id>/checkpoints.db` | That agent's `AsyncSqliteSaver` | That agent worker only | Transient/resumable LangGraph super-step state & `interrupt()` state |
| **Agent Sessions & Cost** | `data/bots/<id>/sessions.db` | That agent's `SessionManager` | That agent worker (proxied to Console via Hub) | Human-readable chat transcripts, task status, per-turn token & cost ledger |
| **Household Memory** | `data/memory/memory_fts.db` + `*.md` | `memory-mcp` (owned by `memory-bot`) | `memory-mcp` only | Durable Markdown notes + SQLite FTS5 keyword index |

> [!IMPORTANT]
> **Single-writer rule on `control.db`:** Only the Control Plane API process (`mesh-hub` / `provisioning`) performs writes to `control.db`. `launcher` and `event-bridge` mutate state via serialized internal calls, eliminating multi-process `SQLITE_BUSY` write contention.

---

## 2. Candidate Entity Evaluation (Avoiding Over-Normalisation)

All 13 candidate entities were evaluated against real query/FK needs to keep `control.db` clean and minimal:

| Candidate Entity | Decision in `control.db` | Rationale |
|---|---|---|
| `integration_providers` | **Static Python/JSON Registry (NOT a DB table)** | Provider definitions (Gmail, HA, GitHub, OpenAPI, Custom MCP) ship with Butler code; storing static catalog metadata in SQLite adds migration churn with zero benefit. |
| `integration_instances` | **Table (`integration_instances`)** | Core independent entity supporting multiple accounts per provider (e.g., Personal Gmail vs Work Gmail) with independent connection lifecycle. |
| `integration_capabilities` | **Merged into `integration_manifests`** | Versioned manifest snapshot (`schema_hash`, scopes, summary, discovery timestamp) cleanly owns capability metadata without an extra join table. |
| `integration_tools` | **Table (`integration_tools`)** | Required as first-class rows so `agent_tool_permissions` holds real FK references and manifest diffs (`vN` vs `vN+1`) work cleanly. |
| `integration_credentials` | **Table (`integration_credentials`)** | Stores Fernet-encrypted credentials scoped strictly to `integration_instance_id` or `llm_endpoint_id` (`owner_type='llm_provider'`). |
| `llm_endpoints` | **Table (`llm_endpoints`)** | Reusable LLM connections (e.g., remote Mac mini oMLX `openai_compatible`, Anthropic, OpenAI, Gemini, Ollama) with `is_default_master` / `is_default_specialist` flags and `/v1/models` live discovery — avoids duplicating `base_url` across every child bot. |
| `agents` | **Table (`agents`)** | Core AI identity entity; enforces **1:1 primary specialist per integration instance** via partial unique index `UNIQUE(integration_instance_id) WHERE integration_instance_id IS NOT NULL AND lifecycle_status != 'archived'`. |
| `agent_prompts` + `agent_prompt_versions` | **Consolidated into `agent_prompt_versions` + `active_prompt_version_id` FK on `agents`** | Eliminates duplicate current-vs-history tables while cleanly storing Layer 2 + Layer 3 separately with `origin`, `status`, and `is_user_modified`. (Layer 1 lives in immutable platform code.) |
| `agent_runtime_config` | **Table (`agent_runtime_configs`)** | Versioned model/runtime/timeout/Deep-Agents policy enabling rollback and hot-reload without mutating active execution snapshots. |
| `agent_tool_permissions` | **Table (`agent_tool_permissions`)** | Enforces per-agent tool allowlists and HITL `requires_approval` flags tied directly to `integration_tools`. |
| `agent_sessions` | **Isolated Per-Bot (`data/bots/<id>/sessions.db`, NOT in `control.db`)** | Keeps chat transcripts and high-volume message writes isolated per agent so one chatty bot never contends with Control Plane operations. |
| `agent_activity` | **Table (`activity_log`)** | Unified business audit & live Village feed across delegations, tool permissions, approvals, and lifecycle transitions. |
| `approvals` | **Table (`approvals`)** | Durable HITL approval queue linked to `agents` + LangGraph `thread_id`. |
| `worker_instances` & `remote_agents` | **Tables (`worker_instances`, `remote_agents`)** | Operational runtime state (PID, loopback port, heartbeats) and external A2A endpoint metadata kept cleanly separate from core agent definitions. |

**Result:** **14 focused, well-indexed tables** in `control.db` — zero static-catalog bloat, zero cross-bot session contention, central LLM endpoint management with per-agent model selection, and database-enforced 1:1 integration-to-agent integrity.

---

## 3. SQLite Configuration & Migrations

Applied on every SQLite connection:

```sql
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
PRAGMA foreign_keys = ON;
PRAGMA busy_timeout = 5000;
PRAGMA temp_store = MEMORY;
```

- **Write transactions:** Explicit `BEGIN IMMEDIATE` for atomic multi-table updates (e.g., provisioning an agent + initial prompt + tool permissions in one transaction).
- **Migrations:** Forward-only numbered SQL files (`migrations/0001_initial.sql`, ...) tracked via `PRAGMA user_version` — no Alembic/ORM bloat.

---

## 4. Control Plane SQL Schema (`data/control.db`)

```sql
-- 1. Connected external integration instances (supports multiple accounts per provider)
CREATE TABLE integration_instances (
    id                      TEXT PRIMARY KEY,              -- e.g. 'int_gmail_personal', 'int_gmail_work', 'int_ha_main'
    provider_id             TEXT NOT NULL,                 -- references static provider registry: 'gmail', 'google_calendar', 'home_assistant', 'github', 'notion', 'custom_openapi', 'custom_mcp'
    display_label           TEXT NOT NULL,                 -- user-facing: 'Personal Gmail', 'Work Gmail'
    integration_type        TEXT NOT NULL CHECK (integration_type IN ('mcp_stdio', 'mcp_http', 'http_openapi', 'channel', 'event_source')),
    auth_method             TEXT NOT NULL CHECK (auth_method IN ('oauth2_pkce', 'api_key', 'bearer', 'basic_tls', 'none')),
    endpoint_config_json    TEXT NOT NULL DEFAULT '{}',    -- MCP command/URL or OpenAPI base_url (zero secrets!)
    granted_scopes_json     TEXT NOT NULL DEFAULT '[]',
    connection_status       TEXT NOT NULL DEFAULT 'connecting' CHECK (connection_status IN ('connecting', 'healthy', 'cred_expired', 'error', 'disconnected')),
    active_manifest_version INTEGER NOT NULL DEFAULT 0,
    last_verified_at        TEXT,
    last_error              TEXT,
    created_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_integrations_provider ON integration_instances(provider_id, connection_status);

-- 2. Encrypted credentials scoped strictly to an integration instance or reusable LLM endpoint
CREATE TABLE integration_credentials (
    owner_type              TEXT NOT NULL CHECK (owner_type IN ('integration_instance', 'llm_provider')),
    owner_id                TEXT NOT NULL,                 -- integration_instance.id or llm_endpoints.id ('omlx-mini', 'openai-cloud')
    secret_key              TEXT NOT NULL,                 -- e.g. 'OAUTH_ACCESS_TOKEN', 'OAUTH_REFRESH_TOKEN', 'HA_TOKEN', 'LLM_API_KEY'
    encrypted_value         BLOB NOT NULL,                 -- MultiFernet ciphertext
    key_id                  TEXT NOT NULL,                 -- references active key in data/master.key
    expires_at              TEXT,                          -- optional OAuth access token expiry
    updated_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    PRIMARY KEY (owner_type, owner_id, secret_key)
);

-- 3. Reusable LLM inference endpoints (supports local LAN oMLX/vLLM/Ollama + future cloud providers per bot)
CREATE TABLE llm_endpoints (
    id                      TEXT PRIMARY KEY,              -- e.g. 'omlx-mini', 'anthropic-cloud', 'openai-cloud'
    display_name            TEXT NOT NULL,                 -- e.g. 'Mac mini 16GB (oMLX)', 'Anthropic Claude'
    provider_type           TEXT NOT NULL CHECK (provider_type IN ('openai_compatible', 'openai', 'anthropic', 'google_genai', 'ollama')),
    base_url                TEXT,                          -- e.g. 'http://192.168.1.50:8000/v1' for oMLX; NULL for default cloud SDK URL
    default_model           TEXT,                          -- default model_name when selecting this endpoint
    is_default_master       INTEGER NOT NULL DEFAULT 0 CHECK (is_default_master IN (0, 1)),
    is_default_specialist   INTEGER NOT NULL DEFAULT 0 CHECK (is_default_specialist IN (0, 1)),
    extra_config_json       TEXT NOT NULL DEFAULT '{}',    -- e.g. {"max_parallel": 2, "structured_output_method": "json_schema"}
    enabled                 INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    created_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- 4. Immutable discovered capability manifests (independent of agent prompts)
CREATE TABLE integration_manifests (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    integration_instance_id TEXT NOT NULL REFERENCES integration_instances(id) ON DELETE CASCADE,
    manifest_version        INTEGER NOT NULL,
    schema_hash             TEXT NOT NULL,                 -- SHA-256 of canonicalized discovered tool set
    capabilities_json       TEXT NOT NULL DEFAULT '[]',    -- high-level capability summaries
    raw_spec_ref            TEXT,                          -- optional path/hash for imported OpenAPI spec
    discovered_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE(integration_instance_id, manifest_version)
);

-- 5. Discovered tools belonging to a specific manifest version
CREATE TABLE integration_tools (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    manifest_id             INTEGER NOT NULL REFERENCES integration_manifests(id) ON DELETE CASCADE,
    tool_name               TEXT NOT NULL,
    description             TEXT NOT NULL DEFAULT '',
    input_schema_json       TEXT NOT NULL,                 -- JSON Schema
    output_schema_json      TEXT,
    http_binding_json       TEXT,                          -- for http_openapi: {method, path, param_map}
    mcp_annotations_json    TEXT,                          -- raw readOnlyHint/destructiveHint hints
    permission_class        TEXT NOT NULL CHECK (permission_class IN ('read', 'write', 'destructive')),
    tool_version            TEXT,
    UNIQUE(manifest_id, tool_name)
);
CREATE INDEX idx_integration_tools_manifest ON integration_tools(manifest_id, permission_class);

-- 6. Agents (Master, integration-backed specialists, built-in memory-bot, pure-purpose, JS helpers, remote A2A)
CREATE TABLE agents (
    id                      TEXT PRIMARY KEY,              -- 'master', 'memory-bot', 'agent_gmail_personal'
    name                    TEXT NOT NULL,
    role                    TEXT NOT NULL CHECK (role IN ('master', 'specialist', 'helper')),
    kind                    TEXT NOT NULL CHECK (kind IN ('llm_agent', 'function', 'a2a_remote')),
    integration_instance_id TEXT REFERENCES integration_instances(id) ON DELETE SET NULL,
    builtin                 INTEGER NOT NULL DEFAULT 0 CHECK (builtin IN (0, 1)),
    shared_helper           INTEGER NOT NULL DEFAULT 0 CHECK (shared_helper IN (0, 1)),
    lifecycle_status        TEXT NOT NULL DEFAULT 'pending_review' CHECK (lifecycle_status IN ('pending_review', 'active', 'disabled', 'detached', 'archived')),
    category                TEXT NOT NULL,                 -- 'orchestrator', 'communication', 'smart_home', 'calendar', 'memory', 'homelab', 'research', 'utility'
    tags_json               TEXT NOT NULL DEFAULT '[]',    -- flexible semantic routing tags (discovery only — never grants permissions)
    capabilities_json       TEXT NOT NULL DEFAULT '[]',    -- manifest-validated supported operations e.g. ["search_emails","create_drafts"]
    summary                 TEXT NOT NULL,                 -- human-readable description/purpose
    avatar_style            TEXT NOT NULL DEFAULT 'cottage_default',
    trust_zone              TEXT NOT NULL CHECK (trust_zone IN ('orchestrator', 'trusted_local', 'untrusted_input', 'remote_untrusted')),
    allow_shell             INTEGER NOT NULL DEFAULT 0 CHECK (allow_shell IN (0, 1)),
    allow_host_fs           INTEGER NOT NULL DEFAULT 0 CHECK (allow_host_fs IN (0, 1)),
    active_prompt_version   INTEGER,
    active_runtime_version  INTEGER NOT NULL DEFAULT 1,
    created_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
-- DB-ENFORCED 1:1 INVARIANT: Exactly one non-archived primary specialist agent per integration instance
CREATE UNIQUE INDEX uq_agents_one_per_integration
    ON agents(integration_instance_id)
    WHERE integration_instance_id IS NOT NULL AND lifecycle_status != 'archived';
CREATE INDEX idx_agents_routing ON agents(lifecycle_status, category);

-- 7. Versioned 3-layer prompt history (Layer 1 is immutable in platform code; Layer 2 & 3 stored here)
CREATE TABLE agent_prompt_versions (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_id                TEXT NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    version                 INTEGER NOT NULL,
    manifest_version        INTEGER,                       -- integration manifest version used to generate Layer 2
    origin                  TEXT NOT NULL CHECK (origin IN ('master_generated', 'master_regenerated', 'user_edited', 'rollback')),
    status                  TEXT NOT NULL CHECK (status IN ('proposed', 'active', 'superseded', 'rejected')),
    layer2_specialist_text  TEXT NOT NULL DEFAULT '',
    layer3_user_text        TEXT NOT NULL DEFAULT '',
    is_user_modified        INTEGER NOT NULL DEFAULT 0 CHECK (is_user_modified IN (0, 1)),
    created_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE(agent_id, version)
);
CREATE INDEX idx_prompt_versions_lookup ON agent_prompt_versions(agent_id, status, version DESC);

-- 8. Versioned runtime & per-agent LLM model configurations
CREATE TABLE agent_runtime_configs (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_id                TEXT NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    version                 INTEGER NOT NULL,
    runtime_type            TEXT NOT NULL CHECK (runtime_type IN ('master_graph', 'langgraph_agent', 'deep_agent', 'js_sandbox', 'remote_a2a')),
    llm_endpoint_id         TEXT REFERENCES llm_endpoints(id) ON DELETE RESTRICT, -- per-bot LLM server (e.g. 'omlx-mini' for child, cloud/local for master)
    model_name              TEXT,                          -- per-bot model ID (populated via GET /api/v1/llm-endpoints/{id}/models)
    fallback_endpoint_id    TEXT REFERENCES llm_endpoints(id) ON DELETE SET NULL,
    fallback_model_name     TEXT,
    model_params_json       TEXT NOT NULL DEFAULT '{}',    -- temperature, max_tokens, extra_body (e.g. {"enable_thinking": false})
    deep_agent_policy_json  TEXT NOT NULL DEFAULT '{"backend":"state","subagents_enabled":false}',
    code_source             TEXT,                          -- for kind='function'
    input_schema_json       TEXT,                          -- for kind='function'
    task_timeout_sec        INTEGER NOT NULL DEFAULT 120 CHECK (task_timeout_sec BETWEEN 5 AND 1800),
    max_iterations          INTEGER NOT NULL DEFAULT 10 CHECK (max_iterations BETWEEN 1 AND 50),
    created_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE(agent_id, version)
);

-- 9. Explicit per-agent tool allowlist & HITL approval policy (bound to discovered integration_tools)
CREATE TABLE agent_tool_permissions (
    agent_id                TEXT NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    tool_id                 INTEGER NOT NULL REFERENCES integration_tools(id) ON DELETE CASCADE,
    tool_name               TEXT NOT NULL,                 -- denormalized for fast worker boot validation
    enabled                 INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1)),
    requires_approval       INTEGER NOT NULL DEFAULT 1 CHECK (requires_approval IN (0, 1)),
    quarantined             INTEGER NOT NULL DEFAULT 0 CHECK (quarantined IN (0, 1)), -- 1 for newly discovered write/destructive tools awaiting review
    updated_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    PRIMARY KEY (agent_id, tool_id)
);
CREATE INDEX idx_agent_tool_perms_active ON agent_tool_permissions(agent_id, enabled);

-- 10. Remote A2A agent metadata (Phase 4)
CREATE TABLE remote_agents (
    agent_id                TEXT PRIMARY KEY REFERENCES agents(id) ON DELETE CASCADE,
    base_url                TEXT NOT NULL,
    agent_card_json         TEXT,
    auth_scheme             TEXT NOT NULL DEFAULT 'bearer' CHECK (auth_scheme IN ('none', 'bearer', 'api_key')),
    last_card_fetch_at      TEXT,
    last_health_status      TEXT NOT NULL DEFAULT 'unknown' CHECK (last_health_status IN ('unknown', 'online', 'offline')),
    poll_interval_sec       INTEGER NOT NULL DEFAULT 60 CHECK (poll_interval_sec >= 15)
);

-- 11. Operational worker lifecycle state (ephemeral runtime view)
CREATE TABLE worker_instances (
    agent_id                TEXT PRIMARY KEY REFERENCES agents(id) ON DELETE CASCADE,
    worker_instance_id      TEXT NOT NULL,
    pid                     INTEGER,
    port                    INTEGER UNIQUE,
    loaded_runtime_version  INTEGER NOT NULL,
    loaded_prompt_version   INTEGER,
    loaded_manifest_version INTEGER,
    status                  TEXT NOT NULL CHECK (status IN ('starting', 'online', 'working', 'input_required', 'degraded', 'stopping', 'offline', 'crashed')),
    restart_count           INTEGER NOT NULL DEFAULT 0,
    last_heartbeat_at       TEXT,
    last_error              TEXT,
    started_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- 12. Deterministic event routing rules (Event Bridge)
CREATE TABLE event_rules (
    id                      TEXT PRIMARY KEY,
    name                    TEXT NOT NULL,
    integration_instance_id TEXT REFERENCES integration_instances(id) ON DELETE CASCADE,
    source                  TEXT NOT NULL CHECK (source IN ('home_assistant', 'mqtt', 'webhook', 'cron')),
    match_json              TEXT NOT NULL,
    action_mode             TEXT NOT NULL CHECK (action_mode IN ('deterministic_notify', 'dispatch_agent')),
    target_agent_id         TEXT REFERENCES agents(id) ON DELETE SET NULL,
    prompt_template         TEXT,
    debounce_sec            INTEGER NOT NULL DEFAULT 30 CHECK (debounce_sec >= 0),
    quiet_hours_json        TEXT,
    enabled                 INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    updated_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- 13. Human-in-the-Loop approval gate queue
CREATE TABLE approvals (
    id                      TEXT PRIMARY KEY,
    request_id              TEXT NOT NULL,
    agent_id                TEXT NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    thread_id               TEXT NOT NULL,
    a2a_task_id             TEXT NOT NULL,
    manifest_version        INTEGER,                       -- detects schema drift before resuming stale checkpoint
    tool_name               TEXT NOT NULL,
    tool_args_json          TEXT NOT NULL,
    tool_args_hash          TEXT NOT NULL,                 -- SHA-256 preventing TOCTOU tampering on resume
    reason                  TEXT,
    status                  TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'denied', 'expired', 'schema_changed')),
    decided_by              TEXT,
    expires_at              TEXT NOT NULL,
    created_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    resolved_at             TEXT
);
CREATE INDEX idx_approvals_pending ON approvals(status, expires_at);

-- 14. Central audit & live activity feed
CREATE TABLE activity_log (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id              TEXT,
    source                  TEXT NOT NULL,                 -- 'telegram', 'console', 'event_bridge', 'mesh_hub', 'provisioning', 'launcher'
    from_agent_id           TEXT,
    to_agent_id             TEXT,
    event_type              TEXT NOT NULL,                 -- 'routing_decision', 'delegation', 'escalation', 'tool_call', 'approval', 'provisioning', 'schema_drift', 'worker_lifecycle', 'error'
    summary                 TEXT NOT NULL,
    metadata_json           TEXT NOT NULL DEFAULT '{}',    -- structured routing trace (matched categories/tags, candidates, selected agents, rationale) or event details
    tokens_in               INTEGER DEFAULT 0,
    tokens_out              INTEGER DEFAULT 0,
    estimated_cost_usd      REAL DEFAULT 0.0,
    duration_ms             INTEGER,
    created_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_activity_created ON activity_log(created_at DESC);
CREATE INDEX idx_activity_request ON activity_log(request_id);
```

*(Note: 14 total tables including `llm_endpoints` + `integration_manifests` + `integration_tools` + `agent_tool_permissions` + `remote_agents` + `worker_instances` — zero static-provider table, zero shared session table.)*

---

## 5. Secret Encryption & Key Rotation

- **Key ring:** `data/master.key` (`0600`, owned solely by `butler-control` UID) storing `{"active_key_id": "k1", "keys": {"k1": "<fernet-key>"}}`.
- **Encryption:** `cryptography.fernet.MultiFernet` encrypts every row in `integration_credentials`.
- **Zero-downtime rotation:** Add `k2` → transactional `MultiFernet.rotate()` across rows where `key_id != 'k2'` → prune `k1` once zero rows reference it.
- **Write-only API:** Control API never returns plaintext secrets to the Console.

---

## 6. Launcher & Worker Lifecycle Management

`services/launcher` supervises every active local `llm_agent` worker independently (a change to `gmail-work` never restarts `master`, `gmail-personal`, or `home-main`):

```mermaid
stateDiagram-v2
    [*] --> pending_review: Provisioned by Agent Provisioning Service
    pending_review --> starting: User reviews & activates agent
    [*] --> starting: Boot (lifecycle_status='active')
    starting --> online: A2A Card registered + MCP healthy
    starting --> crashed: Boot / MCP error
    online --> working: A2A task active
    working --> input_required: LangGraph interrupt (HITL)
    input_required --> working: Signed approval decision resumed
    working --> online: Task completed/failed/canceled
    online --> degraded: Integration credential expired / MCP lost
    degraded --> online: Credential refreshed / MCP recovered
    online --> stopping: Disable / Disconnect / Hot-Reload
    working --> stopping: Graceful drain (15s timeout)
    stopping --> offline: Deregistered & exited
    online --> crashed: Process exit / 3 missed heartbeats
    working --> crashed: Unexpected crash
    crashed --> starting: Exponential backoff (1s..16s, cap 5/5m)
    crashed --> offline: Circuit breaker tripped -> alert owner
```

- **Credential & Config Injection:** `launcher` assembles the immutable boot bundle for `agent_id` (active Layer 2+3 prompt, active runtime config + resolved `llm_endpoints` connection & decrypted `LLM_API_KEY` for that agent's `llm_endpoint_id`, active `agent_tool_permissions`, decrypted `integration_credentials` for that `integration_instance_id` ONLY, plus fresh 256-bit `WORKER_BEARER_TOKEN` & `HUB_TOKEN`) and injects secrets exclusively via child `subprocess` env (no plaintext `.env` files on disk).
- **Live LLM Model Discovery (`GET /api/v1/llm-endpoints/{id}/models`):** Control API queries `/v1/models` on OpenAI-compatible endpoints (such as the remote Mac mini oMLX server) or provider catalogs so Console dropdowns let the owner select models independently for `master` and each child bot; changing an agent's LLM hot-reloads only that single worker.
- **Port Allocation:** Ephemeral loopback pool `127.0.0.1:8100–8199` tracked in `worker_instances.port`.
- **Active Session & Checkpoint Recovery:**
  - Paused HITL (`input_required`): Survives restart via `data/bots/<id>/checkpoints.db` **unless** `approvals.manifest_version` suffered a breaking tool schema change (in which case `status` transitions to `schema_changed` and the user is asked to re-confirm).
  - Mid-flight Crash (`working`): Marked `interrupted_by_restart` in `sessions.db` on reboot rather than blindly replaying non-idempotent external API/MCP calls.
- **Resource Limits:** Per-worker OS memory (`RLIMIT_AS`) and FD caps enforced on Linux spawn.
