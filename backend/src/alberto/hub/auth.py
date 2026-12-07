"""Single-owner .env auth, JWT access tokens, revocable client_sessions, QR pairing & ws-ticket."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt

from alberto.core.config import Settings, get_settings
from alberto.core.db import open_sqlite
from alberto.core.ids import new_ulid
from alberto.core.logging import register_secret_for_redaction
from alberto.models.api.auth import (
    AuthTokenResponse,
    ClientPlatform,
    ClientSessionInfo,
    QrPairCreateResponse,
    WsTicketResponse,
)

_JWT_ALGO = "HS256"


class AuthError(PermissionError):
    """Raised on invalid credentials, expired/revoked tokens, or bad QR/WS codes."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _sha256_hex(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _iso_utc(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


@dataclass
class _PendingCode:
    expires_monotonic: float
    expires_at_iso: str
    session_id: str | None = None


class AuthService:
    """Single-owner auth backed by root .env credentials and data/control/auth.db (0600)."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._signing_key: str | None = None
        self._qr_codes: dict[str, _PendingCode] = {}
        self._ws_tickets: dict[str, _PendingCode] = {}
        register_secret_for_redaction(self._settings.auth_password.get_secret_value())

    async def _get_signing_key(self) -> str:
        if self._signing_key is not None:
            return self._signing_key
        auth_db = self._settings.control_db_path("auth")
        async with open_sqlite(auth_db, secure_file=True) as conn:
            async with conn.execute(
                "SELECT value_json FROM system_settings WHERE key = 'jwt_signing_key'"
            ) as cur:
                row = await cur.fetchone()
            if row is not None:
                key = str(json.loads(str(row["value_json"]))["secret"])
            else:
                key = secrets.token_urlsafe(48)
                await conn.execute("BEGIN IMMEDIATE;")
                try:
                    await conn.execute(
                        "INSERT OR IGNORE INTO system_settings(key, value_json) VALUES (?, ?)",
                        ("jwt_signing_key", json.dumps({"secret": key})),
                    )
                    await conn.execute("COMMIT;")
                except Exception:
                    if conn.in_transaction:
                        await conn.execute("ROLLBACK;")
                    raise
                async with conn.execute(
                    "SELECT value_json FROM system_settings WHERE key = 'jwt_signing_key'"
                ) as cur2:
                    row2 = await cur2.fetchone()
                    if row2 is not None:
                        key = str(json.loads(str(row2["value_json"]))["secret"])
        register_secret_for_redaction(key)
        self._signing_key = key
        return key

    def verify_owner_credentials(self, username: str, password: str) -> bool:
        """Constant-time verification against single-owner .env credentials."""
        expected_user = self._settings.auth_username
        expected_pass = self._settings.auth_password.get_secret_value()
        user_ok = hmac.compare_digest(username.encode("utf-8"), expected_user.encode("utf-8"))
        pass_ok = hmac.compare_digest(password.encode("utf-8"), expected_pass.encode("utf-8"))
        return user_ok and pass_ok

    async def _mint_access_token(self, session_id: str) -> tuple[str, int]:
        signing_key = await self._get_signing_key()
        ttl_sec = self._settings.access_token_ttl_min * 60
        now = datetime.now(UTC)
        payload: dict[str, Any] = {
            "sub": "usr_primary",
            "sid": session_id,
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(seconds=ttl_sec)).timestamp()),
        }
        token = jwt.encode(payload, signing_key, algorithm=_JWT_ALGO)
        return str(token), ttl_sec

    async def _create_session(
        self, *, device_name: str, platform: ClientPlatform
    ) -> AuthTokenResponse:
        session_id = new_ulid("sess")
        refresh_token = secrets.token_urlsafe(48)
        refresh_hash = _sha256_hex(refresh_token)
        now = datetime.now(UTC)
        expires_at = now + timedelta(days=self._settings.refresh_token_ttl_days)
        now_iso = _iso_utc(now)
        exp_iso = _iso_utc(expires_at)

        auth_db = self._settings.control_db_path("auth")
        async with open_sqlite(auth_db, secure_file=True) as conn:
            await conn.execute("BEGIN IMMEDIATE;")
            try:
                await conn.execute(
                    """
                    INSERT INTO client_sessions(
                        id, device_name, platform, refresh_token_hash,
                        last_seen_at, expires_at, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (session_id, device_name, platform, refresh_hash, now_iso, exp_iso, now_iso),
                )
                await conn.execute("COMMIT;")
            except Exception:
                if conn.in_transaction:
                    await conn.execute("ROLLBACK;")
                raise

        access_token, ttl_sec = await self._mint_access_token(session_id)
        return AuthTokenResponse(
            access_token=access_token,
            refresh_token=refresh_token,
            expires_in_sec=ttl_sec,
            session=ClientSessionInfo(
                id=session_id,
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
        if not self.verify_owner_credentials(username, password):
            raise AuthError("INVALID_CREDENTIALS", "Invalid owner username or password")
        return await self._create_session(device_name=device_name, platform=platform)

    async def refresh(self, refresh_token: str) -> AuthTokenResponse:
        """Rotate opaque refresh_token -> fresh access_token + refresh_token."""
        old_hash = _sha256_hex(refresh_token)
        new_refresh = secrets.token_urlsafe(48)
        new_hash = _sha256_hex(new_refresh)
        now = datetime.now(UTC)
        now_iso = _iso_utc(now)
        new_exp_iso = _iso_utc(now + timedelta(days=self._settings.refresh_token_ttl_days))

        auth_db = self._settings.control_db_path("auth")
        async with open_sqlite(auth_db, secure_file=True) as conn:
            await conn.execute("BEGIN IMMEDIATE;")
            try:
                async with conn.execute(
                    "SELECT * FROM client_sessions WHERE refresh_token_hash = ?",
                    (old_hash,),
                ) as cur:
                    row = await cur.fetchone()
                if row is None or row["revoked_at"] is not None:
                    await conn.execute("ROLLBACK;")
                    raise AuthError("INVALID_REFRESH_TOKEN", "Refresh token invalid or revoked")
                if str(row["expires_at"]) <= now_iso:
                    await conn.execute("ROLLBACK;")
                    raise AuthError("REFRESH_TOKEN_EXPIRED", "Refresh token has expired")

                session_id = str(row["id"])
                await conn.execute(
                    """
                    UPDATE client_sessions
                    SET refresh_token_hash = ?, last_seen_at = ?, expires_at = ?
                    WHERE id = ?
                    """,
                    (new_hash, now_iso, new_exp_iso, session_id),
                )
                await conn.execute("COMMIT;")
            except AuthError:
                raise
            except Exception:
                if conn.in_transaction:
                    await conn.execute("ROLLBACK;")
                raise

        access_token, ttl_sec = await self._mint_access_token(session_id)
        return AuthTokenResponse(
            access_token=access_token,
            refresh_token=new_refresh,
            expires_in_sec=ttl_sec,
            session=ClientSessionInfo(
                id=session_id,
                device_name=str(row["device_name"]),
                platform=row["platform"],
                last_seen_at=now_iso,
                expires_at=new_exp_iso,
                created_at=str(row["created_at"]),
            ),
        )

    async def verify_access_token(self, token: str) -> ClientSessionInfo:
        """Verify JWT signature, expiry, and non-revoked status in client_sessions."""
        signing_key = await self._get_signing_key()
        try:
            payload = jwt.decode(token, signing_key, algorithms=[_JWT_ALGO])
        except jwt.PyJWTError as exc:
            raise AuthError("INVALID_ACCESS_TOKEN", "Access token invalid or expired") from exc

        session_id = str(payload.get("sid", ""))
        if not session_id:
            raise AuthError("INVALID_ACCESS_TOKEN", "Access token missing session id")

        auth_db = self._settings.control_db_path("auth")
        async with open_sqlite(auth_db, secure_file=True) as conn:
            async with conn.execute(
                "SELECT * FROM client_sessions WHERE id = ?", (session_id,)
            ) as cur:
                row = await cur.fetchone()
        if row is None or row["revoked_at"] is not None:
            raise AuthError("SESSION_REVOKED", "Client session has been revoked")

        return ClientSessionInfo(
            id=str(row["id"]),
            device_name=str(row["device_name"]),
            platform=row["platform"],
            last_seen_at=str(row["last_seen_at"]),
            expires_at=str(row["expires_at"]),
            created_at=str(row["created_at"]),
            revoked_at=row["revoked_at"],
        )

    async def list_sessions(self) -> list[ClientSessionInfo]:
        auth_db = self._settings.control_db_path("auth")
        async with open_sqlite(auth_db, secure_file=True) as conn:
            async with conn.execute(
                """
                SELECT id, device_name, platform, last_seen_at, expires_at, created_at, revoked_at
                FROM client_sessions
                WHERE revoked_at IS NULL
                ORDER BY last_seen_at DESC
                """
            ) as cur:
                rows = await cur.fetchall()
        return [ClientSessionInfo(**dict(r)) for r in rows]

    async def revoke_session(self, session_id: str) -> bool:
        now_iso = _iso_utc(datetime.now(UTC))
        auth_db = self._settings.control_db_path("auth")
        async with open_sqlite(auth_db, secure_file=True) as conn:
            await conn.execute("BEGIN IMMEDIATE;")
            try:
                cur = await conn.execute(
                    """
                    UPDATE client_sessions
                    SET revoked_at = ?
                    WHERE id = ? AND revoked_at IS NULL
                    """,
                    (now_iso, session_id),
                )
                await conn.execute("COMMIT;")
                return cur.rowcount > 0
            except Exception:
                if conn.in_transaction:
                    await conn.execute("ROLLBACK;")
                raise

    def create_qr_pair(self, *, base_url: str) -> QrPairCreateResponse:
        """Mint a 60-second single-use QR pairing code for Flutter mobile onboarding."""
        self._prune_expired(self._qr_codes)
        ttl_sec = self._settings.qr_pair_ttl_sec
        code = secrets.token_urlsafe(24)
        exp_iso = _iso_utc(datetime.now(UTC) + timedelta(seconds=ttl_sec))
        self._qr_codes[code] = _PendingCode(
            expires_monotonic=time.monotonic() + ttl_sec,
            expires_at_iso=exp_iso,
        )
        return QrPairCreateResponse(
            pair_code=code,
            base_url=base_url.rstrip("/"),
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
        now = now_monotonic if now_monotonic is not None else time.monotonic()
        pending = self._qr_codes.pop(pair_code, None)
        if pending is None or now > pending.expires_monotonic:
            raise AuthError("INVALID_QR_PAIR_CODE", "QR pairing code is invalid or expired")
        return await self._create_session(device_name=device_name, platform=platform)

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
