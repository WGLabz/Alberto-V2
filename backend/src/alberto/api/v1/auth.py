"""Owner /api/v1/auth endpoints (.env login, refresh, QR pairing, sessions, ws-ticket)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request

from alberto.core.ids import new_ulid
from alberto.hub.auth import AuthError, AuthService
from alberto.models.api.auth import (
    AuthTokenResponse,
    ClientSessionInfo,
    LoginRequest,
    QrPairClaimRequest,
    QrPairCreateResponse,
    RefreshRequest,
    WsTicketResponse,
)


def _auth_http_error(exc: AuthError, status_code: int = 401) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={
            "error": {
                "code": exc.code,
                "message": exc.message,
                "retryable": False,
                "request_id": new_ulid("req"),
            }
        },
    )


def make_require_owner(auth: AuthService) -> Callable[..., Awaitable[ClientSessionInfo]]:
    """Build a FastAPI dependency enforcing a valid, non-revoked owner Bearer token."""

    async def _require_owner(
        authorization: str | None = Header(default=None),
    ) -> ClientSessionInfo:
        if not authorization or not authorization.startswith("Bearer "):
            raise _auth_http_error(
                AuthError("UNAUTHORIZED", "Missing Bearer access token"), status_code=401
            )
        token = authorization[7:].strip()
        try:
            return await auth.verify_access_token(token)
        except AuthError as exc:
            raise _auth_http_error(exc, status_code=401) from exc

    return _require_owner


def create_auth_router(auth: AuthService) -> APIRouter:
    """Create /api/v1/auth router (zero user registration endpoints)."""
    router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
    require_owner = make_require_owner(auth)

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
            raise _auth_http_error(exc, status_code=401) from exc

    @router.post("/refresh", response_model=AuthTokenResponse)
    async def refresh(body: RefreshRequest) -> AuthTokenResponse:
        try:
            return await auth.refresh(body.refresh_token)
        except AuthError as exc:
            raise _auth_http_error(exc, status_code=401) from exc

    @router.post("/pair/qr", response_model=QrPairCreateResponse)
    async def create_qr_pair(
        request: Request,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> QrPairCreateResponse:
        base_url = str(request.base_url).rstrip("/")
        return auth.create_qr_pair(base_url=base_url)

    @router.post("/pair/claim", response_model=AuthTokenResponse)
    async def claim_qr_pair(body: QrPairClaimRequest) -> AuthTokenResponse:
        try:
            return await auth.claim_qr_pair(
                pair_code=body.pair_code,
                device_name=body.device_name,
                platform=body.platform,
            )
        except AuthError as exc:
            raise _auth_http_error(exc, status_code=401) from exc

    @router.get("/sessions")
    async def list_sessions(
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        items = await auth.list_sessions()
        return {"items": [s.model_dump() for s in items]}

    @router.delete("/sessions/{session_id}")
    async def revoke_session(
        session_id: str,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        revoked = await auth.revoke_session(session_id)
        if not revoked:
            raise _auth_http_error(
                AuthError("SESSION_NOT_FOUND", f"Session '{session_id}' not found"),
                status_code=404,
            )
        return {"revoked": True, "session_id": session_id}

    @router.post("/ws-ticket", response_model=WsTicketResponse)
    async def mint_ws_ticket(
        session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> WsTicketResponse:
        return auth.create_ws_ticket(session_id=session.id)

    return router
