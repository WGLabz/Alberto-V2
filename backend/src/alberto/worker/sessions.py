"""Per-bot sessions.db repository (conversations, messages, cursor catch-up & boot recovery)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from alberto.core.db import MIGRATIONS_ROOT, apply_migrations, open_sqlite
from alberto.core.ids import new_ulid


class SessionStore:
    """Async repository for a single bot's data/bots/<id>/sessions.db."""

    def __init__(self, sessions_db_path: Path) -> None:
        self._db_path = sessions_db_path

    async def initialize(self) -> int:
        """Apply per-bot sessions.db migrations and mark stale 'running' sessions interrupted."""
        await apply_migrations(
            self._db_path,
            MIGRATIONS_ROOT / "bot" / "sessions",
            secure_file=True,
        )
        return await self.mark_inflight_interrupted()

    async def mark_inflight_interrupted(self) -> int:
        """Mark mid-flight 'running' sessions/messages as 'interrupted_by_restart' on boot."""
        async with open_sqlite(self._db_path, secure_file=True) as conn:
            await conn.execute("BEGIN IMMEDIATE;")
            try:
                cur = await conn.execute(
                    """
                    UPDATE sessions
                    SET status = 'interrupted_by_restart',
                        updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                    WHERE status = 'running'
                    """
                )
                count = cur.rowcount
                await conn.execute(
                    """
                    UPDATE messages
                    SET status = 'interrupted_by_restart'
                    WHERE status = 'streaming'
                    """
                )
                await conn.execute("COMMIT;")
                return count
            except Exception:
                if conn.in_transaction:
                    await conn.execute("ROLLBACK;")
                raise

    async def ensure_session(self, session_id: str, *, title: str = "") -> None:
        async with open_sqlite(self._db_path, secure_file=True) as conn:
            await conn.execute("BEGIN IMMEDIATE;")
            try:
                await conn.execute(
                    """
                    INSERT OR IGNORE INTO sessions(id, title, status)
                    VALUES (?, ?, 'idle')
                    """,
                    (session_id, title),
                )
                await conn.execute("COMMIT;")
            except Exception:
                if conn.in_transaction:
                    await conn.execute("ROLLBACK;")
                raise

    async def set_session_status(
        self,
        session_id: str,
        status: str,
        *,
        last_a2a_task_id: str | None = None,
    ) -> None:
        async with open_sqlite(self._db_path, secure_file=True) as conn:
            await conn.execute("BEGIN IMMEDIATE;")
            try:
                await conn.execute(
                    """
                    UPDATE sessions
                    SET status = ?,
                        last_a2a_task_id = COALESCE(?, last_a2a_task_id),
                        updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                    WHERE id = ?
                    """,
                    (status, last_a2a_task_id, session_id),
                )
                await conn.execute("COMMIT;")
            except Exception:
                if conn.in_transaction:
                    await conn.execute("ROLLBACK;")
                raise

    async def append_message(
        self,
        *,
        session_id: str,
        role: str,
        content: str,
        a2a_task_id: str | None = None,
        status: str = "completed",
        attachments: list[dict[str, Any]] | None = None,
        message_id: str | None = None,
    ) -> str:
        msg_id = message_id or new_ulid("msg")
        att_json = json.dumps(attachments or [])
        async with open_sqlite(self._db_path, secure_file=True) as conn:
            await conn.execute("BEGIN IMMEDIATE;")
            try:
                await conn.execute(
                    """
                    INSERT INTO messages(
                        id, session_id, role, content, attachments_json, a2a_task_id, status
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (msg_id, session_id, role, content, att_json, a2a_task_id, status),
                )
                await conn.execute(
                    """
                    UPDATE sessions
                    SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                    WHERE id = ?
                    """,
                    (session_id,),
                )
                await conn.execute("COMMIT;")
                return msg_id
            except Exception:
                if conn.in_transaction:
                    await conn.execute("ROLLBACK;")
                raise

    async def list_sessions(self, *, limit: int = 25) -> list[dict[str, Any]]:
        async with open_sqlite(self._db_path, secure_file=True) as conn:
            async with conn.execute(
                """
                SELECT id, title, status, last_a2a_task_id, unread_count, created_at, updated_at
                FROM sessions
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (limit,),
            ) as cur:
                return [dict(row) for row in await cur.fetchall()]

    async def list_messages(
        self,
        session_id: str,
        *,
        after_id: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        async with open_sqlite(self._db_path, secure_file=True) as conn:
            if after_id:
                async with conn.execute(
                    """
                    SELECT id, session_id, role, content, attachments_json,
                           a2a_task_id, status, created_at
                    FROM messages
                    WHERE session_id = ? AND id > ?
                    ORDER BY id ASC
                    LIMIT ?
                    """,
                    (session_id, after_id, limit),
                ) as cur:
                    return [dict(row) for row in await cur.fetchall()]
            async with conn.execute(
                """
                SELECT id, session_id, role, content, attachments_json,
                       a2a_task_id, status, created_at
                FROM messages
                WHERE session_id = ?
                ORDER BY id ASC
                LIMIT ?
                """,
                (session_id, limit),
            ) as cur:
                return [dict(row) for row in await cur.fetchall()]
