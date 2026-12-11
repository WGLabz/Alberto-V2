"""Household /api/v1/auth & /api/v1/users endpoints."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Request

from alberto.core.ids import new_ulid
from alberto.hub.auth import AuthError, AuthService
from alberto.models.api.auth import (
    AuthTokenResponse,
    ClientSessionInfo,
    LoginRequest,
    QrPairClaimRequest,
    QrPairCreateRequest,
    QrPairCreateResponse,
    RefreshRequest,
    UserCreateRequest,
    UserInfo,
    UserRole,
    UserUpdateRequest,
    WsTicketResponse,
)


def _auth_http_error(exc: AuthError, status_code: int | None = None) -> HTTPException:
    return HTTPException(
        status_code=status_code or exc.status_code or 401,
        detail={
            "error": {
                "code": exc.code,
                "message": exc.message,
                "retryable": False,
                "request_id": new_ulid("req"),
            }
        },
    )


def _make_role_guard(
    auth: AuthService, *, allowed_roles: frozenset[UserRole] | None = None
) -> Callable[..., Awaitable[ClientSessionInfo]]:
    """Build a FastAPI dependency enforcing a valid Bearer token and optional role ceiling."""

    async def _require(
        authorization: str | None = Header(default=None),
    ) -> ClientSessionInfo:
        if not authorization or not authorization.startswith("Bearer "):
            raise _auth_http_error(
                AuthError("UNAUTHORIZED", "Missing Bearer access token"), status_code=401
            )
        token = authorization[7:].strip()
        try:
            session = await auth.verify_access_token(token)
        except AuthError as exc:
            raise _auth_http_error(exc, status_code=exc.status_code) from exc

        if allowed_roles is not None:
            role: UserRole = session.user.role if session.user else "owner"
            if role not in allowed_roles:
                raise _auth_http_error(
                    AuthError(
                        "FORBIDDEN",
                        f"Role '{role}' is not permitted for this action",
                        status_code=403,
                    ),
                    status_code=403,
                )
        return session

    return _require


def make_require_user(auth: AuthService) -> Callable[..., Awaitable[ClientSessionInfo]]:
    """Enforce any active authenticated household user (owner, adult, or child)."""
    return _make_role_guard(auth, allowed_roles=None)


def make_require_adult(auth: AuthService) -> Callable[..., Awaitable[ClientSessionInfo]]:
    """Enforce an active adult or owner user (blocks child accounts with 403)."""
    return _make_role_guard(auth, allowed_roles=frozenset({"owner", "adult"}))


def make_require_owner(auth: AuthService) -> Callable[..., Awaitable[ClientSessionInfo]]:
    """Enforce the primary owner account (blocks adult and child accounts with 403)."""
    return _make_role_guard(auth, allowed_roles=frozenset({"owner"}))


def create_auth_router(auth: AuthService) -> APIRouter:
    """Create /api/v1/auth router (login, refresh, QR pairing, sessions, ws-ticket, me)."""
    router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
    require_user = make_require_user(auth)

    @router.post("/login", response_model=AuthTokenResponse)
    async def login(body: LoginRequest) -> AuthTokenResponse:
        try:
            return await auth.login(
                username=body.username,
                password=body.password,
                device_name=body.device_name,
                platform=body.platform,
            )
        except AuthError as exc:
            raise _auth_http_error(exc) from exc

    @router.post("/refresh", response_model=AuthTokenResponse)
    async def refresh(body: RefreshRequest) -> AuthTokenResponse:
        try:
            return await auth.refresh(body.refresh_token)
        except AuthError as exc:
            raise _auth_http_error(exc) from exc

    @router.get("/me", response_model=UserInfo)
    async def me(
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> UserInfo:
        if session.user is not None:
            return session.user
        user = await auth.get_user(session.user_id)
        if user is None:
            raise _auth_http_error(AuthError("USER_NOT_FOUND", "User not found"), status_code=404)
        return user

    @router.post("/pair/qr", response_model=QrPairCreateResponse)
    async def create_qr_pair(
        request: Request,
        body: QrPairCreateRequest | None = Body(default=None),  # noqa: B008
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> QrPairCreateResponse:
        actor_role = session.user.role if session.user else "owner"
        target_uid = (body.target_user_id if body else None) or session.user_id
        if target_uid != session.user_id:
            if actor_role != "owner":
                raise _auth_http_error(
                    AuthError(
                        "FORBIDDEN",
                        "Only the owner can generate QR pairing codes for another person",
                        status_code=403,
                    ),
                    status_code=403,
                )
            target_user = await auth.get_user(target_uid)
            if target_user is None or not target_user.is_active:
                raise _auth_http_error(
                    AuthError("USER_NOT_FOUND", f"User '{target_uid}' not found or inactive"),
                    status_code=404,
                )
        base_url = str(request.base_url).rstrip("/")
        return auth.create_qr_pair(base_url=base_url, target_user_id=target_uid)

    @router.post("/pair/claim", response_model=AuthTokenResponse)
    async def claim_qr_pair(body: QrPairClaimRequest) -> AuthTokenResponse:
        try:
            return await auth.claim_qr_pair(
                pair_code=body.pair_code,
                device_name=body.device_name,
                platform=body.platform,
            )
        except AuthError as exc:
            raise _auth_http_error(exc) from exc

    @router.get("/sessions")
    async def list_sessions(
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        items = await auth.list_sessions(viewer=session.user)
        return {"items": [s.model_dump() for s in items]}

    @router.delete("/sessions/{session_id}")
    async def revoke_session(
        session_id: str,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        try:
            revoked = await auth.revoke_session(session_id, actor=session.user)
        except AuthError as exc:
            raise _auth_http_error(exc) from exc
        if not revoked:
            raise _auth_http_error(
                AuthError("SESSION_NOT_FOUND", f"Session '{session_id}' not found"),
                status_code=404,
            )
        return {"revoked": True, "session_id": session_id}

    @router.post("/ws-ticket", response_model=WsTicketResponse)
    async def mint_ws_ticket(
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> WsTicketResponse:
        return auth.create_ws_ticket(session_id=session.id)

    return router


def create_users_router(auth: AuthService) -> APIRouter:
    """Create /api/v1/users router (owner-only household person account management)."""
    router = APIRouter(prefix="/api/v1/users", tags=["users"])
    require_owner = make_require_owner(auth)

    @router.get("")
    async def list_household_users(
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        users = await auth.list_users()
        return {"items": [u.model_dump() for u in users]}

    @router.post("", response_model=UserInfo, status_code=201)
    async def create_household_user(
        body: UserCreateRequest,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> UserInfo:
        try:
            return await auth.create_user(
                username=body.username,
                display_name=body.display_name,
                password=body.password,
                role=body.role,
            )
        except AuthError as exc:
            raise _auth_http_error(exc) from exc

    @router.patch("/{user_id}", response_model=UserInfo)
    async def update_household_user(
        user_id: str,
        body: UserUpdateRequest,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> UserInfo:
        try:
            updated = await auth.update_user(
                user_id,
                display_name=body.display_name,
                password=body.password,
                role=body.role,
                is_active=body.is_active,
            )
        except AuthError as exc:
            raise _auth_http_error(exc) from exc
        if updated is None:
            raise _auth_http_error(
                AuthError("USER_NOT_FOUND", f"User '{user_id}' not found"),
                status_code=404,
            )
        return updated

    @router.delete("/{user_id}")
    async def deactivate_household_user(
        user_id: str,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        try:
            ok = await auth.deactivate_user(user_id)
        except AuthError as exc:
            raise _auth_http_error(exc) from exc
        if not ok:
            raise _auth_http_error(
                AuthError("USER_NOT_FOUND", f"User '{user_id}' not found"),
                status_code=404,
            )
        return {"deactivated": True, "user_id": user_id}

    return router
