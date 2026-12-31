"""Shared /api/v1/goals endpoints for Master Butler multi-day Goals & Checklists."""

from __future__ import annotations

import json
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from alberto.api.v1.auth import make_require_user
from alberto.core.config import Settings
from alberto.core.ids import new_ulid
from alberto.hub.auth import AuthService
from alberto.hub.visibility import session_user
from alberto.models.api.auth import ClientSessionInfo
from alberto.stores.automation import (
    delete_goal as repo_delete_goal,
)
from alberto.stores.automation import (
    get_goal as repo_get_goal,
)
from alberto.stores.automation import (
    insert_goal as repo_insert_goal,
)
from alberto.stores.automation import (
    list_goals as repo_list_goals,
)
from alberto.stores.automation import (
    update_goal as repo_update_goal,
)


class ChecklistItem(BaseModel):
    id: str = Field(default_factory=lambda: new_ulid("chk"))
    text: str = Field(..., min_length=1, max_length=240)
    done: bool = False


class GoalCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=160)
    notes_md: str = Field(default="", max_length=4000)
    checklist: list[ChecklistItem] = Field(default_factory=list, max_length=50)
    target_date: str | None = Field(default=None, max_length=32)
    visibility: Literal["shared", "private"] | None = None


class GoalPatchRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=160)
    status: Literal["active", "paused", "completed", "archived"] | None = None
    notes_md: str | None = Field(default=None, max_length=4000)
    checklist: list[ChecklistItem] | None = Field(default=None, max_length=50)
    target_date: str | None = Field(default=None, max_length=32)
    clear_target_date: bool = False


def serialize_goal(row: dict[str, Any]) -> dict[str, Any]:
    checklist: list[dict[str, Any]] = []
    raw_chk = row.get("checklist_json")
    if isinstance(raw_chk, str) and raw_chk.strip():
        try:
            loaded = json.loads(raw_chk)
            if isinstance(loaded, list):
                checklist = [c for c in loaded if isinstance(c, dict)]
        except json.JSONDecodeError:
            checklist = []
    done_count = sum(1 for item in checklist if item.get("done"))
    return {
        "id": row["id"],
        "user_id": row["user_id"],
        "visibility": row.get("visibility") or "shared",
        "title": row["title"],
        "status": row["status"],
        "notes_md": row.get("notes_md") or "",
        "checklist": checklist,
        "done_count": done_count,
        "total_count": len(checklist),
        "target_date": row.get("target_date"),
        "reminded_at": row.get("reminded_at"),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def create_goals_v1_router(
    *,
    settings: Settings,
    auth: AuthService,
) -> APIRouter:
    router = APIRouter(prefix="/api/v1/goals", tags=["goals"])
    require_user = make_require_user(auth)
    auto_db = settings.control_db_path("automation")

    def _check_access(row: dict[str, Any], viewer_id: str, viewer_role: str) -> None:
        if viewer_role == "child" and row["user_id"] != viewer_id:
            raise HTTPException(status_code=403, detail="Goal access forbidden")
        if row.get("visibility") == "private" and row["user_id"] != viewer_id:
            raise HTTPException(status_code=403, detail="Private goal access forbidden")

    @router.get("")
    async def list_goals_endpoint(
        status: str | None = Query(default=None),
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        viewer = session_user(session)
        rows = await repo_list_goals(auto_db, user_id=viewer.id, role=viewer.role, status=status)
        return {"items": [serialize_goal(r) for r in rows]}

    @router.post("", status_code=201)
    async def create_goal_endpoint(
        body: GoalCreateRequest,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        viewer = session_user(session)
        vis = "private" if viewer.role == "child" else (body.visibility or "shared")
        chk_json = json.dumps([c.model_dump() for c in body.checklist], ensure_ascii=False)
        row = await repo_insert_goal(
            auto_db,
            goal_id=new_ulid("gol"),
            user_id=viewer.id,
            visibility=vis,
            title=body.title,
            notes_md=body.notes_md,
            checklist_json=chk_json,
            target_date=(body.target_date or "").strip() or None,
        )
        return serialize_goal(row)

    @router.patch("/{goal_id}")
    async def patch_goal_endpoint(
        goal_id: str,
        body: GoalPatchRequest,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        viewer = session_user(session)
        existing = await repo_get_goal(auto_db, goal_id)
        if existing is None:
            raise HTTPException(status_code=404, detail=f"Goal '{goal_id}' not found")
        _check_access(existing, viewer.id, viewer.role)

        chk_json = (
            json.dumps([c.model_dump() for c in body.checklist], ensure_ascii=False)
            if body.checklist is not None
            else None
        )
        target_changed = body.target_date is not None and body.target_date != existing.get("target_date")
        updated = await repo_update_goal(
            auto_db,
            goal_id,
            title=body.title,
            status=body.status,
            notes_md=body.notes_md,
            checklist_json=chk_json,
            target_date=(body.target_date.strip() or None) if body.target_date is not None else None,
            clear_target_date=body.clear_target_date,
            clear_reminded_at=target_changed,
        )
        if updated is None:
            raise HTTPException(status_code=404, detail=f"Goal '{goal_id}' not found")
        return serialize_goal(updated)

    @router.delete("/{goal_id}")
    async def delete_goal_endpoint(
        goal_id: str,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        viewer = session_user(session)
        existing = await repo_get_goal(auto_db, goal_id)
        if existing is None:
            raise HTTPException(status_code=404, detail=f"Goal '{goal_id}' not found")
        _check_access(existing, viewer.id, viewer.role)
        deleted = await repo_delete_goal(auto_db, goal_id)
        return {"deleted": deleted, "id": goal_id}

    return router
