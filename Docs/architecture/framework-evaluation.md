# Butler v2 — Framework & Model Integration Evaluation

**Authoritative Scope:** Evaluation of LangGraph, Deep Agents, custom execution wrappers, runtime selection by bot category, LiteLLM vs native LangChain model integration, and resource/operational overhead.
**Related Documents:** [architecture-review.md](./architecture-review.md), [bot-worker-design.md](./bot-worker-design.md), [architecture-decisions.md](./architecture-decisions.md)

---

## 1. Verified Ecosystem Snapshot (Official Sources)

All version and capability statements below distinguish **`[Verified]`** facts (from official documentation and PyPI as of December 2026) from **`[Estimate — requires POC]`** projections.

| Component | Verified Version | Official Source |
|---|---|---|
| **LangGraph** | `langgraph 1.2.25` | [LangGraph Docs](https://docs.langchain.com/oss/python/langgraph/overview) · [GitHub](https://github.com/langchain-ai/langgraph) |
| **LangGraph SQLite Checkpointer** | `langgraph-checkpoint-sqlite 3.1.3` | [LangGraph Persistence Docs](https://docs.langchain.com/oss/python/langgraph/persistence) |
| **Deep Agents** | `deepagents 0.7.45` | [Deep Agents Docs](https://docs.langchain.com/oss/python/deepagents/overview) · [GitHub](https://github.com/langchain-ai/deepagents) |
| **LiteLLM LangChain Adapter** | `langchain-litellm 0.12.0` | [LiteLLM Docs](https://docs.litellm.ai/) |
| **MCP Python SDK** | `mcp 2.3.0` (`FastMCP` + Client) | [MCP Spec](https://modelcontextprotocol.io/) · [GitHub](https://github.com/modelcontextprotocol/python-sdk) |
| **A2A Python SDK** | `a2a-sdk 1.4.0` (A2A v1.0, Protobuf-first) | [A2A Protocol](https://a2a-protocol.org/) · [GitHub](https://github.com/a2aproject/a2a-python) |
| **FastAPI / SQLite** | FastAPI + SQLite 3 (WAL + FTS5) | [FastAPI](https://fastapi.tiangolo.com/) · [SQLite](https://www.sqlite.org/) |

---

## 2. LangGraph Evaluation

### 2.1 Capability Assessment (`[Verified]`)

| Capability | Native LangGraph Support | Use in Butler v2? | Control Plane vs Framework Ownership |
|---|---|---|---|
| **`StateGraph` (nodes, edges, conditional routing)** | Native core primitive | **Yes (Master Bot)** | Master uses explicit `StateGraph`: `classify_route → delegate_fanout → synthesize` |
| **Prebuilt tool-calling agent** | `langchain.agents.create_agent` (runs on LangGraph runtime; replaces deprecated `langgraph.prebuilt.create_react_agent`) | **Yes (Standard Specialists)** | Eliminates writing a custom ReAct loop while adding composable middleware |
| **Checkpointing & persistence** | `AsyncSqliteSaver` (`langgraph-checkpoint-sqlite`) per `thread_id` | **Yes (Per-Bot Isolated)** | Stored in `data/bots/<id>/checkpoints.db`; **not** used as business audit log or control DB |
| **Human-in-the-Loop (`interrupt()`)** | Native `interrupt()` + `Command(resume=...)`; propagates across subgraphs | **Yes (Joint with Mesh Hub)** | Worker triggers `interrupt()` before high-risk tool; Mesh Hub persists approval record in `automation.db` and exposes Approve/Deny to UI/Telegram |
| **Streaming** | `astream(..., stream_mode=["messages", "updates"])`, `subgraphs=True` | **Yes** | Mapped to A2A `TaskStatusUpdateEvent` / `TaskArtifactUpdateEvent` and Console SSE |
| **Parallel execution** | Dynamic map-reduce via `Send` API; parallel tool calls inside tool execution node | **Yes (Master Fan-Out)** | Master fans out concurrent A2A calls to multiple Children in one super-step |
| **Subgraphs** | Supported; inherits parent checkpointer automatically | **Limited / Internal Only** | Allowed inside a single worker for clean graph decomposition; never crosses bot boundaries |
| **Retry & Timeout policies** | Native `RetryPolicy` (exponential backoff + jitter) & `TimeoutPolicy` per node | **Yes** | Applied to LLM call nodes and transient MCP/A2A network calls |
| **Cancellation** | Async task cancellation (`asyncio.CancelledError`) | **Yes (with caveat)** | **Limitation:** Checkpoints commit at discrete super-step boundaries; mid-node token streams or side effects are uncommitted on cancel and must be handled explicitly |
| **Crash / restart recovery** | Resume from last committed checkpoint per `thread_id` | **Partial (Safe only for idempotent steps)** | **Limitation:** Cannot auto-resume an in-flight non-idempotent HTTP/MCP call; requires explicit recovery policy (see [control-plane-design.md](./control-plane-design.md)) |

### 2.2 Minimum LangGraph Abstraction per Bot
- **Standard Specialist Bot:** `create_agent(model, tools, system_prompt, checkpointer, middleware=[permission_guard, usage_tracker, hitl_guard])` — ~40 lines of glue, zero custom ReAct loop.
- **Master Bot:** 4-node `StateGraph` (`fetch_live_roster → plan_or_respond → parallel_a2a_delegate (via Send) → synthesize_reply`) — deterministic routing visibility, explicit 4-state offline/unconfigured handling, zero risk of Master inventing non-existent tools.

---

## 3. Deep Agents Evaluation (`deepagents 0.7.45`)

### 3.1 Architecture & Capabilities (`[Verified]`)
Deep Agents (`create_deep_agent`) is a high-level agent harness that compiles down to a standard LangGraph `CompiledStateGraph` with an opinionated middleware stack:
- **Planning:** `write_todos` task decomposition tool.
- **Virtual Filesystem & Context Offloading:** `FilesystemMiddleware` (`ls`, `read_file`, `write_file`, `edit_file`, `glob`, `grep`) backed by pluggable `BackendProtocol` implementations:
  - `StateBackend` (default — virtual files stored inside LangGraph thread state; zero host disk access).
  - `FilesystemBackend` (host directory access — **high security risk if unconstrained**).
  - LangGraph `Store` backend (cross-thread persistence).
  - Remote Sandbox backends (Modal, Daytona, E2B, etc. — exposes `execute` shell tool).
- **Subagents:** `SubAgentMiddleware` exposes a `task` tool to spawn isolated context windows for subtasks, injecting a default general-purpose subagent automatically.
- **Skills & Memory:** `SkillsMiddleware` (progressive disclosure of Markdown skills) and `/memories/` store conventions.
- **HITL & Checkpointing:** Native `interrupt_on={"tool_name": True}` and standard LangGraph `checkpointer` support.

### 3.2 Value vs Risk Analysis for Butler v2

| Deep Agents Feature | Real Value in Butler? | Risk / Complexity | Policy in Butler v2 |
|---|---|---|---|
| **Planning (`write_todos`) & Context Compaction** | **High** for multi-step research, multi-document analysis, complex troubleshooting | Unnecessary token overhead for 1-turn Home/Mail queries | Enable **only** on `deep_agent` bots (e.g., Research Bot) |
| **Virtual `StateBackend` scratchpad** | **High** for offloading large web scrapes / tool payloads without context rot | Safe (in-memory/checkpointed, no host FS) | **Mandatory default** for any `deep_agent` bot |
| **`FilesystemBackend` (host disk)** | Rarely needed (MCP handles explicit file access cleanly) | **High risk** of cross-bot secret/state traversal inside shared container | **Denied by default.** Only allowed with explicit jailed root dir & dedicated UID |
| **Shell `execute` tool** | Only for explicitly sandboxed coding/ops tasks | **Critical risk** inside multi-process single container | **Denied by default.** Never enabled on Home, Gmail, Calendar, or Master |
| **Built-in Subagent (`task` tool)** | Useful *internally* for Research Bot context isolation | **Architectural risk** if confused with Butler bots or if Core middleware resists naive disabling (`ValueError` when removing core middleware directly) | **Strictly internal to the worker.** Never receives `mesh-hub` delegation tools. Disabled where unneeded via `subagents=[]` + profile config (requires Phase 0 POC verification) |
| **Deep Agents `/memories/`** | Overlaps with Butler's `memory-agent` | Creates fragmented, invisible memory silos | **Disabled / not used for persistent memory.** Deep Agents scratchpad is thread-scoped working memory only (see [memory-architecture.md](./memory-architecture.md)) |

### 3.3 Verdict on Deep Agents
**Use selectively, never globally.** Deep Agents compiles to a `CompiledStateGraph`, so Butler's reusable `bot-worker` can support it cleanly as an opt-in `runtime_type="deep_agent"` adapter without duplicating A2A, MCP, or checkpoint plumbing. Making every bot a Deep Agent would add prompt overhead (~2–4k extra system/tool tokens per turn `[Estimate — requires POC]`), unintended filesystem/subagent tools, and higher attack surface on simple bots like `home-bot` or `gmail-bot`.

---

## 4. Runtime Selection by Integration & Agent Category (Final Recommendation)

Under the **One Connected Integration Instance = One Dedicated Specialist Agent** model, the Agent Provisioning Service selects the simplest suitable runtime based on discovered capability manifest complexity rather than defaulting every integration to Deep Agents. One reusable `bot-worker` hosts all three LangGraph-compatible adapters (each compiling to a `CompiledStateGraph`), while deterministic integrations run outside LLM workers entirely:

| Integration / Agent Category | Recommended Runtime | Hosted Inside `bot-worker`? | Justification |
|---|---|---|---|
| **Master Agent** (`master`) | `master_graph` (Custom LangGraph `StateGraph`) | Yes | Explicit 4-state lookup (`online`/`offline`/`unconfigured`/`detached`), `Send` parallel A2A fan-out, structured provisioning proposals, zero Deep Agents overhead |
| **Calendar Agent** (Google Calendar / CalDAV) | `langgraph_agent` (`langchain.agents.create_agent`) | Yes | Simple 1–2 tool CRUD/availability lookups; Deep Agents planning/scratchpad adds pure latency and token waste |
| **Home Assistant Agent** (`home-main`) | `langgraph_agent` (default) · *optional `deep_agent` opt-in for heavy automation debugging* | Yes | 95% of home queries are fast state reads or device calls (1–2 steps); `langgraph_agent` keeps voice/Telegram latency crisp |
| **Gmail / Email Agent** (`gmail-personal`, `gmail-work`) | `langgraph_agent` (default) · *optional `deep_agent` opt-in for deep multi-thread inbox research* | Yes | Standard triage, search, and draft creation need 1–3 tool calls; keeping default on `langgraph_agent` minimizes attack surface in the `untrusted_input` zone |
| **Read-Only Monitoring / Simple REST API Agent** | `langgraph_agent` (lightweight) | Yes | Bounded schema queries (`GET` endpoints); low token budget, fast local/mini model |
| **Memory Agent** (`memory-agent`) | `memory_graph` (LangGraph `StateGraph` + deterministic engines; optional `deep_agent` synthesis in Phase M4) | Yes (First-class system worker) | Owns embedded LadybugDB (structured/bi-temporal SoT), Markdown (narrative SoT), derived Chroma `1.5.x` index, and `ops/{memory_meta,memory_queue,memory_audit}.db` ([memory-agent/README.md](./memory-agent/README.md)) |
| **Complex Research / Multi-Doc Notion / Multi-Repo GitHub Agent** | `deep_agent` (`create_deep_agent`, opt-in) | Yes | Genuine multi-step decomposition (`write_todos`), large payload offloading (`StateBackend`), and context compaction across long horizons |
| **Pure-Purpose Zero-Integration Bot** (e.g., summarizer, translator) | `langgraph_agent` (0 MCPs) | Yes | Simple prompt-driven specialist with zero external credentials |
| **Messaging Channels & Event Sources** (Telegram, WhatsApp, MQTT, Webhooks) | Deterministic Python service (`telegram-adapter`, `event-bridge`) | **No** | 0 LLM tokens, <50ms acks, deterministic debounce & quiet hours (unless user explicitly opts into an AI channel persona) |
| **Deterministic Utilities** (`json-to-md-table`, converters) | Sandboxed JS (`function` via `helpers-mcp`) | **No** | ~5ms, 0 LLM tokens, stateless, safely shared with Master & Children |

> [!IMPORTANT]
> **Provisioning Service Rule:** Unless an integration manifest explicitly involves open-ended multi-step research/synthesis (or the user explicitly opts in during Step 6 review), the Agent Provisioning Service **always defaults to `langgraph_agent`**. Deep Agents is strictly opt-in and locked to `StateBackend` with zero Mesh Hub bypass.

---

## 5. LiteLLM vs LangChain Model Integration

### 5.1 Compatibility Investigation (`[Verified]`)

| Criterion | Option 1: `ChatLiteLLM` (`langchain-litellm 0.12.0`) | Option 2: Native LangChain `init_chat_model` | Option 3: Custom Model Adapter |
|---|---|---|---|
| **LangGraph & Deep Agents alignment** | Wrapper layer; Deep Agents defaults to `init_chat_model("provider:model")` | **First-class native standard** for both LangGraph and Deep Agents | High maintenance; re-implements `BaseChatModel` |
| **Tool calling** | Good for major models; occasional nested schema translation quirks across providers | **Native provider schemas** via `langchain-openai`, `langchain-anthropic`, `langchain-google-genai`, `langchain-ollama` | Fragile across provider updates |
| **Structured output (`.with_structured_output`)** | Depends on LiteLLM JSON/schema translation; edge cases on smaller models | **Native model-profile awareness** (uses provider strict JSON mode or tool fallback automatically) | Must maintain per-provider |
| **Async streaming (`astream`) & token usage** | **Known issue (`[Verified]`):** `ChatLiteLLM.astream()` drops `usage_metadata`/`token_usage` on several non-OpenAI providers; `ChatLiteLLMRouter` masks underlying model names breaking cost attribution | **Native `usage_metadata` streaming** + `astream_events` reasoning/tool chunks | Custom work |
| **Local models (oMLX / vLLM / llama.cpp / LM Studio / Ollama) & OpenRouter** | Supported natively | **Supported cleanly:** `langchain-openai` with custom `base_url` (`stream_usage=True`) for remote Apple Silicon **oMLX**, vLLM, llama.cpp, LM Studio, OpenRouter, and external LiteLLM Proxy; optional `langchain-ollama` | Custom work |
| **Retries & fallbacks** | Built-in via LiteLLM Router (adds global mutable state pitfalls in async code) | Native LangGraph `RetryPolicy` + LangChain `.with_fallbacks([...])` (scoped per call, async-safe) | Custom work |
| **Dependency weight** | Pulls full `litellm` SDK + transitive provider/tokenizers (~100+ MB installed `[Estimate — requires POC]`) | Modular: install only needed provider packages (`langchain-openai`, `langchain-anthropic`, `langchain-google-genai`, `langchain-ollama`) | Minimal, high dev cost |

### 5.2 Canonical Decision (Zero Competing Model Systems + Per-Agent LLM Selection)
- **Adopt Option 2: LangChain `init_chat_model` as the single canonical model invocation path** across all `bot-worker` instances (Master, LangGraph specialists, and Phase 1+ Deep Agents).
- **Reusable `llm_endpoints` + Per-Agent Selection:** `registry.db` stores configured LLM servers once in `llm_endpoints` (e.g., `omlx-mini` pointing to remote Mac mini 16 GB oMLX `http://<mac-mini>:8000/v1`, plus optional cloud providers like Anthropic, OpenAI, Gemini, or OpenRouter) with independent `is_default_master` and `is_default_specialist` flags and live `GET /v1/models` discovery. Each agent (`master` and every specialist) binds its own `llm_endpoint_id` + `model_name` + `model_params_json` in `agent_runtime_configs`, allowing `master` to upgrade to a frontier cloud LLM later while child bots stay on local oMLX.
- **`openai_compatible` Local Server Rules (oMLX / vLLM / llama.cpp):** Mapped in `ModelFactory` to `langchain-openai` (`ChatOpenAI`) with **`stream_usage=True`** (`stream_options={"include_usage": True}` so streaming emits `usage_metadata`) and grammar-constrained `.with_structured_output(Schema, method="json_schema")` for `RoutingPlan` and `ProposedAgentConfig`.
- **Token, Latency & Cost Tracking:** Captured consistently via an async `BaseCallbackHandler` reading `AIMessage.usage_metadata` (`input_tokens`, `output_tokens`, `total_tokens`), TTFT, and tok/s + a local JSON pricing table (`$0.00` for local oMLX; cloud rates when cloud endpoints are selected) stored in per-bot `sessions.db` and summarized to `audit_logs.db`.
- **LiteLLM role:** **Not** imported as an in-process SDK (`ChatLiteLLM` rejected). Users who run a standalone **LiteLLM Proxy** add it as an `openai_compatible` row in `llm_endpoints`.

---

## 6. Dependency & Resource Overhead Analysis

> [!IMPORTANT]
> Figures below explicitly separate **`[Verified]`** architecture facts from **`[Estimate — requires POC]`** numbers. No synthetic benchmarks are claimed as measured.

| Metric | Estimate / Reality | Status | Mitigation / POC Plan |
|---|---|---|---|
| **Dependency footprint** | Phase 0 core (`langgraph` + `langchain` + `langchain-openai` + `mcp` + `a2a-sdk` + `fastapi`) ≈ 180–300 MB venv; cloud provider adapters (`langchain-anthropic`, `langchain-google-genai`) and `deepagents` kept as optional extras (`pip install .[cloud,deepagents]`) | `[Estimate — requires POC]` | Phase 0 ships only `langchain-openai` (covers oMLX + OpenAI-compatible servers); zero LLM weight RAM on Butler host because oMLX runs on dedicated LAN Mac mini |
| **Worker startup time** | Python interpreter + FastAPI + LangGraph + MCP stdio spawn ≈ 1.0–2.5s cold start per worker | `[Estimate — requires POC]` | Keep Master + Memory warm; support optional lazy-spawn / idle-reap for rarely used child bots in Phase 2+ |
| **Idle RSS memory per worker process** | Python + LangChain/LangGraph + FastAPI + `a2a-sdk` ≈ 90–160 MB RSS per running worker (higher than a bare HTTP client, lower than separate Docker containers) | `[Estimate — requires POC]` | **Dormant blueprints = 0 MB** (`unconfigured` bots never spawn); 4–6 active bots ≈ 450–950 MB total RAM — verify in Phase 0 POC #1 |
| **Active execution memory** | +20–80 MB transient spike during large context or Deep Agents `StateBackend` scratchpad | `[Estimate — requires POC]` | Enforce per-process memory limits (`RLIMIT_AS` / cgroup) and context compaction thresholds |
| **Process count** | `1` Control/Mesh Hub + `1` Launcher + `1` Event Bridge + `N` active LLM workers (typically 3–6) + stdio MCP children | `[Verified structure]` | Deterministic helpers & channels share Mesh Hub process — zero process explosion |
| **Checkpoint DB growth** | `AsyncSqliteSaver` stores serialized state per super-step; long threads with large tool outputs grow rapidly | `[Verified behavior]` | Isolate per bot (`data/bots/<id>/checkpoints.db`) + TTL/pruning job (e.g., prune checkpoints >30 days while keeping compact `sessions.db` summaries) |
| **Upgrade & maintenance burden** | LangChain/LangGraph/Deep Agents iterate fast (`deepagents` still `0.7.x` pre-1.0); `a2a-sdk 1.x` stabilized on Protobuf | `[Verified]` | Pin exact lockfile (`uv.lock`), isolate all framework imports behind the thin `RuntimeAdapter` interface in `bot-worker` |

### Required Validation POCs (Defined in [implementation-roadmap.md](./implementation-roadmap.md#2-phase-0-validation-experiments-pocs))
1. **POC-1 (Memory & Startup — Phase 0):** Measure actual cold start and idle/active RSS of 1 Master + 3 Child `bot-worker` processes (`master_graph` + `langgraph_agent`) on target hardware.
2. **POC-3 (oMLX Streaming Usage, `json_schema` & Tool Calling — Phase 0):** Verify `init_chat_model` (`langchain-openai` with `stream_usage=True`) against remote Mac mini oMLX emits `usage_metadata`, executes MCP tool calls, and enforces `.with_structured_output(..., method="json_schema")`.
3. **POC-4 (A2A v1.4 Cancellation & Checkpoint Resume — Phase 0):** Measure behavior of `a2a-sdk 1.4.0` cancel + `AsyncSqliteSaver` resume after `SIGKILL`.
4. **POC-2 (Deep Agents Lockdown — Deferred to Phase 1 Entry Gate):** Verify exact API in `deepagents 0.7.45` to disable default general-purpose subagent and lock `FilesystemMiddleware` to `StateBackend` before enabling `deep_agent` in Phase 1.

---

## 7. Final Framework Decision

1. **Adopt LangGraph (`1.2.25`) + LangChain `create_agent` as the primary agent execution runtime** — eliminates a custom ReAct engine while keeping standard bots lean.
2. **Adopt Deep Agents (`0.7.45`) strictly as an opt-in `deep_agent` adapter** for high-complexity, multi-step specialists (Research Bot) starting in Phase 1, with locked-down `StateBackend` and zero Mesh Hub bypass.
3. **Retain a minimal ~250–350 LOC `bot-worker` wrapper** solely for Butler-specific invariants (A2A `AgentExecutor` bridge, MCP lifecycle + tool permission wrapper, per-bot session/cost logging, and uniform `RuntimeAdapter` dispatch) — **not** a custom agent execution loop.
4. **Standardize on LangChain `init_chat_model`**, rejecting in-process `ChatLiteLLM` to avoid dual model stacks and async usage bugs.
