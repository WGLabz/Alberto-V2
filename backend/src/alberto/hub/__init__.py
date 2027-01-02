"""Internal A2A Mesh Hub exports."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from alberto.hub.auth import AuthError, AuthService
from alberto.hub.mesh import (
    HEARTBEAT_TTL_SEC,
    MAX_DELEGATION_HOPS,
    AgentRoutingState,
    MeshHub,
    RegisteredWorker,
    StarTopologyViolationError,
)

if TYPE_CHECKING:
    from alberto.hub.app import create_hub_app, seed_default_control_records

__all__ = [
    "HEARTBEAT_TTL_SEC",
    "MAX_DELEGATION_HOPS",
    "AgentRoutingState",
    "AuthError",
    "AuthService",
    "MeshHub",
    "RegisteredWorker",
    "StarTopologyViolationError",
    "create_hub_app",
    "seed_default_control_records",
]


def __getattr__(name: str) -> Any:
    if name in ("create_hub_app", "seed_default_control_records"):
        from alberto.hub import app as _hub_app

        return getattr(_hub_app, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
