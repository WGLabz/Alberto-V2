"""24-hour Idempotency-Key deduplication middleware for mutating /api/v1 POST requests."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

IDEMPOTENCY_TTL_SEC = 24 * 60 * 60


@dataclass(frozen=True)
class _CachedResponse:
    status_code: int
    body: bytes
    media_type: str | None
    expires_monotonic: float


class IdempotencyMiddleware(BaseHTTPMiddleware):
    """Deduplicates mutating /api/v1 POSTs carrying an Idempotency-Key header (non-SSE)."""

    def __init__(self, app: Any, *, ttl_sec: float = IDEMPOTENCY_TTL_SEC) -> None:
        super().__init__(app)
        self._ttl_sec = ttl_sec
        self._cache: dict[str, _CachedResponse] = {}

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
        cached = self._cache.get(cache_key)
        if cached is not None and now <= cached.expires_monotonic:
            return Response(
                content=cached.body,
                status_code=cached.status_code,
                media_type=cached.media_type,
                headers={"X-Idempotency-Replay": "true"},
            )

        response: Response = await call_next(request)
        # Never buffer infinite SSE streams; cache JSON/standard POST responses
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

        return Response(
            content=raw_body,
            status_code=response.status_code,
            media_type=response.media_type,
            headers=dict(response.headers),
        )
