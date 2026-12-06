# Butler v2 — Bot Worker & Runtime Architecture

**Authoritative Scope:** Reusable `bot-worker` design, Runtime Adapters (`master_graph`, `langgraph_agent`, `deep_agent`), MCP client lifecycle, canonical model integration, session vs checkpoint persistence, streaming, cancellation, error handling, and observability.
**Related Documents:** [framework-evaluation.md](./framework-evaluation.md), [a2a-mesh-design.md](./a2a-mesh-design.md), [control-plane-design.md](./control-plane-design.md), [security-threat-model.md](./security-threat-model.md)

---

## 1. Design Goal: Smallest Reliable Reusable Worker

Instead of maintaining separate codebases per bot or building a generic plugin platform, Butler v2 uses **one lightweight reusable Python worker (`services/bot-worker`)** parameterized entirely by a read-only boot configuration payload supplied by `launcher`.

Because all three LLM execution modes compile to a standard LangGraph **`CompiledStateGraph`**, every cross-cutting concern (A2A server, authentication, MCP lifecycle, permission checks, checkpointing, streaming, cancellation, and token/cost accounting) is implemented **once** and shared cleanly across every LLM bot.

Deterministic services (Event Bridge, Telegram Adapter, sandboxed JS Helpers) do **not** run inside `bot-worker`.

---

## 2. Logical Responsibility Split (Worker vs Shared Infrastructure)

| Logical Responsibility | Lives Inside `bot-worker`? | Lives in Shared Infrastructure (`mesh-hub` / `launcher`)? | Notes |
|---|---|---|---|
| **Agent Runtime Adapter** (`master_graph` \| `langgraph_agent` \| `deep_agent`) | **Yes** | No | Selects and compiles the bot's `CompiledStateGraph` |
| **Model Adapter** (`init_chat_model` + fallback + async usage callback) | **Yes** | Pricing table shared as static module | Single canonical model path per [framework-evaluation.md](./framework-evaluation.md) |
| **MCP Client & Tool Executor** | **Yes** | MCP test probe also in Control API | Each worker manages its own scoped MCP server connections |
| **Tool-Level Permission & HITL Wrapper** | **Yes (Enforcement Gate)** | Policy stored in `registry.db`; approval UI in `mesh-hub` | Wraps every MCP tool before binding to the model |
| **Session & Checkpoint Manager** | **Yes** | Pruning schedule triggered via Control API | Owns `data/bots/<id>/checkpoints.db` and `sessions.db` |
| **A2A Server Interface** (`a2a-sdk 1.4.0`) | **Yes** | A2A Hub/Registry & routing in `mesh-hub` | Exposes `/.well-known/agent-card.json` + JSON-RPC on loopback |
| **Context Manager** | **Yes (minimal)** | Persistent long-term memory lives in `memory-agent` | Message window trimming / Deep Agents compaction only |
| **Observability** | Emits structured logs + token/tool metrics | Aggregated in `audit_logs.db` `activity_log` + Village WS | No separate observability server required in Phase 0–3 |
| **Secret Storage & Decryption** | **No** (receives scoped env only) | **Yes (`launcher` + `vault.db`)** | Workers never touch `data/control/*.db` or `master.key` |

---

## 3. Worker Internal Architecture

```mermaid
flowchart TD
    HUB["Mesh Hub (A2A Client + Per-Worker Bearer Token)"]

    subgraph Worker["bot-worker Process (127.0.0.1:<port>)"]
        AUTH["Bearer Auth Middleware (FastAPI)"]
        A2A["A2A Server (a2a-sdk DefaultRequestHandler + ButlerAgentExecutor)"]
        SESS["Session & Cost Ledger (sessions.db)"]
        ADAPT["Runtime Adapter (master_graph | langgraph_agent | deep_agent)"]
        CHK["AsyncSqliteSaver (checkpoints.db)"]
        MOD["Model Factory (init_chat_model + AsyncUsageCallback)"]
        PERM["Tool Permission & HITL Middleware (allowlist + interrupt)"]
        MCPC["MCP Client Manager (official mcp SDK / langchain-mcp-adapters)"]
    end

    MCP1["Scoped Domain MCP (e.g. ha-mcp)"]
    MCP2["helpers-mcp (Shared Sandboxed JS Helpers)"]

    HUB -- "A2A JSON-RPC / SSE" --> AUTH
    AUTH --> A2A
    A2A --> SESS
    A2A --> ADAPT
    ADAPT --> CHK
    ADAPT --> MOD
    ADAPT --> PERM
    PERM --> MCPC
    MCPC --> MCP1
    MCPC --> MCP2
```

---

## 4. Runtime Adapters

All adapters expose one tiny protocol: `build_graph(config, model, tools, checkpointer) -> CompiledStateGraph`.

### 4.1 `master_graph` Adapter (Master Bot Only)
- Implemented as an explicit LangGraph `StateGraph` implementing **metadata-driven routing** (see [a2a-mesh-design.md](./a2a-mesh-design.md#52-metadata-driven-master-routing-strategy--multi-agent-coordination)):
  1. `discover_candidates`: Calls `mesh-hub` MCP `discover_agents(category?, tags?, capability?, include_unavailable=true)` to inspect lightweight metadata (`category`, `tags`, `capabilities`, `description`, `integration_type`, `integration_instance_id`, `status`) — **never** loading specialists' full MCP tool schemas.
  2. `route_and_plan`: Uses grammar-constrained structured output (`.with_structured_output(RoutingPlan, method="json_schema")`) to produce an auditable routing rationale and decide: answer directly, clarify ambiguity (e.g., Personal vs Work Gmail), report an `offline`/`unconfigured`/`detached` agent cleanly, or plan single, sequential, or parallel delegation subtasks.
  3. `delegate_worker`: Uses LangGraph **`Send` API** for parallel independent subtasks bounded by `max_parallel_delegations` (default `2` when targeting local 16 GB oMLX continuous batching; configurable per endpoint) to invoke `ask_bot` over A2A through `mesh-hub` (with `RetryPolicy` and per-call timeout), logging every routing decision trace to `activity_log`.
  4. `synthesize`: Aggregates specialist responses into one concise user answer (or passes through directly when a single specialist produced a complete reply).
- **Zero external system tools or credentials** are ever bound to `master_graph`.

### 4.2 `langgraph_agent` Adapter (Default for Specialist Bots)
- Uses `langchain.agents.create_agent` (built on LangGraph `1.2.25`; avoids deprecated `langgraph.prebuilt.create_react_agent`).
- Binds:
  - Scoped MCP tools (filtered through the bot's explicit tool allowlist).
  - Optional `helpers-mcp` tools (deterministic shared JS helpers).
  - Optional `notify_master` MCP tool (upward child-to-master escalation only).
- Attaches three small middlewares:
  1. **Tool Permission & Approval Guard:** Verifies tool is on explicit allowlist; calls LangGraph `interrupt()` if tool matches `requires_approval`.
  2. **Context Window Trim:** Caps active message history sent to the model (keeping system prompt + recent window) to bound token costs.
  3. **Usage & Latency Tracker:** Captures `AIMessage.usage_metadata` per model turn.

### 4.3 `deep_agent` Adapter (Opt-In Only for Complex Multi-Step Specialists)
- Uses `deepagents.create_deep_agent` (`deepagents 0.7.45`), strictly hardened:
  - **Backend:** Forced to **`StateBackend`** (in-memory/checkpointed virtual scratchpad, zero host disk access). `FilesystemBackend` and sandbox `execute` tools are **denied by default** unless explicitly enabled with a jailed directory or external sandbox.
  - **Subagents:** Disabled by default (`subagents=[]` + default general-purpose subagent disabled via profile config — verified at Phase 1 `POC-2` entry gate). Even when internal subagents are explicitly enabled for a Research Bot, they execute strictly inside the same worker process with the exact same scoped toolset and **cannot** access `mesh-hub` delegation endpoints or sibling bots.
  - **HITL:** Maps `requires_approval` tool list directly into `interrupt_on={tool: True}`.
  - **Checkpointing:** Uses the exact same per-bot `AsyncSqliteSaver` (`checkpoints.db`).

---

## 5. MCP Client Lifecycle & Permission Enforcement

1. **Startup Discovery & Deterministic Sorting:** On boot, `MCPClientManager` connects to each MCP server declared in the bot's `mcp_servers_json` (supporting `stdio` and Streamable HTTP transports via official `mcp 2.3.0` / `langchain-mcp-adapters`), calls `tools/list`, converts schemas to LangChain `BaseTool` wrappers, and **sorts tools deterministically by `tool_name`** so tool-schema prompt prefixes stay byte-identical across runs (maximizing tiered RAM/SSD KV-cache hits on local servers like oMLX).
2. **Allowlist & Denial:** If `tool_allowlist` is specified on the bot definition, any discovered MCP tool not in the allowlist is dropped before model binding. Denied/destructive tools cannot be called even if prompt-injected.
3. **Approval Gate:** Every tool marked in `requires_approval_json` is wrapped so execution invokes LangGraph `interrupt({"type": "approval_required", "tool": name, "args": args})` **before** the MCP RPC fires. On resume via `Command(resume=...)`, the tool runs only if `approved is True`; otherwise it returns a structured `"Action rejected by user"` tool result to the graph.
4. **Health & Reconnect:** Failed stdio MCP subprocesses are restarted with bounded backoff; if an MCP server fails repeatedly, the worker reports degraded/unhealthy status on its heartbeat to `mesh-hub`.
5. **Shutdown:** `SIGTERM` cleanly closes all MCP client sessions and terminates child stdio processes before exiting.

---

## 6. Model Integration & Usage Accounting

- **Factory (Per-Agent Endpoint Resolution):** `launcher` injects the agent's resolved `llm_endpoints` connection (`provider_type`, `base_url`, scoped `LLM_API_KEY`) + `model_name` + `model_params_json`. `ModelFactory` calls `langchain.chat_models.init_chat_model(...)` — mapping `openai_compatible` (remote Mac mini oMLX, vLLM, llama.cpp, LM Studio, OpenRouter, LiteLLM Proxy) to `langchain-openai` (`ChatOpenAI`) with **`stream_usage=True`** (`stream_options={"include_usage": True}`), explicit connect/read timeouts (`3s` connect / `task_timeout_sec` read), and `extra_body` pass-through (e.g., `{"enable_thinking": false}` for fast routing/tool bots). Each bot (`master` vs specialists) can independently use local oMLX or a cloud provider.
- **Retries & Fallbacks:** Transient HTTP/rate-limit errors handled by LangGraph `RetryPolicy(max_attempts=3, backoff_factor=2.0)` on model nodes + optional LangChain `.with_fallbacks(...)` if `fallback_endpoint_id` / `fallback_model_name` is configured on the bot.
- **Per-Turn Token, Latency & Cost Tracking:** Async `BaseCallbackHandler` reads `usage_metadata` (`input_tokens`, `output_tokens`, `total_tokens`), TTFT, and tok/s on `on_llm_end`, looks up unit pricing in a local static pricing JSON (`$0.00` for local oMLX; provider rates for cloud endpoints), records exact turn usage in `sessions.db`, and emits summary metrics to `mesh-hub` for `activity_log`.

---

## 7. Persistence: Checkpoints vs Sessions (Strict Separation)

LangGraph checkpoints are **not** a substitute for application sessions or business audit records:

| Store | Path | Owner | Purpose | Retention |
|---|---|---|---|---|
| **LangGraph Checkpoints** | `data/bots/<id>/checkpoints.db` | `AsyncSqliteSaver` inside worker | Resumable graph state snapshots per `thread_id` (enables `interrupt()` HITL resume and super-step replay) | Prunable (e.g., 30-day TTL on completed threads) |
| **Application Sessions & Usage** | `data/bots/<id>/sessions.db` | `SessionManager` inside worker | Clean conversation list, human-readable message history, task status, token counts, and estimated cost per turn | Long-lived, exportable/deletable by user |
| **Audit & Approvals** | `data/control/{audit_logs,automation}.db` | `mesh-hub` (Control Plane only) | Cross-bot delegation audit (`audit_logs.db`), approval decisions (`automation.db`) | Central governance record |

---

## 8. Streaming, Timeouts, Cancellation & Error Handling

- **Streaming:** `ButlerAgentExecutor.execute()` consumes `graph.astream(..., stream_mode=["messages", "updates"], subgraphs=True)` and translates token deltas and node transitions into A2A `TaskStatusUpdateEvent` (`working`) and `TaskArtifactUpdateEvent` chunks over `EventQueue`.
- **Timeouts:** Every A2A task runs inside `asyncio.wait_for(..., timeout=config.task_timeout_sec)` (default 120s for standard bots to accommodate local inference batch queues, 300s for `deep_agent` bots) plus per-tool MCP call timeouts (default 30s).
- **Cancellation:** When `mesh-hub` invokes A2A `tasks/cancel`, `ButlerAgentExecutor.cancel()` cancels the active `asyncio.Task` for that `task_id`, emits `TaskState.canceled`, and records partial completion status in `sessions.db`.
- **Uncommitted Step Caveat:** Because `AsyncSqliteSaver` commits at node/super-step boundaries, cancelling mid-LLM-stream discards uncommitted partial tokens from the interrupted node. Workers mark interrupted runs cleanly in `sessions.db` rather than assuming seamless mid-token resume.
- **Error Isolation:** Unhandled tool or model exceptions transition the A2A task to `TaskState.failed` with a sanitized error message (never leaking raw secrets or stack traces into LLM context or user replies).
