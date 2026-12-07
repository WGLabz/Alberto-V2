# Phase 6 Tracker — Flutter Mobile App (`mobile/` — iOS & Android)

**Goal:** Ship the native cross-platform **Flutter Mobile App** consuming the exact same `/api/v1` REST, SSE, and `WS /api/v1/ws/village` contract as `ui/` over private LAN and Home VPN — zero separate mobile BFF.
**Spec References:** [api-v1-design.md](../architecture/api-v1-design.md) · [ui-ux-design-system.md](../architecture/ui-ux-design-system.md) · [../../mobile/AGENTS.md](../../mobile/AGENTS.md)

---

## 6.1 Mobile Foundation, Theme Parity & Onboarding (`mobile/`)
- [ ] **`P6-01` Dart OpenAPI Client & Shared Theme Tokens:** Generate typed Dart `dio` models (`mobile/lib/api/` via `swagger_parser`) from `/api/v1/openapi.json` and mirror dark/light design tokens from `ui-ux-design-system.md` in `mobile/lib/shared/theme.dart` + reusable widgets.
- [ ] **`P6-02` LAN/VPN Networking, `.env` Login & 1-Scan QR Pairing:** Configure iOS `NSAllowsLocalNetworking` + Android private-subnet `network_security_config.xml`, `mobile_scanner` 1-scan QR claim (`POST /api/v1/auth/pair/claim`) + direct login fallback, `flutter_secure_storage` Keychain/Keystore persistence, `dio` refresh + `Idempotency-Key` interceptor, and 1-call `/api/v1/bootstrap` on `AppLifecycleState.resumed`.

## 6.2 Core Mobile Surfaces
- [ ] **`P6-03` Mobile Village Roster & Disconnect-Safe Chat:** Compact pinch-zoomable 2D SVG Village + live status cards (`WS /api/v1/ws/village`), Butler + direct-bot SSE chat, lock-screen `?after_id=` delta catch-up, native OS voice dictation input, and camera/file Share Sheet upload (`/api/v1/files`).
- [ ] **`P6-04` 1-Tap Approvals, Schedules, Model Picker & Memory Inspector:** Live HITL Approve/Deny cards, conversational reminder/schedule list, per-bot `llm_endpoints` model switcher, and mobile Memory/Markdown browser (`if_match_hash`).

## 6.3 Phase 6 Exit Gate
- [ ] **`P6-05` Flutter Test & Reconnect Verification:** `flutter test` widget, `Idempotency-Key`, and lock-screen SSE catch-up contract suite (`tests/mobile/`).
