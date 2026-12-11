"""Centralized household visibility & role-based access rules."""

from __future__ import annotations

from alberto.models.api.auth import ClientSessionInfo, UserInfo


def session_user(session: ClientSessionInfo) -> UserInfo:
    """Return UserInfo from a verified ClientSessionInfo (fallback to primary owner)."""
    if session.user is not None:
        return session.user
    return UserInfo(
        id=session.user_id,
        username="owner",
        display_name="Owner",
        role="owner",
        is_active=True,
    )


def can_access_record(
    viewer: UserInfo | None,
    *,
    owner_user_id: str | None = None,
    visibility: str = "shared",
) -> bool:
    """Enforce household visibility: adults see all non-owner_only; children see shared + own."""
    if viewer is None or viewer.role == "owner":
        return True
    if viewer.role == "adult":
        return visibility != "owner_only"
    # viewer.role == "child"
    if owner_user_id is not None:
        return owner_user_id == viewer.id
    return visibility == "shared"


def default_personal_visibility(user: UserInfo | None) -> str:
    """Default visibility for a user-created integration, bot, or schedule."""
    if user is None or user.role in ("owner", "adult"):
        return "adults"
    return "shared"
