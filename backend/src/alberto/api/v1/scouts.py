"""/api/v1/scouts REST endpoints for non-chat periodic Scouts & Scout Town."""

from __future__ import annotations

import json
import re
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from alberto.agents.scouts.service import ScoutService
from alberto.api.v1.auth import make_require_owner, make_require_user
from alberto.api.v1.errors import api_error as _api_error
from alberto.api.v1.village_ws import VillageEventBus
from alberto.core.bot_files import (
    ensure_bot_prompt_files,
    read_bot_prompt_files,
    write_bot_prompt_files,
)
from alberto.core.config import Settings
from alberto.events.scheduler import DeterministicScheduler
from alberto.hub.auth import AuthService
from alberto.hub.visibility import session_user
from alberto.models.api.auth import ClientSessionInfo
from alberto.stores.auth import get_user_by_id
from alberto.stores.automation import (
    delete_scout as repo_delete_scout,
)
from alberto.stores.automation import (
    get_scout as repo_get_scout,
)
from alberto.stores.automation import (
    get_scout_by_name as repo_get_scout_by_name,
)
from alberto.stores.automation import (
    insert_scout as repo_insert_scout,
)
from alberto.stores.automation import (
    list_scout_runs as repo_list_scout_runs,
)
from alberto.stores.automation import (
    list_scouts as repo_list_scouts,
)
from alberto.stores.automation import (
    update_scout as repo_update_scout,
)
from alberto.stores.registry import (
    delete_agent as repo_delete_agent,
)
from alberto.stores.registry import (
    get_agent_runtime_config,
    patch_agent_runtime,
    update_agent_metadata,
)
from alberto.stores.registry import (
    list_agents as repo_list_agents,
)
from alberto.stores.registry import (
    register_agent as repo_register_agent,
)

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _slugify_scout_id(name: str) -> str:
    slug = _SLUG_RE.sub("-", name.strip().lower()).strip("-")
    if not slug:
        raise ValueError("Scout name must contain at least one letter or digit")
    return f"scout_{slug[:48]}"


class QuietHoursConfig(BaseModel):
    enabled: bool = False
    start: str = "22:00"
    end: str = "07:00"


class ScoutCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=64)
    cron_expr: str = Field(..., min_length=5, max_length=64)
    timezone: str = Field(default="Asia/Kolkata", max_length=64)
    target_integration_bot_id: str = Field(default="", max_length=64)
    target_bot_ids: list[str] = Field(default_factory=list)
    fetch_prompt: str = Field(
        default="Provide a concise current status and inventory summary.",
        max_length=2000,
    )
    analysis_prompt: str = Field(
        default=(
            "Analyze the fetched data. Publish an Attention Hub briefing if actionable. "
            "Extract durable personal facts for Memory."
        ),
        max_length=8000,
    )
    soul_md: str | None = Field(default=None, max_length=8000)
    llm_endpoint_id: str | None = Field(default=None, max_length=64)
    model_name: str | None = Field(default=None, max_length=128)
    diff_only: bool = True
    quiet_hours: QuietHoursConfig | None = None
    enabled: bool = True
    owner_user_id: str | None = Field(default=None, max_length=64)
    thinking_mode: Literal["fast", "butler", "deep"] = "fast"


class ScoutUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=64)
    cron_expr: str | None = Field(default=None, min_length=5, max_length=64)
    timezone: str | None = Field(default=None, max_length=64)
    target_integration_bot_id: str | None = Field(default=None, max_length=64)
    target_bot_ids: list[str] | None = None
    fetch_prompt: str | None = Field(default=None, max_length=2000)
    analysis_prompt: str | None = Field(default=None, max_length=8000)
    llm_endpoint_id: str | None = Field(default=None, max_length=64)
    model_name: str | None = Field(default=None, max_length=128)
    diff_only: bool | None = None
    quiet_hours: QuietHoursConfig | None = None
    enabled: bool | None = None
    owner_user_id: str | None = Field(default=None, max_length=64)
    thinking_mode: Literal["fast", "butler", "deep"] | None = None
    working_state_md: str | None = Field(default=None, max_length=1500)


class ScoutAnalyzePromptRequest(BaseModel):
    name: str = Field(default="", max_length=64)
    fetch_prompt: str = Field(default="", max_length=2000)
    analysis_prompt: str = Field(default="", max_length=8000)
    cron_expr: str = Field(default="0 8 * * *", max_length=64)
    thinking_mode: Literal["fast", "butler", "deep"] = "fast"
    target_bot_ids: list[str] = Field(default_factory=list)


class ScoutSoulUpdateRequest(BaseModel):
    soul_md: str = Field(..., min_length=1, max_length=8000)


class ScoutGenerateSoulRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=64)
    target_integration_bot_id: str = Field(default="", max_length=64)
    prompt: str = Field(default="", max_length=4000)


class ScoutTestRequest(BaseModel):
    dry_run: bool = True


async def _hydrate_scout(
    row: dict[str, Any],
    *,
    settings: Settings,
) -> dict[str, Any]:
    scout_id = str(row["id"])
    files = read_bot_prompt_files(scout_id, settings=settings)
    prompt_md = str(files.get("prompt_md") or "")
    soul_md = str(files.get("soul_md") or "")
    soul_traits = files.get("soul") or {}
    reg_db = settings.control_db_path("registry")
    rt = await get_agent_runtime_config(reg_db, scout_id)
    quiet_hours = None
    if row.get("quiet_hours_json"):
        try:
            quiet_hours = json.loads(str(row["quiet_hours_json"]))
        except Exception:  # noqa: BLE001
            quiet_hours = None
    target_bot_ids: list[str] = []
    if row.get("target_bot_ids_json"):
        try:
            arr = json.loads(str(row["target_bot_ids_json"]))
            if isinstance(arr, list):
                target_bot_ids = [str(x).strip() for x in arr if str(x).strip()]
        except Exception:  # noqa: BLE001
            target_bot_ids = []
    legacy_bot = str(row.get("target_integration_bot_id") or "").strip()
    if legacy_bot and legacy_bot != "auto" and legacy_bot not in target_bot_ids:
        target_bot_ids.append(legacy_bot)
    return {
        **row,
        "diff_only": bool(row.get("diff_only", 1)),
        "enabled": bool(row.get("enabled", 1)),
        "thinking_mode": str(row.get("thinking_mode") or "fast"),
        "target_bot_ids": target_bot_ids,
        "routing_mode": "pinned" if target_bot_ids else "auto",
        "quiet_hours": quiet_hours,
        "analysis_prompt": prompt_md,
        "soul_md": soul_md,
        "soul_traits": soul_traits,
        "llm_endpoint_id": rt.get("llm_endpoint_id") if rt else None,
        "model_name": rt.get("model_name") if rt else None,
    }


def create_scouts_v1_router(
    *,
    settings: Settings,
    auth: AuthService,
    scheduler: DeterministicScheduler,
    scout_service: ScoutService,
    village_bus: VillageEventBus | None = None,
    briefing_minion: Any | None = None,
) -> APIRouter:
    """Create /api/v1/scouts router for Scout CRUD, Soul generation, Testing, and Runs."""
    router = APIRouter(prefix="/api/v1", tags=["scouts"])
    require_owner = make_require_owner(auth)
    require_user = make_require_user(auth)
    auto_db = settings.control_db_path("automation")
    reg_db = settings.control_db_path("registry")

    def _notify_roster_changed() -> None:
        if village_bus is not None:
            village_bus.publish("agent.soul_updated", {"source": "scouts"})

    @router.get("/scouts")
    async def list_scouts_endpoint(
        _user: dict[str, Any] = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        rows = await repo_list_scouts(auto_db)
        items = [await _hydrate_scout(r, settings=settings) for r in rows]
        return {"items": items}

    @router.post("/scouts/analyze-prompt")
    async def analyze_scout_prompt_endpoint(
        body: ScoutAnalyzePromptRequest,
        _owner: dict[str, Any] = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        """Use briefing-minion to audit & rectify a draft Scout prompt against active bots."""
        if briefing_minion is None:
            raise _api_error(503, "BRIEFING_MINION_UNAVAILABLE", "Briefing Minion is unavailable.")
        all_agents = await repo_list_agents(settings, include_helpers=False)
        eligible = [
            a
            for a in all_agents
            if a.get("lifecycle_status") == "active"
            and a.get("role") != "master"
            and a.get("id") not in ("master", "memory-agent", "soul-agent")
            and a.get("category") not in ("minion", "scout", "soul_planner", "helper")
        ]
        result = await briefing_minion.analyze_scout_prompt(
            name=body.name.strip(),
            fetch_prompt=body.fetch_prompt.strip(),
            analysis_prompt=body.analysis_prompt.strip(),
            cron_expr=body.cron_expr.strip(),
            thinking_mode=body.thinking_mode,
            pinned_bot_ids=[b.strip() for b in body.target_bot_ids if b.strip()],
            available_bots=eligible,
        )
        return dict(result)

    @router.post("/scouts/generate-soul")
    async def generate_scout_soul_endpoint(
        body: ScoutGenerateSoulRequest,
        _owner: dict[str, Any] = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        soul_md = await scout_service.generate_soul_with_butler(
            name=body.name.strip(),
            target_integration_bot_id=body.target_integration_bot_id.strip(),
            prompt=body.prompt.strip(),
        )
        return {"soul_md": soul_md}

    @router.post("/agents/{agent_id}/generate-soul")
    async def generate_agent_soul_endpoint(
        agent_id: str,
        body: ScoutGenerateSoulRequest,
        _owner: dict[str, Any] = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        soul_md = await scout_service.generate_soul_with_butler(
            name=body.name.strip() or agent_id,
            target_integration_bot_id=body.target_integration_bot_id.strip() or agent_id,
            prompt=body.prompt.strip(),
        )
        return {"soul_md": soul_md}

    @router.post("/auth/me/generate-personality")
    async def generate_user_personality_endpoint(
        user: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        viewer = session_user(user)
        display_name = str(viewer.display_name or viewer.username or "Resident")
        role = str(viewer.role or "adult")
        content = await scout_service.generate_soul_with_butler(
            name=display_name,
            target_integration_bot_id=f"household_{role}",
            prompt=(
                f"Household {role} resident living in Homevale. "
                "Write a warm, grounded personality.md describing communication style, "
                "interests, daily rhythm, and favorite places in Alberto's city."
            ),
        )
        return {"content": content}

    @router.post("/scouts")
    async def create_scout_endpoint(
        body: ScoutCreateRequest,
        owner: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        clean_name = body.name.strip()
        existing = await repo_get_scout_by_name(auto_db, clean_name)
        if existing is not None:
            raise _api_error(
                409, "SCOUT_NAME_TAKEN", f"A scout named '{clean_name}' already exists."
            )
        try:
            scout_id = _slugify_scout_id(clean_name)
        except ValueError as exc:
            raise _api_error(400, "INVALID_SCOUT_NAME", str(exc)) from exc

        if await repo_get_scout(auto_db, scout_id) is not None:
            raise _api_error(409, "SCOUT_ID_TAKEN", f"Scout ID '{scout_id}' already exists.")

        pinned_ids = [b.strip() for b in body.target_bot_ids if b.strip()]
        legacy_target = body.target_integration_bot_id.strip()
        if legacy_target and legacy_target != "auto" and legacy_target not in pinned_ids:
            pinned_ids.append(legacy_target)
        primary_target = pinned_ids[0] if pinned_ids else ""
        target_label = ", ".join(pinned_ids) if pinned_ids else "Auto (from prompt)"
        effective_owner_id = (body.owner_user_id or "").strip() or session_user(owner).id
        if body.owner_user_id and body.owner_user_id.strip():
            auth_db = settings.control_db_path("auth")
            if not await get_user_by_id(auth_db, effective_owner_id):
                raise _api_error(
                    400, "INVALID_OWNER_USER", f"User '{effective_owner_id}' does not exist."
                )

        try:
            job = await scheduler.create_job(
                title=f"Scout: {clean_name}",
                schedule_kind="cron",
                cron_expr=body.cron_expr.strip(),
                timezone=body.timezone.strip() or "Asia/Kolkata",
                action_mode="dispatch_agent",
                target_agent_id=scout_id,
                prompt_or_message=body.fetch_prompt.strip(),
                created_by="owner",
                owner_user_id=effective_owner_id,
                thinking_mode=body.thinking_mode,
            )
        except Exception as exc:  # noqa: BLE001
            raise _api_error(400, "INVALID_CRON", f"Invalid cron expression: {exc}") from exc

        if not body.enabled:
            await scheduler.patch_job(str(job["id"]), status="paused")

        # Register in registry.db as category='scout', avatar_style='scout'
        await repo_register_agent(
            agent_id=scout_id,
            name=clean_name,
            role="specialist",
            kind="llm_agent",
            category="scout",
            summary=f"Periodic Scout ({target_label})",
            avatar_style="scout",
            trust_zone="trusted_local",
            llm_endpoint_id=body.llm_endpoint_id,
            model_name=body.model_name,
            settings=settings,
        )
        if not body.enabled:
            await update_agent_metadata(reg_db, scout_id, lifecycle_status="disabled")

        ensure_bot_prompt_files(
            scout_id,
            name=clean_name,
            summary=f"Periodic Scout monitoring {target_label}.",
            settings=settings,
        )
        write_bot_prompt_files(
            scout_id,
            prompt_md=body.analysis_prompt,
            skills_md=f"# {clean_name} Skills\n\n- Target integration: `{target_label}`\n",
            soul_md=body.soul_md if (body.soul_md and body.soul_md.strip()) else None,
            settings=settings,
        )

        quiet_json = body.quiet_hours.model_dump_json() if body.quiet_hours else None
        row = await repo_insert_scout(
            auto_db,
            scout_id=scout_id,
            name=clean_name,
            schedule_job_id=str(job["id"]),
            target_integration_bot_id=primary_target,
            target_bot_ids_json=json.dumps(pinned_ids),
            fetch_prompt=body.fetch_prompt.strip(),
            diff_only=body.diff_only,
            quiet_hours_json=quiet_json,
            enabled=body.enabled,
            owner_user_id=effective_owner_id,
            thinking_mode=body.thinking_mode,
        )
        full = await repo_get_scout(auto_db, str(row["id"]))
        _notify_roster_changed()
        return await _hydrate_scout(full or row, settings=settings)

    @router.get("/scouts/{scout_id}")
    async def get_scout_endpoint(
        scout_id: str,
        _user: dict[str, Any] = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        row = await repo_get_scout(auto_db, scout_id)
        if row is None:
            raise _api_error(404, "SCOUT_NOT_FOUND", f"Scout '{scout_id}' not found.")
        return await _hydrate_scout(row, settings=settings)

    @router.put("/scouts/{scout_id}")
    async def update_scout_endpoint(
        scout_id: str,
        body: ScoutUpdateRequest,
        _owner: dict[str, Any] = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        existing = await repo_get_scout(auto_db, scout_id)
        if existing is None:
            raise _api_error(404, "SCOUT_NOT_FOUND", f"Scout '{scout_id}' not found.")

        if body.name is not None:
            clean_name = body.name.strip()
            dup = await repo_get_scout_by_name(auto_db, clean_name)
            if dup is not None and str(dup["id"]) != scout_id:
                raise _api_error(
                    409, "SCOUT_NAME_TAKEN", f"A scout named '{clean_name}' already exists."
                )
        else:
            clean_name = str(existing["name"])

        new_owner_id: str | None = None
        if body.owner_user_id is not None:
            cleaned_owner = body.owner_user_id.strip()
            if cleaned_owner:
                auth_db = settings.control_db_path("auth")
                if not await get_user_by_id(auth_db, cleaned_owner):
                    raise _api_error(
                        400, "INVALID_OWNER_USER", f"User '{cleaned_owner}' does not exist."
                    )
                new_owner_id = cleaned_owner

        job_id = str(existing["schedule_job_id"])
        patch_kwargs: dict[str, Any] = {}
        if body.name is not None:
            patch_kwargs["title"] = f"Scout: {clean_name}"
        if body.cron_expr is not None:
            patch_kwargs["cron_expr"] = body.cron_expr.strip()
        if body.timezone is not None:
            patch_kwargs["timezone"] = body.timezone.strip()
        if body.fetch_prompt is not None:
            patch_kwargs["prompt_or_message"] = body.fetch_prompt.strip()
        if body.enabled is not None:
            patch_kwargs["status"] = "active" if body.enabled else "paused"
        if body.thinking_mode is not None:
            patch_kwargs["thinking_mode"] = body.thinking_mode
        if new_owner_id is not None:
            patch_kwargs["owner_user_id"] = new_owner_id
        if patch_kwargs:
            try:
                await scheduler.patch_job(job_id, **patch_kwargs)
            except Exception as exc:  # noqa: BLE001
                raise _api_error(400, "INVALID_CRON", f"Invalid schedule update: {exc}") from exc

        if body.analysis_prompt is not None:
            write_bot_prompt_files(
                scout_id,
                prompt_md=body.analysis_prompt,
                settings=settings,
            )

        if body.llm_endpoint_id is not None or body.model_name is not None:
            await patch_agent_runtime(
                scout_id,
                llm_endpoint_id=body.llm_endpoint_id,
                model_name=body.model_name,
                settings=settings,
            )

        new_target_bot: str | None = None
        new_target_ids_json: str | None = None
        if body.target_bot_ids is not None:
            cleaned_ids = [b.strip() for b in body.target_bot_ids if b.strip()]
            new_target_ids_json = json.dumps(cleaned_ids)
            new_target_bot = cleaned_ids[0] if cleaned_ids else ""
            target_label = ", ".join(cleaned_ids) if cleaned_ids else "Auto (from prompt)"
        elif body.target_integration_bot_id is not None:
            val = body.target_integration_bot_id.strip()
            new_target_bot = "" if val == "auto" else val
            new_target_ids_json = json.dumps([new_target_bot] if new_target_bot else [])
            target_label = new_target_bot or "Auto (from prompt)"
        else:
            target_label = (
                str(existing.get("target_integration_bot_id") or "") or "Auto (from prompt)"
            )

        enabled_val = body.enabled if body.enabled is not None else bool(existing.get("enabled", 1))
        await update_agent_metadata(
            reg_db,
            scout_id,
            name=clean_name,
            summary=f"Periodic Scout ({target_label})",
            lifecycle_status="active" if enabled_val else "disabled",
        )

        quiet_json = body.quiet_hours.model_dump_json() if body.quiet_hours is not None else None
        updated = await repo_update_scout(
            auto_db,
            scout_id,
            name=clean_name if body.name is not None else None,
            target_integration_bot_id=new_target_bot,
            target_bot_ids_json=new_target_ids_json,
            fetch_prompt=body.fetch_prompt.strip() if body.fetch_prompt is not None else None,
            diff_only=body.diff_only,
            quiet_hours_json=quiet_json,
            enabled=body.enabled,
            owner_user_id=new_owner_id,
            thinking_mode=body.thinking_mode,
            working_state_md=body.working_state_md,
        )
        _notify_roster_changed()
        if updated is None:
            raise _api_error(404, "SCOUT_NOT_FOUND", f"Scout '{scout_id}' not found.")
        return await _hydrate_scout(updated, settings=settings)

    @router.delete("/scouts/{scout_id}")
    async def delete_scout_endpoint(
        scout_id: str,
        _owner: dict[str, Any] = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        deleted_job = await repo_delete_scout(auto_db, scout_id)
        if deleted_job is None:
            raise _api_error(404, "SCOUT_NOT_FOUND", f"Scout '{scout_id}' not found.")
        await repo_delete_agent(reg_db, scout_id)
        _notify_roster_changed()
        return {"deleted": True, "id": scout_id}

    @router.get("/scouts/{scout_id}/soul")
    async def get_scout_soul_endpoint(
        scout_id: str,
        _user: dict[str, Any] = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        if await repo_get_scout(auto_db, scout_id) is None:
            raise _api_error(404, "SCOUT_NOT_FOUND", f"Scout '{scout_id}' not found.")
        files = read_bot_prompt_files(scout_id, settings=settings)
        return {"soul_md": str(files.get("soul_md") or ""), "traits": files.get("soul") or {}}

    @router.put("/scouts/{scout_id}/soul")
    async def put_scout_soul_endpoint(
        scout_id: str,
        body: ScoutSoulUpdateRequest,
        _owner: dict[str, Any] = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        if await repo_get_scout(auto_db, scout_id) is None:
            raise _api_error(404, "SCOUT_NOT_FOUND", f"Scout '{scout_id}' not found.")
        files = write_bot_prompt_files(scout_id, soul_md=body.soul_md, settings=settings)
        _notify_roster_changed()
        return {"soul_md": str(files.get("soul_md") or ""), "traits": files.get("soul") or {}}

    @router.post("/scouts/{scout_id}/test")
    async def test_scout_endpoint(
        scout_id: str,
        body: ScoutTestRequest,
        _owner: dict[str, Any] = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        if await repo_get_scout(auto_db, scout_id) is None:
            raise _api_error(404, "SCOUT_NOT_FOUND", f"Scout '{scout_id}' not found.")
        return await scout_service.run_scout(scout_id, dry_run=body.dry_run)

    @router.get("/scouts/{scout_id}/runs")
    async def list_scout_runs_endpoint(
        scout_id: str,
        _user: dict[str, Any] = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        if await repo_get_scout(auto_db, scout_id) is None:
            raise _api_error(404, "SCOUT_NOT_FOUND", f"Scout '{scout_id}' not found.")
        runs = await repo_list_scout_runs(auto_db, scout_id, limit=20)
        return {
            "items": [
                {
                    **r,
                    "diff_changed": bool(r.get("diff_changed")),
                    "butler_notified": bool(r.get("butler_notified")),
                    "memory_submitted": bool(r.get("memory_submitted")),
                }
                for r in runs
            ]
        }

    return router
