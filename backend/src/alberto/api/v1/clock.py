"""Public /api/v1/clock endpoints backed by dedicated clock.db (alarms, timers, reminders)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from alberto.api.v1.auth import make_require_user
from alberto.core.config import Settings
from alberto.events.clock_scheduler import ClockKind, ClockService
from alberto.hub.auth import AuthService
from alberto.hub.visibility import can_access_record, session_user
from alberto.models.api.auth import ClientSessionInfo


class ClockCreateRequest(BaseModel):
    kind: ClockKind = "reminder"
    title: str = Field(..., min_length=1, max_length=200)
    spoken_message: str = Field(default="", max_length=1000)
    schedule_kind: Literal["once", "cron"] = "once"
    run_at: str | None = None
    delay_seconds: int | None = Field(default=None, ge=1, le=31_536_000)
    cron_expr: str | None = None
    timezone: str | None = None


class ClockPatchRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    spoken_message: str | None = Field(default=None, max_length=1000)
    status: Literal["active", "paused", "completed", "cancelled"] | None = None
    cron_expr: str | None = None
    run_at: str | None = None
    delay_seconds: int | None = Field(default=None, ge=1, le=31_536_000)


def create_clock_v1_router(
    *,
    settings: Settings,
    auth: AuthService,
    clock_service: ClockService,
    on_clock_changed: Callable[[], None] | None = None,
) -> APIRouter:
    """Create /api/v1/clock router for alarms, timers, and reminders."""
    router = APIRouter(prefix="/api/v1/clock", tags=["v1-clock"])
    require_user = make_require_user(auth)

    @router.get("")
    async def list_clock(
        kind: ClockKind | None = None,
        status: str | None = None,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        viewer = session_user(session)
        rows = await clock_service.list_items(kind=kind, status=status, limit=300)
        visible = [
            row
            for row in rows
            if can_access_record(
                viewer,
                owner_user_id=row.get("owner_user_id"),
                visibility=str(row.get("visibility") or "shared"),
            )
        ]
        return {"items": visible, "count": len(visible)}

    @router.post("", status_code=201)
    async def create_clock(
        body: ClockCreateRequest,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        viewer = session_user(session)
        tz = body.timezone or settings.house_timezone
        try:
            created = await clock_service.create_item(
                kind=body.kind,
                title=body.title,
                spoken_message=body.spoken_message,
                schedule_kind=body.schedule_kind,
                run_at=body.run_at,
                delay_seconds=body.delay_seconds,
                cron_expr=body.cron_expr,
                timezone=tz,
                owner_user_id=viewer.id,
                visibility="owner_only" if viewer.role == "child" else "shared",
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if on_clock_changed is not None:
            on_clock_changed()
        return created

    @router.patch("/{item_id}")
    async def patch_clock(
        item_id: str,
        body: ClockPatchRequest,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        viewer = session_user(session)
        existing = await clock_service.get_item(item_id)
        if existing is None:
            raise HTTPException(status_code=404, detail=f"Clock item '{item_id}' not found")
        if viewer.role == "child" and str(existing.get("owner_user_id") or "") != viewer.id:
            raise HTTPException(status_code=403, detail="Cannot modify another person's clock item")
        try:
            updated = await clock_service.patch_item(
                item_id,
                title=body.title,
                spoken_message=body.spoken_message,
                status=body.status,
                cron_expr=body.cron_expr,
                run_at=body.run_at,
                delay_seconds=body.delay_seconds,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if updated is None:
            raise HTTPException(status_code=404, detail=f"Clock item '{item_id}' not found")
        if on_clock_changed is not None:
            on_clock_changed()
        return updated

    @router.delete("/{item_id}")
    async def delete_clock(
        item_id: str,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        viewer = session_user(session)
        existing = await clock_service.get_item(item_id)
        if existing is None:
            raise HTTPException(status_code=404, detail=f"Clock item '{item_id}' not found")
        if viewer.role == "child" and str(existing.get("owner_user_id") or "") != viewer.id:
            raise HTTPException(status_code=403, detail="Cannot delete another person's clock item")
        deleted = await clock_service.delete_item(item_id)
        if not deleted:
            raise HTTPException(status_code=404, detail=f"Clock item '{item_id}' not found")
        if on_clock_changed is not None:
            on_clock_changed()
        return {"deleted": True, "id": item_id}

    return router
