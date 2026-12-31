"""Shared household scope token factory and canonical entity ID normalization for Memory."""

from __future__ import annotations

from collections.abc import Iterable

from alberto.agents.bots.memory.api import CallerScopeToken

ADULT_SHARED_SCOPE = "household:adults"
DEFAULT_OWNER_SCOPES: frozenset[str] = frozenset(
    {"global:system", ADULT_SHARED_SCOPE, "user:usr_primary"}
)
OWNER_ALIASES: frozenset[str] = frozenset({"user", "me", "i", "we", "owner", "usr_primary"})


def scopes_for_user(
    role: str,
    user_id: str,
    *,
    all_user_ids: Iterable[str] | None = None,
) -> frozenset[str]:
    """Return authorized memory scope keys for a household role ('owner', 'adult', 'child')."""
    if role == "child":
        return frozenset({"global:system", f"user:{user_id}"})
    scopes: set[str] = {"global:system", ADULT_SHARED_SCOPE, "user:usr_primary", f"user:{user_id}"}
    if all_user_ids is not None:
        for uid in all_user_ids:
            if uid:
                scopes.add(f"user:{uid}")
    return frozenset(scopes)


def scope_token_for_user(
    user_id: str,
    *,
    role: str = "owner",
    caller_agent_id: str = "master",
    all_user_ids: Iterable[str] | None = None,
    requested_scopes: Iterable[str] | None = None,
) -> CallerScopeToken:
    """Build a CallerScopeToken enforcing household role ceilings (blocks child -> adult)."""
    authorized = scopes_for_user(role, user_id, all_user_ids=all_user_ids)
    if requested_scopes is not None:
        req_set = frozenset(s for s in requested_scopes if s)
        # Never allow a child (or any caller) to escalate beyond their authorized ceiling
        effective = req_set & authorized if role == "child" else (req_set or authorized)
        if role == "child" and not effective:
            effective = authorized
    else:
        effective = authorized

    return CallerScopeToken(
        caller_role="master" if caller_agent_id == "master" else "owner",
        caller_agent_id=caller_agent_id,
        authorized_scope_keys=effective,
        include_restricted=(role in ("owner", "adult")),
    )


def agent_private_scope(agent_id: str) -> str:
    """Return the canonical `agent_private:<agent_id>` scope key (excluded from household recall)."""
    return f"agent_private:{agent_id.strip()}"


def scope_token_for_agent_private(target_agent_id: str) -> CallerScopeToken:
    """Build a Hub-internal CallerScopeToken restricted strictly to one bot's private notes."""
    return CallerScopeToken(
        caller_role="master",
        caller_agent_id="master",
        authorized_scope_keys=frozenset({agent_private_scope(target_agent_id)}),
        include_restricted=False,
    )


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
        caller_role=caller_role,  # type: ignore[arg-type]
        caller_agent_id=caller_agent_id,
        authorized_scope_keys=auth_scopes,
        include_restricted=include_restricted,
    )


def normalize_entity_id(
    raw: str,
    *,
    speaker_user_id: str | None = None,
    speaker_display_name: str | None = None,
) -> str:
    """Normalize an entity name or alias into a stable canonical slug (per-person aware)."""
    cleaned = " ".join(raw.strip().split()).lower()
    if cleaned in OWNER_ALIASES:
        if speaker_user_id and speaker_user_id != "usr_primary":
            return f"person_{speaker_user_id.lower()}"
        return "owner"
    if speaker_display_name and cleaned == " ".join(speaker_display_name.strip().split()).lower():
        if speaker_user_id and speaker_user_id != "usr_primary":
            return f"person_{speaker_user_id.lower()}"
    slug = "".join(ch if ch.isalnum() else "_" for ch in cleaned).strip("_")
    while "__" in slug:
        slug = slug.replace("__", "_")
    return slug or "entity"


def canonical_entity_label(
    raw: str,
    entity_id: str,
    *,
    speaker_display_name: str | None = None,
) -> str:
    """Return 'Owner' for primary owner, speaker_display_name for person nodes, else clean name."""
    if entity_id == "owner":
        return "Owner"
    if entity_id.startswith("person_usr_") and speaker_display_name:
        return speaker_display_name.strip()
    return " ".join(raw.strip().split())
