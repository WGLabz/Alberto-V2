# Butler v2 — Architecture Decision Records (ADRs)

**Authoritative Scope:** Formal record of all frozen architectural decisions, context, considered alternatives, chosen decisions, and consequences.
**Related Documents:** [architecture-review.md](./architecture-review.md), [framework-evaluation.md](./framework-evaluation.md), [open-decisions.md](./open-decisions.md)

---

## ADR-001: Clean-Slate Architecture (No Fork of Alberto v1 / Forge / Hermes / CrewAI / AutoGen)
- **Context:** Alberto v1 (~83k LOC) inherited multi-tenant enterprise SaaS complexity from Forge. Forking another comprehensive platform (such as Hermes Agent) risks repeating upstream divergence and monolith coupling.
- **Alternatives:** (a) Refactor Alberto v1 in place; (b) Fork Hermes Agent; (c) Adopt CrewAI/AutoGen; (d) Build a clean-slate lightweight core on composable standard libraries.
- **Decision:** Clean-slate modular build using LangGraph, official `mcp` SDK, official `a2a-sdk`, and FastAPI. Keep Alberto v1 untouched as inspiration only.
- **Consequences:** Full ownership of a ~2–3k LOC control plane & worker runtime; zero inherited enterprise dead weight. Requires building our own thin launcher, Mesh Hub, and Console.

---

## ADR-002: Hybrid Agent Runtime — LangGraph Default, Deep Agents Opt-In Only
- **Context:** Need durable checkpointing, streaming, retries, and HITL without writing a custom ReAct loop or paying Deep Agents prompt/tool overhead on simple bots.
- **Alternatives:** (a) Custom ReAct loop; (b) Deep Agents for all bots; (c) LangGraph directly for all bots; (d) LangGraph default (`StateGraph` for Master, `langchain.agents.create_agent` for standard bots) + opt-in `deepagents` for complex multi-step bots.
- **Decision:** **Option (d).** All three modes compile to a standard LangGraph `CompiledStateGraph` inside one reusable `bot-worker` via `RuntimeAdapter`. Deterministic automation (Event Bridge, Channels, JS Helpers) stays completely outside LLM frameworks.
- **Consequences:** Eliminates custom ReAct maintenance while keeping simple bots fast and locked down. Deep Agents (`0.7.45`, pre-1.0) is isolated behind an optional adapter and explicitly restricted to `StateBackend`.
- **References:** [LangGraph Overview](https://docs.langchain.com/oss/python/langgraph/overview) · [Deep Agents Overview](https://docs.langchain.com/oss/python/deepagents/overview)

---

## ADR-003: Single Canonical Model Layer (`init_chat_model`) & Reusable `llm_endpoints` Per-Agent Selection
- **Context:** LangGraph and Deep Agents operate on LangChain `BaseChatModel`. Maintaining both LiteLLM SDK and LangChain provider SDKs creates configuration duplication and known async streaming `usage_metadata` drops in `ChatLiteLLM`. Additionally, Butler runs local inference on a dedicated LAN Mac mini (16 GB running oMLX) while allowing `master` or individual child bots to independently switch to smarter cloud or alternate local LLMs later without retyping server URLs per bot.
- **Alternatives:** (a) `langchain-litellm` (`ChatLiteLLM`); (b) Raw per-bot `model_base_url` strings with no central endpoint registry; (c) Native LangChain `init_chat_model` backed by a reusable `llm_endpoints` table (`is_default_master`, `is_default_specialist`, live `/v1/models` discovery) referenced per agent in `agent_runtime_configs`.
- **Decision:** **Option (c).** Each agent (`master` and every specialist) binds to an `llm_endpoint_id` + `model_name`. `openai_compatible` endpoints (such as remote oMLX, vLLM, llama.cpp, LM Studio, or an external LiteLLM Proxy) route through `langchain-openai` with `stream_usage=True` and grammar-constrained `.with_structured_output(..., method="json_schema")`. Switching an agent's LLM hot-reloads only that single worker.
- **Consequences:** Zero LLM weight RAM on the Butler host, effortless hybrid upgrade path (e.g., Cloud Master + Local oMLX Specialists), 1-place endpoint IP/key updates, live model dropdowns in the Console, and reliable async `usage_metadata` streaming. Phase 0 requires only `langchain-openai`; cloud provider packages (`langchain-anthropic`, `langchain-google-genai`, `langchain-ollama`) are optional extras installed when needed.
- **References:** [LiteLLM Docs](https://docs.litellm.ai/) · [LangChain Chat Models](https://docs.langchain.com/oss/python/langchain/models)

---

## ADR-004: Strict Bidirectional Star Topology Enforced by Mesh Hub
- **Context:** Peer-to-peer bot meshes create context leaks, runaway loops, and lateral prompt-injection blast radii (e.g., email bot unlocking smart home doors).
- **Alternatives:** (a) Peer-to-peer A2A mesh; (b) Single monolithic agent with all tools; (c) Strict Star (`Master ↔ Mesh Hub ↔ Child`, zero `Child → Child`, `max_hops=1`, trust tagging).
- **Decision:** **Option (c).** All cross-bot communication passes through `mesh-hub`. Users can still chat directly with any authorized Child via `mesh-hub` proxy (0 Master hops). Framework-level Deep Agents subagents remain strictly internal to their parent worker and cannot bypass `mesh-hub`.
- **Consequences:** Strong containment of prompt injection and simple mental model (also mirrored visually by the 2D Village). Cross-domain requests route through Master (1 controlled hop).

---

## ADR-005: Official A2A v1.0 (`a2a-sdk`) for Agents Only; MCP (`mcp`) for Tools & Helpers
- **Context:** Need standardized inter-agent discovery/delegation without wrapping 5ms deterministic functions or Telegram relays in heavy agent protocols.
- **Alternatives:** (a) Custom HTTP JSON protocol everywhere; (b) MCP everywhere; (c) A2A v1.0 everywhere including functions/channels; (d) Official `a2a-sdk` (`1.4.0`) strictly for independently running agents + official `mcp` (`2.3.0`) for integrations & shared deterministic JS helpers + FastAPI HTTP/WS for channels & Console.
- **Decision:** **Option (d).** Standard A2A `AgentCard` (`skills`/`tags`) handles capability discovery; custom Butler metadata stays in `registry.db`/Hub rather than polluting A2A schemas.
- **Consequences:** Plug-and-play future support for remote external A2A agents while keeping helpers and channels fast and simple. Note: `a2a-sdk 1.x` uses Protobuf-first (ProtoJSON) types.
- **References:** [A2A Protocol](https://a2a-protocol.org/) · [a2a-python](https://github.com/a2aproject/a2a-python) · [MCP Spec](https://modelcontextprotocol.io/) · [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk)

---

## ADR-006: Single Deployment, Multiple Isolated Worker Processes (No Container Per Bot)
- **Context:** Running 6–10 separate Docker containers on a personal home server adds RAM/operational overhead, while running all bots in one Python process destroys secret and crash isolation.
- **Alternatives:** (a) One Docker container per bot; (b) All bots in one Python event loop; (c) Multiple isolated Python worker processes under one deployment with distinct OS UIDs (on Linux), per-bot tokens, and disabled shell by default.
- **Decision:** **Option (c).** Accepted residual risk: shared OS kernel inside one container (see [security-threat-model.md](./security-threat-model.md)). Any future high-risk untrusted code-execution bot can be split out to its own container over `a2a_remote` without architectural changes.
- **Consequences:** Low ops friction, dynamic hot-reload per bot without editing Docker Compose, and ~0 MB cost for dormant blueprints.

---

## ADR-007: Logical Multi-File Embedded SQLite Partitioning (By Write Churn, Sensitivity & FK Coupling)
- **Context:** Conflating read-mostly agent configuration, encrypted credentials, 5-second worker heartbeats, append-only audit logs, LangGraph binary checkpoints, and chat transcripts into one monolithic SQLite file causes WAL lock contention, bloated backups, and `VACUUM` stalls on lightweight embedded storage. Conversely, splitting into 1-file-per-table everywhere breaks SQLite `FOREIGN KEY` cascades and atomic provisioning transactions.
- **Alternatives:** (a) Single monolithic `control.db`; (b) External PostgreSQL server; (c) Naive 1-file-per-table (loses SQLite FKs); (d) **Domain-partitioned embedded SQLite WAL files**:
  - **Control Plane (`data/control/`):** `registry.db` (9 FK-linked config/manifest/agent tables, `< 2 MB`), `vault.db` (`0600` encrypted credentials), `auth.db` (`0600` owner & Web/Flutter `client_sessions`), `automation.db` (schedules, rules, HITL approvals, uploaded files), `runtime_state.db` (ephemeral 5s heartbeats — never backed up), and `audit_logs.db` (append-only `activity_log` — monthly rotatable without `VACUUM`).
  - **Per-Bot (`data/bots/<id>/`):** `checkpoints.db` (`AsyncSqliteSaver`) and `sessions.db` (chat transcripts + token/cost ledger).
  - **Memory Agent (`data/memory/ops/`):** `memory_meta.db` (type registry, sync hashes, tombstones), `memory_queue.db` (transient saga outbox), and `memory_audit.db` (append-only operation journal).
- **Decision:** **Option (d)** with forward-only numbered SQL migrations (`PRAGMA user_version`) per `.db` file instead of Alembic.
- **Consequences:** Preserves SQLite `FOREIGN KEY` integrity where needed while isolating logs, heartbeats, queues, and secrets into tiny, fast, independently rotatable/prunable files.
- **References:** [SQLite WAL](https://www.sqlite.org/wal.html) · [control-plane-design.md](./control-plane-design.md)

---

## ADR-008: First-Class `memory-agent` with Dual Authoritative Stores (LadybugDB + Markdown) & Derived Chroma Index
- **Context:** Butler v2 requires historical/bi-temporal structured knowledge, human-editable narrative Markdown notes/decisions, semantic similarity retrieval, automatic 5-source selective capture, and strict Master-mediated star-topology access from the outset — without external database containers or ambiguous sources of truth.
- **Alternatives:** (a) Thin `memory-mcp` with Markdown + SQLite FTS5 only (lacks bi-temporal fact lineage, entity resolution, and semantic recall); (b) Vector-only DB as source of truth; (c) External Neo4j + Qdrant server containers; (d) First-class `memory-agent` worker hosting embedded **LadybugDB** (authoritative structured/temporal knowledge), **Markdown** (authoritative narrative knowledge), **Chroma `1.5.x` `PersistentClient`** (disposable derived vector index), and domain-split **SQLite WAL** (`memory_meta.db`, `memory_queue.db`, `memory_audit.db`).
- **Decision:** **Option (d)** *(supersedes earlier FTS5-only staged draft; see [`./memory-agent/adrs.md`](./memory-agent/adrs.md) `MADR-001`–`MADR-012`)*. Disables Deep Agents' cross-thread `/memories/` store and forbids direct specialist-to-memory access (`Specialist -> Master -> Mesh Hub -> memory-agent`).
- **Consequences:** Coherent bi-temporal + narrative + semantic retrieval inside a single embedded worker process (`butler-memory` UID), 100% rebuildable vector index across embedding upgrades, and tombstone-guaranteed irreversible deletion. LadybugDB and Chroma runtime specifics are gated by Phase `M0` validation POCs ([`./memory-agent/ARCHITECTURE_FREEZE.md`](./memory-agent/ARCHITECTURE_FREEZE.md)).

---

## ADR-009: Deterministic HITL Approval Gate Outside LLM Reasoning
- **Context:** Prompt instructions ("ask before unlocking door") can be bypassed by prompt injection or model error.
- **Alternatives:** (a) Prompt-only safety; (b) Frontend-only confirmation; (c) Deterministic tool-wrapper `interrupt()` inside `bot-worker` backed by `automation.db` `approvals` state and signed Mesh Hub resume tokens.
- **Decision:** **Option (c).** Maps cleanly onto LangGraph `interrupt()` and A2A `TaskState.input_required`.
- **Consequences:** High-risk MCP tools cannot execute without an explicit server-verified owner decision from Console or Telegram.

---

## ADR-010: Non-LLM Channels & Event Bridge Routing Strictly Through Mesh Hub
- **Context:** Running an LLM just to acknowledge a Telegram message or debounce 50 MQTT sensor ticks wastes tokens and latency; letting Event Bridge call workers directly bypasses security policies.
- **Alternatives:** (a) Make Telegram and Event Bridge LLM bots; (b) Let Event Bridge call workers directly; (c) Thin deterministic Python services submitting all escalated requests through `mesh-hub`.
- **Decision:** **Option (c).**
- **Consequences:** <50ms Telegram acks at \$0 cost, zero LLM noise on deterministic home rules, and uniform Mesh Hub logging, hop limits, and Village telemetry.

---

## ADR-011: Thin Dual Clients (Vite + Vue 3 Web App & Flutter Mobile App) Over One Shared `/api/v1` Contract
- **Context:** Alberto v1's 17-screen Next.js frontend accumulated massive monolith components (`chat.tsx` 2,751 lines) and browser-coupled server logic. Butler v2 requires both a desktop Web App (`ui/`) built with reusable components and global CSS variables, and a native cross-platform **Flutter Mobile App** (`mobile/` for iOS & Android) operating over home Wi-Fi LAN and the owner's Home VPN without backend duplication.
- **Alternatives:** (a) Reuse Alberto v1 Next.js console + separate mobile BFF API; (b) 3D WebGL/game-engine village; (c) Thin **Vite + Vue 3** SPA (`ui/`, using global CSS custom properties in `src/styles/`, reusable `src/components/base/` primitives, and `src/composables/`) and thin Flutter Mobile App (`mobile/`) consuming the **exact same mobile-ready `/api/v1` REST, SSE, and WebSocket contract** (`Bearer` + revocable `client_sessions`, single-use `ws-ticket`, disconnect-safe SSE runs + cursor catch-up).
- **Decision:** **Option (c).** Zero SSR/Next.js server layer and zero separate mobile BFF; `/api/v1` is built mobile-ready in Phase 0, the Web App (`ui/`) ships in **Phase 3**, and the Flutter Mobile App (`mobile/`) ships in **Phase 6** (with Telegram handling mobile approvals in the meantime).
- **Consequences:** Single OpenAPI 3.1 surface for TypeScript and Dart clients, independent per-device token revocation, lock-screen resilience on mobile SSE drops, and strict separation of UI state from Control Plane authority.

---

## ADR-012: One Connected Integration Instance = One Dedicated Specialist Agent
- **Context:** Grouping unrelated integrations or multiple accounts (Personal Gmail + Work Gmail) into a single agent causes cross-account credential exposure, prompt bloat, and noisy schema drift.
- **Alternatives:** (a) One monolithic agent with all tools; (b) Many-to-many arbitrary integration sharing; (c) Separate `integration_instances` and `agents` entities with a DB-enforced 1:1 primary mapping (`UNIQUE(integration_instance_id) WHERE integration_instance_id IS NOT NULL AND lifecycle_status != 'archived'`).
- **Decision:** **Option (c).** Each connected AI-operated integration instance provisions its own dedicated specialist agent with independent credentials, prompt layers, runtime config, and session store. Future explicit cross-integration sharing can be added via a permissioned secondary join table without altering the 1:1 default.
- **Consequences:** Clean multi-account isolation and crisp domain prompts. Deterministic-only integrations (Telegram channel relay, MQTT/webhook event feeds, JS helpers) remain non-LLM services so no unnecessary agent workers are spawned.

---

## ADR-013: Dedicated Agent Provisioning Service ("Master Proposes, Platform Validates")
- **Context:** Manually writing system prompts and permission policies every time a user connects an MCP or OpenAPI integration is tedious, yet allowing the Master LLM to directly write database records or grant permissions violates least privilege.
- **Alternatives:** (a) Manual prompt/tool authoring only; (b) Let Master write directly to `registry.db` and spawn workers; (c) Dedicated Control Plane **Agent Provisioning Service** (`services/provisioning`) that runs discovery, builds immutable Capability Manifests, asks Master for a structured proposal, deterministically validates against security floors, and stages for user review & activation.
- **Decision:** **Option (c).**
- **Consequences:** Zero-friction onboarding grounded in actual discovered tools (never phantom capabilities), deterministic fallback if Master is unavailable, and hard security boundaries that Master cannot override.

---

## ADR-014: Three-Layer System Prompt Ownership & Non-Destructive Regeneration
- **Context:** Single-blob system prompts mix immutable security rules with auto-generated tool descriptions and user preferences — causing regeneration to wipe out user customisations or letting user edits weaken platform guardrails.
- **Alternatives:** (a) Single editable prompt field; (b) Static uneditable templates; (c) Three distinct layers: Layer 1 (Protected Platform — immutable in code), Layer 2 (Specialist Instructions — versioned in `agent_prompt_versions`, Master proposes, user can edit), Layer 3 (User Custom Instructions — additive, never overwritten by Master).
- **Decision:** **Option (c).** On schema drift, Master generates a `status='proposed'` Layer 2 draft shown as a diff; Layer 3 is untouched; user accepts, edits, or rejects.
- **Consequences:** Preserves user tuning across integration updates, provides 1-click rollback, and enforces clear precedence beneath code-level tool guards.

---

## ADR-015: Trusted `http-tool-proxy` Execution Boundary for HTTP/OpenAPI Integrations
- **Context:** Exposing arbitrary HTTP endpoints from large OpenAPI specs or granting raw `curl`/HTTP tools invites SSRF, path traversal, and destructive API calls.
- **Alternatives:** (a) Generic `http_request` tool in LLM worker; (b) Auto-expose all OpenAPI operations blindly; (c) Curated OpenAPI discovery + Butler's trusted `mcps/http-tool-proxy` MCP server validating schemas, blocking SSRF/redirects, and injecting credentials out-of-band.
- **Decision:** **Option (c).** Newly discovered `write`/`destructive` tools default to quarantined (`enabled=0`) until explicitly opted in by the user.
- **Consequences:** Uniform MCP execution boundary across both MCP and REST/OpenAPI integrations while guaranteeing the LLM never touches raw API credentials.
- **References:** [MCP Authorization Spec](https://modelcontextprotocol.io/specification/draft/basic/authorization) · [MCP Tool Annotations](https://modelcontextprotocol.io/specification/draft/server/tools)

---

## ADR-016: Metadata-Driven Master Routing (Category, Tags & Capabilities; No Vector Router in MVP)
- **Context:** Exposing every specialist's full MCP tool JSON schemas to Master recreates prompt bloat, while adding a vector database solely to route across 5–20 personal household agents is premature complexity.
- **Alternatives:** (a) Inject all specialist tool schemas into Master; (b) Embedding/vector-based agent router in MVP; (c) First-class structured metadata (`category`, `tags`, `capabilities`, `description`, `integration_type`, `integration_instance_id`, `status`) exposed via a lightweight `discover_agents(...)` Registry MCP interface + Master structured reasoning + routing decision traces in `activity_log`.
- **Decision:** **Option (c).** Strict separation enforced: routing metadata (`category`, `tags`, `capabilities`) is strictly for discovery and NEVER grants execution permissions (`agent_tool_permissions` and `mesh-hub` enforce all permissions). Evaluate semantic agent retrieval only if the registry grows beyond ~50+ agents.
- **Consequences:** Tiny Master context window, fast deterministic filtering by category/tags/capabilities/instance, full routing observability, and zero extra vector infrastructure in MVP.

---

## ADR-017: Household Multi-User Person Accounts (`owner`, `adult`, `child`) & Shared-by-Default Visibility
- **Context:** Connecting personal household integrations (such as individual Google/CalDAV calendars) requires per-person identity and integration ownership, without turning Alberto into a siloed enterprise multi-tenant system where adults cannot see shared family context.
- **Alternatives:** (a) Single `.env` owner account only; (b) Strict per-user privacy silos across all accounts; (c) Household person accounts (`users` in `auth.db`, with `.env` owner synced to `usr_primary` as `role='owner'`) supporting `owner`, `adult`, and `child` roles: `owner` & `adult` share full visibility across shared, adult, and child data while keeping integrations/sessions attributed per person, whereas `child` accounts are strictly restricted in Python code to `shared` family data and their own records (`owner_user_id == child.id`).
- **Decision:** **Option (c).**
  - Only the `.env` `owner` can manage system settings (LLM endpoints, backups, memory vector/reranker admin, and `/api/v1/users` CRUD).
  - Adults can connect their own integrations, chat with all shared/adult/child bots, filter chat history by person (`?user_id=`), and resolve approvals.
  - Child isolation is enforced in Python (never prompts) across `/api/v1/*`, `/internal/mcp/master` (active-speaker tracking on `MeshHub`), `/internal/memory/*`, `sessions.db`, `automation.db` (schedules & uploaded files), and `WS /api/v1/ws/village`.
  - Onboarding uses standard username/password login (Argon2id hashed) plus Owner-generated per-person 1-scan QR pairing (`POST /api/v1/auth/pair/qr` with `target_user_id`).
  - Push notifications remain a single unified notification system + chat interface (mobile-first, without per-user Telegram channel complexity).
- **Consequences:** Clean per-person isolation for calendars and personal bots, zero friction between adults, and defense-in-depth child protection across REST, SSE, MCP, Memory, and WebSocket surfaces.

---

## ADR-018: Per-Person Curated Profiles, `personality.md` on Disk, Graph Profiling & Cyber City Residents
- **Context:** Household members (including the primary `owner`) need personalized responses (e.g., child grade/school context, adult work/email/DOB, family relationships, communication tone) without burying personal preferences inside global bot prompts.
- **Alternatives:** (a) Store preferences only as unstructured chat history; (b) Store everything only inside SQLite JSON blobs; (c) Hybrid structured profile + `user_relationships` in `auth.db`, paired with a path-jailed `data/users/<user_id>/personality.md` file on disk (mirroring `data/bots/<id>/prompt.md`), per-person Knowledge Graph nodes (`owner` + `person_<user_id>`) & `user:<user_id>` Vector/DB scoping, and visible Resident avatars in Cyber City (3D `ResidentsProp` + HUD drawer).
- **Decision:** **Option (c).**
  - Every user (including `owner`) can curate their own profile (`PATCH /api/v1/auth/me/profile`) and `personality.md` (`PUT /api/v1/auth/me/personality`); `owner` can curate any person and manage `user_relationships` (mirrored into LadybugDB Graph).
  - On `POST /api/v1/chat/master`, Hub injects `[Speaker: ...]` + `[Speaker Profile]` (curated fields, relationships, and `personality.md`) and routes `chat.turn_completed` → `graph-minion` under `scope="user"`, `owner_id=<user_id>` so each person builds their own Graph node and `user:<id>` memory profile while remaining visible to adults.
- **Consequences:** Human-readable, backup-safe per-person Markdown on disk, personalized Butler replies for every household member, and live family presence in Cyber City across Web and Flutter Mobile.
