"""/api/v1/attention REST endpoints for Alberto's Attention Hub."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from alberto.api.v1.auth import make_require_user
from alberto.api.v1.errors import api_error as _api_error
from alberto.core.config import Settings
from alberto.hub.auth import AuthService
from alberto.hub.visibility import can_access_record, session_user
from alberto.models.api.auth import ClientSessionInfo
from alberto.stores.automation import (
    delete_attention_item as repo_delete_attention_item,
)
from alberto.stores.automation import (
    get_attention_item as repo_get_attention_item,
)
from alberto.stores.automation import (
    list_attention_items as repo_list_attention_items,
)
from alberto.stores.automation import (
    mark_all_attention_read as repo_mark_all_attention_read,
)
from alberto.stores.automation import (
    update_attention_item as repo_update_attention_item,
)


class AttentionPinRequest(BaseModel):
    pinned: bool


def _serialize_item(row: dict[str, Any]) -> dict[str, Any]:
    meta: dict[str, Any] = {}
    if row.get("metadata_json"):
        try:
            parsed = json.loads(str(row["metadata_json"]))
            if isinstance(parsed, dict):
                meta = parsed
        except Exception:  # noqa: BLE001
            meta = {}
    return {
        **row,
        "pinned": bool(row.get("pinned", 0)),
        "metadata": meta,
    }


def create_attention_v1_router(
    *,
    settings: Settings,
    auth: AuthService,
) -> APIRouter:
    """Create /api/v1/attention router for Attention Hub briefings (Web & Mobile)."""
    router = APIRouter(prefix="/api/v1", tags=["attention"])
    require_user = make_require_user(auth)
    auto_db = settings.control_db_path("automation")

    @router.get("/attention")
    async def list_attention(
        status: str | None = Query(default=None, pattern=r"^(unread|read|archived|all)$"),
        limit: int = Query(default=50, ge=1, le=200),
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        viewer = session_user(session)
        eff_status = None if status in (None, "all") else status
        raw_items = await repo_list_attention_items(auto_db, status=eff_status, limit=limit)
        visible = [
            _serialize_item(r)
            for r in raw_items
            if can_access_record(
                viewer,
                owner_user_id=r.get("owner_user_id"),
                visibility=str(r.get("visibility") or "shared"),
            )
        ]
        # Compute viewer-scoped unread count cleanly
        all_unread = await repo_list_attention_items(auto_db, status="unread", limit=500)
        unread_count = sum(
            1
            for r in all_unread
            if can_access_record(
                viewer,
                owner_user_id=r.get("owner_user_id"),
                visibility=str(r.get("visibility") or "shared"),
            )
        )
        return {"items": visible, "unread_count": unread_count}

    @router.get("/attention/{item_id}")
    async def get_attention(
        item_id: str,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        viewer = session_user(session)
        row = await repo_get_attention_item(auto_db, item_id)
        if row is None or not can_access_record(
            viewer,
            owner_user_id=row.get("owner_user_id"),
            visibility=str(row.get("visibility") or "shared"),
        ):
            raise _api_error(404, "ATTENTION_NOT_FOUND", f"Attention item '{item_id}' not found.")
        return _serialize_item(row)

    @router.post("/attention/read-all")
    async def read_all_attention(
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        viewer = session_user(session)
        if viewer.role == "child":
            # Only mark items visible to this child as read
            unread = await repo_list_attention_items(auto_db, status="unread", limit=500)
            updated = 0
            for r in unread:
                if can_access_record(
                    viewer,
                    owner_user_id=r.get("owner_user_id"),
                    visibility=str(r.get("visibility") or "shared"),
                ):
                    await repo_update_attention_item(auto_db, str(r["id"]), status="read")
                    updated += 1
            return {"updated": updated}
        updated = await repo_mark_all_attention_read(auto_db)
        return {"updated": updated}

    @router.post("/attention/{item_id}/read")
    async def mark_attention_read(
        item_id: str,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        viewer = session_user(session)
        row = await repo_get_attention_item(auto_db, item_id)
        if row is None or not can_access_record(
            viewer,
            owner_user_id=row.get("owner_user_id"),
            visibility=str(row.get("visibility") or "shared"),
        ):
            raise _api_error(404, "ATTENTION_NOT_FOUND", f"Attention item '{item_id}' not found.")
        updated = await repo_update_attention_item(auto_db, item_id, status="read")
        if updated is None:
            raise _api_error(404, "ATTENTION_NOT_FOUND", f"Attention item '{item_id}' not found.")
        return _serialize_item(updated)

    @router.post("/attention/{item_id}/archive")
    async def archive_attention(
        item_id: str,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        viewer = session_user(session)
        row = await repo_get_attention_item(auto_db, item_id)
        if row is None or not can_access_record(
            viewer,
            owner_user_id=row.get("owner_user_id"),
            visibility=str(row.get("visibility") or "shared"),
        ):
            raise _api_error(404, "ATTENTION_NOT_FOUND", f"Attention item '{item_id}' not found.")
        updated = await repo_update_attention_item(auto_db, item_id, status="archived")
        if updated is None:
            raise _api_error(404, "ATTENTION_NOT_FOUND", f"Attention item '{item_id}' not found.")
        return _serialize_item(updated)

    @router.post("/attention/{item_id}/pin")
    async def pin_attention(
        item_id: str,
        body: AttentionPinRequest,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        viewer = session_user(session)
        row = await repo_get_attention_item(auto_db, item_id)
        if row is None or not can_access_record(
            viewer,
            owner_user_id=row.get("owner_user_id"),
            visibility=str(row.get("visibility") or "shared"),
        ):
            raise _api_error(404, "ATTENTION_NOT_FOUND", f"Attention item '{item_id}' not found.")
        updated = await repo_update_attention_item(auto_db, item_id, pinned=body.pinned)
        if updated is None:
            raise _api_error(404, "ATTENTION_NOT_FOUND", f"Attention item '{item_id}' not found.")
        return _serialize_item(updated)

    @router.delete("/attention/{item_id}")
    async def delete_attention(
        item_id: str,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        viewer = session_user(session)
        row = await repo_get_attention_item(auto_db, item_id)
        if row is None or not can_access_record(
            viewer,
            owner_user_id=row.get("owner_user_id"),
            visibility=str(row.get("visibility") or "shared"),
        ):
            raise _api_error(404, "ATTENTION_NOT_FOUND", f"Attention item '{item_id}' not found.")
        deleted = await repo_delete_attention_item(auto_db, item_id)
        return {"deleted": deleted, "id": item_id}

    return router
