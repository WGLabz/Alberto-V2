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
                    id, username, display_name, password_hash, role,
                    is_active, created_at, updated_at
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
            if row is None:
                raise RuntimeError("Primary user row missing after upsert")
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
            SELECT id, username, display_name, role, is_active,
                   email, dob, relationship_label, school_or_work, notes, avatar_color,
                   avatar_style, telegram_user_id, created_at, updated_at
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
    email: str = "",
    dob: str = "",
    relationship_label: str = "",
    school_or_work: str = "",
    notes: str = "",
    avatar_color: str = "#38bdf8",
    avatar_style: str = "neutral",
    telegram_user_id: str = "",
) -> dict[str, Any]:
    async with open_sqlite(auth_db, secure_file=True) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                """
                INSERT INTO users(
                    id, username, display_name, password_hash, role, is_active,
                    email, dob, relationship_label, school_or_work, notes, avatar_color,
                    avatar_style, telegram_user_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    username,
                    display_name,
                    password_hash,
                    role,
                    email,
                    dob,
                    relationship_label,
                    school_or_work,
                    notes,
                    avatar_color,
                    avatar_style,
                    telegram_user_id,
                    now_iso,
                    now_iso,
                ),
            )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise
        async with conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)) as cur:
            row = await cur.fetchone()
            if row is None:
                raise RuntimeError(f"User row '{user_id}' missing after insert")
            return dict(row)


async def update_user(
    auth_db: Path,
    user_id: str,
    *,
    display_name: str | None = None,
    password_hash: str | None = None,
    role: str | None = None,
    is_active: bool | None = None,
    email: str | None = None,
    dob: str | None = None,
    relationship_label: str | None = None,
    school_or_work: str | None = None,
    notes: str | None = None,
    avatar_color: str | None = None,
    avatar_style: str | None = None,
    telegram_user_id: str | None = None,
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
    if email is not None:
        assignments.append("email = ?")
        params.append(email)
    if dob is not None:
        assignments.append("dob = ?")
        params.append(dob)
    if relationship_label is not None:
        assignments.append("relationship_label = ?")
        params.append(relationship_label)
    if school_or_work is not None:
        assignments.append("school_or_work = ?")
        params.append(school_or_work)
    if notes is not None:
        assignments.append("notes = ?")
        params.append(notes)
    if avatar_color is not None:
        assignments.append("avatar_color = ?")
        params.append(avatar_color)
    if avatar_style is not None:
        assignments.append("avatar_style = ?")
        params.append(avatar_style)
    if telegram_user_id is not None:
        assignments.append("telegram_user_id = ?")
        params.append(telegram_user_id)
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


async def get_user_by_telegram_id(auth_db: Path, telegram_user_id: str) -> dict[str, Any] | None:
    clean = telegram_user_id.strip()
    if not clean:
        return None
    async with open_sqlite(auth_db, secure_file=True) as conn:
        async with conn.execute(
            "SELECT * FROM users WHERE telegram_user_id = ? AND is_active = 1", (clean,)
        ) as cur:
            row = await cur.fetchone()
    return dict(row) if row is not None else None


async def list_user_relationships(
    auth_db: Path, *, user_id: str | None = None
) -> list[dict[str, Any]]:
    async with open_sqlite(auth_db, secure_file=True) as conn:
        if user_id is not None:
            sql = """
                SELECT r.id, r.user_id, r.related_user_id, u.display_name AS related_display_name,
                       r.relation_type, r.created_at
                FROM user_relationships r
                JOIN users u ON u.id = r.related_user_id
                WHERE r.user_id = ?
                ORDER BY r.created_at ASC
            """
            params: tuple[Any, ...] = (user_id,)
        else:
            sql = """
                SELECT r.id, r.user_id, r.related_user_id, u.display_name AS related_display_name,
                       r.relation_type, r.created_at
                FROM user_relationships r
                JOIN users u ON u.id = r.related_user_id
                ORDER BY r.created_at ASC
            """
            params = ()
        async with conn.execute(sql, params) as cur:
            return [dict(r) for r in await cur.fetchall()]


async def upsert_user_relationship(
    auth_db: Path,
    *,
    rel_id: str,
    user_id: str,
    related_user_id: str,
    relation_type: str,
    now_iso: str,
) -> dict[str, Any]:
    async with open_sqlite(auth_db, secure_file=True) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                """
                INSERT INTO user_relationships(
                    id, user_id, related_user_id, relation_type, created_at
                )
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(user_id, related_user_id, relation_type) DO NOTHING
                """,
                (rel_id, user_id, related_user_id, relation_type, now_iso),
            )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise
        async with conn.execute(
            """
            SELECT r.id, r.user_id, r.related_user_id, u.display_name AS related_display_name,
                   r.relation_type, r.created_at
            FROM user_relationships r
            JOIN users u ON u.id = r.related_user_id
            WHERE r.user_id = ? AND r.related_user_id = ? AND r.relation_type = ?
            """,
            (user_id, related_user_id, relation_type),
        ) as cur:
            row = await cur.fetchone()
            if row is None:
                raise RuntimeError("User relationship row missing after insert")
            return dict(row)


async def delete_user_relationship(auth_db: Path, rel_id: str, user_id: str) -> bool:
    async with open_sqlite(auth_db, secure_file=True) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            cur = await conn.execute(
                "DELETE FROM user_relationships WHERE id = ? AND user_id = ?",
                (rel_id, user_id),
            )
            await conn.execute("COMMIT;")
            return cur.rowcount > 0
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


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
        async with conn.execute("SELECT * FROM client_sessions WHERE id = ?", (session_id,)) as cur:
            row = await cur.fetchone()
    return dict(row) if row is not None else None


async def list_active_client_sessions(
    auth_db: Path, *, user_id: str | None = None
) -> list[dict[str, Any]]:
    async with open_sqlite(auth_db, secure_file=True) as conn:
        if user_id is not None:
            query = """
                SELECT id, user_id, device_name, platform, last_seen_at,
                       expires_at, created_at, revoked_at
                FROM client_sessions
                WHERE revoked_at IS NULL AND user_id = ?
                ORDER BY last_seen_at DESC
            """
            params: tuple[Any, ...] = (user_id,)
        else:
            query = """
                SELECT id, user_id, device_name, platform, last_seen_at,
                       expires_at, created_at, revoked_at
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


async def get_system_setting(auth_db: Path, key: str) -> dict[str, Any] | None:
    """Return a JSON dict stored in system_settings by key, or None if absent."""
    async with open_sqlite(auth_db, secure_file=True) as conn:
        async with conn.execute(
            "SELECT value_json FROM system_settings WHERE key = ?",
            (key,),
        ) as cur:
            row = await cur.fetchone()
    if row is None:
        return None
    data = json.loads(str(row["value_json"]))
    return data if isinstance(data, dict) else None


async def set_system_setting(auth_db: Path, key: str, value: dict[str, Any]) -> None:
    """Upsert a JSON dict into system_settings."""
    encoded = json.dumps(value)
    async with open_sqlite(auth_db, secure_file=True) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                """
                INSERT INTO system_settings(key, value_json) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json
                """,
                (key, encoded),
            )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise
