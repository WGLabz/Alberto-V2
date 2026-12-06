"""Sortable ULID identifier helpers."""

from __future__ import annotations

from ulid import ULID


def new_ulid(prefix: str | None = None) -> str:
    """Generate a monotonically sortable ULID, optionally prefixed (e.g. 'agt_01J...')."""
    raw = str(ULID())
    if prefix:
        clean = prefix.strip().rstrip("_")
        return f"{clean}_{raw}"
    return raw
