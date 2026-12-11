"""Household multi-user auth, JWT access tokens, revocable client_sessions, QR pairing & ws-ticket."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from alberto.core.config import Settings, get_settings
from alberto.core.ids import new_ulid
from alberto.core.logging import register_secret_for_redaction
from alberto.models.api.auth import (
    AuthTokenResponse,
    ClientPlatform,
    ClientSessionInfo,
    QrPairCreateResponse,
    UserInfo,
    UserRole,
    WsTicketResponse,
)
from alberto.stores.auth import (
    get_client_session,
    get_or_create_jwt_signing_key,
    get_user_by_id,
    get_user_by_username,
    insert_client_session,
    insert_user,
    list_active_client_sessions,
    list_users,
    revoke_client_session,
    revoke_user_sessions,
    rotate_client_session_refresh,
    update_user,
    upsert_primary_owner,
)

_JWT_ALGO = "HS256"
_PASSWORD_HASHER = PasswordHasher()


class AuthError(PermissionError):
    """Raised on invalid credentials, expired/revoked tokens, forbidden actions, or bad QR/WS codes."""

    def __init__(self, code: str, message: str, *, status_code: int = 401) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def _sha256_hex(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _iso_utc(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _row_to_user(row: dict[str, Any]) -> UserInfo:
    return UserInfo(
        id=str(row["id"]),
        username=str(row["username"]),
        display_name=str(row["display_name"]),
        role=row["role"],
        is_active=bool(row["is_active"]),
        created_at=str(row.get("created_at") or ""),
        updated_at=str(row.get("updated_at") or ""),
    )


@dataclass
class _PendingCode:
    expires_monotonic: float
    expires_at_iso: str
    session_id: str | None = None
    user_id: str = "usr_primary"


class AuthService:
    """Household auth backed by root .env primary owner + data/control/auth.db (0600)."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._signing_key: str | None = None
        self._owner_synced = False
        self._qr_codes: dict[str, _PendingCode] = {}
        self._ws_tickets: dict[str, _PendingCode] = {}
        register_secret_for_redaction(self._settings.auth_password.get_secret_value())

    async def _get_signing_key(self) -> str:
        if self._signing_key is not None:
            return self._signing_key
        auth_db = self._settings.control_db_path("auth")
        key = await get_or_create_jwt_signing_key(auth_db, secrets.token_urlsafe(48))
        register_secret_for_redaction(key)
        self._signing_key = key
        return key

    async def ensure_primary_owner(self) -> UserInfo:
        """Ensure .env primary owner ('usr_primary') is seeded/synced in auth.db users."""
        auth_db = self._settings.control_db_path("auth")
        if self._owner_synced:
            existing = await get_user_by_id(auth_db, "usr_primary")
            if existing is not None:
                return _row_to_user(existing)
        expected_user = self._settings.auth_username
        expected_pass = self._settings.auth_password.get_secret_value()
        pw_hash = _PASSWORD_HASHER.hash(expected_pass)
        row = await upsert_primary_owner(
            auth_db,
            username=expected_user,
            display_name=expected_user.capitalize(),
            password_hash=pw_hash,
            now_iso=_iso_utc(datetime.now(UTC)),
        )
        self._owner_synced = True
        return _row_to_user(row)

    def verify_owner_credentials(self, username: str, password: str) -> bool:
        """Constant-time verification against single-owner .env credentials."""
        expected_user = self._settings.auth_username
        expected_pass = self._settings.auth_password.get_secret_value()
        user_ok = hmac.compare_digest(username.encode("utf-8"), expected_user.encode("utf-8"))
        pass_ok = hmac.compare_digest(password.encode("utf-8"), expected_pass.encode("utf-8"))
        return user_ok and pass_ok

    @staticmethod
    def _verify_password(password_hash: str, password: str) -> bool:
        try:
            return bool(_PASSWORD_HASHER.verify(password_hash, password))
        except VerifyMismatchError:
            return False

    async def _mint_access_token(
        self, session_id: str, *, user_id: str, role: UserRole
    ) -> tuple[str, int]:
        signing_key = await self._get_signing_key()
        ttl_sec = self._settings.access_token_ttl_min * 60
        now = datetime.now(UTC)
        payload: dict[str, Any] = {
            "sub": user_id,
            "role": role,
            "sid": session_id,
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(seconds=ttl_sec)).timestamp()),
        }
        token = jwt.encode(payload, signing_key, algorithm=_JWT_ALGO)
        return str(token), ttl_sec

    async def _create_session(
        self, *, user: UserInfo, device_name: str, platform: ClientPlatform
    ) -> AuthTokenResponse:
        session_id = new_ulid("sess")
        refresh_token = secrets.token_urlsafe(48)
        refresh_hash = _sha256_hex(refresh_token)
        now = datetime.now(UTC)
        expires_at = now + timedelta(days=self._settings.refresh_token_ttl_days)
        now_iso = _iso_utc(now)
        exp_iso = _iso_utc(expires_at)

        auth_db = self._settings.control_db_path("auth")
        await insert_client_session(
            auth_db,
            session_id=session_id,
            user_id=user.id,
            device_name=device_name,
            platform=platform,
            refresh_token_hash=refresh_hash,
            now_iso=now_iso,
            expires_at_iso=exp_iso,
        )

        access_token, ttl_sec = await self._mint_access_token(
            session_id, user_id=user.id, role=user.role
        )
        return AuthTokenResponse(
            access_token=access_token,
            refresh_token=refresh_token,
            expires_in_sec=ttl_sec,
            session=ClientSessionInfo(
                id=session_id,
                user_id=user.id,
                user=user,
                device_name=device_name,
                platform=platform,
                last_seen_at=now_iso,
                expires_at=exp_iso,
                created_at=now_iso,
            ),
        )

    async def login(
        self, *, username: str, password: str, device_name: str, platform: ClientPlatform
    ) -> AuthTokenResponse:
        owner = await self.ensure_primary_owner()
        if self.verify_owner_credentials(username, password):
            return await self._create_session(
                user=owner, device_name=device_name, platform=platform
            )

        auth_db = self._settings.control_db_path("auth")
        row = await get_user_by_username(auth_db, username.strip())
        if row is None or not bool(row["is_active"]):
            raise AuthError("INVALID_CREDENTIALS", "Invalid username or password")
        if not self._verify_password(str(row["password_hash"]), password):
            raise AuthError("INVALID_CREDENTIALS", "Invalid username or password")

        return await self._create_session(
            user=_row_to_user(row), device_name=device_name, platform=platform
        )

    async def refresh(self, refresh_token: str) -> AuthTokenResponse:
        """Rotate opaque refresh_token -> fresh access_token + refresh_token."""
        await self.ensure_primary_owner()
        old_hash = _sha256_hex(refresh_token)
        new_refresh = secrets.token_urlsafe(48)
        new_hash = _sha256_hex(new_refresh)
        now = datetime.now(UTC)
        now_iso = _iso_utc(now)
        new_exp_iso = _iso_utc(now + timedelta(days=self._settings.refresh_token_ttl_days))

        auth_db = self._settings.control_db_path("auth")
        status, row = await rotate_client_session_refresh(
            auth_db,
            old_hash=old_hash,
            new_hash=new_hash,
            now_iso=now_iso,
            new_expires_at_iso=new_exp_iso,
        )
        if status == "invalid" or row is None:
            raise AuthError("INVALID_REFRESH_TOKEN", "Refresh token invalid or revoked")
        if status == "expired":
            raise AuthError("REFRESH_TOKEN_EXPIRED", "Refresh token has expired")

        session_id = str(row["id"])
        user_id = str(row.get("user_id") or "usr_primary")
        user_row = await get_user_by_id(auth_db, user_id)
        if user_row is None or not bool(user_row["is_active"]):
            raise AuthError("USER_DISABLED", "User account is disabled or missing")
        user = _row_to_user(user_row)

        access_token, ttl_sec = await self._mint_access_token(
            session_id, user_id=user.id, role=user.role
        )
        return AuthTokenResponse(
            access_token=access_token,
            refresh_token=new_refresh,
            expires_in_sec=ttl_sec,
            session=ClientSessionInfo(
                id=session_id,
                user_id=user.id,
                user=user,
                device_name=str(row["device_name"]),
                platform=row["platform"],
                last_seen_at=now_iso,
                expires_at=new_exp_iso,
                created_at=str(row["created_at"]),
            ),
        )

    async def verify_access_token(self, token: str) -> ClientSessionInfo:
        """Verify JWT signature, expiry, active user, and non-revoked client_sessions."""
        await self.ensure_primary_owner()
        signing_key = await self._get_signing_key()
        try:
            payload = jwt.decode(token, signing_key, algorithms=[_JWT_ALGO])
        except jwt.PyJWTError as exc:
            raise AuthError("INVALID_ACCESS_TOKEN", "Access token invalid or expired") from exc

        session_id = str(payload.get("sid", ""))
        if not session_id:
            raise AuthError("INVALID_ACCESS_TOKEN", "Access token missing session id")

        auth_db = self._settings.control_db_path("auth")
        row = await get_client_session(auth_db, session_id)
        if row is None or row["revoked_at"] is not None:
            raise AuthError("SESSION_REVOKED", "Client session has been revoked")

        user_id = str(row.get("user_id") or payload.get("sub") or "usr_primary")
        user_row = await get_user_by_id(auth_db, user_id)
        if user_row is None or not bool(user_row["is_active"]):
            raise AuthError("USER_DISABLED", "User account is disabled or missing")
        user = _row_to_user(user_row)

        return ClientSessionInfo(
            id=str(row["id"]),
            user_id=user.id,
            user=user,
            device_name=str(row["device_name"]),
            platform=row["platform"],
            last_seen_at=str(row["last_seen_at"]),
            expires_at=str(row["expires_at"]),
            created_at=str(row["created_at"]),
            revoked_at=row["revoked_at"],
        )

    async def list_sessions(self, *, viewer: UserInfo | None = None) -> list[ClientSessionInfo]:
        auth_db = self._settings.control_db_path("auth")
        filter_uid = None if (viewer is None or viewer.role == "owner") else viewer.id
        rows = await list_active_client_sessions(auth_db, user_id=filter_uid)
        users_by_id = {u.id: u for u in await self.list_users()}
        result: list[ClientSessionInfo] = []
        for r in rows:
            uid = str(r.get("user_id") or "usr_primary")
            result.append(ClientSessionInfo(**r, user=users_by_id.get(uid)))
        return result

    async def revoke_session(self, session_id: str, *, actor: UserInfo | None = None) -> bool:
        auth_db = self._settings.control_db_path("auth")
        if actor is not None and actor.role != "owner":
            existing = await get_client_session(auth_db, session_id)
            if existing is None:
                return False
            if str(existing.get("user_id") or "usr_primary") != actor.id:
                raise AuthError(
                    "FORBIDDEN",
                    "You can only revoke your own device sessions",
                    status_code=403,
                )
        now_iso = _iso_utc(datetime.now(UTC))
        return await revoke_client_session(auth_db, session_id, now_iso)

    async def list_users(self) -> list[UserInfo]:
        await self.ensure_primary_owner()
        auth_db = self._settings.control_db_path("auth")
        return [_row_to_user(r) for r in await list_users(auth_db)]

    async def get_user(self, user_id: str) -> UserInfo | None:
        await self.ensure_primary_owner()
        auth_db = self._settings.control_db_path("auth")
        row = await get_user_by_id(auth_db, user_id)
        return _row_to_user(row) if row is not None else None

    async def create_user(
        self,
        *,
        username: str,
        display_name: str,
        password: str,
        role: UserRole = "adult",
    ) -> UserInfo:
        await self.ensure_primary_owner()
        if role == "owner":
            raise AuthError("FORBIDDEN", "Cannot create additional owner accounts", status_code=403)
        clean_username = username.strip()
        auth_db = self._settings.control_db_path("auth")
        existing = await get_user_by_username(auth_db, clean_username)
        if existing is not None:
            raise AuthError(
                "USERNAME_EXISTS",
                f"Username '{clean_username}' is already taken",
                status_code=409,
            )
        pw_hash = _PASSWORD_HASHER.hash(password)
        row = await insert_user(
            auth_db,
            user_id=new_ulid("usr"),
            username=clean_username,
            display_name=display_name.strip(),
            password_hash=pw_hash,
            role=role,
            now_iso=_iso_utc(datetime.now(UTC)),
        )
        return _row_to_user(row)

    async def update_user(
        self,
        user_id: str,
        *,
        display_name: str | None = None,
        password: str | None = None,
        role: UserRole | None = None,
        is_active: bool | None = None,
    ) -> UserInfo | None:
        await self.ensure_primary_owner()
        if user_id == "usr_primary":
            if role is not None and role != "owner":
                raise AuthError("FORBIDDEN", "Cannot change primary owner role", status_code=403)
            if is_active is False:
                raise AuthError("FORBIDDEN", "Cannot deactivate primary owner", status_code=403)
        if role == "owner" and user_id != "usr_primary":
            raise AuthError("FORBIDDEN", "Cannot promote user to owner", status_code=403)

        now_iso = _iso_utc(datetime.now(UTC))
        pw_hash = _PASSWORD_HASHER.hash(password) if password is not None else None
        auth_db = self._settings.control_db_path("auth")
        row = await update_user(
            auth_db,
            user_id,
            display_name=display_name.strip() if display_name is not None else None,
            password_hash=pw_hash,
            role=role,
            is_active=is_active,
            now_iso=now_iso,
        )
        if row is None:
            return None
        if is_active is False:
            await revoke_user_sessions(auth_db, user_id, now_iso)
        return _row_to_user(row)

    async def deactivate_user(self, user_id: str) -> bool:
        updated = await self.update_user(user_id, is_active=False)
        return updated is not None

    def create_qr_pair(
        self, *, base_url: str, target_user_id: str = "usr_primary"
    ) -> QrPairCreateResponse:
        """Mint a 60-second single-use QR pairing code for Flutter mobile onboarding."""
        self._prune_expired(self._qr_codes)
        ttl_sec = self._settings.qr_pair_ttl_sec
        code = secrets.token_urlsafe(24)
        exp_iso = _iso_utc(datetime.now(UTC) + timedelta(seconds=ttl_sec))
        self._qr_codes[code] = _PendingCode(
            expires_monotonic=time.monotonic() + ttl_sec,
            expires_at_iso=exp_iso,
            user_id=target_user_id,
        )
        return QrPairCreateResponse(
            pair_code=code,
            base_url=base_url.rstrip("/"),
            target_user_id=target_user_id,
            expires_at=exp_iso,
            ttl_sec=ttl_sec,
        )

    async def claim_qr_pair(
        self,
        *,
        pair_code: str,
        device_name: str,
        platform: ClientPlatform,
        now_monotonic: float | None = None,
    ) -> AuthTokenResponse:
        """Atomically consume a single-use QR code and issue a new device session."""
        await self.ensure_primary_owner()
        now = now_monotonic if now_monotonic is not None else time.monotonic()
        pending = self._qr_codes.pop(pair_code, None)
        if pending is None or now > pending.expires_monotonic:
            raise AuthError("INVALID_QR_PAIR_CODE", "QR pairing code is invalid or expired")

        user = await self.get_user(pending.user_id)
        if user is None or not user.is_active:
            raise AuthError("USER_DISABLED", "Target user account is disabled or missing")
        return await self._create_session(user=user, device_name=device_name, platform=platform)

    def create_ws_ticket(self, *, session_id: str) -> WsTicketResponse:
        """Mint a 30-second single-use ticket for WS /api/v1/ws/village."""
        self._prune_expired(self._ws_tickets)
        ttl_sec = self._settings.ws_ticket_ttl_sec
        ticket = secrets.token_urlsafe(24)
        exp_iso = _iso_utc(datetime.now(UTC) + timedelta(seconds=ttl_sec))
        self._ws_tickets[ticket] = _PendingCode(
            expires_monotonic=time.monotonic() + ttl_sec,
            expires_at_iso=exp_iso,
            session_id=session_id,
        )
        return WsTicketResponse(ticket=ticket, expires_at=exp_iso, ttl_sec=ttl_sec)

    def consume_ws_ticket(
        self, ticket: str, *, now_monotonic: float | None = None
    ) -> str:
        """Validate & consume a single-use WS ticket; returns its owning session_id."""
        now = now_monotonic if now_monotonic is not None else time.monotonic()
        pending = self._ws_tickets.pop(ticket, None)
        if pending is None or pending.session_id is None or now > pending.expires_monotonic:
            raise AuthError("INVALID_WS_TICKET", "WebSocket ticket is invalid or expired")
        return pending.session_id

    @staticmethod
    def _prune_expired(store: dict[str, _PendingCode]) -> None:
        now = time.monotonic()
        for key in [k for k, v in store.items() if now > v.expires_monotonic]:
            store.pop(key, None)
