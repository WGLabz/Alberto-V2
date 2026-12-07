# Phase 0 Tracker — Working Core Spine & Mobile-Ready `/api/v1`

**Goal:** Deliver a working, tested end-to-end spine (`User -> /api/v1 -> Mesh Hub -> Master -> Tasks Agent -> tasks-mcp`) backed by the 6 domain-split Control SQLite DBs, remote Mac mini 16 GB **oMLX** inference, and mobile-ready `/api/v1` auth/SSE primitives — zero UI required yet.
**Spec References:** [implementation-roadmap.md](../architecture/implementation-roadmap.md) · [control-plane-design.md](../architecture/control-plane-design.md) · [api-v1-design.md](../architecture/api-v1-design.md)

---

## 0.1 Environment & Validation POCs (`scripts/pocs/`)
- [x] **`P0-01` Dev Toolchain & Package Bootstrap:** Install `uv` (on existing Python `3.13.14`), wire `./butler.sh setup` (Git Bash on Windows / bash on Linux), create `backend/.venv`, add package `__init__.py` files under `backend/src/alberto/`, install core deps (`-e .` + `requirements-dev.txt`), and verify `ruff` & `pytest`.
- [x] **`P0-02` `POC-1` Worker Footprint:** Spawn `1` Master + `3` Specialist `bot-worker` processes; verify cold start `<= 3s` and idle RSS `<= 180 MB`/worker.
- [x] **`P0-03` `POC-3` Remote oMLX Contract:** Populate root `.env` with real Mac mini 16 GB oMLX IP/key/model; validate `langchain-openai` (`stream_usage=True`) against `/v1/chat/completions` & `/v1/models` for `usage_metadata`, MCP tool calls, and `.with_structured_output(..., method="json_schema")`.
- [x] **`P0-04` `POC-4` A2A Cancel & Checkpoint Recovery:** Verify `a2a-sdk 1.4.0` `tasks/cancel` and `AsyncSqliteSaver` state after `SIGKILL` during `interrupt()`.

## 0.2 Core Foundation & Domain-Split SQLite (`backend/src/alberto/core/`)
- [x] **`P0-05` Config & Cross-Platform File ACLs:** `ALBERTO_*` Pydantic settings loader (reading shared root `.env`) + `0600`/`0700` Linux permission helper with Windows dev shim + ULID/logging helpers.
- [x] **`P0-06` SQLite Runner & Initial Migrations:** WAL connection factory + `PRAGMA user_version` runner + `0001_initial.sql` across all 6 Control DBs (`registry.db` [9 tables], `vault.db`, `auth.db`, `automation.db`, `runtime_state.db`, `audit_logs.db`) and per-bot `sessions.db`.
- [x] **`P0-07` MultiFernet Credential Vault (`vault.db`):** `master.key` generation, encrypt/decrypt scoped by `(owner_type, owner_id)`, zero-downtime key rotation, and log secret-redaction filter.

## 0.3 Reusable Bot Worker & Productivity MCP (`backend/src/alberto/worker/`, `backend/mcps/tasks-mcp/`)
- [x] **`P0-08` Self-Contained `tasks-mcp` Server:** Local `stdio` MCP server exposing `read` (`list_tasks`, `search_notes`), `write` (`create_task`, `update_task`), and `destructive` (`delete_task`) tools for Phase 0 E2E testing.
- [x] **`P0-09` Canonical `ModelFactory` & Usage Ledger:** Per-agent `llm_endpoints` resolution (`openai_compatible` -> `ChatOpenAI(stream_usage=True)`), retry/fallback wrapper, and TTFT/tok-s/token recording in `sessions.db`.
- [x] **`P0-10` `MCPClientManager` & Deterministic Tool Guard:** Connect `stdio`/HTTP MCPs, **alphabetical tool sorting** (for oMLX KV-cache prefix stability), `agent_tool_permissions` allowlist filter, and `requires_approval` `interrupt()` gate.
- [x] **`P0-11` Runtime Adapters (`master_graph` & `langgraph_agent`) + A2A Server:** 4-node metadata-driven `master_graph` (`RoutingPlan` `json_schema`, bounded `Send` fan-out `max_parallel_delegations=2`), `create_agent` specialist wrapper, and loopback `a2a-sdk` server (`127.0.0.1:8100-8199`).

## 0.4 Agent Provisioning & Process Launcher (`provisioning/`, `launcher/`)
- [x] **`P0-12` Agent Provisioning Service (MVP):** MCP `tools/list` discovery -> immutable `integration_manifests` + `integration_tools` -> Master `ProposedAgentConfig` proposal (with deterministic template fallback) -> security-floor validation -> 3-layer byte-static prompt assembly.
- [ ] **`P0-13` Process Launcher & Supervisor:** Port pool allocation, ephemeral 256-bit `WORKER_BEARER_TOKEN` & `HUB_TOKEN`, scoped `subprocess` env injection, single-agent hot-reload, and exponential crash backoff (`runtime_state.db`).

## 0.5 Mesh Hub & Mobile-Ready `/api/v1` (`backend/src/alberto/hub/`)
- [ ] **`P0-14` Internal A2A Hub & Master Registry MCP:** Worker registration, 45s heartbeat monitor, 4-state routing (`online`/`offline`/`unconfigured`/`detached`), `max_hops=1` star enforcement, and Master-only `/internal/mcp/master` (`discover_agents`, `ask_bot`).
- [ ] **`P0-15` Single-Owner `.env` Auth & 1-Scan Flutter QR Pairing (`auth.db`):** Constant-time `.env` owner login (`POST /api/v1/auth/login`, zero user creation), token refresh, 60s QR `/api/v1/auth/pair/qr` & `claim`, revocable `client_sessions`, and 30s `ws-ticket`.
- [ ] **`P0-16` Shared `/api/v1` Core Endpoints:** `/api/v1/bootstrap`, `Idempotency-Key` middleware, disconnect-safe `/api/v1/chat/{agent_id}` SSE proxy (continues on mobile lock-screen drop), `?after_id=` message catch-up, `/api/v1/llm-endpoints/{id}/models` live oMLX discovery, `/api/v1/files`, `/api/v1/schedules` CRUD, and `/api/v1/openapi.json`.

## 0.6 Phase 0 Exit Gate (`tests/backend/` & `tests/integration/`)
- [ ] **`P0-17` E2E & Fault Acceptance Suite:** Onboarding `tasks-mcp` -> Master delegation -> direct 0-hop specialist SSE + detach resume -> offline graceful message -> disconnect cleanup -> `SIGKILL` checkpoint recovery.
- [ ] **`P0-18` Security Smoke Suite:** Specialist `403` on `/internal/mcp/master`, `401` on sibling worker ports, invalid QR/revoked `client_sessions` rejection, and `0` secrets in logs/`registry.db`.
