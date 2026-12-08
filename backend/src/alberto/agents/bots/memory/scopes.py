"""Shared owner scope token factory and canonical entity ID normalization for Memory."""

from __future__ import annotations

from collections.abc import Iterable

from alberto.agents.bots.memory.api import CallerScopeToken

DEFAULT_OWNER_SCOPES: frozenset[str] = frozenset({"global:system", "user:usr_primary"})
OWNER_ALIASES: frozenset[str] = frozenset({"user", "me", "i", "we", "owner", "usr_primary"})


def default_owner_scope_token(
    caller_agent_id: str,
    *,
    caller_role: str = "master",
    scopes: Iterable[str] | None = None,
    include_restricted: bool = False,
) -> CallerScopeToken:
    """Build a standard owner-authorized CallerScopeToken without duplicating scope constants."""
    auth_scopes = frozenset(scopes) if scopes is not None else DEFAULT_OWNER_SCOPES
    return CallerScopeToken(
        caller_role=caller_role,
        caller_agent_id=caller_agent_id,
        authorized_scope_keys=auth_scopes,
        include_restricted=include_restricted,
    )


def normalize_entity_id(raw: str) -> str:
    """Normalize an entity name or alias into a stable canonical slug (maps owner aliases)."""
    cleaned = " ".join(raw.strip().split()).lower()
    if cleaned in OWNER_ALIASES:
        return "owner"
    slug = "".join(ch if ch.isalnum() else "_" for ch in cleaned).strip("_")
    while "__" in slug:
        slug = slug.replace("__", "_")
    return slug or "entity"


def canonical_entity_label(raw: str, entity_id: str) -> str:
    """Return 'Owner' for the canonical owner entity, else normalized display name."""
    return "Owner" if entity_id == "owner" else " ".join(raw.strip().split())
