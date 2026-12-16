"""Real-time WS /api/v1/ws/village telemetry bus & ring-buffer replay (P3-01)."""

from __future__ import annotations

import asyncio
from collections import deque
from contextlib import suppress
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from alberto.core.bot_files import read_bot_soul
from alberto.core.config import Settings
from alberto.stores.registry import list_agents as repo_list_agents

if TYPE_CHECKING:
    from alberto.hub.auth import AuthService
    from alberto.hub.mesh import MeshHub

VillageEventType = Literal[
    "village.snapshot",
    "bot.status_changed",
    "mesh.message_routed",
    "helper.invoked",
    "approval.created",
    "approval.resolved",
    "activity.appended",
    "agent.alert",
    "agent.soul_intent",
    "agent.soul_updated",
    "agent.renamed",
    "memory.graph_updated",
    "attention.created",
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

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)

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

    def can_replay_since(self, since_event_id: int) -> bool:
        """Return True if since_event_id is within the retained ring-buffer window."""
        if since_event_id <= 0 or since_event_id > self._seq:
            return False
        if not self._buffer:
            return since_event_id == self._seq
        oldest = int(self._buffer[0]["event_id"])
        return since_event_id >= oldest - 1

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
    minions: dict[str, Any] | None = None,
    soul_director: Any = None,
) -> APIRouter:
    """Create WS /api/v1/ws/village router with single-use ws-ticket auth."""
    from alberto.hub.approvals import ApprovalService
    from alberto.hub.auth import AuthError

    router = APIRouter(prefix="/api/v1", tags=["village-ws"])
    active_sockets: set[tuple[WebSocket, str, str]] = set()

    def _on_auth_revoked(revoked_session_id: str | None, revoked_user_id: str | None) -> None:
        for ws, sid, uid in list(active_sockets):
            if (revoked_session_id and sid == revoked_session_id) or (
                revoked_user_id and uid == revoked_user_id
            ):
                asyncio.create_task(ws.close(code=4401, reason="Session or user revoked"))

    auth.register_revocation_listener(_on_auth_revoked)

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
            session_id = auth.consume_ws_ticket(ticket)
        except AuthError:
            await websocket.close(code=4401, reason="Invalid or expired ws-ticket")
            return

        from alberto.hub.visibility import can_access_record
        from alberto.stores.auth import get_client_session

        sess_row = await get_client_session(settings.control_db_path("auth"), session_id)
        if sess_row is None or sess_row.get("revoked_at") is not None:
            await websocket.close(code=4401, reason="Session revoked or invalid")
            return
        viewer = await auth.get_user(str(sess_row.get("user_id") or "usr_primary"))
        if viewer is None or not viewer.is_active:
            await websocket.close(code=4401, reason="User disabled or missing")
            return

        await websocket.accept()
        ws_entry = (websocket, session_id, viewer.id)
        active_sockets.add(ws_entry)
        queue = bus.subscribe()

        approvals_svc = ApprovalService.from_settings(settings)
        read_task: asyncio.Task[None] | None = None
        write_task: asyncio.Task[None] | None = None
        try:
            all_agent_rows = await repo_list_agents(settings)
            hidden_agent_ids: set[str] = set()
            agent_rows: list[dict[str, Any]] = []
            for r in all_agent_rows:
                if can_access_record(
                    viewer,
                    owner_user_id=r.get("owner_user_id"),
                    visibility=str(r.get("visibility") or "shared"),
                ):
                    agent_rows.append(r)
                else:
                    hidden_agent_ids.add(str(r["id"]))

            def _event_allowed(ev: dict[str, Any]) -> bool:
                if viewer.role != "child":
                    return True
                ev_type = str(ev.get("type") or "")
                if ev_type in ("approval.created", "approval.resolved", "memory.graph_updated"):
                    return False
                data = ev.get("data")
                if isinstance(data, dict):
                    ev_uid = data.get("user_id") or data.get("owner_user_id")
                    if ev_uid and str(ev_uid) != viewer.id:
                        return False
                    if ev_type in ("agent.alert", "activity.appended") and not ev_uid:
                        return False
                    for key in ("agent_id", "from", "to", "caller_bot"):
                        if str(data.get(key) or "") in hidden_agent_ids:
                            return False
                return True

            await hub.resolve_all_agent_states(
                agent_rows, graph_minion=graph_minion, minions=minions
            )
            for row in agent_rows:
                aid = str(row.get("id") or "")
                if aid:
                    with suppress(Exception):
                        row["soul"] = read_bot_soul(aid, settings=settings).traits.model_dump(
                            mode="json"
                        )
            approvals = [
                a
                for a in await approvals_svc.list_approvals(status="pending")
                if can_access_record(
                    viewer,
                    owner_user_id=a.get("owner_user_id"),
                    visibility=str(a.get("visibility") or "adults"),
                )
            ]

            snapshot_seq = bus.latest_event_id
            snapshot = {
                "v": 1,
                "event_id": snapshot_seq,
                "type": "village.snapshot",
                "ts": _now_iso(),
                "data": {
                    "agents": agent_rows,
                    "pending_approvals": approvals,
                    "soul_intents": (
                        soul_director.last_intents if soul_director is not None else {}
                    ),
                },
            }
            await websocket.send_json(snapshot)

            last_sent_id = snapshot_seq
            if since_event_id > 0 and since_event_id < snapshot_seq:
                # Only replay non-state-overwriting telemetry (packets/activity/alerts) or
                # events newer than since_event_id when caller explicitly asked for delta catch-up.
                for missed in bus.replay_since(since_event_id):
                    ev_id = int(missed["event_id"])
                    if ev_id <= snapshot_seq and missed.get("type") == "bot.status_changed":
                        # Snapshot already holds the fresher live status; skip stale status flips.
                        continue
                    if not _event_allowed(missed):
                        continue
                    await websocket.send_json(missed)
                    if ev_id > last_sent_id:
                        last_sent_id = ev_id

            async def _reader() -> None:
                try:
                    while True:
                        msg = await websocket.receive_json()
                        if isinstance(msg, dict) and msg.get("type") == "ping":
                            await websocket.send_json({"v": 1, "type": "pong", "ts": _now_iso()})
                        elif (
                            isinstance(msg, dict)
                            and msg.get("type") == "city.clock"
                            and soul_director is not None
                        ):
                            soul_director.update_city_clock(
                                phase=msg.get("phase"),
                                season=msg.get("season"),
                            )
                except WebSocketDisconnect:
                    return

            async def _writer() -> None:
                nonlocal last_sent_id
                while True:
                    event = await queue.get()
                    ev_id = int(event.get("event_id", 0))
                    if ev_id > 0 and ev_id <= last_sent_id:
                        continue
                    if ev_id > last_sent_id:
                        last_sent_id = ev_id
                    if not _event_allowed(event):
                        continue
                    await websocket.send_json(event)

            read_task = asyncio.create_task(_reader())
            write_task = asyncio.create_task(_writer())
            _done, pending = await asyncio.wait(
                {read_task, write_task}, return_when=asyncio.FIRST_COMPLETED
            )
            for t in pending:
                t.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
        except (WebSocketDisconnect, asyncio.CancelledError):
            pass
        finally:
            for task in (read_task, write_task):
                if task is not None and not task.done():
                    task.cancel()
            active_sockets.discard(ws_entry)
            bus.unsubscribe(queue)

    return router
