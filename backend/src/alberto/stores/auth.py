"""SQLite store for data/control/auth.db (system_settings, client_sessions)."""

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


async def insert_client_session(
    auth_db: Path,
    *,
    session_id: str,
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
                    id, device_name, platform, refresh_token_hash,
                    last_seen_at, expires_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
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


async def list_active_client_sessions(auth_db: Path) -> list[dict[str, Any]]:
    async with open_sqlite(auth_db, secure_file=True) as conn:
        async with conn.execute(
            """
            SELECT id, device_name, platform, last_seen_at, expires_at, created_at, revoked_at
            FROM client_sessions
            WHERE revoked_at IS NULL
            ORDER BY last_seen_at DESC
            """
        ) as cur:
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
