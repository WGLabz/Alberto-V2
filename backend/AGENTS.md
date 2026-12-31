---
description: Backend Python coding, reusability, SQLite, LLM, and security rules for Alberto v2.
---

# Backend Rules (`backend/`)

## 1. Reusability & Module Discipline
- Keep shared primitives in `src/alberto/core/` (settings, SQLite WAL runner, MultiFernet vault, SSRF HTTP transport, ULIDs, structured logging) — never duplicate DB, auth, or HTTP helpers across `hub/`, `provisioning/`, `worker/`, or `agents/`.
- Define all API DTOs, domain schemas, and LLM structured-output schemas once in **Pydantic v2** under `src/alberto/models/{api,domain,llm}/`.
- Keep all LLM bots on the single reusable `src/alberto/worker/` runtime shell (`A2A` server, `ModelFactory`, `MCPClientManager`, tool/HITL guard, `sessions.db`, `checkpoints.db`).

## 2. Database & Migrations
- **No SQLAlchemy, no Alembic.** Use `aiosqlite` + numbered `.sql` files in `backend/migrations/{control,bot,memory}/` tracked via `PRAGMA user_version`.
- **Strict `src/alberto/stores/` SQL Boundary:** Never call `open_sqlite()` or inline SQL in `api/`, `hub/`, `events/`, `provisioning/`, `launcher/`, `worker/`, or `core/vault.py`. All Control Plane & per-bot SQLite queries live exclusively in `src/alberto/stores/{registry,provisioning,auth,vault,automation,control,worker,harvest}.py` (owning `BEGIN IMMEDIATE` transactions, `CHECK`/FK invariants, and typed I/O). Only two exceptions exist: `core/db.py` (migration runner) and the self-contained Memory Agent module (`agents/bots/memory/`). Keep `src/alberto/models/` pure Pydantic (zero DB/IO).
- Never write cross-file SQLite `FOREIGN KEY REFERENCES` between separate `.db` files; enforce cross-DB IDs in service code.
- Never place secrets in `registry.db`, logs, prompts, or `sessions.db`; all encrypted credentials live exclusively in `data/control/vault.db`.

## 3. LLM, oMLX & MCP Standards
- Single canonical model path: LangChain `init_chat_model` (never `ChatLiteLLM`). Map `openai_compatible` -> `ChatOpenAI(stream_usage=True)`.
- Use `.with_structured_output(Schema, method="json_schema")` for `RoutingPlan`, `ProposedAgentConfig`, and `ExtractionBatch`.
- **KV-Cache Prefix Stability:** Keep assembled `[Layer 1 + Layer 2 + Layer 3]` system prompts byte-static across turns and sort MCP tools alphabetically by `tool_name` in `MCPClientManager` to maximize Mac mini oMLX RAM/SSD KV-cache hits.
- Cap parallel `Send` delegations (`ALBERTO_MAX_PARALLEL_DELEGATIONS=2` default) for 16 GB oMLX batching.

## 4. API & Tests
- Owner endpoints live under `src/alberto/api/v1/` (mobile-first: cursor pagination, `Idempotency-Key`, disconnect-safe SSE, uniform `{error: {code, message, retryable, request_id}}`). Internal adapter/hub endpoints live under `src/alberto/api/internal/`.
- Place all backend tests in `../tests/backend/{unit,protocol,security,fault}/`.
