"""Shared Hub-mediated AgentEventBus for async reactive Master, Bot & Minion workflows."""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from alberto.core.ids import new_ulid
from alberto.core.logging import get_logger

logger = get_logger(__name__)

EventHandler = Callable[["AgentEvent"], Awaitable[None]]


class TopicPermissionError(PermissionError):
    """Raised when a publisher is not authorized to emit on a protected topic."""


# Hub-enforced topic publish ACLs ("*" allows any authenticated worker)
DEFAULT_PUBLISH_ACL: dict[str, frozenset[str]] = {
    "chat.turn_completed": frozenset({"hub", "master"}),
    "memory.graph_requested": frozenset({"hub", "master", "memory-agent"}),
    "memory.graph_updated": frozenset({"hub", "graph-minion"}),
    "agent.alert": frozenset({"*"}),
}


@dataclass(frozen=True)
class AgentEvent:
    """Immutable event envelope dispatched through Mesh Hub."""

    event_id: str
    topic: str
    publisher_id: str
    payload: dict[str, Any]
    ts: str = field(
        default_factory=lambda: datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    )


@dataclass
class _Subscription:
    subscriber_id: str
    topic: str
    handler: EventHandler
    queue: asyncio.Queue[AgentEvent] = field(default_factory=lambda: asyncio.Queue(maxsize=64))
    task: asyncio.Task[None] | None = None


class AgentEventBus:
    """In-process pub/sub bus with Hub-enforced topic ACLs and per-subscriber backpressure."""

    def __init__(
        self,
        *,
        publish_acl: dict[str, frozenset[str]] | None = None,
        max_history: int = 100,
    ) -> None:
        self._acl: dict[str, frozenset[str]] = dict(
            publish_acl if publish_acl is not None else DEFAULT_PUBLISH_ACL
        )
        self._subs: dict[str, list[_Subscription]] = {}
        self._history: deque[AgentEvent] = deque(maxlen=max_history)
        self._running = False

    def subscribe(self, topic: str, *, subscriber_id: str, handler: EventHandler) -> None:
        """Register an async subscriber with its own single-concurrency bounded queue."""
        sub = _Subscription(subscriber_id=subscriber_id, topic=topic, handler=handler)
        self._subs.setdefault(topic, []).append(sub)
        if self._running:
            self._start_sub(sub)

    def _start_sub(self, sub: _Subscription) -> None:
        if sub.task is not None and not sub.task.done():
            return

        async def _loop() -> None:
            while True:
                ev = await sub.queue.get()
                try:
                    await sub.handler(ev)
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "event_bus_handler_failed",
                        topic=sub.topic,
                        subscriber=sub.subscriber_id,
                        event_id=ev.event_id,
                        error=type(exc).__name__,
                    )
                finally:
                    sub.queue.task_done()

        sub.task = asyncio.create_task(_loop())

    def start(self) -> None:
        """Start background worker loops for all registered subscribers."""
        self._running = True
        for subs in self._subs.values():
            for sub in subs:
                self._start_sub(sub)

    async def stop(self) -> None:
        """Gracefully cancel all subscriber loops on Hub shutdown."""
        self._running = False
        tasks: list[asyncio.Task[None]] = []
        for subs in self._subs.values():
            for sub in subs:
                if sub.task is not None and not sub.task.done():
                    sub.task.cancel()
                    tasks.append(sub.task)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def _check_publish_acl(self, topic: str, publisher_id: str) -> None:
        allowed = self._acl.get(topic)
        if allowed is None:
            raise TopicPermissionError(f"Unknown or unpermitted event topic: '{topic}'")
        if "*" in allowed or publisher_id in allowed:
            return
        raise TopicPermissionError(
            f"Publisher '{publisher_id}' is not authorized to publish on topic '{topic}'"
        )

    def publish(
        self,
        topic: str,
        *,
        publisher_id: str,
        payload: dict[str, Any] | None = None,
    ) -> AgentEvent:
        """Validate ACL and enqueue an event to all subscribers of topic (non-blocking)."""
        self._check_publish_acl(topic, publisher_id)
        ev = AgentEvent(
            event_id=new_ulid("evt"),
            topic=topic,
            publisher_id=publisher_id,
            payload=dict(payload or {}),
        )
        self._history.append(ev)
        for sub in self._subs.get(topic, ()):
            if self._running and (sub.task is None or sub.task.done()):
                self._start_sub(sub)
            try:
                sub.queue.put_nowait(ev)
            except asyncio.QueueFull:
                logger.warning(
                    "event_bus_queue_full",
                    topic=topic,
                    subscriber=sub.subscriber_id,
                    event_id=ev.event_id,
                )
        return ev

    async def drain(self, topic: str | None = None) -> None:
        """Wait until all queued events (for topic or all topics) have been processed."""
        targets = (
            self._subs.get(topic, [])
            if topic is not None
            else [s for subs in self._subs.values() for s in subs]
        )
        for sub in targets:
            await sub.queue.join()

    def recent_events(self, limit: int = 50) -> list[dict[str, Any]]:
        """Return recent published events (newest first) for debugging/inspection."""
        items = list(self._history)[-limit:]
        items.reverse()
        return [
            {
                "event_id": e.event_id,
                "topic": e.topic,
                "publisher_id": e.publisher_id,
                "payload": e.payload,
                "ts": e.ts,
            }
            for e in items
        ]
