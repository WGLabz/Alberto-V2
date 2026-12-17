"""Bounded in-memory LRU TTL cache for read-only MCP tool invocations."""

from __future__ import annotations

import json
import time
from typing import Any


class ReadOnlyToolCache:
    """Exact-arg LRU TTL cache with monotonic epoch invalidation for async read/write safety."""

    def __init__(self, *, ttl_sec: float = 15.0, max_entries: int = 64) -> None:
        self._ttl_sec = ttl_sec
        self._max_entries = max_entries
        self._entries: dict[tuple[str, str], tuple[float, str]] = {}
        self._epoch: int = 0

    @property
    def enabled(self) -> bool:
        return self._ttl_sec > 0 and self._max_entries > 0

    @property
    def epoch(self) -> int:
        return self._epoch

    @staticmethod
    def make_key(tool_name: str, args: dict[str, Any]) -> tuple[str, str]:
        canon = json.dumps(args, sort_keys=True, separators=(",", ":"), default=str)
        return (tool_name, canon)

    def get(self, key: tuple[str, str]) -> str | None:
        if not self.enabled:
            return None
        cached = self._entries.get(key)
        if cached is None:
            return None
        expires_at, payload = cached
        if expires_at <= time.monotonic():
            self._entries.pop(key, None)
            return None
        # Refresh LRU order
        self._entries.pop(key, None)
        self._entries[key] = cached
        return payload

    def set(self, key: tuple[str, str], payload: str, *, expected_epoch: int) -> None:
        if not self.enabled or self._epoch != expected_epoch:
            return
        self._entries.pop(key, None)
        if len(self._entries) >= self._max_entries:
            oldest = next(iter(self._entries))
            self._entries.pop(oldest, None)
        self._entries[key] = (time.monotonic() + self._ttl_sec, payload)

    def invalidate(self) -> None:
        self._entries.clear()
        self._epoch += 1
