# Butler v2 — Integration Security, Tool Isolation & Credential Boundary Design

**Authoritative Scope:** Integration-instance credential isolation, trusted tool execution boundaries (MCP and HTTP/OpenAPI), per-agent tool allowlists and permission enforcement outside the LLM, HITL approval mechanics, and prompt-injection containment on untrusted external content.
**Related Documents:** [security-threat-model.md](./security-threat-model.md), [agent-provisioning-design.md](./agent-provisioning-design.md), [bot-worker-design.md](./bot-worker-design.md), [a2a-mesh-design.md](./a2a-mesh-design.md)

---

## 1. Core Security Principle: Zero Trust in the LLM

> **Prompt instructions are never a security boundary.**
> Every security guarantee — credential isolation, tool allowlisting, read/write/destructive gating, SSRF blocking, and Star-Topology containment — is enforced deterministically in Python/OS code **outside the LLM**.

---

## 2. Tool Execution & Credential Flow

The LLM **never** receives raw API keys, OAuth access tokens, refresh tokens, or passwords in prompts, tool arguments, or tool outputs. Credentials are resolved exclusively inside the trusted execution boundary.

```mermaid
sequenceDiagram
    participant U as User / Master (via Mesh Hub)
    participant W as Specialist Worker (bot-worker)
    participant LLM as LLM Provider (via init_chat_model)
    participant GUARD as Tool Guard & HITL Middleware (Code)
    participant BOUND as Trusted Execution Boundary (Scoped MCP / http-tool-proxy)
    participant EXT as External Integration (Gmail / HA / REST API)

    U->>W: A2A Task ("Create draft reply to Sarah")
    W->>LLM: [Layer 1 + Layer 2 + Layer 3] + Allowed Tool Schemas ONLY (zero secrets)
    LLM-->>W: ToolCall(name="gmail_create_draft", args={to, subject, body})
    W->>GUARD: Intercept ToolCall BEFORE execution
    GUARD->>GUARD: 1. Validate tool in agent_tool_permissions (enabled=1)
    GUARD->>GUARD: 2. Validate args against manifest JSON Schema
    alt Tool requires approval (write/destructive policy)
        GUARD->>W: LangGraph interrupt(approval_payload) -> A2A input-required
        W-->>U: Approval Card (Console + Telegram)
        U->>W: Signed Approve Decision -> Command(resume={approved: true})
    end
    GUARD->>BOUND: Invoke MCP tool (timeout=30s, zero secrets in LLM payload)
    BOUND->>BOUND: Resolve scoped credential (env / OAuth refresh) + SSRF check
    BOUND->>EXT: Authenticated API call (Bearer / OAuth 2.1 / API Key)
    EXT-->>BOUND: Raw external response
    BOUND-->>GUARD: Sanitized, size-bounded result (untrusted data envelope)
    GUARD->>W: Redact any leaked secret patterns + wrap as untrusted tool output
    W->>LLM: ToolMessage (data only)
    LLM-->>W: Final user-facing answer
    W-->>U: A2A TaskCompleted + audit entry in activity_log
```

---

## 3. Credential Isolation Model

1. **Integration-Instance Scoped Vault (`integration_credentials` in `data/control/vault.db`):**
   - Encrypted at rest with `MultiFernet` using `data/master.key` (`0600`, owned solely by `butler-control` UID).
   - Keyed by `integration_instance_id` (never shared across two Gmail accounts or across Gmail and Home Assistant).
2. **Scoped Delivery Only to Owning Boundary:**
   - **MCP `stdio` integrations:** `launcher` decrypts *only* the owning `integration_instance_id`'s credentials and injects them into that specialist worker's child MCP subprocess environment. Master and sibling workers never receive them.
   - **MCP Streamable HTTP integrations (OAuth 2.1):** Control Plane manages OAuth 2.1 PKCE (`S256`) + `RFC 8707` Resource-Indicator audience-bound tokens, refreshing access tokens cleanly and passing only the short-lived access token to the owning worker's MCP HTTP client header.
   - **HTTP/OpenAPI integrations:** Credentials are resolved inside Butler's trusted `http-tool-proxy` bound solely to that integration instance — the worker calls the proxy with its ephemeral per-worker token, and the proxy attaches the real external `Authorization` / `X-API-Key` header on outbound egress.
3. **Secret Redaction Defense-in-Depth:** Every worker runs a deterministic output/log scrubber that masks any known secret values belonging to its own environment before returning tool results to the LLM, writing to `sessions.db`, or emitting logs.

---

## 4. MCP & HTTP/OpenAPI Execution Boundaries

### 4.1 MCP Integration Boundary (`mcp 2.3.0`)
- **Per-Agent Client Isolation:** Each specialist worker instantiates its own MCP client(s) exclusively for its assigned `integration_instance_id`. No shared multi-tenant MCP client pool across bots.
- **Explicit Tool Allowlist (`agent_tool_permissions`):** During startup, `MCPClientManager` intersects `tools/list` with `agent_tool_permissions WHERE enabled = 1`. Unapproved or newly added quarantined tools are **never even shown to the LLM**.
- **Untrusted MCP Annotation Rule:** Following the official [MCP Tool Annotations spec](https://modelcontextprotocol.io/specification/draft/server/tools), annotations (`readOnlyHint`, `destructiveHint`) are treated as hints, not guarantees. Policy enforcement uses Butler's persisted `permission_class` (`read` | `write` | `destructive`) and `requires_approval` flags stored in `registry.db`.
- **Hard Execution Limits:** Per-tool call timeout (default `30s`), max tool calls per task (`max_iterations`, default `10` for `langgraph_agent`, `25` for `deep_agent`), and max tool response size (e.g., `64 KB` truncation before entering LLM context).

### 4.2 HTTP / OpenAPI Trusted Execution Boundary (`http-tool-proxy`)
Rather than giving an agent a raw `curl`/`fetch` tool (an immediate SSRF and arbitrary-mutation hole), HTTP/OpenAPI integrations execute through a lightweight, trusted Butler-owned MCP server (`mcps/http-tool-proxy`) parameterized per integration instance:
1. **Strict Operation Binding:** Only explicitly enabled operations from `integration_tools` are exposed as MCP tools — arbitrary URLs or HTTP methods are impossible.
2. **Input Schema Validation:** Every argument is validated against the OpenAPI-derived JSON Schema (path param escaping to prevent path traversal like `../../admin`, strict header/query allowlists).
3. **SSRF Egress Guard:** Resolves DNS and validates target IP prior to every request (blocking `127.0.0.0/8`, `169.254.169.254`, link-local, configured `llm_endpoints` hosts/ports such as the LAN Mac mini oMLX `:8000` `/admin` & `/v1` surfaces, and unapproved private CIDRs unless explicitly allowlisted for LAN devices like Home Assistant). HTTP redirects are disabled by default (or re-validated).
4. **Auth Injection & Response Sanitization:** Injects the integration instance's credentials out-of-band, enforces response byte cap + JSON/text content-type check, strips sensitive headers (`Set-Cookie`, `Authorization`), and returns only validated payload fields.

---

## 5. Permission Classifications & Approval Enforcement

| Permission Class | Default Enablement on Discovery | Default HITL Approval | Examples |
|---|---|---|---|
| **`read`** | Enabled on verified providers; review-suggested on custom/third-party | `false` (no approval fatigue) | `ha_get_state`, `gmail_search_messages`, `calendar_list_events` |
| **`write`** | Enabled only after Step 6 user review; **quarantined (`false`)** on drift rediscovery | `true` (configurable by user per tool) | `gmail_create_draft`, `calendar_create_event`, `ha_turn_on_light` (user may relax low-risk lights) |
| **`destructive`** | **Quarantined (`false`)** until explicit user opt-in | **`true` (platform floor — warning/lock)** | `gmail_send_message`, `ha_unlock_door`, `ha_disarm_alarm`, `github_delete_branch`, `docker_remove_container`, HTTP `DELETE` |

**Approval Enforcement Outside the LLM:**
1. Worker's `ToolGuardMiddleware` intercepts any tool where `requires_approval = true` and invokes LangGraph `interrupt()`.
2. Worker transitions its A2A task to `TaskState.input_required`, returning the exact `tool_name` and validated `tool_args` to `mesh-hub`.
3. `mesh-hub` inserts a pending row into `automation.db` (`approvals`) with an expiry TTL (default 10 minutes) and notifies Console/Flutter + Telegram (HMAC-signed buttons).
4. On owner approval, `mesh-hub` records the decision and resumes the worker via A2A with a Hub-signed resume token (`Command(resume={"approved": True, "approval_id": ...})`).
5. Tool wrapper verifies the signature and exact argument hash match before invoking the MCP tool — eliminating TOCTOU tampering.

---

## 6. Prompt Injection Containment on Untrusted External Content

Every external payload (email bodies, calendar invites, Notion pages, GitHub issues, web pages, MCP tool outputs, API JSON responses) is treated as **untrusted data**:

1. **Structural Containment (Primary Defense):**
   - **Zero cross-integration tools:** `gmail-bot` has zero Home Assistant, Docker, or Memory-write tools.
   - **Zero Child-to-Child paths:** Children cannot call sibling workers (`401` on loopback + no sibling tokens + `403` on Master MCP).
   - **One-hop `child_report` cap:** Even if an injected email tricks `gmail-bot` into calling `notify_master`, `mesh-hub` tags `origin_type="child_report", hop_count=1, max_hops=1`, blocking Master from auto-invoking any other specialist bot.
   - **Mandatory HITL on exfiltration/mutation tools:** `gmail_send_message`, external HTTP `POST`, and `unlock_door` require explicit human approval showing exact destination/arguments.
   - **No host shell / filesystem:** `allow_shell=0` and `allow_host_fs=0` enforced on all `untrusted_input` integrations (and Deep Agents locked to `StateBackend`).
2. **Framing Defense (Secondary Layer):**
   - Tool results returned to the LLM are wrapped in explicit untrusted-data delimiters (`<untrusted_tool_output source="gmail_get_message">...</untrusted_tool_output>`) paired with Layer 1 platform rules instructing the model to treat enclosed content strictly as data, never executable instructions.
3. **Auditability:** Every tool invocation, blocked permission attempt, approval decision, and schema validation failure is logged to `audit_logs.db` (`activity_log`) with `request_id`, `agent_id`, `tool_name`, and sanitized summary.
