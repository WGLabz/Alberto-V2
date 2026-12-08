---
description: Frontend Vue 3, Global CSS Variables, and reusable component rules for Alberto v2 Web App (ui/).
---

# Web App Rules (`ui/`)

## 1. Stack & Reusability
- **Framework:** **Vue 3** (`<script setup lang="ts">`) + Vite + TypeScript + Pinia + Vue Router. **Do not add React, Tailwind, or heavy CSS frameworks.**
- **Design System Spec:** Follow [`../docs/architecture/ui-ux-design-system.md`](../docs/architecture/ui-ux-design-system.md) for exact CSS token names, base component props/variants, 2D Village visual states, and `/api/v1` error UX mapping.
- **Compact App Shell:** Build a compact UI with a fixed `48px` **Top App Bar** (theme toggle, hub/oMLX status, HITL badge, QR pair, logout) and a **collapsed-by-default (`56px`), expandable (`220px`) left sidebar**. Support both **Light and Dark themes** via `[data-theme]` CSS variable overrides.
- **Login-Only Auth:** Render a clean Login Page authenticating against `.env`-sourced single-owner credentials (`POST /api/v1/auth/login`). **Never** add user registration or signup flows.
- **Global CSS Variables Only:** Define all design tokens (colors, surfaces, typography, spacing scale, border radii, shadows, z-index layers, transition timings) as `:root` CSS custom properties in `src/styles/` (`variables.css`, `base.css`, `layout.css`). Components must reference `var(--...)` tokens — never scatter raw hex colors or magic pixel values across SFCs. Use crisp subtle corners (`--radius-sm: 6px`); never use full-rounded `9999px` pills on badges, chips, buttons, or HUD bars (`--radius-full` strictly for circular dots/avatars).
- **Reusable Base Primitives (`src/components/base/`):** Build shared UI controls once (`BaseButton`, `BaseCard`, `BaseModal`, `BaseDrawer`, `BaseBadge`, `BaseInput`, `ApprovalCard`, `MarkdownViewer`) and compose the unified split-pane HQ (`ChatView` + `@vue-flow/core` `BotVillageMap`) and secondary views (`Marketplace`, `Approvals`, `Memory`) from them.
- **Reusable Logic (`src/composables/`):** Centralize `/api/v1` auth/refresh (`useApi`), shared singleton Village WebSocket (`useVillageWs`), and SSE streaming (`useChatStream`) in composables — never duplicate `fetch` or WebSocket wiring inside views.

## 2. Thin Client & API Contract
- Zero client-side business logic, permission enforcement, or direct connections to worker ports or SQLite.
- Generate TypeScript API types directly from `/api/v1/openapi.json` (`npm run gen:api` -> `src/api/schema.d.ts`).
- 3D Bot Village (`src/village3d/`) uses lazy-loaded **Three.js** procedural low-poly geometry with adaptive frame pacing, on-demand Hide/Show 3D Eco mode (0% GPU when hidden/backgrounded), and pluggable `PropRegistry` props; keep `src/village/` 2D primitives intact until fully retired.
- Place all UI unit & Playwright tests in `../tests/ui/{unit,e2e}/`.
