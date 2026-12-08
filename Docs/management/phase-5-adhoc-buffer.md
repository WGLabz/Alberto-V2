# Phase 5 Tracker — Ad-Hoc & Intermediate Enhancements (Placeholder)

**Goal:** Reserved buffer phase for ad-hoc features, integrations, performance tuning, or hardening planned between Phase 4 and the Phase 6 Flutter Mobile App.
**Spec References:** [backlog.md](./backlog.md) · [implementation-roadmap.md](../architecture/implementation-roadmap.md)

---

## 5.1 Completed Ad-Hoc Enhancements
- [x] **`P5-01` 3D Agents Village (Three.js + Living Valley World + Eco Mode):** Replaced HQ right-pane 2D map with lazy-loaded procedural Three.js 3D Village (`ui/src/village3d/`) featuring:
  - Multi-avenue valley city grid, East Outskirts Office Campus, tiered homes (Master Manor, Bot Cottages, Minion Pods), Tool Shed Workshop (live tool-icon pegboard + pop-out wrench-bot on `helper.invoked`), Bistro, Bakery, Bookshop, Grand Cinema, Clocktower, West Playground, East Lakeside Pool, alpine mountain range, valley highway tunnels, traffic, and wildlife.
  - Humanoid age/stature characters (matured Master, adult Bots, kid Minions) with awake/sleep window lights, idle venue rotation & indoor home visits, shared `VehicleManager` bicycle/e-scooter fleet with parking zones & idle rebalancing, road-following routing with hard water/fence collision guards, and `localStorage` story/reload continuity.
  - Real-time local clock Day/Night sky cycle (`Dawn`/`Day`/`Dusk`/`Night` + manual preview), smooth `City`/`Office`/`Master`/`Follow` camera presets, adaptive FPS, and on-demand `0%` GPU Hide/Show 3D Eco Mode (`tests/ui/unit/Village3D.spec.ts`).
- [x] **`P5-02` Memory Observer Cold-Wake Resilience:** Raised `chat.turn_completed` EventBus timeout (`45s` -> `120s`, `2.0s` backoff) and evicted stale `memory-agent` registration on `httpx.ConnectError` in `backend/src/alberto/hub/app.py` so retries cleanly re-wake sleeping workers.

## 5.2 Remaining Buffer
- [ ] **`P5-03` *(Placeholder)* Promote Selected `backlog.md` / Ad-Hoc Items:** Pull any remaining emergent integrations, `infra/` hardening (`BKL-04`), or UX improvements into this tracker before starting Phase 6.
