# Butler v2 — Shared `/api/v1` Client API & Mobile-First Specification

**Authoritative Scope:** Single canonical `/api/v1` REST, SSE, and WebSocket contract shared identically by the **Vite + Vue 3 Web App (`ui/`)** and the **Flutter Mobile App (`mobile/` for iOS & Android)** over LAN and Home VPN; strict boundary separating owner `/api/v1/*` from internal adapter `/internal/*` endpoints.
**Related Documents:** [system-architecture.md](./system-architecture.md), [control-plane-design.md](./control-plane-design.md), [a2a-mesh-design.md](./a2a-mesh-design.md), [memory-agent/api-and-tool-contracts.md](./memory-agent/api-and-tool-contracts.md)

---

## 1. Core API Principles (Zero Mobile BFF, Mobile-Resilient from Phase 0)

1. **One Contract, Two Thin Clients:** `mesh-hub` exposes `/api/v1/openapi.json` (OpenAPI 3.1 generated from Pydantic v2 models). Both `ui/` (TypeScript) and `mobile/` (Flutter Dart + `dio`) consume the exact same endpoints with zero client-side permission logic and zero separate mobile BFF.
2. **Strict Surface Separation (`/api/v1/*` vs `/internal/*`):**
   - `/api/v1/*` — Owner-facing client APIs (Web Console, Flutter Mobile, Owner CLI).
   - `/internal/*` — Non-owner machine-to-machine surfaces (`/internal/mcp/master`, `/internal/channels/telegram/ingest`, `/internal/events/dispatch`, worker heartbeats). Excluded from client OpenAPI codegen.
3. **Household `.env` Owner + Person Accounts (`owner`, `adult`, `child`) + 1-Scan Flutter QR Pairing:**
   - Primary owner credentials are sourced from shared root `.env` (`ALBERTO_AUTH_USERNAME` + `ALBERTO_AUTH_PASSWORD`, synced into `auth.db` `users` as `usr_primary` with `role='owner'`). The `owner` can create/deactivate `adult` and `child` person accounts via `/api/v1/users`.
   - **Visibility Model:** `owner` and `adult` accounts see all shared, adult, and child data (e.g., each adult's personal calendar bot). `child` accounts see only `shared` family data and their own (`owner_user_id == child.id`) bots, sessions, schedules, and memory scopes (`global:system` + `user:<child_id>`).
   - **Web & Mobile Login:** `POST /api/v1/auth/login` exchanges username/password for short-lived `access_token` (`15m` Bearer JWT) + opaque `refresh_token` (`90d`, SHA-256 hashed in `client_sessions`). `GET /api/v1/auth/me` returns the signed-in `UserInfo`.
   - **Flutter 1-Scan QR Pairing:** Logged-in Web Console (or Owner mobile) calls `POST /api/v1/auth/pair/qr` (optionally passing `{target_user_id}` to pair a child's or family member's device) -> renders a 60-second single-use QR payload `{base_url, lan_vpn_hint, pair_code}`. Flutter scans QR -> calls `POST /api/v1/auth/pair/claim` -> stores its own device-scoped `access_token` + `refresh_token` in iOS Keychain / Android Keystore (`flutter_secure_storage`). Lost phones are revoked in 1 click (`DELETE /api/v1/auth/sessions/{id}`).
4. **Mobile Network Handoff & Lock-Screen Resilience:**
   - **`Idempotency-Key` Header:** Accepted (and required on mutating `POST`s from mobile) with 24h in-memory/SQLite dedupe so Wi-Fi <-> Home VPN retries never duplicate chat turns, approvals, or schedules.
   - **Disconnect-Safe SSE:** Dropping `POST /api/v1/chat/{agent_id}` when a phone screen locks **detaches the stream viewer only**; the worker completes execution in the background and writes to `sessions.db`. Only `POST /api/v1/tasks/{task_id}/cancel` cancels execution.
   - **1-RTT Bootstrap & Delta Sync:** `GET /api/v1/bootstrap?since_event_id=<n>` hydrates roster, pending approvals, due reminders, and unread session cursors in one round-trip on mobile app open/resume.
   - **Cursor Pagination Everywhere:** All list endpoints use opaque `?cursor=<str>&limit=<1..100>` (`{items, next_cursor, has_more}`) — never offset pagination — preventing skipped/duplicate rows in Flutter `ListView` infinite scroll.

---

## 2. QR Pairing & Mobile Reconnect Sequence

```mermaid
sequenceDiagram
    participant W as Web Console (Logged In)
    participant H as Mesh Hub (/api/v1)
    participant F as Flutter Mobile App (LAN / Home VPN)

    Note over W,F: One-Time 1-Scan Device Pairing
    W->>H: POST /api/v1/auth/pair/qr
    H-->>W: {pair_code (60s TTL), server_url} -> Render QR
    F->>F: Scan QR Code
    F->>H: POST /api/v1/auth/pair/claim {pair_code, device_name, platform: "ios"}
    H-->>F: {session_id, access_token, refresh_token} (Saved in Secure Enclave)

    Note over H,F: Daily Mobile Foreground / Lock-Screen Resume
    F->>H: GET /api/v1/bootstrap?since_event_id=1042 (Bearer access_token)
    H-->>F: {agents, pending_approvals, unread_sessions, delta_events, latest_event_id: 1049}
    F->>H: POST /api/v1/auth/ws-ticket
    H-->>F: {ticket (30s single-use)}
    F->>H: WS /api/v1/ws/village?ticket=...&since_event_id=1049
```

---

## 3. Complete `/api/v1` Endpoint Catalog

### 3.1 Auth, Device Pairing & Bootstrap
| Method & Path | Purpose | Mobile Notes |
|---|---|---|
| `GET /api/v1/health` | Unauthenticated liveness & service status (`status: "ok"`) | Fast `2s` LAN/VPN reachability probe |
| `POST /api/v1/auth/login` | Household username/password login -> `{access_token, refresh_token, session}` | Creates `client_sessions` row bound to `user_id` |
| `GET /api/v1/auth/me` | Return current authenticated `UserInfo` (`id`, `username`, `display_name`, `role`, profile & relationships) | Used to gate UI role views |
| `PATCH /api/v1/auth/me/profile` | Self-curate profile fields (`display_name`, `email`, `dob`, `relationship_label`, `school_or_work`, `notes`, `avatar_color`, `telegram_user_id`) | Available to all roles (including Owner & Child) |
| `POST /api/v1/auth/me/password` | Self-service password change for non-owner (`adult`/`child`) accounts (revokes all active sessions & live WS) | Primary owner password remains `.env`-managed |
| `GET` / `PUT /api/v1/auth/me/personality` | Read or update own `data/users/<user_id>/personality.md` on disk | Injected into Butler `[Speaker Profile]` |
| `GET /api/v1/users/directory` | Visible active household Residents (`owner`/`adult`: all; `child`: self only) | Powers Cyber City Residents & Chat filter |
| `GET /api/v1/users` / `POST` / `PATCH /{id}` / `DELETE /{id}` | Owner-only CRUD, role/password update & deactivation for `adult` and `child` person accounts | Deactivation & password reset revoke all sessions + close live WS |
| `GET` / `PUT /api/v1/users/{id}/personality` | Read/edit a person's `personality.md` (owner or self; child blocked from others `403`) | Path-jailed under `data/users/` |
| `POST` / `DELETE /api/v1/users/{id}/relationships` | Add or remove household relationships (`parent_of`, `child_of`, `spouse_of`, `sibling_of`) | Mirrored into LadybugDB Graph |
| `POST /api/v1/auth/refresh` | Rotate `refresh_token` -> fresh `{access_token, refresh_token}` | Transparent `dio` 401 interceptor |
| `POST /api/v1/auth/pair/qr` | Mint 60-second single-use QR pairing token (optional `{target_user_id}` for owner) | Rendered as QR in Web Console |
| `POST /api/v1/auth/pair/claim` | Claim QR code from Flutter -> `{access_token, refresh_token, session}` | Zero typing on phone keyboard |
| `GET /api/v1/auth/sessions` | List active `web` / `ios` / `android` / `cli` device sessions | Shows `device_name` & `last_seen_at` |
| `DELETE /api/v1/auth/sessions/{id}` | Immediately revoke a lost phone or old browser session | Instant token invalidation |
| `POST /api/v1/auth/ws-ticket` | Mint 30s single-use ticket for `WS /api/v1/ws/village` | Avoids Bearer token in WS URL |
| `GET /api/v1/bootstrap` | 1-call startup/resume payload (`agents`, `pending_approvals`, `active_tasks`, `delta_events`) | Supports `?since_event_id=<int>` |

### 3.2 Real-Time Village Stream, Chat, Tasks & File Attachments
| Method & Path | Purpose | Mobile Notes |
|---|---|---|
| `WS /api/v1/ws/village` | Live Village & status event stream (`?ticket=&since_event_id=`) | Replays missed ring-buffer/DB events |
| `POST /api/v1/chat/{agent_id}` | Send user message (`master` or direct child) with optional `attachment_ids` and `enable_thinking` (default `false`) -> SSE stream | `Idempotency-Key` + SSE detach-safe |
| `POST /api/v1/tasks/{task_id}/cancel` | Explicitly cancel an in-flight A2A task | Only way a client aborts execution |
| `GET /api/v1/agents/{agent_id}/sessions` | Cursor-paginated session list (slim summary, `user_id`, optional `?user_id=` filter for adults; children locked to self) | `?cursor=&limit=25&user_id=` |
| `GET /api/v1/sessions/{session_id}/messages` | Fetch message history or catch-up delta (`?after_id=<msg_id>&limit=50`) | Called on Flutter wake from lock screen |
| `DELETE /api/v1/sessions/{session_id}` | Delete conversation transcript from agent's `sessions.db` | — |
| `POST /api/v1/files` | Multipart upload (`<= 25 MB` PDF, MD, CSV, PNG/JPG/WebP) -> `{file_id, mime_type, sha256}` | Used by Chat, VLM vision & Mobile Share Sheet;phone OS dictation sends text directly |
| `GET /api/v1/files/{file_id}` | Authenticated download/thumbnail preview | — |

### 3.3 Agents, LLM Endpoints, Integrations & Provisioning
| Method & Path | Purpose | Mobile Notes |
|---|---|---|
| `GET /api/v1/agents` | Slim list of all agents (`status`, `category`, `llm_endpoint_id`, `model_name`, `avatar_style`) | Omit full prompts/schemas on list |
| `GET /api/v1/agents/{id}` | Full agent detail (runtime config, active Layer 1/2/3 prompt, tool permissions, health) | Loaded when opening Villager Drawer |
| `PATCH /api/v1/agents/{id}` | Rename non-OOB agent `name` (syncs linked `integration_instances.display_label` & broadcasts `agent.renamed`) or update `summary` | Owner-only; `403` for the 7 OOB agents |
| `PATCH /api/v1/agents/{id}/runtime` | Switch per-agent `llm_endpoint_id`, `model_name`, or `model_params` -> hot-reloads single bot | Instant local oMLX <-> Cloud LLM toggle |
| `GET /api/v1/agents/{id}/prompts` | Version history (`agent_prompt_versions`) + proposed regeneration diffs | — |
| `PUT /api/v1/agents/{id}/prompts` | Save Layer 2 / Layer 3 edit or approve proposed drift diff | — |
| `POST /api/v1/agents/{id}/prompts/{ver}/rollback` | 1-click prompt rollback + worker hot-reload | — |
| `PUT /api/v1/agents/{id}/permissions` | Update per-tool `enabled` / `requires_approval` flags within security ceilings | — |
| `POST /api/v1/agents/{id}/lifecycle` | `{action: "restart" \| "disable" \| "enable"}` | — |
| `GET /api/v1/llm-endpoints` / `POST` / `PATCH` / `DELETE` | Manage reusable LLM servers (`omlx-mini`, `openai`, `anthropic`, etc.) | Secrets write-only |
| `GET /api/v1/llm-endpoints/{id}/models` | Live model discovery (`GET /v1/models` on Mac mini oMLX or cloud catalog) | Populates Web & Flutter model pickers |
| `GET /api/v1/integrations/catalog` | Static provider catalog (Google Calendar, Gmail, Drive, Open-Meteo, OpenRouteService, WealthFam, GitHub, Notion, CalDAV/IMAP, Home Assistant, Custom MCP) | Cached via `ETag` |
| `POST /api/v1/integrations` | Connect new integration instance -> triggers Provisioning discovery + Master proposal | Supports `butler://oauth/callback` for Flutter |
| `POST /api/v1/provisioning/{agent_id}/activate` | Approve staged `ProposedAgentConfig` & spawn specialist worker | `Idempotency-Key` |
| `DELETE /api/v1/integrations/{id}` | Disconnect integration, wipe credentials, stop worker (`detached`) | — |

### 3.4 HITL Approvals, Conversational Schedules & Activity Feed
| Method & Path | Purpose | Mobile Notes |
|---|---|---|
| `GET /api/v1/approvals` | Cursor-paginated HITL queue (`?status=pending`) | — |
| `POST /api/v1/approvals/{id}/decision` | `{decision: "approved" \| "denied", tool_args_hash}` | `Idempotency-Key`; anti-TOCTOU check |
| `GET /api/v1/schedules` / `POST` / `PATCH` / `DELETE` | Inspect, create, pause, or delete one-shot reminders & recurring cron briefings (`scheduled_jobs`) | Shows schedules created via Chat by `master` or via UI |
| `GET /api/v1/activity` | Cursor-paginated `activity_log` (`?cursor=&agent_id=&event_type=`) | Lightweight mobile feed |

### 3.5 Memory & Knowledge Governance (Proxied by `mesh-hub` -> `memory-agent` & `graph-minion`)
| Method & Path | Purpose | Mobile Notes |
|---|---|---|
| `GET /api/v1/memory/search` | Hybrid / filtered search across authorized scopes (`?q=&scope=&intent=&include_historical=`) | Slim cards + `score_breakdown` |
| `GET /api/v1/memory/graph` | Bi-temporal Knowledge Graph snapshot (`?as_of=&entity_id=&scope=&include_historical=`) returning typed `nodes`, `edges`, `facts`, and `timeline_points` | Powers Interactive Graph & Timeline Explorer |
| `GET /api/v1/memory/vectors` | Embedding model metadata, counts by kind (`fact`/`markdown`), and source-linked vector entries (`vec_id`, `source_id`, `dims`) | Powers Memory `Vectors` tab & Settings status |
| `PUT /api/v1/memory/embeddings/config` | Update runtime embedding `base_url`, `model_name`, and `dimensions` (pair with `rebuild-vectors`) | Configurable in Settings (`/settings`) |
| `GET /api/v1/memory/entities/{id}` | Entity detail + active `Fact`s + `RELATED` neighbors + supersession timeline | Powers Mobile/Web Timeline view |
| `POST /api/v1/memory/facts` | Create/deduplicate durable fact (optional `object_id` link) | Idempotent on normalized statement |
| `POST /api/v1/memory/facts/{id}/correct` | Submit explicit Tier 1 correction or resolve `CONFLICTS_WITH` dispute (`update_memory`) | Synchronous commit |
| `GET /api/v1/memory/documents` | Markdown vault index (`doc_id`, `rel_path`, `title`, `scope`, `content_hash`) | Body omitted in list |
| `GET /api/v1/memory/documents/{rel_path:path}` | Full Markdown text + frontmatter `tags` + `content_hash` | Path-jailed under `data/memory/markdown/` |
| `PUT /api/v1/memory/documents/{doc_id}` | Save Markdown edit with `if_match_hash` (`409 Conflict` if edited concurrently on disk) | Optimistic concurrency safe |
| `POST /api/v1/memory/imports` | Import an uploaded `file_id` (`POST /api/v1/files`) into selective Memory extraction | Supports iOS/Android Share Sheet |
| `DELETE /api/v1/memory/records/{target_id}` | Tombstone-backed irreversible deletion (`fct_*`, `ent_*`, `doc_*`) | Returns `DeletionReceipt` |
| `POST /api/v1/memory/admin/{action}` | `rebuild-vectors` \| `sync-markdown` \| `create-backup` \| `retry-job` | Memory-scoped admin actions |
| `POST /api/v1/system/backups` | Create unified passphrase-encrypted whole-system backup (`data/control/{registry,vault,auth,automation}.db` + wrapped `master.key` + `sessions.db` + `data/users/*/personality.md` + `memory/`) to `ALBERTO_BACKUP_DIR` | Protects against full host SSD loss |
| `GET /api/v1/system/backups` / `POST /api/v1/system/restore` | List encrypted archives in `ALBERTO_BACKUP_DIR` or execute verified full-system restore (with tombstone replay) | Owner admin only |

### 3.6 Deterministic JS Helpers (`Tool Shed`) & Internal Minions
| Method & Path | Purpose | Notes |
|---|---|---|
| `GET /api/v1/helpers` / `GET /{id}` | List or inspect active JS helpers (`kind='function'`) + `deno_available` status | Includes seeded OOB helpers |
| `POST /api/v1/helpers` / `PUT /{id}` / `DELETE /{id}` | Create, update, or archive custom JS helpers (OOB helpers protected `403`) | Stored in `registry.db` |
| `POST /api/v1/helpers/{id}/run` | Execute helper in zero-permission Deno sandbox (`2s` timeout, `64 MB` V8 cap) | Emits `helper.invoked` on Village WS |
| `POST /internal/minions/graph/extract` | Internal Hub-mediated structured E-R extraction via `graph-minion` (worker `hub_token`) | Emits ephemeral Village edge from caller -> `graph-minion` |
| `POST /internal/events/publish` | Internal Hub `AgentEventBus` publish (`{topic, payload}`, worker `hub_token`, ACL-enforced) | Drives async reactive subscribers (`chat.turn_completed`, `memory.graph_requested`, `memory.graph_updated`, `agent.alert`) |
| `POST /internal/memory/{search,facts,notes,forget}` | Single-writer Hub memory proxy used by `memory-mcp` (prevents multi-process vector/SQLite locking) | Worker `hub_token` authenticated |
| `GET /internal/admin/inventory` | Sanitized read-only system inventory (bots, minions, helpers, LLM endpoints, memory reranker/embeddings, runtime flags) used by `admin-mcp` | ACL-restricted to `admin-agent` / `master` (`403` for other bots) |

---

## 4. Uniform Error & Pagination Envelopes

All non-2xx `/api/v1/*` responses return a deterministic machine-parseable envelope:

```json
{
  "error": {
    "code": "AGENT_OFFLINE",
    "message": "Home Agent is currently offline.",
    "retryable": true,
    "request_id": "req_01JEF9Z8K2M1"
  }
}
```

Standard error codes shared across TypeScript and Dart clients: `AUTH_REQUIRED`, `TOKEN_EXPIRED`, `SESSION_REVOKED`, `INVALID_PAIR_CODE`, `AGENT_OFFLINE`, `AGENT_UNCONFIGURED`, `INFERENCE_UNREACHABLE`, `APPROVAL_EXPIRED`, `APPROVAL_HASH_MISMATCH`, `CONFLICT_HASH_MISMATCH`, `VALIDATION_ERROR`, `RATE_LIMITED`.
