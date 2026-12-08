"""Shared /api/v1 deterministic error envelope builder."""

from __future__ import annotations

from fastapi import HTTPException

from alberto.core.ids import new_ulid


def api_error(
    status_code: int,
    code: str,
    message: str,
    *,
    retryable: bool = False,
) -> HTTPException:
    """Build a uniform /api/v1 error HTTPException matching api-v1-design.md."""
    return HTTPException(
        status_code=status_code,
        detail={
            "error": {
                "code": code,
                "message": message,
                "retryable": retryable,
                "request_id": new_ulid("req"),
            }
        },
    )
