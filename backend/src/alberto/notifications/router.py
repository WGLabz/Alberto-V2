"""Decoupled /api/v1/notifications/* REST & WebSocket push endpoints."""

from __future__ import annotations

import asyncio
import logging
from contextlib import suppress
from typing import Any, Literal

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from alberto.api.v1.auth import make_require_user
from alberto.hub.auth import AuthError, AuthService
from alberto.hub.visibility import session_user
from alberto.models.api.auth import ClientSessionInfo
from alberto.notifications.engine import NotificationEngine, NotificationKind, NotificationSeverity

logger = logging.getLogger(__name__)


class TestNotificationRequest(BaseModel):
    title: str = Field(default="Alberto Test Notification", min_length=1, max_length=140)
    body: str = Field(default="WebSocket push channel is connected.", max_length=500)
    kind: NotificationKind = "system"
    severity: NotificationSeverity = "info"
    action_route: str = "/attention"


def create_notifications_v1_router(
    *,
    auth: AuthService,
    engine: NotificationEngine,
) -> APIRouter:
    """Create /api/v1/notifications router (WS push channel + status + test)."""
    router = APIRouter(prefix="/api/v1/notifications", tags=["notifications"])
    require_user = make_require_user(auth)

    @router.get("/status")
    async def notifications_status(
        _session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        return engine.status()

    @router.post("/test")
    async def send_test_notification(
        body: TestNotificationRequest,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        viewer = session_user(session)
        vis: Literal["owner_only", "shared"] = "owner_only" if viewer.role == "child" else "shared"
        payload = engine.publish(
            kind=body.kind,
            severity=body.severity,
            title=body.title,
            body=body.body,
            source_id="hub",
            source_name="Alberto",
            owner_user_id=viewer.id,
            visibility=vis,
            action_route=body.action_route,
        )
        return {
            "delivered": True,
            "connected_clients": engine.status()["connected_clients"],
            "notification": payload.to_wire_dict(),
        }

    @router.websocket("/ws")
    async def notifications_ws(
        websocket: WebSocket,
        ticket: str = "",
        after_id: int | None = None,
    ) -> None:
        if not ticket:
            logger.warning("notifications_ws rejected: missing ws-ticket")
            await websocket.close(code=4401, reason="Missing ws-ticket")
            return
        try:
            session_id = auth.consume_ws_ticket(ticket)
        except AuthError as exc:
            logger.warning("notifications_ws rejected: invalid/expired ws-ticket (%s)", exc.code)
            await websocket.close(code=4401, reason="Invalid or expired ws-ticket")
            return

        from alberto.stores.auth import get_client_session

        sess_row = await get_client_session(auth._settings.control_db_path("auth"), session_id)
        if sess_row is None or sess_row.get("revoked_at") is not None:
            logger.warning("notifications_ws rejected: session %s revoked or missing", session_id)
            await websocket.close(code=4401, reason="Session revoked or invalid")
            return
        viewer = await auth.get_user(str(sess_row.get("user_id") or "usr_primary"))
        if viewer is None or not viewer.is_active:
            logger.warning("notifications_ws rejected: user missing or inactive for session %s", session_id)
            await websocket.close(code=4401, reason="User disabled or missing")
            return
        await websocket.accept()
        sub = engine.subscribe(viewer)
        replay_from = max(0, int(after_id)) if after_id is not None else None
        last_sent_seq = replay_from if replay_from is not None else engine.latest_seq

        try:
            await websocket.send_json(
                {
                    "type": "connected",
                    "latest_seq": engine.latest_seq,
                    "user_id": viewer.id,
                }
            )
            if replay_from is not None:
                for missed in engine.replay_since(replay_from, viewer):
                    last_sent_seq = max(last_sent_seq, missed.seq)
                    await websocket.send_json(missed.to_wire_dict())

            async def _reader() -> None:
                while True:
                    msg = await websocket.receive_json()
                    if isinstance(msg, dict) and msg.get("type") == "ping":
                        await websocket.send_json({"type": "pong", "latest_seq": engine.latest_seq})

            async def _writer() -> None:
                nonlocal last_sent_seq
                while True:
                    try:
                        item = await asyncio.wait_for(sub.queue.get(), timeout=25.0)
                    except TimeoutError:
                        await websocket.send_json({"type": "ping", "latest_seq": engine.latest_seq})
                        continue
                    if item.seq <= last_sent_seq:
                        continue
                    last_sent_seq = item.seq
                    await websocket.send_json(item.to_wire_dict())

            read_task = asyncio.create_task(_reader())
            write_task = asyncio.create_task(_writer())
            done, pending = await asyncio.wait(
                {read_task, write_task}, return_when=asyncio.FIRST_COMPLETED
            )
            for t in pending:
                t.cancel()
            with suppress(Exception):
                await asyncio.gather(*done, *pending, return_exceptions=True)
        except (WebSocketDisconnect, asyncio.CancelledError):
            pass
        finally:
            engine.unsubscribe(sub)

    return router
