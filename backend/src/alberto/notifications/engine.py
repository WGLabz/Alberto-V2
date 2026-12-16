"""Decoupled pub/sub NotificationEngine with bounded replay ring and per-user ACL filtering."""

from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from alberto.core.ids import new_ulid
from alberto.hub.visibility import can_access_record
from alberto.models.api.auth import UserInfo

NotificationKind = Literal["alarm", "reminder", "timer", "briefing", "approval", "alert", "system"]
NotificationSeverity = Literal["info", "warning", "urgent"]


def _iso_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


@dataclass(frozen=True)
class NotificationPayload:
    """Typed notification envelope pushed over /api/v1/notifications/ws."""

    seq: int
    id: str
    kind: NotificationKind
    severity: NotificationSeverity
    title: str
    body: str
    source_id: str = "hub"
    source_name: str = "Alberto"
    details_html: str = ""
    owner_user_id: str | None = None
    visibility: str = "shared"
    action_route: str = "/attention"
    attention_id: str | None = None
    created_at: str = field(default_factory=_iso_now)

    def to_wire_dict(self) -> dict[str, Any]:
        return {
            "seq": self.seq,
            "id": self.id,
            "type": "notification",
            "kind": self.kind,
            "severity": self.severity,
            "title": self.title,
            "body": self.body,
            "details_html": self.details_html,
            "source_id": self.source_id,
            "source_name": self.source_name,
            "owner_user_id": self.owner_user_id,
            "visibility": self.visibility,
            "action_route": self.action_route,
            "attention_id": self.attention_id,
            "created_at": self.created_at,
        }


@dataclass(eq=False)
class _Subscriber:
    viewer: UserInfo
    queue: asyncio.Queue[NotificationPayload]


class NotificationEngine:
    """Standalone, decoupled push notification broker with per-user ACL & cursor catch-up."""

    def __init__(self, *, history_size: int = 200) -> None:
        self._seq = 0
        self._total_published = 0
        self._history: deque[NotificationPayload] = deque(maxlen=max(10, history_size))
        self._subscribers: set[_Subscriber] = set()

    @property
    def latest_seq(self) -> int:
        return self._seq

    def subscribe(self, viewer: UserInfo) -> _Subscriber:
        sub = _Subscriber(viewer=viewer, queue=asyncio.Queue(maxsize=128))
        self._subscribers.add(sub)
        return sub

    def unsubscribe(self, sub: _Subscriber) -> None:
        self._subscribers.discard(sub)

    def _allowed(self, viewer: UserInfo, payload: NotificationPayload) -> bool:
        return can_access_record(
            viewer,
            owner_user_id=payload.owner_user_id,
            visibility=payload.visibility,
        )

    def publish(
        self,
        *,
        kind: NotificationKind,
        title: str,
        body: str,
        severity: NotificationSeverity = "info",
        source_id: str = "hub",
        source_name: str = "Alberto",
        details_html: str = "",
        owner_user_id: str | None = None,
        visibility: str = "shared",
        action_route: str = "/attention",
        attention_id: str | None = None,
        notification_id: str | None = None,
    ) -> NotificationPayload:
        """Publish a notification to all ACL-authorized connected WebSocket clients."""
        self._seq += 1
        self._total_published += 1
        payload = NotificationPayload(
            seq=self._seq,
            id=notification_id or new_ulid("ntf"),
            kind=kind,
            severity=severity,
            title=title[:140] or "Alberto Notification",
            body=body[:500],
            source_id=source_id,
            source_name=source_name,
            details_html=details_html,
            owner_user_id=owner_user_id,
            visibility=visibility,
            action_route=action_route,
            attention_id=attention_id,
        )
        self._history.append(payload)
        for sub in list(self._subscribers):
            if not self._allowed(sub.viewer, payload):
                continue
            if sub.queue.full():
                try:
                    sub.queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                sub.queue.put_nowait(payload)
            except asyncio.QueueFull:
                pass
        return payload

    def replay_since(self, after_seq: int, viewer: UserInfo) -> list[NotificationPayload]:
        """Return buffered notifications with seq > after_seq visible to viewer."""
        return [
            item
            for item in self._history
            if item.seq > after_seq and self._allowed(viewer, item)
        ]

    def status(self) -> dict[str, Any]:
        return {
            "transport": "websocket",
            "ws_path": "/api/v1/notifications/ws",
            "connected_clients": len(self._subscribers),
            "latest_seq": self._seq,
            "total_published": self._total_published,
        }
