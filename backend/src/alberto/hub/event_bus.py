"""Enterprise Hub-mediated AgentEventBus for async reactive Master, Bot & Minion workflows."""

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
DLQSink = Callable[["AgentEvent", str, int, str, str], Awaitable[None]]


class TopicPermissionError(PermissionError):
    """Raised when a publisher is not authorized to emit on a protected topic."""


# Hub-enforced topic publish ACLs ("*" allows any authenticated worker)
DEFAULT_PUBLISH_ACL: dict[str, frozenset[str]] = {
    "chat.turn_completed": frozenset({"hub", "master"}),
    "memory.graph_requested": frozenset({"hub", "master", "memory-agent"}),
    "memory.graph_updated": frozenset({"hub", "graph-minion"}),
    "scout.memory_candidate": frozenset({"hub", "master"}),
    "bot.memory_candidate": frozenset({"hub", "master"}),
    "agent.alert": frozenset({"*"}),
}


@dataclass(frozen=True)
class AgentEvent:
    """Immutable versioned event envelope dispatched through Mesh Hub."""

    event_id: str
    topic: str
    publisher_id: str
    payload: dict[str, Any]
    ts: str = field(
        default_factory=lambda: datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    )
    v: int = 1
    correlation_id: str = ""
    causation_id: str = ""
    idempotency_key: str = ""


@dataclass
class _Subscription:
    subscriber_id: str
    topic: str
    handler: EventHandler
    queue: asyncio.Queue[AgentEvent]
    timeout_sec: float = 30.0
    max_retries: int = 2
    backoff_base_sec: float = 0.25
    max_concurrency: int = 1
    in_flight: int = 0
    delivered: int = 0
    retried: int = 0
    failed: int = 0
    dropped: int = 0
    tasks: list[asyncio.Task[None]] = field(default_factory=list)


class AgentEventBus:
    """Enterprise in-process pub/sub bus with ACLs, timeouts, retries, DLQ, and graceful drain."""

    def __init__(
        self,
        *,
        publish_acl: dict[str, frozenset[str]] | None = None,
        max_history: int = 100,
        dlq_sink: DLQSink | None = None,
        dedupe_window: int = 512,
    ) -> None:
        self._acl: dict[str, frozenset[str]] = dict(
            publish_acl if publish_acl is not None else DEFAULT_PUBLISH_ACL
        )
        self._subs: dict[str, list[_Subscription]] = {}
        self._history: deque[AgentEvent] = deque(maxlen=max_history)
        self._dlq_sink = dlq_sink
        self._dedupe_order: deque[str] = deque(maxlen=dedupe_window)
        self._dedupe_set: set[str] = set()
        self._dlq_tasks: set[asyncio.Task[None]] = set()
        self._running = False
        self._accepting = True
        self._published_count = 0
        self._deduped_count = 0
        self._dlq_written_count = 0

    def set_dlq_sink(self, sink: DLQSink | None) -> None:
        """Attach or replace the async Dead Letter Queue persistence sink."""
        self._dlq_sink = sink

    def subscribe(
        self,
        topic: str,
        *,
        subscriber_id: str,
        handler: EventHandler,
        timeout_sec: float = 30.0,
        max_retries: int = 2,
        backoff_base_sec: float = 0.25,
        max_concurrency: int = 1,
        queue_maxsize: int = 128,
    ) -> None:
        """Register an async subscriber with bounded queue, timeout, retry, and concurrency."""
        sub = _Subscription(
            subscriber_id=subscriber_id,
            topic=topic,
            handler=handler,
            queue=asyncio.Queue(maxsize=max(1, queue_maxsize)),
            timeout_sec=max(0.05, timeout_sec),
            max_retries=max(0, max_retries),
            backoff_base_sec=max(0.0, backoff_base_sec),
            max_concurrency=max(1, max_concurrency),
        )
        self._subs.setdefault(topic, []).append(sub)
        if self._running:
            self._start_sub(sub)

    async def _write_dlq(
        self,
        ev: AgentEvent,
        subscriber_id: str,
        attempts: int,
        error_type: str,
        error_message: str,
    ) -> None:
        if self._dlq_sink is None:
            return
        try:
            await self._dlq_sink(ev, subscriber_id, attempts, error_type, error_message)
            self._dlq_written_count += 1
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "event_bus_dlq_write_failed",
                event_id=ev.event_id,
                subscriber=subscriber_id,
                error=type(exc).__name__,
            )

    def _schedule_dlq(
        self,
        ev: AgentEvent,
        subscriber_id: str,
        attempts: int,
        error_type: str,
        error_message: str,
    ) -> None:
        if self._dlq_sink is None:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        task = loop.create_task(
            self._write_dlq(ev, subscriber_id, attempts, error_type, error_message)
        )
        self._dlq_tasks.add(task)
        task.add_done_callback(self._dlq_tasks.discard)

    async def _execute_with_retry(self, sub: _Subscription, ev: AgentEvent) -> None:
        max_attempts = sub.max_retries + 1
        for attempt in range(1, max_attempts + 1):
            try:
                await asyncio.wait_for(sub.handler(ev), timeout=sub.timeout_sec)
                sub.delivered += 1
                return
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                err_type = type(exc).__name__
                err_msg = str(exc) or err_type
                if attempt < max_attempts:
                    sub.retried += 1
                    delay = sub.backoff_base_sec * (2 ** (attempt - 1))
                    logger.warning(
                        "event_bus_handler_retry",
                        topic=sub.topic,
                        subscriber=sub.subscriber_id,
                        event_id=ev.event_id,
                        correlation_id=ev.correlation_id,
                        attempt=attempt,
                        max_attempts=max_attempts,
                        delay_sec=delay,
                        error=err_type,
                    )
                    if delay > 0:
                        await asyncio.sleep(delay)
                else:
                    sub.failed += 1
                    logger.warning(
                        "event_bus_handler_failed",
                        topic=sub.topic,
                        subscriber=sub.subscriber_id,
                        event_id=ev.event_id,
                        correlation_id=ev.correlation_id,
                        attempts=attempt,
                        error=err_type,
                        detail=err_msg[:300],
                    )
                    await self._write_dlq(ev, sub.subscriber_id, attempt, err_type, err_msg)

    def _start_sub(self, sub: _Subscription) -> None:
        sub.tasks = [t for t in sub.tasks if not t.done()]
        needed = sub.max_concurrency - len(sub.tasks)
        if needed <= 0:
            return

        async def _loop() -> None:
            while True:
                ev = await sub.queue.get()
                sub.in_flight += 1
                try:
                    await self._execute_with_retry(sub, ev)
                finally:
                    sub.in_flight = max(0, sub.in_flight - 1)
                    sub.queue.task_done()

        for _ in range(needed):
            sub.tasks.append(asyncio.create_task(_loop()))

    def start(self) -> None:
        """Start background worker loops for all registered subscribers."""
        self._running = True
        self._accepting = True
        for subs in self._subs.values():
            for sub in subs:
                self._start_sub(sub)

    async def stop(self, *, drain_timeout_sec: float = 5.0) -> None:
        """Gracefully drain queued events up to drain_timeout_sec, then cancel loops."""
        self._accepting = False
        if self._running and drain_timeout_sec > 0:
            try:
                await asyncio.wait_for(self.drain(), timeout=drain_timeout_sec)
            except TimeoutError:
                logger.warning("event_bus_drain_timeout", timeout_sec=drain_timeout_sec)
        self._running = False
        tasks: list[asyncio.Task[None]] = []
        for subs in self._subs.values():
            for sub in subs:
                for t in sub.tasks:
                    if not t.done():
                        t.cancel()
                        tasks.append(t)
                sub.tasks.clear()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        if self._dlq_tasks:
            await asyncio.gather(*list(self._dlq_tasks), return_exceptions=True)

    def _check_publish_acl(self, topic: str, publisher_id: str) -> None:
        allowed = self._acl.get(topic)
        if allowed is None:
            raise TopicPermissionError(f"Unknown or unpermitted event topic: '{topic}'")
        if "*" in allowed or publisher_id in allowed:
            return
        raise TopicPermissionError(
            f"Publisher '{publisher_id}' is not authorized to publish on topic '{topic}'"
        )

    def _check_and_record_dedupe(self, topic: str, idempotency_key: str) -> bool:
        if not idempotency_key:
            return False
        key = f"{topic}:{idempotency_key}"
        if key in self._dedupe_set:
            return True
        if len(self._dedupe_order) == self._dedupe_order.maxlen:
            evicted = self._dedupe_order.popleft()
            self._dedupe_set.discard(evicted)
        self._dedupe_order.append(key)
        self._dedupe_set.add(key)
        return False

    def publish(
        self,
        topic: str,
        *,
        publisher_id: str,
        payload: dict[str, Any] | None = None,
        correlation_id: str = "",
        causation_id: str = "",
        idempotency_key: str = "",
    ) -> AgentEvent:
        """Validate ACL, deduplicate optional key, and enqueue event to all topic subscribers."""
        self._check_publish_acl(topic, publisher_id)
        ev = AgentEvent(
            event_id=new_ulid("evt"),
            topic=topic,
            publisher_id=publisher_id,
            payload=dict(payload or {}),
            correlation_id=correlation_id or new_ulid("cor"),
            causation_id=causation_id,
            idempotency_key=idempotency_key,
        )
        if not self._accepting:
            logger.warning("event_bus_not_accepting", topic=topic, event_id=ev.event_id)
            return ev
        if self._check_and_record_dedupe(topic, idempotency_key):
            self._deduped_count += 1
            return ev

        self._published_count += 1
        self._history.append(ev)
        for sub in self._subs.get(topic, ()):
            if self._running:
                self._start_sub(sub)
            try:
                sub.queue.put_nowait(ev)
            except asyncio.QueueFull:
                sub.dropped += 1
                logger.warning(
                    "event_bus_queue_full",
                    topic=topic,
                    subscriber=sub.subscriber_id,
                    event_id=ev.event_id,
                    correlation_id=ev.correlation_id,
                )
                self._schedule_dlq(
                    ev,
                    sub.subscriber_id,
                    0,
                    "QueueFull",
                    f"Subscriber queue full (maxsize={sub.queue.maxsize})",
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
        if self._dlq_tasks:
            await asyncio.gather(*list(self._dlq_tasks), return_exceptions=True)

    def metrics(self) -> dict[str, Any]:
        """Return live operational counters and per-subscriber queue depths."""
        subscribers: list[dict[str, Any]] = []
        total_delivered = 0
        total_retried = 0
        total_failed = 0
        total_dropped = 0
        for subs in self._subs.values():
            for sub in subs:
                total_delivered += sub.delivered
                total_retried += sub.retried
                total_failed += sub.failed
                total_dropped += sub.dropped
                subscribers.append(
                    {
                        "topic": sub.topic,
                        "subscriber_id": sub.subscriber_id,
                        "queue_depth": sub.queue.qsize(),
                        "queue_maxsize": sub.queue.maxsize,
                        "in_flight": sub.in_flight,
                        "delivered": sub.delivered,
                        "retried": sub.retried,
                        "failed": sub.failed,
                        "dropped": sub.dropped,
                    }
                )
        return {
            "running": self._running,
            "published": self._published_count,
            "deduped": self._deduped_count,
            "delivered": total_delivered,
            "retried": total_retried,
            "failed": total_failed,
            "dropped": total_dropped,
            "dlq_written": self._dlq_written_count,
            "subscribers": subscribers,
        }

    def recent_events(self, limit: int = 50) -> list[dict[str, Any]]:
        """Return recent published events (newest first) for debugging/inspection."""
        items = list(self._history)[-limit:]
        items.reverse()
        return [
            {
                "v": e.v,
                "event_id": e.event_id,
                "topic": e.topic,
                "publisher_id": e.publisher_id,
                "correlation_id": e.correlation_id,
                "causation_id": e.causation_id,
                "payload": e.payload,
                "ts": e.ts,
            }
            for e in items
        ]
