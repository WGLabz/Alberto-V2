# Phase 3 Tracker — Web App (`ui/`) & Flutter Mobile App (`mobile/`)

**Goal:** Ship both thin clients over the shared `/api/v1` REST, SSE, and `WS /api/v1/ws/village` contract on private LAN and Home VPN — zero client-side business logic, zero duplicate BFF.
**Spec References:** [system-architecture.md](../architecture/system-architecture.md) · [api-v1-design.md](../architecture/api-v1-design.md)

---

## 3.1 Shared Telemetry & Type Generation
- [ ] **`P3-01` `WS /api/v1/ws/village` Event Stream:** Emit versioned `village.snapshot`, `bot.status_changed`, `mesh.message_routed`, `helper.invoked`, `approval.created/resolved`, and `activity.appended` with `?since_event_id=` ring-buffer replay.
- [ ] **`P3-02` Typed Client SDK Generation:** Generate TypeScript types (`ui/src/api/schema.d.ts` via `openapi-typescript`) and Dart `dio` models (`mobile/lib/api/` via `swagger_parser`) directly from `/api/v1/openapi.json`.

## 3.2 Web App (`ui/` — Vite + Vue 3 + TypeScript + Global CSS Variables)
- [ ] **`P3-02b` Global CSS Design Tokens & Reusable Base Components:** Define `:root` CSS variables (`ui/src/styles/{variables,base,layout}.css` — colors, spacing, typography, radii, elevation), reusable primitives (`ui/src/components/base/` — `BaseButton`, `BaseCard`, `BaseModal`, `BaseDrawer`, `BaseBadge`, `BaseInput`), and shared composables (`ui/src/composables/` — `useApi`, `useVillageWs`, `useChatStream`).
- [ ] **`P3-03` Compact App Shell, Theme Toggle, Login Page & QR Modal:** Fixed `48px` top app bar, collapsed-by-default (`56px`) expandable (`220px`) sidebar, Light/Dark `[data-theme]` toggle, Login Page authenticating against `.env` owner credentials (no user creation), active `client_sessions` revoker, and 60s QR pairing modal.
- [ ] **`P3-04` View 1 — 2D SVG/CSS Bot Village:** Town Square (`master`), dynamic ring of specialist cottages (1 per integration instance), star-road animated message packets, amber `!` HITL badges, and slide-over Villager Drawer (0-hop chat, live per-bot `llm_endpoints` `/v1/models` switcher, permissions, restart).
- [ ] **`P3-05` View 2 — Marketplace, LLM Endpoints & Provisioning Wizard:** Configure `llm_endpoints` (Mac mini oMLX + cloud), connect integrations, review/edit Master-proposed Layer 2 + Layer 3 + tool toggles, 1-click Activate.
- [ ] **`P3-06` View 3 & 4 — Chat Workspace, Approvals & Schedules:** SSE streaming chat (`master` + specialist switcher + `/api/v1/files` upload), 1-click HITL approval queue, Layer 2 drift diff reviewer, reminders/schedules manager, and live activity ticker.
- [ ] **`P3-07` View 5 — Memory & Prompt Inspector:** Search memories with `score_breakdown`, entity/timeline browser, conflict resolver, optimistic-locked Markdown editor (`if_match_hash`), and prompt version rollback.

## 3.3 Flutter Mobile App (`mobile/` — iOS & Android)
- [ ] **`P3-08` Mobile Core, LAN/VPN Config & QR Onboarding:** Configure iOS `NSAllowsLocalNetworking` + Android private-subnet `network_security_config.xml`, `mobile_scanner` 1-scan QR claim -> `flutter_secure_storage`, `dio` token-refresh + `Idempotency-Key` interceptor, and 1-call `/api/v1/bootstrap` on `AppLifecycleState.resumed`.
- [ ] **`P3-09` Mobile Village Roster & Disconnect-Safe Chat:** Compact 2D SVG Village / live status cards (`WS /api/v1/ws/village`), Master + direct-child SSE chat, lock-screen `?after_id=` delta catch-up, native OS voice dictation input, and camera/file Share Sheet upload (`/api/v1/files`).
- [ ] **`P3-10` Mobile 1-Tap Approvals, Schedules, Model Picker & Memory:** Live HITL Approve/Deny cards, reminder/schedule list, per-bot LLM model switcher, and mobile Memory/Markdown browser.

## 3.4 Phase 3 Exit Gate
- [ ] **`P3-11` Web & Mobile E2E Verification:** Vitest + Playwright smoke suite (`tests/ui/`) and `flutter test` widget/reconnect contract suite (`tests/mobile/`).
