# Butler v2 — Architecture Freeze Decisions & Deferred Phase Decisions

**Authoritative Scope:** Record of approved Phase-0-blocking decisions and remaining non-blocking Phase 1–4 decisions.
**Related Documents:** [architecture-review.md](./architecture-review.md), [architecture-decisions.md](./architecture-decisions.md), [implementation-roadmap.md](./implementation-roadmap.md)

---

## Decision 1: Primary Production Host OS & OS-Level UID Isolation Mode — **APPROVED**
- **Decision:** **Develop locally on Windows; deploy in production on Linux (Docker or bare-metal home server) with distinct `butler-control` vs worker UIDs.**
- **Impact:** File-permission helpers use a cross-platform shim (no-op / owner ACL on Windows dev; strict `0600` on `control.db` / `master.key` and distinct UIDs on Linux prod — see [security-threat-model.md](./security-threat-model.md#4-mandatory-security-controls-summary)).
- **Status:** **Frozen.**

---

## Decision 2: LLM Inference Topology & Per-Agent LLM Selection — **APPROVED**
- **Decision:** **100% Local AI baseline via remote Apple Silicon Mac mini (16 GB) running oMLX (`openai_compatible` endpoint), with first-class per-agent LLM selection (`llm_endpoints` registry) for `master` and every child specialist.**
- **Details:**
  - All Phase 0 agents (`master` + specialists) connect to the remote Mac mini oMLX server (`http://<mac-mini-ip>:8000/v1`) via `langchain-openai` (`stream_usage=True`, `.with_structured_output(..., method="json_schema")`), imposing **0 GB LLM weight RAM** on the Butler host.
  - `control.db` maintains a dedicated `llm_endpoints` table (`is_default_master`, `is_default_specialist`) + `/v1/models` live model discovery so `master` (or any individual child bot) can be independently pointed to a smarter cloud or local LLM later and hot-reloaded without restarting sibling bots.
- **Status:** **Frozen.**

---

## Decision 3: Project Workspace & Repository Location — **APPROVED**
- **Decision:** **Build directly inside `c:\Users\oksbw\OneDrive\Desktop\Workspace\Alberto V2`** (keeping `Alberto` v1 untouched in its separate workspace).
- **Status:** **Frozen.**

---

## Decision 4: Deep Agents (`deepagents 0.7.45`) Timing — **APPROVED**
- **Decision:** **Defer `deepagents` (both `POC-2` and production `deep_agent` adapter) to Phase 1+.** Phase 0 ships a lean LangGraph spine (`master_graph` + `langgraph_agent`) optimized for fast local inference and minimal token overhead.
- **Status:** **Frozen.**

---

## Decision 5: Deterministic JS Helper Sandbox Engine (Phase 4)
- **Question:** Which sandbox runtime should execute user-authored deterministic JS Helpers (`kind=function`)?
- **Options:**
  1. **Deno subprocess (`deno run --allow-none --no-remote`) (Recommended):** True OS-isolated process with zero permissions, full modern ES2024 JS/TS support, hard timeout + memory cap. Tradeoff: includes the ~90 MB Deno binary in the deployment image.
  2. **Embedded QuickJS (`quickjs` Python binding):** Tiny footprint (~2 MB), zero external binary, microsecond startup, strictly isolated VM. Tradeoff: runs inside the Mesh Hub process (requires careful timeout/memory guards) and smaller stdlib than Deno.
- **Impact:** Container image size vs isolation strength for user-authored JS code.
- **Reversibility:** High (hidden cleanly behind `JSHelperRunner` interface in `mesh-hub`; only needed in Phase 4).
- **Approval Required:** **Yes (can defer final sign-off until Phase 4 if preferred).**

---

## Decision 6: Telegram Direct-Child Interaction UX (Phase 2)
- **Question:** When messaging Butler on Telegram, how should users optionally bypass Master and talk directly to a Child Bot?
- **Options:**
  1. **Single Telegram Bot with Slash Prefixes (Recommended):** Normal messages go to `master`; `/home <msg>`, `/memory <msg>`, `/ops <msg>` route directly to that child via `mesh-hub` (0 Master hops). Simplest setup (1 BotFather token).
  2. **Telegram Supergroup with Forum Topics:** 1 topic for Master, 1 topic per Child Bot. Richer thread separation, slightly more Telegram group setup.
- **Impact:** Only affects `telegram-adapter` routing logic in Phase 2.
- **Reversibility:** High (can support slash prefixes first and add Forum Topics later).
- **Approval Required:** **Yes (can finalize before Phase 2).**

---

## Decision 7: Local OAuth 2.1 Callback Strategy (Phase 1 — Gmail / Calendar / Notion)
- **Question:** How should OAuth 2.1 PKCE redirect callbacks (`<base_url>/api/v1/oauth/callback`) work on a local-first home server for cloud vendors like Google that reject plain non-loopback HTTP URLs?
- **Options:**
  1. **`http://localhost:8000/api/v1/oauth/callback` for local browser onboarding + optional Tailscale HTTPS (`https://<machine>.ts.net`) for remote access (Recommended):** Works out of the box with Google/GitHub Web OAuth apps without exposing home ports to the public internet.
  2. **Public reverse proxy domain (Cloudflare Tunnel / Caddy + domain):** Enables remote OAuth and webhooks from anywhere, adds external DNS/tunnel setup.
- **Impact:** OAuth redirect URI configuration and webhook reachability in Phase 1–2.
- **Reversibility:** High (single `PUBLIC_BASE_URL` setting).
- **Approval Required:** **Yes (can finalize before Phase 1).**

---

## Summary Checklist for Architecture Freeze

| # | Decision | Status / Resolution | Blocking Phase 0? |
|---|---|---|---|
| 1 | Production Host OS / UID mode | **Approved:** Windows dev; Linux (Docker/bare-metal) prod | Resolved |
| 2 | Phase 0 LLM & per-agent selection | **Approved:** Remote Mac mini 16 GB oMLX (`openai_compatible`) + per-bot `llm_endpoints` | Resolved |
| 3 | Project workspace & repo path | **Approved:** `Workspace\Alberto V2` | Resolved |
| 4 | Deep Agents timing | **Approved:** Deferred (both POC-2 & adapter) to Phase 1+ | Resolved |
| 5 | JS Helper sandbox runtime | Recommended: Deno `--allow-none` | No (Phase 4) |
| 6 | Telegram direct-child UX | Recommended: Single bot + `/<alias>` slash prefix | No (Phase 2) |
| 7 | OAuth 2.1 local callback strategy | Recommended: `localhost` + optional Tailscale HTTPS | No (Phase 1) |
