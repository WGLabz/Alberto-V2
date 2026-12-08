# Alberto v2 — Local-First Personal AI Butler

Clean-slate, local-first multi-agent AI butler built on a strict **Master–Child Star Topology** (`Butler ↔ Mesh Hub ↔ Bots / Helpers`), domain-partitioned embedded SQLite WAL stores, first-class bi-temporal **Memory Bot** (LadybugDB + Markdown + derived Chroma), OOB **Browser Bot** (Playwright), and a single mobile-ready **`/api/v1`** contract shared by the **Vite + Vue 3 Web App (`ui/`)** and **Flutter Mobile App (`mobile/`)**.

## Self-Contained Monorepo Structure

| Folder | Purpose |
|---|---|
| [`backend/`](./backend/) | Python `3.12+` (`alberto` reusable shared modules in `core/`, `models/` Pydantic v2, `worker/` shell, FastAPI `/api/v1` + `/internal`, `agents/{butler,bots,helpers}`, domain-split `migrations/`, first-party `mcps/`) |
| [`ui/`](./ui/) | Vite + **Vue 3** + TypeScript Web App with global CSS custom properties (`src/styles/`), reusable base components (`src/components/base/`), composables & lazy-loaded **Three.js 3D Agents Village** (with on-demand `0%` GPU Eco Mode) |
| [`mobile/`](./mobile/) | Flutter iOS/Android Mobile App consuming the exact same `/api/v1` contract |
| [`infra/`](./infra/) | Single-container multi-UID `Dockerfile`, `docker-compose.yml` & `/data` bind-mount `entrypoint.sh` |
| [`scripts/`](./scripts/) | Operational, DB & POC helper scripts (invoked via root [`./butler.sh`](./butler.sh)) |
| [`tests/`](./tests/) | Unified test suites across `backend/`, `ui/`, `mobile/`, and cross-stack `integration/` |
| [`data/`](./data/) | Runtime persistent volume mount (`../data:/data` in Docker; gitignored runtime state) |
| [`docs/`](./docs/) | Frozen architecture specs ([`docs/architecture/`](./docs/architecture/)) & phase task trackers ([`docs/management/`](./docs/management/README.md)) |

## Quick Start (Interactive Menu)

```bash
cp .env.example .env       # Configure ALBERTO_* and remote Mac mini oMLX endpoint
./butler.sh                # Launch interactive menu (or: ./butler.sh dev)
```

## Documentation & Trackers

- **Execution Trackers & Backlog:** [docs/management/README.md](./docs/management/README.md)
- **Architecture Index & Decisions:** [docs/architecture/architecture-review.md](./docs/architecture/architecture-review.md) · [open-decisions.md](./docs/architecture/open-decisions.md)
- **Shared Web + Flutter API & UI/UX Specs:** [docs/architecture/api-v1-design.md](./docs/architecture/api-v1-design.md) · [docs/architecture/ui-ux-design-system.md](./docs/architecture/ui-ux-design-system.md)
- **Control Plane & Split SQLite Schemas:** [docs/architecture/control-plane-design.md](./docs/architecture/control-plane-design.md)
- **Memory Agent Architecture Suite:** [docs/architecture/memory-agent/README.md](./docs/architecture/memory-agent/README.md) · [ARCHITECTURE_FREEZE.md](./docs/architecture/memory-agent/ARCHITECTURE_FREEZE.md)
