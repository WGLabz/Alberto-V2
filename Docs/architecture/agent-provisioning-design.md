# Butler v2 — Agent Provisioning Service & Integration Change Lifecycle

**Authoritative Scope:** Dedicated **Agent Provisioning Service**, 6-step integration-to-agent onboarding pipeline, MCP & OpenAPI/HTTP capability discovery, Capability Manifest specification, Master-proposed configuration & platform validation, user review/activation, and the 10-step integration drift/change regeneration workflow.
**Related Documents:** [integration-agent-architecture.md](./integration-agent-architecture.md), [prompt-management-design.md](./prompt-management-design.md), [integration-security-design.md](./integration-security-design.md), [control-plane-design.md](./control-plane-design.md)

---

## 1. Architectural Placement (Modular Service, Zero Microservice Bloat)

The **Agent Provisioning Service** is an independent, cleanly bounded Python module inside the Control Plane (`services/provisioning`, hosted within the Control Plane FastAPI process alongside `mesh-hub` and `launcher` — **not** a separate Docker container or message broker).

**Core Separation of Authority:**
- **Master Agent *proposes*** specialist name, description, Layer 2 instructions, suggested runtime, and suggested approval policies using **only** the validated Capability Manifest.
- **Agent Provisioning Service *validates, persists, and provisions*** — it is the sole trusted authority that validates schemas, enforces platform security floors, writes `registry.db` & `vault.db` rows, binds credential references, and signals `launcher` to start the worker. Master **never** writes to `data/control/*.db`, creates processes, or grants permissions.

---

## 2. Six-Step Integration-to-Agent Provisioning Workflow

### Sequence Diagram — Integration Onboarding & Automatic Agent Provisioning

```mermaid
sequenceDiagram
    participant U as User (Console)
    participant PROV as Agent Provisioning Service
    participant EXT as External System (MCP / OpenAPI)
    participant DB as registry.db + vault.db
    participant M as Master Agent (via Mesh Hub)
    participant L as Launcher
    participant W as New Specialist Worker

    Note over U,EXT: Step 1 — Integration Connection
    U->>PROV: Connect integration (provider, label, auth/URL/MCP config)
    PROV->>PROV: Validate SSRF / OAuth 2.1 PKCE / auth test
    PROV->>DB: Create integration_instance + encrypted integration_credentials

    Note over PROV,EXT: Step 2 & 3 — Discovery & Capability Manifest
    PROV->>EXT: Discover tools (MCP tools/list OR OpenAPI 3.x parse)
    EXT-->>PROV: Raw tool schemas / endpoints / annotations
    PROV->>PROV: Classify read/write/destructive + build immutable Capability Manifest v1
    PROV->>DB: Persist integration_manifests + integration_tools

    Note over PROV,M: Step 4 — Master Analysis (Proposal Only)
    PROV->>M: A2A request: analyze_manifest(manifest_v1) [structured output]
    M-->>PROV: ProposedAgentConfig (name, Layer 2 prompt, runtime, model, approvals)

    Note over PROV,DB: Step 5 — Deterministic Validation & Staged Provisioning
    PROV->>PROV: Validate proposal against manifest (no phantom tools, security floor enforced)
    PROV->>DB: Create agent (status='pending_review') + Layer 2 prompt v1 + default tool permissions

    Note over U,W: Step 6 — User Review, Customisation & Activation
    PROV-->>U: Present Provisioning Review Card (name, prompts, tools, permissions, model)
    U->>PROV: Customize name/Layer 2/Layer 3/model/tool toggles + Click Activate
    PROV->>PROV: Enforce ceiling (cannot grant undiscovered tools or override Layer 1)
    PROV->>DB: Save final config (status='active')
    PROV->>L: Signal start(agent_id)
    L->>W: Spawn isolated bot-worker (scoped env + MCP + bearer token)
    W->>PROV: Register A2A Agent Card with Mesh Hub -> Live in 2D Village
```

---

## 3. Step-by-Step Specification

### Step 1 — Integration Connection
- Supports multiple independent instances of the same provider (e.g., `gmail-personal`, `gmail-work`), each receiving a unique `integration_instance_id` and user label.
- Supported auth flows:
  - **OAuth 2.1 with PKCE (`S256`)**: Standard for Google/GitHub/Notion and remote HTTP MCP servers (supporting `RFC 9728` Protected Resource Metadata and `RFC 8707` Resource Indicators per the [MCP Authorization Spec](https://modelcontextprotocol.io/specification/draft/basic/authorization)).
  - **API Key / Bearer Token / Long-Lived Token**: Standard for Home Assistant (`ha-mcp`), custom REST APIs, self-hosted services.
  - **Username/Password**: Restricted strictly to legacy local protocols requiring it (e.g., local IMAP/CalDAV/MQTT) over TLS where available, stored Fernet-encrypted.
  - **Stdio / HTTP MCP Config**: Command/args (strictly allowlisted/owner-approved) or Streamable HTTP URL (SSRF-checked).
- Connection test runs immediately before creating `integration_instances` + encrypted `integration_credentials`.

### Step 2 — Integration Discovery

#### A. MCP Integrations (`mcp 2.3.0`)
1. Open a short-lived discovery session to the MCP server using scoped credentials.
2. Invoke `tools/list` (and optionally `resources/list`, `prompts/list`).
3. Extract `name`, `description`, `inputSchema` (JSON Schema), and MCP `ToolAnnotations` (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`).
4. **Security-first classification:** Per the official MCP specification, `ToolAnnotations` are *hints, not cryptographic guarantees*. Provisioning classifies every tool conservatively:
   - On **built-in/verified MCP servers**: `readOnlyHint=true` → `read`; `readOnlyHint=false, destructiveHint=false` → `write`; `destructiveHint=true` (or omitted) → `destructive`.
   - On **third-party/custom MCP servers**: Never blindly trust `readOnlyHint=true` for sensitive verbs (`delete`, `drop`, `exec`, `shell`, `send`, `unlock`, `transfer`, `restart`); flag for explicit user review during Step 6.

#### B. HTTP / OpenAPI Integrations
1. Import OpenAPI 3.0/3.1 JSON/YAML spec (uploaded or fetched from SSRF-validated URL) — or manually define explicit endpoint templates if no OpenAPI spec exists.
2. Parse operations (`operationId`, HTTP method, path, path/query/body schemas, auth requirements, response schema).
3. **Anti-overexposure rule (Critical):** Never blindly convert every endpoint in a 200-endpoint OpenAPI spec into an unrestricted agent tool!
   - Filter out admin/internal/deprecated/webhook-management endpoints by default.
   - Classify by HTTP method + semantic verb: `GET`/`HEAD` → `read`; `POST`/`PUT`/`PATCH` → `write`; `DELETE` or state-destructive verbs → `destructive`.
   - Require explicit user selection in Step 6 (defaulting to a concise set of selected endpoints, capping initial active tools at ~20–25 to preserve LLM tool-selection accuracy, with all `write`/`destructive` endpoints defaulting to `requires_approval=true` or disabled until opted in).
4. Materialize validated operations as tool definitions served at runtime by Butler's trusted **`http-tool-proxy`** MCP server (see [integration-security-design.md](./integration-security-design.md#4-mcp--httpopenapi-execution-boundaries)).

### Step 3 — Immutable Capability Manifest Generation
Stored in `integration_manifests` + `integration_tools` **independently of the agent's system prompt**:

```json
{
  "manifest_version": 1,
  "integration_instance_id": "int_gmail_work",
  "integration_type": "mcp",
  "provider": "gmail",
  "display_label": "Work Gmail",
  "schema_hash": "sha256:9f2c...",
  "discovered_at": "2026-12-06T15:00:00Z",
  "connection_status": "healthy",
  "granted_scopes": ["gmail.readonly", "gmail.compose"],
  "credential_ref": "int_gmail_work",
  "capabilities_summary": ["Search & read emails", "Create draft replies"],
  "tools": [
    {
      "tool_name": "gmail_search_messages",
      "description": "Search messages by Gmail query syntax",
      "input_schema": { "type": "object", "properties": { "query": { "type": "string" } }, "required": ["query"] },
      "output_schema": null,
      "permission_class": "read",
      "default_enabled": true,
      "default_requires_approval": false,
      "mcp_annotations": { "readOnlyHint": true, "destructiveHint": false }
    },
    {
      "tool_name": "gmail_create_draft",
      "description": "Create an email draft without sending",
      "input_schema": { "type": "object", "properties": { "to": { "type": "string" }, "subject": { "type": "string" }, "body": { "type": "string" } } },
      "output_schema": null,
      "permission_class": "write",
      "default_enabled": true,
      "default_requires_approval": true,
      "mcp_annotations": { "readOnlyHint": false, "destructiveHint": false }
    }
  ]
}
```

### Step 4 — Master Agent Analysis (Proposal Only)
- Provisioning Service sends `manifest_v1` to `master` via a dedicated internal structured-output task (`propose_agent_config`).
- Master returns a strict Pydantic schema `ProposedAgentConfig`:
  - **Routing Metadata:** `agent_name`, `description`, `category` (primary classification), `tags` (semantic routing labels), and `capabilities` (explicit operation names grounded strictly in discovered manifest tools — e.g., `["search_emails", "read_emails", "create_drafts"]`).
  - `layer2_specialist_prompt` (must strictly reflect discovered tools — e.g., if `gmail_send_message` is absent due to `gmail.readonly` scope, Master explicitly states *"Read-only inbox access; cannot send emails"* and omits `"send_emails"` from `capabilities`).
  - `recommended_runtime` (`langgraph_agent` default; `deep_agent` only when manifest indicates complex multi-step synthesis/planning).
  - `recommended_model_tier` (`fast` | `balanced` | `reasoning`).
  - `suggested_tool_permissions` and `suggested_approval_tools`.
- **Deterministic Fallback:** If Master's LLM call fails or times out during onboarding, Provisioning falls back cleanly to a deterministic manifest-based template so onboarding is never blocked by an LLM outage.

### Step 5 — Platform Validation & Staged Provisioning
Before saving anything, the Provisioning Service deterministically validates `ProposedAgentConfig`:
1. **Zero phantom tools or capabilities:** Every tool in `suggested_tool_permissions` MUST exist in `integration_tools` for that `manifest_version`, and every advertised item in `capabilities` MUST map to at least one enabled manifest tool (preventing metadata from advertising unsupported operations).
2. **Metadata ≠ permissions:** Validates `category` against allowed taxonomy and normalizes `tags` (lowercase slugs); tags/descriptions never alter `agent_tool_permissions`.
3. **Security floor enforcement:**
   - Every `destructive` tool MUST have `requires_approval = true` (cannot be weakened by Master).
   - `untrusted_input` providers (Gmail, Web, Notion external) MUST have `allow_shell = false` and `allow_host_fs = false`.
   - `deep_agent` recommendations are capped to `StateBackend` only.
4. **1:1 Integrity:** Verifies no active primary agent already owns `integration_instance_id`.
5. Persists the agent + validated routing metadata in `status = 'pending_review'` (no worker process spawned yet).

### Step 6 — User Review, Customisation & Activation
- UI presents the complete provisioning preview: generated name, `category`, `tags`, `capabilities`, description, Layer 2 prompt (editable), Layer 3 custom instructions (optional), discovered tools table (grouped by `read` / `write` / `destructive` with approval switches), model selector, and runtime selector.
- **Platform Guardrails during User Edits:**
  - User cannot edit Layer 1 (Protected Platform Instructions).
  - User may customise descriptive metadata (`name`, `category`, `tags`, `description`), **but tags or descriptions never grant additional execution permissions** and `capabilities` remains bounded by enabled manifest tools.
  - User cannot enable a tool not present in the integration's validated manifest or outside granted OAuth scopes.
  - Platform warns clearly if user attempts to disable approval on a `destructive` tool (and hard-blocks shell/host-FS on `untrusted_input` integrations).
- Clicking **Activate** writes `status = 'active'` + registers validated metadata in the Agent Registry, signals `launcher` to spawn the isolated worker, and displays the new villager live in the 2D Bot Village.

---

## 4. Integration Change, Schema Drift & Regeneration Workflow

Integrations evolve over time (new MCP tools, modified OpenAPI schemas, changed OAuth scopes, expired tokens). Butler handles drift through a controlled **10-step change pipeline**:

1. **Trigger:** Scheduled health/schema check, manual "Sync Integration" button, OAuth scope update, or runtime tool-schema mismatch error.
2. **Rediscover:** Connect and fetch current tools/endpoints without disrupting the running worker.
3. **Generate Manifest `v(N+1)`:** Compute `schema_hash`. If unchanged → update `last_verified_at` and stop (no-op).
4. **Structured Diff (`vN` vs `v(N+1)`):** Categorize exact changes:
   - `added_tools` (split into `read` vs `write`/`destructive`)
   - `removed_tools`
   - `breaking_schema_changes` (required params added, types changed)
   - `non_breaking_changes` (description tweaks, optional params)
5. **Revalidate Permissions (Fail-Safe Default):**
   - **Removed tools:** Immediately stripped from active permissions.
   - **Newly added `write` / `destructive` tools:** **Quarantined (`enabled = false`, `requires_approval = true`)** — NEVER silently enabled on an active agent!
   - **Breaking schema changes:** Flag affected tools `requires_review = true`.
6. **Notify Master:** Pass manifest diff + current Layer 2 prompt to Master to evaluate whether Layer 2 instructions need updating.
7. **Generate Proposed Layer 2 Draft:** If material changes exist, Master outputs a **proposed** `agent_prompt_versions` row (`status = 'proposed'`, `origin = 'master_regeneration'`). **Layer 3 (User Custom Instructions) is never touched.**
8. **User Confirmation Gate:**
   - *Purely non-breaking metadata updates* (e.g., description typo fix) can optionally apply automatically if configured.
   - *Material changes* (new tools, removed tools, breaking schemas, OAuth scope shifts, proposed prompt changes) raise a **Review Update Banner** on the villager in the Console — preserving all prior user edits until explicitly approved (see [prompt-management-design.md](./prompt-management-design.md#4-prompt-generation-update--non-destructive-regeneration-sequence)).
9. **Controlled Rollout (Active Session Protection):**
   - In-flight tasks finish against immutable `manifest_version = N`.
   - On user approval, Control Plane increments `active_version`, `launcher` drains the worker (15s graceful shutdown), and spawns a fresh worker bound to `manifest_version = N+1`.
10. **Interrupted Checkpoint Compatibility Check:** If a paused HITL `interrupt()` checkpoint references a tool whose schema broke or was removed in `v(N+1)`, `mesh-hub` marks that pending approval `expired (schema_changed)` and notifies the user to re-issue the request rather than replaying invalid arguments.
