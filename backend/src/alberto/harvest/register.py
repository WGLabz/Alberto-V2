"""Modular Hub registration entrypoint for Deterministic Memory Harvest (`register_harvest`)."""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass
from typing import Any

from alberto.agents.bots.memory.graph import GraphRepository
from alberto.agents.bots.memory.ops_db import (
    ensure_entity_type_registered,
    ensure_predicate_registered,
)
from alberto.core.config import Settings
from alberto.harvest.api import build_harvest_status_summary, create_harvest_v1_router
from alberto.harvest.pipeline import HarvestPipeline
from alberto.harvest.providers import get_provider_harvester
from alberto.harvest.scheduler import HarvestScheduler
from alberto.harvest.vetting import run_reverse_vetting
from alberto.harvest.worker_client import WorkerHarvestClient
from alberto.harvest.writer import HarvestWriter
from alberto.stores import harvest as store


@dataclass
class HarvestRuntime:
    pipeline: HarvestPipeline
    scheduler: HarvestScheduler
    on_startup: Callable[[], Awaitable[None]]
    tick: Callable[[], Awaitable[None]]
    status_summary: Callable[[], Awaitable[dict[str, Any]]]
    v1_router: Any | None = None


def _make_recipe_id(agent_id: str, tool_name: str) -> str:
    digest = hashlib.sha256(f"{agent_id}:{tool_name}".encode()).hexdigest()[:12]
    return f"hrec_{digest}"


def register_harvest(
    *,
    settings: Settings,
    hub: Any,
    graph: GraphRepository,
    village_bus: Any | None = None,
    chat_idle_event: asyncio.Event | None = None,
    observer_lock: asyncio.Lock | None = None,
    wake_worker: Callable[[str], Awaitable[Any]] | None = None,
    auth: Any | None = None,
    vector: Any | None = None,
) -> HarvestRuntime:
    """Wire Deterministic Memory Harvest into Hub with minimal coupling (0 LLM hops)."""
    auto_db = settings.control_db_path("automation")
    reg_db = settings.control_db_path("registry")

    def _lookup_registered(agent_id: str) -> Any | None:
        if hasattr(hub, "get_registered"):
            return hub.get_registered(agent_id)
        if hasattr(hub, "get_worker"):
            return hub.get_worker(agent_id)
        return None

    async def _resolve_worker(agent_id: str) -> tuple[str, str] | None:
        reg = _lookup_registered(agent_id)
        if reg is None and wake_worker is not None:
            reg = await wake_worker(agent_id)
        if reg is None:
            return None
        tok = getattr(reg, "worker_bearer_token", None) or getattr(reg, "worker_token", "")
        return (str(reg.base_url), str(tok))

    async def _wake_worker_status(agent_id: str) -> str:
        if _lookup_registered(agent_id) is not None:
            return "already_awake"
        if wake_worker is None:
            return "failed"
        reg = await wake_worker(agent_id)
        return "woke" if reg is not None else "failed"

    def _is_worker_awake(agent_id: str) -> bool:
        return _lookup_registered(agent_id) is not None

    agent_meta_cache: dict[str, dict[str, Any]] = {}
    sync_ticks = {"n": 0}

    async def _sync_all_integrations() -> None:
        rows = await store.list_integration_agents_with_tools(reg_db)
        user_names: dict[str, str] = {}
        if auth is not None and hasattr(auth, "list_users"):
            with suppress(Exception):
                for u in await auth.list_users():
                    user_names[str(u.id)] = str(getattr(u, "display_name", "") or u.id)

        active_ids: set[str] = set()
        new_meta: dict[str, dict[str, Any]] = {}

        for row in rows:
            aid = str(row["agent_id"])
            active_ids.add(aid)
            provider_id = str(row.get("provider_id") or "")
            int_id = str(row["integration_id"])
            raw_owner = row.get("owner_user_id")
            scope = "user" if raw_owner else "global"
            owner_id = str(raw_owner) if raw_owner else "system"
            person_user_id = str(raw_owner) if raw_owner else "usr_primary"
            int_name = str(row.get("agent_name") or aid).strip()
            if int_name.endswith(" Agent"):
                int_name = int_name[:-6].strip()
            person_eid = (
                "owner" if person_user_id == "usr_primary" else f"person_{person_user_id.lower()}"
            )
            default_pname = "Owner" if person_eid == "owner" else person_user_id
            owner_name = user_names.get(person_user_id) or default_pname

            # Deterministically ensure Integration node + Person --[USES_INTEGRATION]--> Integration
            int_eid = f"integration_{aid.replace('-', '_')}"
            with suppress(Exception):
                existing_eid = graph.find_entity_by_alias(
                    "integration_id", int_id, scope=scope, owner_id=owner_id
                )
                if not existing_eid:
                    slug = "-".join(int_name.lower().split())
                    by_key = graph.find_entity_by_normalized_key(
                        f"integration:{slug}", scope=scope, owner_id=owner_id
                    )
                    if by_key is not None:
                        existing_eid = str(by_key["id"])
                int_eid = existing_eid or int_eid
                await ensure_entity_type_registered(settings, "Integration")
                await ensure_predicate_registered(settings, "USES_INTEGRATION")
                await graph.upsert_entity(
                    entity_type="Integration",
                    canonical_name=int_name,
                    scope=scope,
                    owner_id=owner_id,
                    entity_id=int_eid,
                    properties={
                        "provider_id": provider_id,
                        "agent_id": aid,
                        "integration_id": int_id,
                        "owner_user_id": owner_id,
                        "status": "active",
                    },
                    origin="harvest",
                    source="harvest:ownership",
                )
                graph.add_alias(
                    entity_id=int_eid,
                    kind="integration_id",
                    value=int_id,
                    scope=scope,
                    owner_id=owner_id,
                )
                await graph.upsert_fact(
                    predicate="USES_INTEGRATION",
                    subject_id=person_eid,
                    object_id=int_eid,
                    statement=f"{owner_name} uses {int_name}",
                    scope=scope,
                    owner_id=owner_id,
                    source_tier=1,
                    source_type="harvest",
                    origin="harvest",
                    source="harvest:ownership",
                )
                person_int_prop_map = {
                    "gmail": ("email_integration_id", "email_agent_id"),
                    "caldav_imap": ("email_integration_id", "email_agent_id"),
                    "google_drive": ("drive_integration_id", "drive_agent_id"),
                    "google_calendar": ("calendar_integration_id", "calendar_agent_id"),
                }
                if provider_id in person_int_prop_map:
                    id_key, agent_key = person_int_prop_map[provider_id]
                    await ensure_entity_type_registered(settings, "Person")
                    await graph.upsert_entity(
                        entity_type="Person",
                        canonical_name=owner_name,
                        scope="global" if person_eid == "owner" else "user",
                        owner_id="system" if person_eid == "owner" else owner_id,
                        entity_id=person_eid,
                        properties={id_key: int_id, agent_key: aid},
                        origin="harvest",
                        source="harvest:ownership",
                    )

            new_meta[aid] = {
                "provider_id": provider_id,
                "integration_id": int_id,
                "integration_entity_id": int_eid,
                "integration_name": int_name,
                "owner_id": owner_id,
                "owner_name": owner_name,
                "scope": scope,
            }

            # Register ONLY the explicit declared tools of the deterministic ProviderHarvester
            harvester = get_provider_harvester(provider_id)
            discovered_names = {str(t["tool_name"]) for t in (row.get("tools") or [])}
            existing_rows = await store.list_recipes(auto_db, agent_id=aid)
            existing_by_tool = {str(r["tool_name"]): r for r in existing_rows}

            if harvester is None or harvester.mode != "deterministic":
                # Remove any stale recipes for skipped providers
                for old in existing_rows:
                    await store.delete_recipe(auto_db, str(old["recipe_id"]))
                continue

            declared = set(harvester.tools)
            # Prune recipes removed from allowlist or disabled/harvest_enabled=0 in Tool Shed
            for old_tool, old_row in existing_by_tool.items():
                if old_tool not in declared or (
                    discovered_names and old_tool not in discovered_names
                ):
                    await store.delete_recipe(auto_db, str(old_row["recipe_id"]))

            for tool_name in harvester.tools:
                if discovered_names and tool_name not in discovered_names:
                    continue
                if tool_name in existing_by_tool:
                    continue
                await store.upsert_recipe(
                    auto_db,
                    recipe_id=_make_recipe_id(aid, tool_name),
                    agent_id=aid,
                    tool_name=tool_name,
                    source="template",
                    spec_json="{}",
                    interval_sec=harvester.default_interval_sec,
                    volatility="slow",
                    wake_policy="wake",
                    scope=scope,
                    owner_id=owner_id if scope == "user" else None,
                    enabled=True,
                    status="active",
                    schema_hash=f"det:{provider_id}:{tool_name}",
                )

        # Clean recipes for removed agents
        all_existing = await store.list_recipes(auto_db)
        for row in all_existing:
            if str(row["agent_id"]) not in active_ids:
                await store.delete_recipe(auto_db, str(row["recipe_id"]))

        agent_meta_cache.clear()
        agent_meta_cache.update(new_meta)

    caller = WorkerHarvestClient(_resolve_worker)
    writer = HarvestWriter(settings=settings, graph=graph, vector=vector)
    pipeline = HarvestPipeline(
        settings=settings,
        caller=caller,
        writer=writer,
        wake_worker=_wake_worker_status,
        agent_meta_lookup=lambda: agent_meta_cache,
        village_bus=village_bus,
        is_sync_busy=(observer_lock.locked if observer_lock is not None else None),
        sync_integrations=_sync_all_integrations,
    )

    async def _run_vetting(local_date: str) -> dict[str, Any]:
        return await run_reverse_vetting(
            automation_db=auto_db,
            graph=graph,
            pipeline=pipeline,
            local_date_str=local_date,
            vector=vector,
        )

    scheduler = HarvestScheduler(
        automation_db=auto_db,
        pipeline=pipeline,
        chat_idle_event=chat_idle_event,
        is_worker_awake=_is_worker_awake,
        on_retention_prune=lambda: graph.prune_stale_harvested_facts(older_than_days=180),
        vetting_fn=_run_vetting,
        house_timezone=settings.house_timezone,
    )

    async def _on_startup() -> None:
        await store.recover_interrupted_runs(auto_db)
        await _sync_all_integrations()

    async def _tick() -> None:
        sync_ticks["n"] += 1
        if sync_ticks["n"] % 20 == 0:
            await _sync_all_integrations()
        await scheduler.tick()

    async def _status_summary() -> dict[str, Any]:
        return await build_harvest_status_summary(settings=settings, pipeline=pipeline)

    v1_router = (
        create_harvest_v1_router(
            settings=settings, auth=auth, pipeline=pipeline, graph=graph, vector=vector
        )
        if auth is not None
        else None
    )

    return HarvestRuntime(
        pipeline=pipeline,
        scheduler=scheduler,
        on_startup=_on_startup,
        tick=_tick,
        status_summary=_status_summary,
        v1_router=v1_router,
    )
