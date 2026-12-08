"""Bounded 24h Idempotency-Key deduplication middleware with in-flight coalescing."""

from __future__ import annotations

import asyncio
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

IDEMPOTENCY_TTL_SEC = 24 * 60 * 60
IDEMPOTENCY_MAX_ENTRIES = 2048


@dataclass(frozen=True)
class _CachedResponse:
    status_code: int
    body: bytes
    media_type: str | None
    expires_monotonic: float


class IdempotencyMiddleware(BaseHTTPMiddleware):
    """Deduplicates mutating /api/v1 POSTs carrying an Idempotency-Key header (non-SSE)."""

    def __init__(
        self,
        app: Any,
        *,
        ttl_sec: float = IDEMPOTENCY_TTL_SEC,
        max_entries: int = IDEMPOTENCY_MAX_ENTRIES,
    ) -> None:
        super().__init__(app)
        self._ttl_sec = ttl_sec
        self._max_entries = max(16, max_entries)
        self._cache: OrderedDict[str, _CachedResponse] = OrderedDict()
        self._in_flight: dict[str, asyncio.Lock] = {}

    def _evict_expired(self, now: float) -> None:
        while self._cache:
            first_key, first_val = next(iter(self._cache.items()))
            if now > first_val.expires_monotonic or len(self._cache) > self._max_entries:
                self._cache.pop(first_key, None)
            else:
                break

    def _get_cached(self, cache_key: str, now: float) -> Response | None:
        cached = self._cache.get(cache_key)
        if cached is None:
            return None
        if now > cached.expires_monotonic:
            self._cache.pop(cache_key, None)
            return None
        self._cache.move_to_end(cache_key)
        return Response(
            content=cached.body,
            status_code=cached.status_code,
            media_type=cached.media_type,
            headers={"X-Idempotency-Replay": "true"},
        )

    async def dispatch(self, request: Request, call_next: Any) -> Response:
        if request.method != "POST" or not request.url.path.startswith("/api/v1/"):
            res: Response = await call_next(request)
            return res

        idem_key = request.headers.get("idempotency-key", "").strip()
        if not idem_key:
            res = await call_next(request)
            return res

        cache_key = f"{request.url.path}:{idem_key}"
        now = time.monotonic()
        hit = self._get_cached(cache_key, now)
        if hit is not None:
            return hit

        lock = self._in_flight.setdefault(cache_key, asyncio.Lock())
        try:
            async with lock:
                now = time.monotonic()
                hit = self._get_cached(cache_key, now)
                if hit is not None:
                    return hit

                response: Response = await call_next(request)
                content_type = response.headers.get("content-type", "")
                if "text/event-stream" in content_type:
                    return response

                body_chunks: list[bytes] = []
                body_iter = getattr(response, "body_iterator", None)
                if body_iter is not None:
                    async for chunk in body_iter:
                        body_chunks.append(bytes(chunk))
                    raw_body = b"".join(body_chunks)
                else:
                    raw_body = bytes(getattr(response, "body", b""))

                if 200 <= response.status_code < 500:
                    self._cache[cache_key] = _CachedResponse(
                        status_code=response.status_code,
                        body=raw_body,
                        media_type=response.media_type,
                        expires_monotonic=now + self._ttl_sec,
                    )
                    self._cache.move_to_end(cache_key)
                    self._evict_expired(now)

                return Response(
                    content=raw_body,
                    status_code=response.status_code,
                    media_type=response.media_type,
                    headers=dict(response.headers),
                )
        finally:
            if not lock.locked():
                self._in_flight.pop(cache_key, None)
