"""SQLite store for data/control/auth.db (system_settings, users, client_sessions)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from alberto.core.db import open_sqlite


async def get_or_create_jwt_signing_key(auth_db: Path, candidate_key: str) -> str:
    """Return persisted jwt_signing_key from system_settings, inserting candidate_key if absent."""
    async with open_sqlite(auth_db, secure_file=True) as conn:
        async with conn.execute(
            "SELECT value_json FROM system_settings WHERE key = 'jwt_signing_key'"
        ) as cur:
            row = await cur.fetchone()
        if row is not None:
            return str(json.loads(str(row["value_json"]))["secret"])

        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                "INSERT OR IGNORE INTO system_settings(key, value_json) VALUES (?, ?)",
                ("jwt_signing_key", json.dumps({"secret": candidate_key})),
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
                return str(json.loads(str(row2["value_json"]))["secret"])
    return candidate_key


async def upsert_primary_owner(
    auth_db: Path,
    *,
    username: str,
    display_name: str,
    password_hash: str,
    now_iso: str,
) -> dict[str, Any]:
    """Ensure the .env primary owner ('usr_primary') exists and stays synced in users."""
    async with open_sqlite(auth_db, secure_file=True) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                """
                INSERT INTO users(
                    id, username, display_name, password_hash, role, is_active, created_at, updated_at
                ) VALUES ('usr_primary', ?, ?, ?, 'owner', 1, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    username = excluded.username,
                    password_hash = excluded.password_hash,
                    role = 'owner',
                    is_active = 1,
                    updated_at = excluded.updated_at
                """,
                (username, display_name, password_hash, now_iso, now_iso),
            )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise
        async with conn.execute("SELECT * FROM users WHERE id = 'usr_primary'") as cur:
            row = await cur.fetchone()
            assert row is not None
            return dict(row)


async def get_user_by_id(auth_db: Path, user_id: str) -> dict[str, Any] | None:
    async with open_sqlite(auth_db, secure_file=True) as conn:
        async with conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)) as cur:
            row = await cur.fetchone()
    return dict(row) if row is not None else None


async def get_user_by_username(auth_db: Path, username: str) -> dict[str, Any] | None:
    async with open_sqlite(auth_db, secure_file=True) as conn:
        async with conn.execute(
            "SELECT * FROM users WHERE username = ? COLLATE NOCASE", (username,)
        ) as cur:
            row = await cur.fetchone()
    return dict(row) if row is not None else None


async def list_users(auth_db: Path) -> list[dict[str, Any]]:
    async with open_sqlite(auth_db, secure_file=True) as conn:
        async with conn.execute(
            """
            SELECT id, username, display_name, role, is_active, created_at, updated_at
            FROM users
            ORDER BY CASE role WHEN 'owner' THEN 0 WHEN 'adult' THEN 1 ELSE 2 END, created_at ASC
            """
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]


async def insert_user(
    auth_db: Path,
    *,
    user_id: str,
    username: str,
    display_name: str,
    password_hash: str,
    role: str,
    now_iso: str,
) -> dict[str, Any]:
    async with open_sqlite(auth_db, secure_file=True) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                """
                INSERT INTO users(
                    id, username, display_name, password_hash, role, is_active, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (user_id, username, display_name, password_hash, role, now_iso, now_iso),
            )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise
        async with conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)) as cur:
            row = await cur.fetchone()
            assert row is not None
            return dict(row)


async def update_user(
    auth_db: Path,
    user_id: str,
    *,
    display_name: str | None = None,
    password_hash: str | None = None,
    role: str | None = None,
    is_active: bool | None = None,
    now_iso: str,
) -> dict[str, Any] | None:
    assignments: list[str] = ["updated_at = ?"]
    params: list[Any] = [now_iso]
    if display_name is not None:
        assignments.append("display_name = ?")
        params.append(display_name)
    if password_hash is not None:
        assignments.append("password_hash = ?")
        params.append(password_hash)
    if role is not None:
        assignments.append("role = ?")
        params.append(role)
    if is_active is not None:
        assignments.append("is_active = ?")
        params.append(1 if is_active else 0)
    params.append(user_id)

    async with open_sqlite(auth_db, secure_file=True) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            cur = await conn.execute(
                f"UPDATE users SET {', '.join(assignments)} WHERE id = ?",  # noqa: S608
                tuple(params),
            )
            await conn.execute("COMMIT;")
            if cur.rowcount == 0:
                return None
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise
        async with conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)) as cur2:
            row = await cur2.fetchone()
            return dict(row) if row is not None else None


async def revoke_user_sessions(auth_db: Path, user_id: str, now_iso: str) -> int:
    async with open_sqlite(auth_db, secure_file=True) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            cur = await conn.execute(
                """
                UPDATE client_sessions
                SET revoked_at = ?
                WHERE user_id = ? AND revoked_at IS NULL
                """,
                (now_iso, user_id),
            )
            await conn.execute("COMMIT;")
            return cur.rowcount
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


async def insert_client_session(
    auth_db: Path,
    *,
    session_id: str,
    user_id: str = "usr_primary",
    device_name: str,
    platform: str,
    refresh_token_hash: str,
    now_iso: str,
    expires_at_iso: str,
) -> None:
    async with open_sqlite(auth_db, secure_file=True) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                """
                INSERT INTO client_sessions(
                    id, user_id, device_name, platform, refresh_token_hash,
                    last_seen_at, expires_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    user_id,
                    device_name,
                    platform,
                    refresh_token_hash,
                    now_iso,
                    expires_at_iso,
                    now_iso,
                ),
            )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


async def rotate_client_session_refresh(
    auth_db: Path,
    *,
    old_hash: str,
    new_hash: str,
    now_iso: str,
    new_expires_at_iso: str,
) -> tuple[str, dict[str, Any] | None]:
    """Rotate refresh hash. Returns ('ok', row), ('invalid', None), or ('expired', None)."""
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
                return "invalid", None
            if str(row["expires_at"]) <= now_iso:
                await conn.execute("ROLLBACK;")
                return "expired", None

            session_id = str(row["id"])
            await conn.execute(
                """
                UPDATE client_sessions
                SET refresh_token_hash = ?, last_seen_at = ?, expires_at = ?
                WHERE id = ?
                """,
                (new_hash, now_iso, new_expires_at_iso, session_id),
            )
            await conn.execute("COMMIT;")
            return "ok", dict(row)
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


async def get_client_session(auth_db: Path, session_id: str) -> dict[str, Any] | None:
    async with open_sqlite(auth_db, secure_file=True) as conn:
        async with conn.execute(
            "SELECT * FROM client_sessions WHERE id = ?", (session_id,)
        ) as cur:
            row = await cur.fetchone()
    return dict(row) if row is not None else None


async def list_active_client_sessions(
    auth_db: Path, *, user_id: str | None = None
) -> list[dict[str, Any]]:
    async with open_sqlite(auth_db, secure_file=True) as conn:
        if user_id is not None:
            query = """
                SELECT id, user_id, device_name, platform, last_seen_at, expires_at, created_at, revoked_at
                FROM client_sessions
                WHERE revoked_at IS NULL AND user_id = ?
                ORDER BY last_seen_at DESC
            """
            params: tuple[Any, ...] = (user_id,)
        else:
            query = """
                SELECT id, user_id, device_name, platform, last_seen_at, expires_at, created_at, revoked_at
                FROM client_sessions
                WHERE revoked_at IS NULL
                ORDER BY last_seen_at DESC
            """
            params = ()
        async with conn.execute(query, params) as cur:
            return [dict(r) for r in await cur.fetchall()]


async def revoke_client_session(auth_db: Path, session_id: str, now_iso: str) -> bool:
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
