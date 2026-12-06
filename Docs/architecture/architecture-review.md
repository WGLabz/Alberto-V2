# Butler v2 — Architecture Review & Executive Assessment

**Status:** **Architecture Frozen for Phase 0** (Phase-0 decisions approved in [open-decisions.md](./open-decisions.md))
**Scope:** Independent architecture validation, framework evaluation, security threat modeling, and phased roadmap for Butler v2 (clean-slate successor to Alberto v1).
**Authoritative Document Index (15 Documents):**
- [integration-agent-architecture.md](./integration-agent-architecture.md) — Core 1-Integration-Instance = 1-Specialist-Agent principle, lifecycle & 15 Q&As
- [agent-provisioning-design.md](./agent-provisioning-design.md) — Agent Provisioning Service, MCP/OpenAPI discovery, Capability Manifests & drift workflow
- [prompt-management-design.md](./prompt-management-design.md) — 3-layer prompt ownership, precedence, versioning & non-destructive regeneration
- [integration-security-design.md](./integration-security-design.md) — Integration credential vault, MCP & `http-tool-proxy` boundaries, HITL & injection defense
- [framework-evaluation.md](./framework-evaluation.md) — LangGraph, Deep Agents, LiteLLM vs native LangChain, runtime selection & overhead
- [system-architecture.md](./system-architecture.md) — System topology, deployment, sequence diagrams, channels & 2D Village frontend
- [bot-worker-design.md](./bot-worker-design.md) — Reusable Bot Worker runtime, adapters, MCP lifecycle, sessions & checkpoints
- [a2a-mesh-design.md](./a2a-mesh-design.md) — A2A v1.0 protocol compliance, Mesh Hub, discovery, routing & hop enforcement
- [security-threat-model.md](./security-threat-model.md) — Threat model, trust boundaries, OS/process isolation & residual risks
- [control-plane-design.md](./control-plane-design.md) — `control.db` SQL DDL (14 tables incl. `llm_endpoints`, 1:1 integration-agent index), secrets & worker lifecycle
- [memory-architecture.md](./memory-architecture.md) — Memory taxonomy, Markdown + FTS5 baseline, staged Vector/Graph criteria
- [implementation-roadmap.md](./implementation-roadmap.md) — Phased delivery (Phase 0–4), POC experiments, acceptance & test strategy
- [architecture-decisions.md](./architecture-decisions.md) — Formal Architecture Decision Records (ADR-001 through ADR-016)
- [open-decisions.md](./open-decisions.md) — Unresolved decisions requiring explicit approval before freeze

---

## 1. Executive Assessment

Alberto v1 grew to ~83k LOC (34 API routers, 53 services, 17 frontend screens, 24 Alembic migrations, 3 overlapping memory engines) largely because it forked a multi-tenant enterprise workflow platform (Forge) and coupled chat, workflows, memory, auth/RBAC, and tool execution inside one shared ORM and runtime.

The proposed Butler v2 direction — **strict Master–Child star topology, isolated per-bot processes in a single deployment, DB-driven control plane, MCP for integrations, A2A v1.0 for inter-agent delegation, and deterministic automation outside LLM reasoning** — is fundamentally sound.

However, independent architectural review identified **six significant gaps and over-engineering risks** in the initial Butler v2 draft that must be corrected before freezing the architecture:

1. **Custom ReAct loop vs LangGraph:** Building a custom 60-line ReAct loop duplicates mature execution primitives (`StateGraph`, `create_agent`, `RetryPolicy`, `interrupt()`, `AsyncSqliteSaver`, `Send` parallel fan-out) already provided by LangGraph (`1.2.25`). **Correction:** Standardize on LangGraph for LLM bots, with selective opt-in to Deep Agents (`0.7.45`) only for genuinely long-horizon, multi-step specialists (e.g., Research Bot).
2. **LiteLLM SDK friction with LangGraph & Deep Agents:** Using `ChatLiteLLM` (`langchain-litellm`) introduces a double translation layer, known async streaming `usage_metadata` drops, and router model-name masking, while Deep Agents and LangGraph natively target LangChain's `init_chat_model`. **Correction:** Standardize on one canonical model path — LangChain's `init_chat_model` with official provider adapters (`langchain-openai`, `langchain-anthropic`, `langchain-google-genai`, `langchain-ollama`) plus OpenAI-compatible `base_url` support (which also cleanly supports an optional external LiteLLM Proxy without dual SDKs).
3. **Premature 3-engine memory (Markdown + Vector + Graph on Day 1):** Shipping Vector and Knowledge Graph in Phase 0–1 repeats Alberto v1's complexity trap. **Correction:** Phase 0–1 uses **Markdown `.md` source-of-truth + SQLite FTS5** only. Vector search (`sqlite-vec` + local embeddings) is deferred to Phase 4 when FTS5 recall demonstrably falls short; Knowledge Graph is gated on proven multi-hop entity queries.
4. **Overstated process isolation in a single container:** Separate `.env` files and loopback bearer tokens do **not** constitute complete OS isolation inside a shared container if a bot can execute shell commands or read sibling files under the same UID. **Correction:** Enforce distinct OS service UIDs/file permissions (`0600` on `control.db` and `master.key`), disable shell/host-filesystem tools by default, restrict Deep Agents to `StateBackend` (in-memory/checkpointed virtual scratchpad), and explicitly document residual shared-kernel risks.
5. **A2A protocol overhead on deterministic functions & channels:** Wrapping pure 5ms JS functions or thin Telegram relays as full A2A servers adds needless protocol ceremony. **Correction:** Use official `a2a-sdk` (`1.4.0`) strictly for independently running agents (`Master ↔ Child` and remote A2A agents). Execute deterministic JS helpers directly via sandboxed calls / `helpers-mcp`, and keep messaging channels as thin non-LLM HTTP/WebSocket adapters.
6. **Deep Agents default permissions & subagents:** Deep Agents automatically attaches `FilesystemMiddleware` and a general-purpose subagent (`task` tool). **Correction:** Treat Deep Agents as an explicit per-bot opt-in, enforce `StateBackend` (no host disk), forbid shell `execute` unless explicitly sandboxed, and guarantee at the tool-binding and network-token layers that internal Deep Agents subagents can **never** call `mesh-hub` delegation endpoints or sibling bots.

---

## 2. Final Recommended Architecture (Summary)

- **Topology:** Strict bidirectional star (`User → Master → Mesh Hub → Child` and `Child → Mesh Hub → Master` with `max_hops=1` and trust tagging). Zero `Child → Child` communication. Direct `User → Child` chat supported via Mesh Hub proxy.
- **Orchestration Runtime:**
  - **Master:** Lightweight custom LangGraph `StateGraph` (explicit routing, `Send` parallel fan-out, `RetryPolicy`, no external credentials).
  - **Standard Specialist Bots** (`home-bot`, `gmail-bot`, `calendar-bot`, `ops-bot`, `memory-bot`, custom pure-purpose bots): Lightweight LangGraph via `langchain.agents.create_agent` (compiled on LangGraph runtime, composable middleware, `AsyncSqliteSaver`).
  - **Complex Multi-Step Specialists** (`research-bot`, opt-in only): `deepagents` (`create_deep_agent`) restricted to `StateBackend` and scoped MCP tools.
  - **Deterministic Services** (Event Bridge, Channels, JS Helpers, simple alerts): Pure Python / zero-permission JS sandbox (zero LLM, zero LangGraph).
- **Model Abstraction & Per-Bot LLM Selection:** Single canonical path via LangChain `init_chat_model` backed by reusable `llm_endpoints` in `control.db` — defaulting in Phase 0 to a dedicated LAN Apple Silicon Mac mini (16 GB) running **oMLX** (`openai_compatible`, `stream_usage=True`), while allowing `master` or any individual specialist bot to independently select cloud or alternate local models later (see [framework-evaluation.md](./framework-evaluation.md#5-litellm-vs-langchain-model-integration)).
- **Protocols:** Official `a2a-sdk` (`1.4.0`, A2A v1.0) for inter-agent delegation; official `mcp` (`2.3.0`) for all external integrations and shared deterministic helpers; FastAPI HTTP/SSE/WebSocket for Control API, Channels, and 2D Village telemetry.
- **Integration-Driven Provisioning & Metadata-Driven Routing:** **One connected integration instance = one dedicated specialist agent** (DB-enforced 1:1 primary mapping; supports multiple accounts like Personal Gmail + Work Gmail). Managed by the Control Plane **Agent Provisioning Service** (`Connect → Discover MCP/OpenAPI → Immutable Capability Manifest → Master Proposes → Platform Validates → User Reviews & Activates`), with a 3-layer prompt hierarchy and trusted `http-tool-proxy` / scoped MCP execution boundaries. Master routes via lightweight structured metadata (`category`, `tags`, `capabilities`, `description`, `integration_type`, `integration_instance_id`, `status`) through `discover_agents(...)` — **never** loading specialists' full tool schemas and **never** using a vector DB router in MVP. Routing metadata is strictly separated from execution permissions, and every routing decision is logged with selection rationale.
- **Persistence Separation:**
  1. `data/control.db` — Control Plane SQLite (14 tables separating integrations, `llm_endpoints`, manifests/tools, agents, prompt versions, runtime configs, tool permissions, approvals & audit; owned solely by Control Plane; bots never connect).
  2. `data/bots/<id>/checkpoints.db` — Per-bot LangGraph `AsyncSqliteSaver` execution checkpoints.
  3. `data/bots/<id>/sessions.db` — Per-bot application session metadata & token/cost ledger.
  4. `data/memory/` — Owned solely by `memory-bot` / `memory-mcp` (`.md` source of truth + SQLite FTS5 index).
- **Frontend:** Thin Vite + React client with a lightweight 2D SVG/CSS Bot Village driven by a single WebSocket stream from `mesh-hub`.

---

## 3. Original Assumptions: Retained, Changed, and Rejected

| Original Proposal Element | Verdict | Rationale & Authoritative Reference |
|---|---|---|
| Strict Master–Child Star Topology (zero Child-to-Child) | **Retained & Hardened** | Enforced via Mesh Hub proxy, per-worker ephemeral tokens, distinct OS UIDs, and tool-binding boundaries ([a2a-mesh-design.md](./a2a-mesh-design.md), [security-threat-model.md](./security-threat-model.md)). |
| No Hermes Agent / No Forge / No CrewAI / No AutoGen | **Retained** | Avoids inherited monolith bloat and upstream divergence ([framework-evaluation.md](./framework-evaluation.md)). |
| Single deployment, multiple isolated Python worker processes (no container per bot) | **Retained (with caveats)** | Practical for personal home server RAM; residual shared-kernel risk explicitly documented and mitigated via UID separation & shell prohibition ([security-threat-model.md](./security-threat-model.md)). |
| Custom ~60-line ReAct loop | **Changed → LangGraph** | Replaced with `langchain.agents.create_agent` / `StateGraph` on LangGraph (`1.2.25`) for mature checkpointing, `interrupt()`, retries, and streaming ([framework-evaluation.md](./framework-evaluation.md)). |
| Selective Deep Agents for complex multi-step bots | **Adopted (Opt-In Only)** | Used only for Research / long-horizon specialists; disabled by default for Master, Home, Mail, Ops, and Memory bots ([framework-evaluation.md](./framework-evaluation.md)). |
| `litellm` SDK as primary worker model client | **Changed → Native LangChain `init_chat_model`** | Eliminates dual translation layer and async streaming `usage_metadata` drops; external LiteLLM Proxy remains supported via OpenAI-compatible `base_url` ([framework-evaluation.md](./framework-evaluation.md)). |
| A2A v1.0 for Bot ↔ Bot + MCP for Bot ↔ Tools | **Retained & Scoped** | Official `a2a-sdk` (`1.4.0`) used for agent-to-agent only; deterministic JS helpers and channels skip A2A ceremony ([a2a-mesh-design.md](./a2a-mesh-design.md)). |
| `control.db` for bot definitions & encrypted secrets | **Retained & Evolved** | Clean 14-table relational model separating `integration_instances`, `llm_endpoints`, `integration_manifests`/`integration_tools`, `agents` (DB-enforced 1:1), 3-layer `agent_prompt_versions`, `agent_runtime_configs`, and `agent_tool_permissions` ([control-plane-design.md](./control-plane-design.md)). |
| Markdown + Vector + Knowledge Graph in Phase 0–1 | **Changed → Staged** | Phase 0–1 ships Markdown + SQLite FTS5 only; Vector deferred to Phase 4; Graph gated on proven multi-hop need ([memory-architecture.md](./memory-architecture.md)). |
| Dormant built-in blueprints (`unconfigured` = 0 RAM) | **Retained** | Clean 4-state routing (`online` / `offline` / `unconfigured` / `missing`) with zero idle cost ([a2a-mesh-design.md](./a2a-mesh-design.md)). |
| 2D SVG/CSS Bot Village Console (Vite + React) | **Retained** | Thin client over `mesh-hub` WebSocket; zero frontend ownership of permissions or execution state ([system-architecture.md](./system-architecture.md)). |
| Single-process in-memory global secrets / `.env`-only isolation | **Rejected** | Insufficient against compromised workers; replaced with MultiFernet-encrypted `integration_credentials`, `0600` permissions, per-bot OS UIDs, and default-deny shell/filesystem ([security-threat-model.md](./security-threat-model.md)). |
| Conflating LangGraph checkpoints with application sessions/audit logs | **Rejected** | Separated into `checkpoints.db` (graph state), `sessions.db` (chat/cost ledger), and `control.db` (`activity_log`) ([control-plane-design.md](./control-plane-design.md)). |

---

## 4. Technical Corrections Required Before Phase 0

1. **Deprecation update:** Do **not** use `langgraph.prebuilt.create_react_agent` (deprecated in LangChain/LangGraph v1.x). Use `langchain.agents.create_agent` for standard specialist bots and `langgraph.graph.StateGraph` for Master.
2. **A2A v1.0 SDK data model:** `a2a-sdk` v1.x (`1.4.0`) migrated from Pydantic models to **Protobuf-first (ProtoJSON)** types and Starlette/FastAPI route factories (`DefaultRequestHandler`, `AgentExecutor`, `EventQueue`). Do not write custom v0.3 Pydantic shims.
3. **Checkpoint vs side-effect recovery:** Restarting a crashed worker resumes from the last committed LangGraph super-step, **not** mid-LLM-stream or mid-MCP-tool-execution. Non-idempotent MCP tools (e.g., unlock door, send email) must use idempotency keys or HITL `interrupt()` gates before side effects.
4. **Phase 0 POC gates:** Before writing production Phase 1 code, execute the 3 Phase 0 validation experiments defined in [implementation-roadmap.md](./implementation-roadmap.md#2-phase-0-validation-experiments-pocs) (idle RSS per worker, remote oMLX `stream_usage=True` + `json_schema` + MCP tool-call check, and `a2a-sdk` v1.4 streaming cancellation + `AsyncSqliteSaver` crash/resume test; `POC-2` Deep Agents lockdown runs at Phase 1 entry).

---

## 5. Freeze Readiness Verdict

**Status:** **FROZEN FOR PHASE 0 EXECUTION.** All 4 Phase-0-blocking decisions in [open-decisions.md](./open-decisions.md) are resolved (Windows dev / Linux Docker prod, remote Mac mini 16 GB oMLX via `llm_endpoints` with per-agent LLM selection, `Alberto V2` workspace root, and Deep Agents deferred to Phase 1+).
