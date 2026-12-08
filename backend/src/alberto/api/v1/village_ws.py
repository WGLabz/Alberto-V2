"""Real-time WS /api/v1/ws/village telemetry bus & ring-buffer replay (P3-01)."""

from __future__ import annotations

import asyncio
from collections import deque
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from alberto.core.config import Settings
from alberto.hub.approvals import ApprovalService
from alberto.hub.auth import AuthError, AuthService
from alberto.hub.mesh import MeshHub
from alberto.stores.registry import list_agents as repo_list_agents

VillageEventType = Literal[
    "village.snapshot",
    "bot.status_changed",
    "mesh.message_routed",
    "helper.invoked",
    "approval.created",
    "approval.resolved",
    "activity.appended",
]


def _now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class VillageEventBus:
    """In-memory ring buffer + fan-out pub/sub for Bot Village WebSocket clients."""

    def __init__(self, *, max_buffer: int = 500) -> None:
        self._seq: int = 0
        self._buffer: deque[dict[str, Any]] = deque(maxlen=max_buffer)
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()

    @property
    def latest_event_id(self) -> int:
        return self._seq

    def publish(self, event_type: VillageEventType, data: dict[str, Any]) -> dict[str, Any]:
        """Record a versioned event in the ring buffer and fan out to all live subscribers."""
        self._seq += 1
        envelope: dict[str, Any] = {
            "v": 1,
            "event_id": self._seq,
            "type": event_type,
            "ts": _now_iso(),
            "data": data,
        }
        self._buffer.append(envelope)
        for q in list(self._subscribers):
            try:
                q.put_nowait(envelope)
            except asyncio.QueueFull:
                # Drop oldest on slow consumer to protect Hub memory
                try:
                    q.get_nowait()
                    q.put_nowait(envelope)
                except asyncio.QueueEmpty:
                    pass
        return envelope

    def replay_since(self, since_event_id: int) -> list[dict[str, Any]]:
        """Return buffered events strictly newer than since_event_id."""
        if since_event_id <= 0:
            return []
        return [ev for ev in self._buffer if int(ev["event_id"]) > since_event_id]

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=128)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        self._subscribers.discard(q)


def create_village_ws_router(
    *,
    settings: Settings,
    auth: AuthService,
    hub: MeshHub,
    bus: VillageEventBus,
    graph_minion: Any = None,
) -> APIRouter:
    """Create WS /api/v1/ws/village router with single-use ws-ticket auth."""
    router = APIRouter(prefix="/api/v1", tags=["village-ws"])

    @router.websocket("/ws/village")
    async def village_stream(
        websocket: WebSocket,
        ticket: str | None = None,
        since_event_id: int = 0,
    ) -> None:
        if not ticket:
            await websocket.close(code=4401, reason="Missing ws-ticket")
            return
        try:
            auth.consume_ws_ticket(ticket)
        except AuthError:
            await websocket.close(code=4401, reason="Invalid or expired ws-ticket")
            return

        await websocket.accept()
        queue = bus.subscribe()
        approvals_svc = ApprovalService.from_settings(settings)
        try:
            agent_rows = await repo_list_agents(settings)
            for row in agent_rows:
                if row.get("category") == "minion":
                    if row.get("lifecycle_status") != "active":
                        row["status"] = "offline"
                    elif graph_minion is not None:
                        row["status"] = graph_minion.status
                    else:
                        row["status"] = "sleeping"
                else:
                    row["status"] = await hub.resolve_agent_state(str(row["id"]))
            approvals = await approvals_svc.list_approvals(status="pending")

            snapshot = {
                "v": 1,
                "event_id": bus.latest_event_id,
                "type": "village.snapshot",
                "ts": _now_iso(),
                "data": {
                    "agents": agent_rows,
                    "pending_approvals": approvals,
                },
            }
            await websocket.send_json(snapshot)

            for missed in bus.replay_since(since_event_id):
                await websocket.send_json(missed)

            async def _reader() -> None:
                try:
                    while True:
                        msg = await websocket.receive_json()
                        if isinstance(msg, dict) and msg.get("type") == "ping":
                            await websocket.send_json({"v": 1, "type": "pong", "ts": _now_iso()})
                except WebSocketDisconnect:
                    return

            async def _writer() -> None:
                while True:
                    event = await queue.get()
                    await websocket.send_json(event)

            read_task = asyncio.create_task(_reader())
            write_task = asyncio.create_task(_writer())
            _done, pending = await asyncio.wait(
                {read_task, write_task}, return_when=asyncio.FIRST_COMPLETED
            )
            for t in pending:
                t.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
        except WebSocketDisconnect:
            pass
        finally:
            bus.unsubscribe(queue)

    return router
