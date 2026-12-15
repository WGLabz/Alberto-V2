"""Decoupled /api/v1/souls & /api/v1/town/registry REST endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from alberto.agents.bots.soul import SoulPlannerService, read_town_registry_json
from alberto.agents.bots.soul.versioning import (
    SubjectKind,
    list_soul_versions,
    read_soul_version,
    snapshot_soul_version,
)
from alberto.agents.templates.loader import (
    apply_template_update,
    check_template_update,
    render_provider_templates,
)
from alberto.api.v1.auth import make_require_owner, make_require_user
from alberto.api.v1.errors import api_error as _api_error
from alberto.api.v1.village_ws import VillageEventBus
from alberto.core.bot_files import (
    read_bot_prompt_files,
    resolve_bot_files_dir,
    write_bot_prompt_files,
)
from alberto.core.config import Settings
from alberto.core.user_files import read_user_personality, write_user_personality
from alberto.hub.auth import AuthService
from alberto.stores.auth import get_user_by_id
from alberto.stores.auth import list_users as repo_list_users
from alberto.stores.registry import (
    is_oob_agent,
)
from alberto.stores.registry import (
    list_agents as repo_list_agents,
)
from alberto.stores.registry import (
    list_integrations as repo_list_integrations,
)


class SoulUpdateBody(BaseModel):
    content: str = Field(..., min_length=1, max_length=12000)


class SoulGenerateBody(BaseModel):
    target_name: str = Field(..., min_length=1, max_length=80)
    target_kind: str = Field(default="bot", max_length=40)
    context: str = Field(default="", max_length=2000)
    is_person: bool = False


class SoulChatBody(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    target_id: str | None = Field(default=None, max_length=80)
    target_name: str | None = Field(default=None, max_length=80)
    target_kind: str | None = Field(default=None, max_length=40)
    current_content: str = Field(default="", max_length=12000)
    history: list[dict[str, str]] = Field(default_factory=list)


def create_souls_v1_router(
    *,
    settings: Settings,
    auth: AuthService,
    soul_planner: SoulPlannerService,
    village_bus: VillageEventBus | None = None,
) -> APIRouter:
    """Create decoupled /api/v1/souls and /api/v1/town/registry router."""
    router = APIRouter(prefix="/api/v1", tags=["souls"])
    require_owner = make_require_owner(auth)
    require_user = make_require_user(auth)
    auth_db = settings.control_db_path("auth")

    @router.get("/town/registry")
    async def get_town_registry_endpoint(
        _user: dict[str, Any] = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        """Read-only view of the code-generated `data/control/town_registry.json`."""
        return read_town_registry_json(settings)

    @router.get("/souls")
    async def list_all_souls_endpoint(
        _owner: dict[str, Any] = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        """List every character (Master, Bots, Minions, Scouts, Town Planner) & Person."""
        agents = await repo_list_agents(settings=settings)
        integrations = await repo_list_integrations(settings=settings)
        provider_by_agent = {
            str(i["agent_id"]): str(i["provider_id"])
            for i in integrations
            if i.get("agent_id") and i.get("provider_id")
        }
        users = await repo_list_users(auth_db)

        items: list[dict[str, Any]] = []
        for a in agents:
            aid = str(a["id"])
            files = read_bot_prompt_files(aid, settings=settings)
            bdir = resolve_bot_files_dir(settings, aid)
            tpl_info = check_template_update(bdir, provider_id=provider_by_agent.get(aid))
            role = str(a.get("role") or "specialist")
            cat = str(a.get("category") or "general")
            if aid == "master" or role == "master":
                group = "master"
            elif cat == "soul_planner":
                group = "town_planner"
            elif cat == "minion":
                group = "minions"
            elif cat == "scout":
                group = "scouts"
            else:
                group = "bots"
            items.append(
                {
                    "id": aid,
                    "name": str(a.get("name") or aid),
                    "group": group,
                    "kind": cat,
                    "is_person": False,
                    "is_oob": is_oob_agent(aid),
                    "summary": str(a.get("summary") or ""),
                    "prompt_md": str(files.get("prompt_md") or ""),
                    "skills_md": str(files.get("skills_md") or ""),
                    "content": str(files.get("soul_md") or ""),
                    "traits": files.get("soul") or {},
                    "llm_endpoint_id": a.get("llm_endpoint_id"),
                    "model_name": a.get("model_name"),
                    "lifecycle_status": str(a.get("lifecycle_status") or "active"),
                    "template_provider_id": tpl_info["provider_id"],
                    "template_update_available": tpl_info["update_available"],
                    "template_updated_files": tpl_info["updated_files"],
                }
            )

        for u in users:
            uid = str(u["id"])
            content = read_user_personality(uid, settings=settings)
            items.append(
                {
                    "id": uid,
                    "name": str(u.get("display_name") or u.get("username") or uid),
                    "group": "people",
                    "kind": str(u.get("role") or "adult"),
                    "is_person": True,
                    "summary": f"Household {u.get('role') or 'adult'} resident",
                    "content": content,
                    "traits": None,
                }
            )

        return {"items": items}

    @router.put("/souls/agent/{agent_id}")
    async def save_agent_soul_endpoint(
        agent_id: str,
        body: SoulUpdateBody,
        _owner: dict[str, Any] = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        updated = write_bot_prompt_files(agent_id, soul_md=body.content, settings=settings)
        ver = snapshot_soul_version("agent", agent_id, body.content, settings=settings)
        if village_bus is not None:
            village_bus.publish("agent.soul_updated", {"source": "souls", "agent_id": agent_id})
        return {
            "id": agent_id,
            "content": str(updated.get("soul_md") or ""),
            "traits": updated.get("soul") or {},
            "version": ver,
        }

    @router.put("/souls/person/{user_id}")
    async def save_person_personality_endpoint(
        user_id: str,
        body: SoulUpdateBody,
        _owner: dict[str, Any] = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        if await get_user_by_id(auth_db, user_id) is None:
            raise _api_error(404, "USER_NOT_FOUND", f"User '{user_id}' not found.")
        write_user_personality(user_id, body.content, settings=settings)
        ver = snapshot_soul_version("person", user_id, body.content, settings=settings)
        return {"id": user_id, "content": body.content, "version": ver}

    @router.get("/souls/{kind}/{target_id}/versions")
    async def list_soul_versions_endpoint(
        kind: SubjectKind,
        target_id: str,
        _owner: dict[str, Any] = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        items = list_soul_versions(kind, target_id, settings=settings)
        return {"items": items}

    @router.post("/souls/{kind}/{target_id}/restore/{version_id}")
    async def restore_soul_version_endpoint(
        kind: SubjectKind,
        target_id: str,
        version_id: str,
        _owner: dict[str, Any] = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        content = read_soul_version(kind, target_id, version_id, settings=settings)
        if content is None:
            raise _api_error(404, "VERSION_NOT_FOUND", f"Version '{version_id}' not found.")
        if kind == "agent":
            updated = write_bot_prompt_files(target_id, soul_md=content, settings=settings)
            ver = snapshot_soul_version("agent", target_id, content, settings=settings)
            if village_bus is not None:
                village_bus.publish(
                    "agent.soul_updated", {"source": "souls", "agent_id": target_id}
                )
            return {
                "id": target_id,
                "content": str(updated.get("soul_md") or ""),
                "traits": updated.get("soul") or {},
                "version": ver,
            }
        if await get_user_by_id(auth_db, target_id) is None:
            raise _api_error(404, "USER_NOT_FOUND", f"User '{target_id}' not found.")
        write_user_personality(target_id, content, settings=settings)
        ver = snapshot_soul_version("person", target_id, content, settings=settings)
        return {"id": target_id, "content": content, "version": ver}

    @router.post("/souls/generate")
    async def generate_soul_endpoint(
        body: SoulGenerateBody,
        _owner: dict[str, Any] = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        content = await soul_planner.generate_soul(
            target_name=body.target_name.strip(),
            target_kind=body.target_kind.strip(),
            context=body.context.strip(),
            is_person=body.is_person,
        )
        return {"content": content}

    @router.post("/souls/chat")
    async def chat_with_town_planner_endpoint(
        body: SoulChatBody,
        _owner: dict[str, Any] = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        """Exclusive chat channel for `soul-agent` (Town Planner), only used on `/souls`."""
        return await soul_planner.chat(
            message=body.message,
            target_id=body.target_id,
            target_name=body.target_name,
            target_kind=body.target_kind,
            current_content=body.current_content,
            history=body.history,
        )

    @router.get("/souls/{agent_id}/template-preview")
    async def preview_soul_template_endpoint(
        agent_id: str,
        _owner: dict[str, Any] = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        """Preview latest shipped developer template vs current files without writing."""
        agents = await repo_list_agents(settings=settings)
        agent = next((a for a in agents if str(a["id"]) == agent_id), None)
        if agent is None:
            raise _api_error(404, "AGENT_NOT_FOUND", f"Agent '{agent_id}' not found")
        integrations = await repo_list_integrations(settings=settings)
        int_row = next((i for i in integrations if str(i.get("agent_id") or "") == agent_id), None)
        provider_id = str((int_row or {}).get("provider_id") or "")
        display_label = str((int_row or {}).get("display_label") or agent.get("name") or agent_id)
        if not provider_id:
            raise _api_error(400, "NO_PROVIDER_TEMPLATE", "Agent has no shipped provider template")
        rendered_res = render_provider_templates(provider_id, display_label=display_label)
        if rendered_res is None:
            raise _api_error(
                404, "TEMPLATE_NOT_FOUND", f"No shipped template found for provider '{provider_id}'"
            )
        rendered, _hashes = rendered_res
        bdir = resolve_bot_files_dir(settings, agent_id)
        tpl_info = check_template_update(bdir, provider_id=provider_id)
        current_files = read_bot_prompt_files(agent_id, settings=settings)
        return {
            "provider_id": provider_id,
            "updated_files": tpl_info["updated_files"],
            "current": {
                "prompt.md": str(current_files.get("prompt_md") or ""),
                "skills.md": str(current_files.get("skills_md") or ""),
                "soul.md": str(current_files.get("soul_md") or ""),
            },
            "template": rendered,
        }

    @router.post("/souls/{agent_id}/apply-template")
    async def apply_soul_template_endpoint(
        agent_id: str,
        body: dict[str, Any] | None = None,
        _owner: dict[str, Any] = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        """Apply latest shipped developer template (or user-reviewed edits) to a bot."""
        agents = await repo_list_agents(settings=settings)
        agent = next((a for a in agents if str(a["id"]) == agent_id), None)
        if agent is None:
            raise _api_error(404, "AGENT_NOT_FOUND", f"Agent '{agent_id}' not found")
        integrations = await repo_list_integrations(settings=settings)
        int_row = next((i for i in integrations if str(i.get("agent_id") or "") == agent_id), None)
        provider_id = str((int_row or {}).get("provider_id") or "")
        display_label = str((int_row or {}).get("display_label") or agent.get("name") or agent_id)
        if not provider_id:
            raise _api_error(400, "NO_PROVIDER_TEMPLATE", "Agent has no shipped provider template")
        files_filter = None
        custom_contents: dict[str, str] | None = None
        if isinstance(body, dict):
            if isinstance(body.get("files"), list):
                files_filter = [str(f) for f in body["files"]]
            if isinstance(body.get("contents"), dict):
                custom_contents = {str(k): str(v) for k, v in body["contents"].items()}
        bdir = resolve_bot_files_dir(settings, agent_id)
        before_files = read_bot_prompt_files(agent_id, settings=settings)
        old_soul = str(before_files.get("soul_md") or "")
        try:
            res = apply_template_update(
                bdir,
                provider_id=provider_id,
                display_label=display_label,
                files=files_filter,
                contents=custom_contents,
            )
        except FileNotFoundError as exc:
            raise _api_error(404, "TEMPLATE_NOT_FOUND", str(exc)) from exc
        refreshed = read_bot_prompt_files(agent_id, settings=settings)
        version = None
        if "soul.md" in res.get("applied_files", []):
            new_soul = str(refreshed.get("soul_md") or "")
            existing_versions = list_soul_versions("agent", agent_id, settings=settings)
            if old_soul and (
                not existing_versions or existing_versions[0].get("content") != old_soul
            ):
                snapshot_soul_version("agent", agent_id, old_soul, settings=settings)
            version = snapshot_soul_version("agent", agent_id, new_soul, settings=settings)
            if village_bus is not None:
                village_bus.publish("agent.soul_updated", {"source": "souls", "agent_id": agent_id})
        remaining = check_template_update(bdir, provider_id=provider_id)
        return {
            **res,
            "prompt_md": str(refreshed.get("prompt_md") or ""),
            "skills_md": str(refreshed.get("skills_md") or ""),
            "content": str(refreshed.get("soul_md") or ""),
            "traits": refreshed.get("soul") or {},
            "version": version,
            "template_update_available": remaining["update_available"],
            "template_updated_files": remaining["updated_files"],
        }

    return router
