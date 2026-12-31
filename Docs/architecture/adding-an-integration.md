# Adding a New OOB Integration to Alberto v2

Every out-of-the-box (OOB) integration shipped in Alberto v2 MUST complete all **4 steps** below so the integration works in Chat, Governance, Memory Vault, and Deterministic Memory Harvest.

> [!IMPORTANT]
> CI enforces Step 3 via `tests/backend/harvest/test_providers_and_contract.py::test_every_catalog_provider_has_harvest_registration`. Adding a preset to `catalog.py` without registering a harvester (or explicit `skip`) will fail `./butler.sh test`.

---

## Step 1 — Catalog Preset & Transport (`provisioning/catalog.py`)
1. Add a `ProviderPreset` entry in `backend/src/alberto/provisioning/catalog.py` with a unique `provider_id` (snake_case, e.g. `home_assistant`, `iploom`, `invento`).
2. Configure `auth_type` (`oauth2`, `api_key`, `none`, etc.), `transport` (`http` or `stdio`), and any required credential fields.
3. If the integration ships a built-in local stdio MCP server, place it in `backend/src/alberto/mcps/<provider_id>_mcp.py` and annotate read-only tools with `ToolAnnotations(readOnlyHint=True)`.

## Step 2 — Shipped Bot Templates (`agents/templates/<provider_id>/`)
Create IDE-editable template files under `backend/src/alberto/agents/templates/<provider_id>/`:
- `prompt.md` — Specialist role, safety rules, and output formatting.
- `skills.md` — Tool usage guidance and preferred workflows.
- `soul.md` — Valid `SoulDirector` YAML frontmatter + persona summary.

*(Never hardcode provider prompt text inline in `provisioning/service.py`.)*

## Step 3 — Deterministic Memory Harvester (`harvest/providers/`)
Create or add a `ProviderHarvester` subclass under `backend/src/alberto/harvest/providers/` and register it in `PROVIDER_REGISTRY` (`backend/src/alberto/harvest/providers/__init__.py`):

### Option A: Deterministic Harvester (`mode = "deterministic"`)
- Declare `provider_id` (matching `catalog.py` 1:1), `default_interval_sec`, and `tools: tuple[str, ...]` (**strict allowlist** of only the 1–5 high-signal read-only tools — never include logs, raw history, diagnostics, or fast-changing telemetry).
- Implement `async def harvest(self, ctx: HarvestContext) -> ProviderHarvestResult`:
  - Call tools via `ctx.call_tool(...)` or `ctx.call_paginated_list(...)`.
  - Map responses into typed `HarvestEntity` and `HarvestEdge` objects:
    - **Properties (`Entity.properties_json`):** Scalar attributes validated against canonical models in `backend/src/alberto/harvest/schemas.py` (`DeviceProps`, `PersonProps`, `AreaProps`, `PlaceProps`, `EventProps`, `DocumentProps`, `ProjectProps`, `StorageBoxProps`, `FinancialItemProps`, `IntegrationDigestProps`). Add new canonical models to `schemas.py` when introducing a new domain type.
    - **Facts (`Fact` table):** Emit ONLY meaningful relationships between entities (`IN_AREA`, `TRACKED_BY`, `MONITORED_BY`, `ATTENDS`, `WORKS_ON`, `OWNS_FILE`, `HAS_GOAL`, etc.) — never emit duplicate `PROP_*` facts for scalar properties.
    - **Strong Fusion Aliases (`EntityAlias`):** Always populate cross-integration keys (`mac`, `ip`, `email`, plus provider-specific IDs like `ha_device`, `iploom_device`, `gcal_event`) so `HarvestWriter` deterministically merges entities across integrations.
    - **Reverse-Vetting Provenance:** Set `item_key` on each durable entity so daily midnight reverse-vetting (`harvest/vetting.py`) automatically closes stale non-locked facts if the item is deleted from the source system.
    - **Anti-Noise:** Never create individual nodes for newsletters, promos, or `noreply@` senders — roll bulk/inbox counts into a single `IntegrationDigest` entity.

### Option B: Explicit Skip (`mode = "skip"`)
If the integration is stateless (routing, web search) or fast-changing telemetry (weather, live market prices), register `_SkippedProviderHarvester("<provider_id>", "<reason>")` in `PROVIDER_REGISTRY` so Harvest never wakes the worker or stores ephemeral noise.

## Step 4 — Tests & Verification
1. Add a fixture unit test for your harvester in `tests/backend/harvest/test_providers_and_contract.py` verifying:
   - Only declared read-only tools are called.
   - Emitted entities pass canonical schema validation in `harvest/schemas.py`.
   - Strong fusion aliases (`mac`/`ip`/`email`) and `item_key` provenance are populated.
2. Run:
   ```bash
   cd backend && python -m pytest -c pyproject.toml ../tests/backend/harvest/
   ```
   Confirm `test_every_catalog_provider_has_harvest_registration` passes.
