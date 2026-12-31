"""Hub -> worker HTTP client for Memory Harvest (/internal/harvest/call & /tools).

Calls worker endpoints directly using the worker's bearer token so credentials never
leave worker processes and Hub's chat idle-reap timer is not artificially refreshed.
"""

from __future__ import annotations

from typing import Any, Protocol

import httpx


class HarvestToolCaller(Protocol):
    async def call_tool(
        self, agent_id: str, tool_name: str, args: dict[str, Any]
    ) -> dict[str, Any]: ...


class WorkerHarvestClient:
    """HTTP client talking to running worker `/internal/harvest/*` endpoints."""

    def __init__(
        self,
        resolve_worker: Any,  # async (agent_id) -> (base_url, token) | None
        *,
        timeout_sec: float = 30.0,
    ) -> None:
        self._resolve = resolve_worker
        self._timeout = float(timeout_sec)

    async def call_tool(
        self, agent_id: str, tool_name: str, args: dict[str, Any]
    ) -> dict[str, Any]:
        target = await self._resolve(agent_id)
        if target is None:
            return {"ok": False, "error": f"Worker '{agent_id}' unavailable", "auth_error": False}
        base_url, token = target
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                resp = await client.post(
                    f"{base_url.rstrip('/')}/internal/harvest/call",
                    json={"tool_name": tool_name, "args": args},
                    headers=headers,
                )
        except httpx.HTTPError as exc:
            return {
                "ok": False,
                "error": f"Worker HTTP error ({type(exc).__name__}): {exc}",
                "auth_error": False,
            }
        if resp.status_code in (401, 403):
            return {
                "ok": False,
                "error": f"HTTP {resp.status_code}: {resp.text[:300]}",
                "auth_error": resp.status_code == 401,
                "blocked": resp.status_code == 403,
            }
        if resp.status_code >= 400:
            return {
                "ok": False,
                "error": f"HTTP {resp.status_code}: {resp.text[:300]}",
                "auth_error": False,
            }
        try:
            return dict(resp.json())
        except ValueError as exc:
            return {
                "ok": False,
                "error": f"Invalid JSON from worker: {exc}",
                "auth_error": False,
            }
