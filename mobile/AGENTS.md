---
description: Flutter Mobile App conventions and shared /api/v1 resilience rules for Alberto v2 (mobile/).
---

# Mobile App Rules (`mobile/`)

## 1. Thin Shared `/api/v1` Client
- Consume the **exact same `/api/v1/*` REST, SSE, and `WS /api/v1/ws/village` endpoints** as `ui/`. Never introduce a separate mobile BFF.
- **Design System Parity:** Mirror the exact color, spacing, radius, status-badge, and error-UX tokens defined in [`../docs/architecture/ui-ux-design-system.md`](../docs/architecture/ui-ux-design-system.md) inside `lib/shared/theme.dart` so `mobile/` and `ui/` feel like one cohesive product.
- Generate typed Dart models from `/api/v1/openapi.json` (`swagger_parser`) and keep shared HTTP/WS/auth clients in `lib/api/` and reusable widgets in `lib/shared/`.
- State management: `flutter_riverpod` + `go_router`.

## 2. Mobile Resilience & Security Rules
- **Auth & Pairing:** 1-scan QR pairing (`mobile_scanner` -> `POST /api/v1/auth/pair/claim`); store `access_token` & `refresh_token` strictly in `flutter_secure_storage` (iOS Keychain / Android Keystore).
- **Network Handoff:** Attach `Idempotency-Key` header on all mutating `POST` calls in the `dio` interceptor so Wi-Fi <-> Home VPN retries never duplicate chat turns or approvals.
- **Lock-Screen Resume:** On `AppLifecycleState.resumed`, call `GET /api/v1/bootstrap?since_event_id=<n>`, catch up active chat via `GET /api/v1/sessions/{id}/messages?after_id=<id>`, and reconnect `WS /api/v1/ws/village` using a fresh `POST /api/v1/auth/ws-ticket`.
- **Private LAN/VPN Transport:** Configure private-subnet HTTP exceptions in iOS `Info.plist` (`NSAllowsLocalNetworking`) and Android `network_security_config.xml`.
- Place all Flutter tests in `../tests/mobile/`.
