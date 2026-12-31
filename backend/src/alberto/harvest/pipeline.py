"""Deterministic HarvestPipeline: ProviderHarvester -> Delta -> HarvestWriter (0 LLM)."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from contextlib import suppress
from datetime import UTC, datetime
from typing import Any, Literal

import structlog

from alberto.core.config import Settings
from alberto.core.ids import new_ulid
from alberto.harvest.providers import get_provider_harvester
from alberto.harvest.providers.base import HarvestContext, ProviderHarvestResult
from alberto.harvest.telemetry import RunRecorder
from alberto.harvest.worker_client import HarvestToolCaller
from alberto.harvest.writer import HarvestWriter
from alberto.stores import harvest as store

logger = structlog.get_logger(__name__)

WakeWorkerFn = Callable[[str], Awaitable[str]]
AgentMetaLookupFn = Callable[[], dict[str, dict[str, Any]]]


class HarvestBusyError(RuntimeError):
    """Raised when a harvest run or vetting job is already in progress."""


class HarvestPipeline:
    """Synchronous deterministic Memory Harvest orchestrator (zero LLM hops)."""

    def __init__(
        self,
        *,
        settings: Settings,
        caller: HarvestToolCaller,
        writer: HarvestWriter,
        wake_worker: WakeWorkerFn | None = None,
        agent_meta_lookup: AgentMetaLookupFn | None = None,
        village_bus: Any | None = None,
        is_sync_busy: Callable[[], bool] | None = None,
        sync_integrations: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self._settings = settings
        self._db = settings.control_db_path("automation")
        self._caller = caller
        self._writer = writer
        self._wake_worker = wake_worker
        self._agent_meta_lookup = agent_meta_lookup
        self._village_bus = village_bus
        self._is_sync_busy = is_sync_busy
        self._sync_integrations = sync_integrations
        self._run_lock = asyncio.Lock()

    @property
    def is_running(self) -> bool:
        return self._run_lock.locked() or bool(
            self._is_sync_busy is not None and self._is_sync_busy()
        )

    async def run_once(
        self,
        *,
        trigger: str = "manual",
        dry_run: bool = False,
        recipe_ids: list[str] | None = None,
        agent_id: str | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        if self.is_running:
            raise HarvestBusyError("A Memory Harvest run is already in progress")
        async with self._run_lock:
            return await self._execute_locked(
                trigger="dry_run" if dry_run else trigger,
                dry_run=dry_run,
                recipe_ids=recipe_ids,
                agent_id=agent_id,
                now=now,
            )

    async def rebuild(self, *, agent_id: str | None = None) -> dict[str, Any]:
        """Purge non-locked harvested data & delta cache, then run a fresh deterministic sweep."""
        if self.is_running:
            raise HarvestBusyError("A Memory Harvest run is already in progress")
        async with self._run_lock:
            graph = self._writer._graph  # noqa: SLF001
            vector = self._writer._vector  # noqa: SLF001
            purged_fact_ids = graph.purge_harvested_facts(agent_id=agent_id)
            if vector is not None:
                for fid in purged_fact_ids:
                    with suppress(Exception):
                        await vector.delete_by_source_id(fid)
            purged_entity_ids = graph.purge_harvest_only_entities(agent_id=agent_id)
            if vector is not None:
                for eid in purged_entity_ids:
                    with suppress(Exception):
                        await vector.delete_by_source_id(eid)
            cleared_items = await store.clear_harvest_items(self._db, agent_id=agent_id)
            res = await self._execute_locked(
                trigger="manual",
                dry_run=False,
                recipe_ids=None,
                agent_id=agent_id,
                now=None,
            )
            res["purged_facts"] = len(purged_fact_ids)
            res["purged_entities"] = len(purged_entity_ids)
            res["cleared_items"] = cleared_items
            return res

    async def _execute_locked(
        self,
        *,
        trigger: str,
        dry_run: bool,
        recipe_ids: list[str] | None,
        agent_id: str | None,
        now: datetime | None,
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        now_dt = (now or datetime.now(UTC)).astimezone(UTC)
        now_iso = now_dt.isoformat().replace("+00:00", "Z")
        run_id = new_ulid("hrun")

        cfg = await store.get_harvest_settings(self._db)
        fail_disable_after = int(cfg.get("fail_disable_after", "3"))
        max_pages = max(1, min(20, int(cfg.get("max_pages", "15"))))
        run_timeout_sec = max(15, min(600, int(cfg.get("run_timeout_sec", "300"))))
        sample_max_bytes = max(256, int(cfg.get("telemetry_sample_bytes", "4096")))

        if self._sync_integrations is not None and trigger in ("manual", "admin", "dry_run"):
            await self._sync_integrations()

        all_recipes = await store.list_recipes(self._db, agent_id=agent_id)
        if recipe_ids is not None:
            wanted = set(recipe_ids)
            recipes = [r for r in all_recipes if r["recipe_id"] in wanted]
        else:
            recipes = [r for r in all_recipes if r["enabled"] and r["status"] == "active"]

        await store.create_run(self._db, run_id=run_id, trigger=trigger, started_at=now_iso)
        rec = RunRecorder(
            self._db,
            run_id=run_id,
            sample_max_bytes=sample_max_bytes,
            village_bus=self._village_bus,
        )
        await rec.record(
            stage="schedule",
            status="ok",
            counts={"recipes": len(recipes), "dry_run": int(dry_run)},
        )

        # Stable primary recipe_id per agent across all recipes (unaffected by disabling a tool)
        primary_rid_by_agent: dict[str, str] = {}
        for r in sorted(all_recipes, key=lambda row: str(row["recipe_id"])):
            primary_rid_by_agent.setdefault(str(r["agent_id"]), str(r["recipe_id"]))

        # Group all active recipes by agent so partial scheduling never drops sibling tools
        active_by_agent: dict[str, list[dict[str, Any]]] = {}
        for r in all_recipes:
            if r["enabled"] and r["status"] == "active":
                active_by_agent.setdefault(str(r["agent_id"]), []).append(r)

        # Group selected recipes by agent_id so each provider runs once per integration
        by_agent: dict[str, list[dict[str, Any]]] = {}
        for r in recipes:
            by_agent.setdefault(str(r["agent_id"]), []).append(r)

        meta_map = self._agent_meta_lookup() if self._agent_meta_lookup is not None else {}

        total_calls = 0
        workers_woken = 0
        items_seen = 0
        added_n = 0
        changed_n = 0
        removed_n = 0
        entities_saved = 0
        facts_saved = 0
        conflicts_total = 0
        failed_agents: list[str] = []
        preview_entities: list[dict[str, Any]] = []
        preview_edges: list[dict[str, Any]] = []

        try:
            for aid, agent_recipes in by_agent.items():
                meta = meta_map.get(aid) or {}
                provider_id = str(meta.get("provider_id") or "")
                harvester = get_provider_harvester(provider_id)
                if harvester is None or harvester.mode != "deterministic":
                    continue

                # Wake worker on demand
                if self._wake_worker is not None:
                    wstatus = await self._wake_worker(aid)
                    if wstatus == "woke":
                        workers_woken += 1
                        await rec.record(stage="wake", status="ok", agent_id=aid)
                    elif wstatus == "failed":
                        err = f"Worker '{aid}' failed to start (check OAuth/logs)"
                        failed_agents.append(aid)
                        await rec.record(stage="wake", status="error", agent_id=aid, error=err)
                        if not dry_run:
                            for r in agent_recipes:
                                await store.record_recipe_failure(
                                    self._db,
                                    recipe_id=str(r["recipe_id"]),
                                    error=err,
                                    now_iso=now_iso,
                                    fail_disable_after=fail_disable_after,
                                )
                        continue

                scope: Literal["user", "global"] = (
                    "user" if meta.get("scope") == "user" else "global"
                )
                owner_id = str(
                    meta.get("owner_id") or ("system" if scope == "global" else "usr_primary")
                )
                owner_name = str(meta.get("owner_name") or "Owner")
                int_id = str(meta.get("integration_id") or aid)
                int_eid = str(meta.get("integration_entity_id") or f"integration_{aid}")
                int_name = str(meta.get("integration_name") or "")
                effective_recipes = active_by_agent.get(aid) or agent_recipes
                allowed_tools = {str(r["tool_name"]) for r in effective_recipes}

                ctx = HarvestContext(
                    agent_id=aid,
                    integration_id=int_id,
                    provider_id=provider_id,
                    owner_id=owner_id,
                    owner_name=owner_name,
                    scope=scope,
                    integration_entity_id=int_eid,
                    integration_name=int_name,
                    caller=self._caller,
                    recorder=rec,
                    allowed_tools=allowed_tools,
                    max_pages=max_pages,
                )

                try:
                    result: ProviderHarvestResult = await asyncio.wait_for(
                        harvester.harvest(ctx), timeout=float(run_timeout_sec)
                    )
                except Exception as exc:  # noqa: BLE001
                    err = f"{type(exc).__name__}: {exc}"
                    failed_agents.append(aid)
                    await rec.record(stage="call", status="error", agent_id=aid, error=err)
                    if not dry_run:
                        for r in agent_recipes:
                            await store.record_recipe_failure(
                                self._db,
                                recipe_id=str(r["recipe_id"]),
                                error=err,
                                now_iso=now_iso,
                                fail_disable_after=fail_disable_after,
                            )
                    continue

                total_calls += ctx.calls
                items_seen += len(result.entities)

                if result.auth_error or (result.errors and not result.entities):
                    failed_agents.append(aid)
                    if not dry_run:
                        err_text = "; ".join(result.errors)[:400] or "harvest_failed"
                        for r in agent_recipes:
                            await store.record_recipe_failure(
                                self._db,
                                recipe_id=str(r["recipe_id"]),
                                error=err_text,
                                now_iso=now_iso,
                                fail_disable_after=fail_disable_after,
                                auth_error=result.auth_error,
                            )
                    continue

                # Per-provider deterministic delta against harvest_items (stable agent primary_rid)
                primary_rid = primary_rid_by_agent.get(aid) or str(agent_recipes[0]["recipe_id"])
                prev_items = await store.get_recipe_items(self._db, primary_rid)
                prev_shas = {k: str(v.get("content_sha") or "") for k, v in prev_items.items()}

                changed_keys: set[str] = set()
                upserts: list[tuple[str, str, str]] = []
                for ikey, sha in result.item_shas.items():
                    if ikey not in prev_shas:
                        added_n += 1
                        changed_keys.add(ikey)
                    elif prev_shas[ikey] != sha:
                        changed_n += 1
                        changed_keys.add(ikey)
                    upserts.append((ikey, sha, "{}"))

                # Only delete missing items on a complete, error-free sweep of all declared tools
                can_prune_removed = not result.errors and set(harvester.tools).issubset(
                    allowed_tools
                )
                removed_keys = (
                    [k for k in prev_shas if k not in result.item_shas]
                    if can_prune_removed
                    else []
                )
                removed_n += len(removed_keys)

                changed_cnt = sum(
                    1
                    for k, s in result.item_shas.items()
                    if k in prev_shas and prev_shas[k] != s
                )
                await rec.record(
                    stage="delta",
                    status="ok",
                    agent_id=aid,
                    counts={
                        "entities": len(result.entities),
                        "edges": len(result.edges),
                        "added": sum(1 for k in result.item_shas if k not in prev_shas),
                        "changed": changed_cnt,
                        "removed": len(removed_keys),
                    },
                )

                if dry_run:
                    preview_entities.extend(e.model_dump(mode="json") for e in result.entities[:40])
                    preview_edges.extend(ed.model_dump(mode="json") for ed in result.edges[:40])
                    continue

                # Filter to new/changed entities + any endpoints referenced by their edges
                if changed_keys or not prev_shas:
                    if prev_shas:
                        changed_entity_keys = {
                            e.key
                            for e in result.entities
                            if e.item_key is None or e.item_key in changed_keys
                        }
                        filtered_edges = [
                            ed
                            for ed in result.edges
                            if ed.source_key in changed_entity_keys
                            or ed.target_key in changed_entity_keys
                        ]
                        needed_keys = set(changed_entity_keys)
                        for ed in filtered_edges:
                            needed_keys.add(ed.source_key)
                            needed_keys.add(ed.target_key)
                        to_write = ProviderHarvestResult(
                            entities=[e for e in result.entities if e.key in needed_keys],
                            edges=filtered_edges,
                            item_shas=result.item_shas,
                        )
                    else:
                        to_write = result
                    outcome = await self._writer.write_result(
                        to_write,
                        agent_id=aid,
                        scope=scope,
                        owner_id=owner_id,
                        builtin_keys={
                            "__owner__": ctx.owner_entity_id,
                            "__integration__": ctx.integration_entity_id,
                        },
                    )
                    entities_saved += outcome.entities_saved
                    facts_saved += outcome.facts_saved
                    conflicts_total += len(outcome.conflicts)
                    for conf in outcome.conflicts[:20]:
                        await rec.record(
                            stage="finalize",
                            status="conflict",
                            agent_id=aid,
                            sample=conf,
                        )
                    await store.apply_item_deltas(
                        self._db,
                        recipe_id=primary_rid,
                        upserts=upserts,
                        deletes=removed_keys,
                        now_iso=now_iso,
                    )
                elif removed_keys:
                    await store.apply_item_deltas(
                        self._db,
                        recipe_id=primary_rid,
                        upserts=[],
                        deletes=removed_keys,
                        now_iso=now_iso,
                    )

                for r in effective_recipes:
                    await store.record_recipe_success(
                        self._db,
                        recipe_id=str(r["recipe_id"]),
                        now_iso=now_iso,
                        interval_sec=int(r["interval_sec"]),
                    )

            dur_ms = int(round((time.perf_counter() - t0) * 1000.0))
            if dry_run:
                status = "ok"
            elif failed_agents and entities_saved == 0 and added_n == 0 and changed_n == 0:
                status = "partial"
            elif added_n == 0 and changed_n == 0 and removed_n == 0 and not failed_agents:
                status = "no_delta"
            else:
                status = "partial" if failed_agents else "ok"

            decision = (
                f"deterministic: {entities_saved}E / {facts_saved}F saved"
                if not dry_run
                else f"dry_run: {len(preview_entities)}E / {len(preview_edges)} edges previewed"
            )
            await rec.record(
                stage="finalize",
                status="ok",
                counts={
                    "entities_saved": entities_saved,
                    "facts_saved": facts_saved,
                    "conflicts": conflicts_total,
                },
            )
            await store.finish_run(
                self._db,
                run_id=run_id,
                status=status,
                duration_ms=dur_ms,
                counts={
                    "recipes": len(recipes),
                    "calls": total_calls,
                    "workers_woken": workers_woken,
                    "items_seen": items_seen,
                    "added": added_n,
                    "changed": changed_n,
                    "removed": removed_n,
                    "clusters": len(by_agent),
                    "minion_calls": 0,
                    "entities_saved": entities_saved,
                    "facts_saved": facts_saved,
                    "conflicts": conflicts_total,
                },
                memory_decision=decision,
            )
            out: dict[str, Any] = {
                "run_id": run_id,
                "status": status,
                "dry_run": dry_run,
                "calls": total_calls,
                "added": added_n,
                "changed": changed_n,
                "removed": removed_n,
                "entities_saved": entities_saved,
                "facts_saved": facts_saved,
                "conflicts": conflicts_total,
                "duration_ms": dur_ms,
            }
            if dry_run:
                out["bundle"] = {
                    "run_id": run_id,
                    "entities": preview_entities,
                    "edges": preview_edges,
                }
            return out
        except Exception as exc:  # noqa: BLE001
            dur_ms = int(round((time.perf_counter() - t0) * 1000.0))
            err_msg = f"{type(exc).__name__}: {exc}"
            logger.exception("harvest_run_failed", run_id=run_id, error=err_msg)
            await store.finish_run(
                self._db,
                run_id=run_id,
                status="failed",
                duration_ms=dur_ms,
                counts={
                    "recipes": len(recipes),
                    "calls": total_calls,
                    "workers_woken": workers_woken,
                    "items_seen": items_seen,
                    "added": added_n,
                    "changed": changed_n,
                    "removed": removed_n,
                    "entities_saved": entities_saved,
                    "facts_saved": facts_saved,
                    "conflicts": conflicts_total,
                },
                error=err_msg,
            )
            return {"run_id": run_id, "status": "failed", "error": err_msg}
