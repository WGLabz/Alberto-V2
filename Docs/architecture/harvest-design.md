# Memory Harvest Architecture (Deterministic v2)

## Overview
**Memory Harvest** is a **100% deterministic, zero-LLM** background subsystem (`backend/src/alberto/harvest/`) that periodically sweeps explicit read-only MCP tools across connected OOB integrations, maps responses through canonical typed Pydantic property schemas (`harvest/schemas.py`), fuses cross-integration entities by strong aliases (`mac`, `ip`, `email`, provider IDs), and writes directly into `GraphRepository` + `VectorRepository` (`harvest/writer.py`).

Every OOB provider in `provisioning/catalog.py` MUST be registered 1:1 in `harvest/providers/__init__.py` (either deterministic harvester or explicit `mode="skip"` with reason) — enforced by CI contract test and documented in [adding-an-integration.md](adding-an-integration.md).

## Core Design Invariants
1. **Zero LLM, Zero Noise:** No `harvest-minion`, no `memory-agent` hop, no `graph-minion` hop. Each provider calls only its curated allowlist of read-only MCP tools (`ProviderHarvester.tools`), with `max_pages=15` pagination support.
2. **Read-Only Python Gate (Never Prompts):** Worker `POST /internal/harvest/call` enforces in Python that called tools are read-only (`read_only_hint=True` or unannotated `permission_class='read'`), non-destructive, enabled, and not quarantined. Credentials never leave worker processes.
3. **Canonical Typed Properties vs. Relationship Facts:**
   - Scalar attributes live **only** in `Entity.properties_json`, validated through `harvest/schemas.py` — see full attribute & relationship catalog in [entity-data-model.md](entity-data-model.md). Zero duplicate `PROP_*` rows in `Fact`.
   - Relationships (`IN_AREA`, `IN_GROUP`, `TRACKED_BY`, `MONITORED_BY`, `USES_INTEGRATION`, `WORKS_ON`, `HAS_GOAL`, `PAYS`, etc.) live in `Fact`.
4. **Provider Scope & Integration Ownership:**
   - On sync, `register.py` deterministically ensures `Integration` nodes, `Person --[USES_INTEGRATION]--> Integration` edges, and stamps `email_integration_id`/`drive_integration_id`/`calendar_integration_id` (+ `*_agent_id`) onto the owner `Person` node.
   - `gmail` and `google_drive` are `mode="skip"` (ownership-only on `Person`, zero inbox/drive sweeping).
   - `google_calendar` attaches a sorted `upcoming_events` array directly as a property on the Calendar `Integration` node (no transient `Event` node flood).
   - `home_assistant` + `iploom` fuse devices deterministically via `mac` and `ip` `EntityAlias` entries.
5. **User-Override Locks:** Any entity field or fact edited by a user sets `Entity.locked_fields_json` / `Fact.user_locked`. Harvester (`origin='harvest'`) never overwrites, supersedes, or closes locked items; conflicts are recorded in run telemetry and unlockable via `POST /api/v1/memory/locks/release`.
6. **Overlap Lock & Daily Midnight Reverse-Vetting:**
   - Single-flight `_run_lock` prevents overlapping harvest runs and startup recovery marks orphaned `running` rows `interrupted`.
   - `harvest/vetting.py` runs daily at `00:00–00:30` local `house_timezone` while holding `pipeline._run_lock` (blocking harvest), closing stale non-locked harvested facts when an entity's `item:<agent_id>` disappears from `harvest_items`.

## Data Flow
`HarvestScheduler` -> `HarvestPipeline` (single-flight lock) -> Worker `POST /internal/harvest/call` (explicit provider tools only) -> `ProviderHarvester.harvest()` -> per-item SHA delta (`harvest_items`) -> `HarvestWriter` (`EntityAlias` fusion + `schemas.py` normalization + user-lock enforcement) -> `GraphRepository` + `VectorRepository` -> `harvest_run_steps` + `harvest.run_progress` WS.

## Storage & API
- `backend/migrations/control/automation/0006_harvest.sql`: `harvest_recipes`, `harvest_items`, `harvest_runs`, `harvest_run_steps`, `harvest_settings`.
- `backend/migrations/control/registry/0003_harvest_flag.sql`: `agent_tool_permissions.harvest_enabled`.
- User API (`/api/v1/harvest/*`, owner/adult only, child `403`): `status`, `runs`, `runs/{run_id}`, `runs/{run_id}/bundle`, `recipes`, `PATCH recipes/{id}`, `POST recipes/bulk`, `POST run`, `DELETE data`, `PATCH settings`, plus `POST /api/v1/memory/locks/release`.
