"""Internal machine-to-machine routes (/internal/*) — excluded from client /api/v1 OpenAPI."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from alberto.hub.mesh import MeshHub, RegisteredWorker, StarTopologyViolationError


class MasterToolCallRequest(BaseModel):
    tool: Literal["discover_agents", "ask_bot"]
    arguments: dict[str, Any] = Field(default_factory=dict)
    hop_count: int = Field(default=0, ge=0)


def create_internal_router(hub: MeshHub) -> APIRouter:
    """Build /internal router with worker heartbeat & Master-only /internal/mcp/master."""
    router = APIRouter(prefix="/internal", include_in_schema=False)

    def _require_worker(authorization: str | None = Header(default=None)) -> RegisteredWorker:
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(status_code=401, detail="Missing worker hub token")
        token = authorization[7:]
        reg = hub.verify_hub_token(token)
        if reg is None:
            raise HTTPException(status_code=401, detail="Invalid worker hub token")
        return reg

    def _require_master(
        worker: RegisteredWorker = Depends(_require_worker),  # noqa: B008
    ) -> RegisteredWorker:
        if worker.role != "master" or worker.agent_id != "master":
            raise HTTPException(
                status_code=403,
                detail="Specialist bots are forbidden from accessing /internal/mcp/master",
            )
        return worker

    @router.post("/workers/heartbeat")
    async def worker_heartbeat(
        worker: RegisteredWorker = Depends(_require_worker),  # noqa: B008
    ) -> dict[str, Any]:
        ok = await hub.record_heartbeat(worker.agent_id)
        return {"ok": ok, "agent_id": worker.agent_id}

    @router.post("/mcp/master")
    async def master_registry_mcp(
        body: MasterToolCallRequest,
        caller: RegisteredWorker = Depends(_require_master),  # noqa: B008
    ) -> dict[str, Any]:
        if body.tool == "discover_agents":
            agents = await hub.discover_agents(
                category=body.arguments.get("category"),
                tags=body.arguments.get("tags"),
                capability=body.arguments.get("capability"),
                include_unavailable=bool(body.arguments.get("include_unavailable", True)),
            )
            return {"tool": "discover_agents", "agents": [a.model_dump() for a in agents]}

        target = str(body.arguments.get("agent_id", "")).strip()
        instruction = str(body.arguments.get("instruction", "")).strip()
        if not target or not instruction:
            raise HTTPException(
                status_code=422, detail="ask_bot requires 'agent_id' and 'instruction'"
            )
        try:
            result = await hub.ask_bot(
                target_agent_id=target,
                instruction=instruction,
                caller_agent_id=caller.agent_id,
                caller_role=caller.role,
                hop_count=body.hop_count,
                context_id=body.arguments.get("context_id"),
            )
        except StarTopologyViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        return {"tool": "ask_bot", "result": result}

    return router
