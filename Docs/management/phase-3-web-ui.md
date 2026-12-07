# Phase 3 Tracker — Web App (`ui/` — Vite + Vue 3)

**Goal:** Ship the lightweight, compact **Vite + Vue 3 + TypeScript** Web App over `/api/v1` and `WS /api/v1/ws/village` using global CSS variables and reusable base components — zero client-side business logic.
**Spec References:** [system-architecture.md](../architecture/system-architecture.md) · [api-v1-design.md](../architecture/api-v1-design.md) · [ui-ux-design-system.md](../architecture/ui-ux-design-system.md)

---

## 3.1 Real-Time Telemetry & TypeScript API Generation
- [ ] **`P3-01` `WS /api/v1/ws/village` Event Stream:** Emit versioned `village.snapshot`, `bot.status_changed`, `mesh.message_routed`, `helper.invoked`, `approval.created/resolved`, and `activity.appended` with `?since_event_id=` ring-buffer replay.
- [ ] **`P3-02` TypeScript OpenAPI Client Generation:** Generate typed `/api/v1` schemas (`ui/src/api/schema.d.ts` via `openapi-typescript`) directly from `/api/v1/openapi.json`.

## 3.2 Design System, Compact Shell & 5 Views (`ui/`)
- [ ] **`P3-03` Global CSS Tokens & Reusable Base Primitives:** Define `:root` & `[data-theme="light"]` CSS variables (`ui/src/styles/{variables,base,layout}.css`), reusable primitives (`ui/src/components/base/` — `BaseButton`, `BaseCard`, `BaseModal`, `BaseDrawer`, `BaseBadge`, `BaseInput`, `ApprovalCard`, `MarkdownViewer`), and composables (`ui/src/composables/` — `useApi`, `useVillageWs`, `useChatStream`).
- [ ] **`P3-04` Compact App Shell, Theme Toggle, Login Page & QR Modal:** Fixed `48px` top app bar, collapsed-by-default (`56px`) expandable (`220px`) left sidebar, Light/Dark `[data-theme]` toggle, Login Page authenticating against `.env` owner credentials (no user creation), active `client_sessions` device revoker, and 60s QR pairing modal (ready for Phase 6 mobile).
- [ ] **`P3-05` View 1 — 2D SVG/CSS Bot Village:** Town Square (`Butler`), dynamic ring of specialist cottages (1 per integration instance), star-road animated message packets, amber `!` HITL badges, and slide-over Villager Drawer (0-hop chat, live per-bot `llm_endpoints` `/v1/models` switcher, permissions, restart).
- [ ] **`P3-06` View 2 — Marketplace, LLM Endpoints & Provisioning Wizard:** Configure `llm_endpoints` (Mac mini oMLX + cloud), connect integrations, review/edit Master-proposed Layer 2 + Layer 3 + tool toggles, 1-click Activate.
- [ ] **`P3-07` View 3 & 4 — Chat Workspace, Approvals & Schedules:** SSE streaming chat (`Butler` + specialist switcher + `/api/v1/files` upload), 1-click HITL approval queue, Layer 2 drift diff reviewer, reminders/schedules manager, and live activity ticker.
- [ ] **`P3-08` View 5 — Memory & Prompt Inspector:** Search memories with `score_breakdown`, entity/timeline browser, conflict resolver, optimistic-locked Markdown editor (`if_match_hash`), and prompt version rollback.

## 3.3 Phase 3 Exit Gate
- [ ] **`P3-09` Web UI Verification:** Vitest unit suite (`tests/ui/unit/`) and Playwright E2E smoke suite (`tests/ui/e2e/`).
