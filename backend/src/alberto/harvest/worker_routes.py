"""Worker-side FastAPI router for Memory Harvest (POST /internal/harvest/call).

Mounted into worker/server.py (protected by the worker's existing bearer_auth_middleware).
Strictly enforces in Python:
  1. tool exists on this worker's MCPClientManager
  2. meta.read_only_hint is True and meta.destructive_hint is not True
  3. agent_tool_permissions: enabled=True, quarantined=False, harvest_enabled=True
  4. bypasses read cache (use_cache=False) so sweeps always see fresh data
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from alberto.models.domain.mcp import DiscoveredMCPTool, ToolPermission
from alberto.worker.mcp_manager import MCPClientManager, ToolPermissionDeniedError

_AUTH_ERROR_RE = re.compile(
    r"\b(401|unauthorized|invalid_grant|invalid_token|"
    r"token expired|expired token|re-?authenticate)\b",
    re.IGNORECASE,
)


class HarvestCallRequest(BaseModel):
    tool_name: str = Field(..., min_length=1, max_length=200)
    args: dict[str, Any] = Field(default_factory=dict)


def _looks_like_auth_error(text: str) -> bool:
    return bool(_AUTH_ERROR_RE.search(text or ""))


def _is_harvest_read_only(
    meta: DiscoveredMCPTool,
    perm: ToolPermission | None,
) -> bool:
    """Allow explicit readOnlyHint=True, or Tool Shed permission_class='read' when unannotated."""
    if meta.destructive_hint is True:
        return False
    if meta.read_only_hint is True:
        return True
    if meta.read_only_hint is None and perm is not None and perm.permission_class == "read":
        return True
    return False


def _check_harvest_policy(
    tool_name: str,
    meta: DiscoveredMCPTool | None,
    permissions: dict[str, ToolPermission] | None,
) -> None:
    if meta is None:
        raise HTTPException(status_code=404, detail=f"Unknown MCP tool: {tool_name}")
    if meta.destructive_hint is True:
        raise HTTPException(
            status_code=403,
            detail=f"Tool '{tool_name}' is annotated destructiveHint=True; harvest denied",
        )
    perm = permissions.get(tool_name) if permissions is not None else None
    if not _is_harvest_read_only(meta, perm):
        raise HTTPException(
            status_code=403,
            detail=f"Tool '{tool_name}' is not annotated readOnlyHint=True; harvest denied",
        )
    if permissions is not None:
        if perm is None or not perm.enabled or perm.quarantined:
            raise HTTPException(
                status_code=403,
                detail=f"Tool '{tool_name}' is disabled or quarantined",
            )
        if not perm.harvest_enabled:
            raise HTTPException(
                status_code=403,
                detail=f"Tool '{tool_name}' has harvest_enabled=False",
            )


def build_harvest_worker_router(
    get_mcp_manager: Callable[[], MCPClientManager | None],
    *,
    get_permissions: Callable[[], dict[str, ToolPermission] | None] | None = None,
) -> APIRouter:
    """Create the worker-side `/internal/harvest/*` router."""
    router = APIRouter(prefix="/internal/harvest", tags=["harvest-worker"])

    def _resolve_perms(mgr: MCPClientManager) -> dict[str, ToolPermission] | None:
        if get_permissions is not None:
            return get_permissions()
        return mgr.permissions_map()

    @router.post("/call")
    async def harvest_call(body: HarvestCallRequest) -> dict[str, Any]:
        mgr = get_mcp_manager()
        if mgr is None:
            raise HTTPException(status_code=503, detail="Worker MCP manager not ready")
        meta = mgr.get_discovered_tool(body.tool_name)
        perms = _resolve_perms(mgr)
        _check_harvest_policy(body.tool_name, meta, perms)

        try:
            raw = await mgr.call_tool(body.tool_name, body.args, use_cache=False)
        except ToolPermissionDeniedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        # Detect structured error envelopes returned by MCPClientManager.call_tool
        auth_err = False
        err_msg: str | None = None
        parsed: Any = None
        try:
            parsed = json.loads(raw)
        except (ValueError, TypeError):
            parsed = None
        if isinstance(parsed, dict) and isinstance(parsed.get("error"), str):
            err_msg = parsed["error"]
            auth_err = _looks_like_auth_error(err_msg)
            return {
                "ok": False,
                "tool_name": body.tool_name,
                "error": err_msg,
                "auth_error": auth_err,
                "result": raw,
            }
        return {
            "ok": True,
            "tool_name": body.tool_name,
            "result": raw,
            "parsed": parsed,
        }

    return router
