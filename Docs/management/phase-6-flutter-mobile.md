# Phase 6 Tracker — Flutter Mobile App (`mobile/` — iOS & Android)

**Goal:** Ship the native cross-platform **Flutter Mobile App** consuming the exact same `/api/v1` REST, SSE, and `WS /api/v1/ws/village` contract as `ui/` over private LAN and Home VPN — zero separate mobile BFF.
**Spec References:** [api-v1-design.md](../architecture/api-v1-design.md) · [ui-ux-design-system.md](../architecture/ui-ux-design-system.md) · [../../mobile/AGENTS.md](../../mobile/AGENTS.md)

---

## 6.1 Mobile Foundation, Theme Parity & Onboarding (`mobile/`)
- [x] **`P6-01` Dart OpenAPI Client & Shared Theme Tokens:** Typed Dart `dio` models & client (`mobile/lib/api/{models,api_client,auth_storage,village_ws}.dart`) and exact Light/Dark design tokens from `ui-ux-design-system.md` in `mobile/lib/shared/theme.dart` + reusable widgets (`StatusBadge`, `SurfaceCard`, `AppShell`).
- [x] **`P6-02` LAN/VPN Networking, `.env` Login & 1-Scan QR Pairing:** Configured iOS `NSAllowsLocalNetworking` + Android private-subnet `network_security_config.xml`, `mobile_scanner` 1-scan QR claim (`POST /api/v1/auth/pair/claim`) + direct login fallback, `flutter_secure_storage` Keychain/Keystore persistence, `dio` 401 refresh + `Idempotency-Key` interceptor, and 1-call `/api/v1/bootstrap` on `AppLifecycleState.resumed`.

## 6.2 Core Mobile Surfaces
- [x] **`P6-03` Mobile Village Roster & Disconnect-Safe Chat:** Compact pinch-zoomable 2D SVG Village + live status cards (`WS /api/v1/ws/village`), Butler + direct-bot SSE chat, lock-screen `?after_id=` delta catch-up, native OS voice dictation input, and file upload (`/api/v1/files`).
- [x] **`P6-04` 1-Tap Approvals, Schedules, Model Picker & Memory Inspector:** Live HITL Approve/Deny cards (`tool_args_hash`), conversational reminder/schedule list, per-bot `llm_endpoints` model switcher (`AgentDetailSheet`), and mobile Memory/Markdown viewer/editor (`if_match_hash`).

## 6.3 Phase 6 Exit Gate
- [x] **`P6-05` Flutter Test & Reconnect Verification:** `flutter analyze` (`0` issues) + `flutter test ../tests/mobile/alberto_mobile_test.dart` (`4/4` passed: QR claim, `Idempotency-Key`, SSE parser, lock-screen `?after_id=` delta catch-up, Light/Dark theme widgets).
