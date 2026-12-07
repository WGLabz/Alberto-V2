"""Owner /api/v1/helpers REST endpoints for Tool Shed JS Helpers (P4-01)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from alberto.agents.helpers import JSHelperRunner
from alberto.api.v1.auth import make_require_owner
from alberto.api.v1.village_ws import VillageEventBus
from alberto.core.config import Settings
from alberto.core.ids import new_ulid
from alberto.hub.auth import AuthService
from alberto.models.api.v1 import (
    HelperCreateRequest,
    HelperRunRequest,
    HelperRunResult,
    HelperUpdateRequest,
)
from alberto.stores.registry import (
    delete_helper as repo_delete_helper,
)
from alberto.stores.registry import (
    get_helper as repo_get_helper,
)
from alberto.stores.registry import (
    list_helpers as repo_list_helpers,
)
from alberto.stores.registry import (
    upsert_helper as repo_upsert_helper,
)


def _api_error(
    status_code: int, code: str, message: str, *, retryable: bool = False
) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={
            "error": {
                "code": code,
                "message": message,
                "retryable": retryable,
                "request_id": new_ulid("req"),
            }
        },
    )


def create_helpers_v1_router(
    *,
    settings: Settings,
    auth: AuthService,
    runner: JSHelperRunner,
    village_bus: VillageEventBus | None = None,
) -> APIRouter:
    """Create /api/v1/helpers router for Tool Shed CRUD and sandboxed execution."""
    router = APIRouter(prefix="/api/v1", tags=["helpers"])
    require_owner = make_require_owner(auth)

    @router.get("/helpers")
    async def list_helpers_endpoint(
        _owner: dict[str, Any] = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        items = await repo_list_helpers(settings=settings)
        return {"items": items, "deno_available": runner.is_available}

    @router.get("/helpers/{helper_id}")
    async def get_helper_endpoint(
        helper_id: str,
        _owner: dict[str, Any] = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        item = await repo_get_helper(helper_id, settings=settings)
        if item is None:
            raise _api_error(404, "HELPER_NOT_FOUND", f"Helper '{helper_id}' not found")
        return item

    @router.post("/helpers", status_code=201)
    async def create_helper_endpoint(
        body: HelperCreateRequest,
        _owner: dict[str, Any] = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        existing = await repo_get_helper(body.id, settings=settings)
        if existing is not None:
            raise _api_error(409, "HELPER_EXISTS", f"Helper '{body.id}' already exists")
        return await repo_upsert_helper(
            helper_id=body.id,
            name=body.name,
            summary=body.summary,
            code_source=body.code_source,
            input_schema=body.input_schema,
            builtin=False,
            settings=settings,
        )

    @router.put("/helpers/{helper_id}")
    async def update_helper_endpoint(
        helper_id: str,
        body: HelperUpdateRequest,
        _owner: dict[str, Any] = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        existing = await repo_get_helper(helper_id, settings=settings)
        if existing is None:
            raise _api_error(404, "HELPER_NOT_FOUND", f"Helper '{helper_id}' not found")
        return await repo_upsert_helper(
            helper_id=helper_id,
            name=body.name if body.name is not None else existing["name"],
            summary=body.summary if body.summary is not None else existing["summary"],
            code_source=(
                body.code_source if body.code_source is not None else existing["code_source"]
            ),
            input_schema=(
                body.input_schema if body.input_schema is not None else existing["input_schema"]
            ),
            builtin=bool(existing["builtin"]),
            settings=settings,
        )

    @router.delete("/helpers/{helper_id}")
    async def delete_helper_endpoint(
        helper_id: str,
        _owner: dict[str, Any] = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        try:
            deleted = await repo_delete_helper(helper_id, settings=settings)
        except PermissionError as exc:
            raise _api_error(403, "BUILTIN_HELPER_PROTECTED", str(exc)) from exc
        if not deleted:
            raise _api_error(404, "HELPER_NOT_FOUND", f"Helper '{helper_id}' not found")
        return {"deleted": True, "id": helper_id}

    @router.post("/helpers/{helper_id}/run", response_model=HelperRunResult)
    async def run_helper_endpoint(
        helper_id: str,
        body: HelperRunRequest,
        _owner: dict[str, Any] = Depends(require_owner),  # noqa: B008
    ) -> HelperRunResult:
        helper = await repo_get_helper(helper_id, settings=settings)
        if helper is None:
            raise _api_error(404, "HELPER_NOT_FOUND", f"Helper '{helper_id}' not found")
        result = await runner.execute(
            helper_id=helper_id,
            code_source=helper["code_source"],
            payload=body.input,
        )
        if village_bus is not None:
            village_bus.publish(
                "helper.invoked",
                {
                    "caller_bot": "owner",
                    "helper_id": helper_id,
                    "duration_ms": result.duration_ms,
                    "ok": result.ok,
                },
            )
        return result

    return router
