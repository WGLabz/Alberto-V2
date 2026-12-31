"""REST API routers for Memory Harvest (/api/v1/harvest/*, lock release & admin routes)."""

from __future__ import annotations

from contextlib import suppress
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request

from alberto.agents.bots.memory.graph import GraphRepository
from alberto.api.v1.auth import make_require_user
from alberto.core.config import Settings
from alberto.harvest.pipeline import HarvestBusyError, HarvestPipeline
from alberto.harvest.recall_format import recall_hit_tracker
from alberto.hub.auth import AuthService
from alberto.hub.visibility import session_user
from alberto.models.api.auth import ClientSessionInfo
from alberto.models.api.harvest import (
    BulkToggleRecipesRequest,
    PatchHarvestSettingsRequest,
    PatchRecipeRequest,
    PurgeHarvestDataRequest,
    RebuildHarvestRequest,
    TriggerHarvestRequest,
)
from alberto.stores import harvest as store


async def build_harvest_status_summary(
    *,
    settings: Settings,
    pipeline: HarvestPipeline,
) -> dict[str, Any]:
    auto_db = settings.control_db_path("automation")
    cfg = await store.get_harvest_settings(auto_db)
    recipes = await store.list_recipes(auto_db)
    recent = await store.list_runs(auto_db, limit=50)
    backlog = 0

    cutoff_24h = (datetime.now(UTC) - timedelta(hours=24)).isoformat().replace("+00:00", "Z")
    runs_24h = [r for r in recent if str(r.get("started_at") or "") >= cutoff_24h]

    active_recipes = [r for r in recipes if r["enabled"] and r["status"] == "active"]
    next_due = min(
        (str(r["next_run_at"]) for r in active_recipes if r.get("next_run_at")),
        default=None,
    )
    failing = [r for r in recipes if r["status"] in ("disabled", "auth_required", "unsweepable")]

    return {
        "enabled": cfg.get("enabled", "false").lower() == "true",
        "is_running": pipeline.is_running,
        "paused_hours": cfg.get("paused_hours", ""),
        "last_run": recent[0] if recent else None,
        "next_due": next_due,
        "backlog_clusters": backlog,
        "recipes_summary": {
            "total": len(recipes),
            "active": len(active_recipes),
            "disabled": sum(1 for r in recipes if r["status"] == "disabled"),
            "auth_required": sum(1 for r in recipes if r["status"] == "auth_required"),
            "unsweepable": sum(1 for r in recipes if r["status"] == "unsweepable"),
        },
        "failing_recipes": [
            {
                "recipe_id": r["recipe_id"],
                "agent_id": r["agent_id"],
                "tool_name": r["tool_name"],
                "status": r["status"],
                "fail_count": r["fail_count"],
                "last_error": r.get("last_error"),
            }
            for r in failing[:15]
        ],
        "totals_24h": {
            "runs": len(runs_24h),
            "calls": sum(int(r.get("calls") or 0) for r in runs_24h),
            "added": sum(int(r.get("added") or 0) for r in runs_24h),
            "changed": sum(int(r.get("changed") or 0) for r in runs_24h),
            "removed": sum(int(r.get("removed") or 0) for r in runs_24h),
            "entities_saved": sum(int(r.get("entities_saved") or 0) for r in runs_24h),
            "facts_saved": sum(int(r.get("facts_saved") or 0) for r in runs_24h),
            "conflicts": sum(int(r.get("conflicts") or 0) for r in runs_24h),
        },
        "recall_kpi": recall_hit_tracker.snapshot(),
    }


def create_harvest_v1_router(
    *,
    settings: Settings,
    auth: AuthService,
    pipeline: HarvestPipeline,
    graph: GraphRepository,
    vector: Any | None = None,
) -> APIRouter:
    """Create `/api/v1/harvest/*` + `/api/v1/memory/locks/release` (owner/adult only; child 403)."""
    router = APIRouter(prefix="/api/v1", tags=["harvest"])
    require_user = make_require_user(auth)
    auto_db = settings.control_db_path("automation")

    async def _require_adult_or_owner(
        sess: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> ClientSessionInfo:
        viewer = session_user(sess)
        if viewer.role not in ("owner", "adult"):
            raise HTTPException(
                status_code=403, detail="Harvest endpoints require adult/owner role"
            )
        return sess

    @router.get("/harvest/status")
    async def harvest_status(
        _sess: ClientSessionInfo = Depends(_require_adult_or_owner),  # noqa: B008
    ) -> dict[str, Any]:
        return await build_harvest_status_summary(settings=settings, pipeline=pipeline)

    @router.get("/harvest/runs")
    async def harvest_runs(
        limit: int = 25,
        status: str | None = None,
        before: str | None = None,
        _sess: ClientSessionInfo = Depends(_require_adult_or_owner),  # noqa: B008
    ) -> dict[str, Any]:
        items = await store.list_runs(auto_db, limit=limit, status=status, before=before)
        return {"items": items}

    @router.get("/harvest/runs/{run_id}")
    async def harvest_run_detail(
        run_id: str,
        _sess: ClientSessionInfo = Depends(_require_adult_or_owner),  # noqa: B008
    ) -> dict[str, Any]:
        run = await store.get_run(auto_db, run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="Harvest run not found")
        steps = await store.list_run_steps(auto_db, run_id)
        return {"run": run, "steps": steps}

    @router.get("/harvest/runs/{run_id}/bundle")
    async def harvest_run_bundle(
        run_id: str,
        _sess: ClientSessionInfo = Depends(_require_adult_or_owner),  # noqa: B008
    ) -> dict[str, Any]:
        run = await store.get_run(auto_db, run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="Harvest run not found")
        steps = await store.list_run_steps(auto_db, run_id)
        return {"run_id": run_id, "source": "steps", "bundle": {"run": run, "steps": steps}}

    @router.get("/harvest/recipes")
    async def harvest_recipes(
        agent_id: str | None = None,
        _sess: ClientSessionInfo = Depends(_require_adult_or_owner),  # noqa: B008
    ) -> dict[str, Any]:
        items = await store.list_recipes(auto_db, agent_id=agent_id)
        return {"items": items}

    @router.post("/harvest/recipes/bulk")
    async def bulk_toggle_harvest_recipes(
        body: BulkToggleRecipesRequest,
        _sess: ClientSessionInfo = Depends(_require_adult_or_owner),  # noqa: B008
    ) -> dict[str, Any]:
        updated = await store.bulk_set_recipes_enabled(
            auto_db,
            enabled=body.enabled,
            include_fast=body.include_fast,
        )
        return {"ok": True, "enabled": body.enabled, "updated": updated}

    @router.patch("/harvest/recipes/{recipe_id}")
    async def patch_harvest_recipe(
        recipe_id: str,
        body: PatchRecipeRequest,
        _sess: ClientSessionInfo = Depends(_require_adult_or_owner),  # noqa: B008
    ) -> dict[str, Any]:
        status_override: str | None = None
        fail_reset: int | None = None
        clear_err = False
        if body.enabled is True:
            status_override = "active"
            fail_reset = 0
            clear_err = True
        elif body.enabled is False:
            status_override = "disabled"
        updated = await store.patch_recipe(
            auto_db,
            recipe_id,
            enabled=body.enabled,
            interval_sec=body.interval_sec,
            volatility=body.volatility,
            wake_policy=body.wake_policy,
            status=status_override,
            fail_count=fail_reset,
            clear_error=clear_err,
        )
        if updated is None:
            raise HTTPException(status_code=404, detail="Recipe not found")
        return {"recipe": updated}

    @router.post("/harvest/run")
    async def trigger_harvest_run(
        body: TriggerHarvestRequest,
        _sess: ClientSessionInfo = Depends(_require_adult_or_owner),  # noqa: B008
    ) -> dict[str, Any]:
        try:
            return await pipeline.run_once(
                trigger="manual",
                dry_run=body.dry_run,
                agent_id=body.agent_id,
                recipe_ids=body.recipe_ids,
            )
        except HarvestBusyError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/harvest/rebuild")
    async def rebuild_harvest(
        body: RebuildHarvestRequest,
        _sess: ClientSessionInfo = Depends(_require_adult_or_owner),  # noqa: B008
    ) -> dict[str, Any]:
        try:
            return await pipeline.rebuild(agent_id=body.agent_id)
        except HarvestBusyError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.delete("/harvest/data")
    async def purge_harvest_data(
        body: PurgeHarvestDataRequest,
        _sess: ClientSessionInfo = Depends(_require_adult_or_owner),  # noqa: B008
    ) -> dict[str, Any]:
        deleted_ids = graph.purge_harvested_facts(agent_id=body.agent_id)
        if vector is not None:
            for fid in deleted_ids:
                with suppress(Exception):
                    await vector.delete_by_source_id(fid)
        return {"ok": True, "facts_purged": len(deleted_ids)}

    @router.get("/harvest/settings")
    async def get_settings_endpoint(
        _sess: ClientSessionInfo = Depends(_require_adult_or_owner),  # noqa: B008
    ) -> dict[str, Any]:
        return {"settings": await store.get_harvest_settings(auto_db)}

    @router.patch("/harvest/settings")
    async def patch_settings_endpoint(
        body: PatchHarvestSettingsRequest,
        _sess: ClientSessionInfo = Depends(_require_adult_or_owner),  # noqa: B008
    ) -> dict[str, Any]:
        updates = body.model_dump(exclude_none=True)
        cfg = await store.set_harvest_settings(auto_db, updates)
        return {"settings": cfg}

    return router


def create_harvest_internal_admin_router(
    *,
    settings: Settings,
    pipeline: HarvestPipeline,
    require_admin_dep: Any,
) -> APIRouter:
    """Create `/admin/harvest/*` sub-router (mounted under `/internal`)."""
    router = APIRouter(prefix="/admin/harvest", tags=["harvest-admin"])
    auto_db = settings.control_db_path("automation")

    @router.get("/status")
    async def admin_harvest_status(
        _caller: Any = Depends(require_admin_dep),  # noqa: B008
    ) -> dict[str, Any]:
        summary = await build_harvest_status_summary(settings=settings, pipeline=pipeline)
        recent = await store.list_runs(auto_db, limit=5)
        recipes = await store.list_recipes(auto_db)
        return {**summary, "recent_runs": recent, "recipes": recipes}

    @router.get("/runs/{run_id}")
    async def admin_harvest_run(
        run_id: str,
        _caller: Any = Depends(require_admin_dep),  # noqa: B008
    ) -> dict[str, Any]:
        run = await store.get_run(auto_db, run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="Harvest run not found")
        steps = await store.list_run_steps(auto_db, run_id)
        return {"run": run, "steps": steps}

    @router.post("/run")
    async def admin_summon_harvest(
        request: Request,
        _caller: Any = Depends(require_admin_dep),  # noqa: B008
    ) -> dict[str, Any]:
        raw = await request.json() if await request.body() else {}
        body = TriggerHarvestRequest.model_validate(raw or {})
        try:
            return await pipeline.run_once(
                trigger="admin",
                dry_run=body.dry_run,
                agent_id=body.agent_id,
                recipe_ids=body.recipe_ids,
            )
        except HarvestBusyError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/rebuild")
    async def admin_rebuild_harvest(
        request: Request,
        _caller: Any = Depends(require_admin_dep),  # noqa: B008
    ) -> dict[str, Any]:
        raw = await request.json() if await request.body() else {}
        body = RebuildHarvestRequest.model_validate(raw or {})
        try:
            return await pipeline.rebuild(agent_id=body.agent_id)
        except HarvestBusyError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    return router
