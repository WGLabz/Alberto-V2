"""SQLite store for per-bot sessions.db (sessions, messages, usage_ledger)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from alberto.core.db import MIGRATIONS_ROOT, apply_migrations, open_sqlite
from alberto.core.fs import enforce_secure_file
from alberto.core.ids import new_ulid
from alberto.models.domain.llm import UsageRecord


class SessionStore:
    """Async repository for a single bot's data/bots/<id>/sessions.db."""

    def __init__(self, sessions_db_path: Path) -> None:
        self._db_path = sessions_db_path

    async def initialize(self) -> int:
        """Apply per-bot sessions.db migrations and mark stale 'running' sessions interrupted."""
        await apply_migrations(
            self._db_path,
            MIGRATIONS_ROOT / "bot" / "sessions",
            secure_file=False,
        )
        # Allow Hub (group member of worker GID) to read sessions.db while worker sleeps (0660)
        if self._db_path.exists():
            enforce_secure_file(self._db_path, mode=0o660)
        return await self.mark_inflight_interrupted()

    async def mark_inflight_interrupted(self) -> int:
        """Mark mid-flight 'running' sessions/messages as 'interrupted_by_restart' on boot."""
        async with open_sqlite(self._db_path, secure_file=False) as conn:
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

    async def ensure_session(
        self, session_id: str, *, title: str = "", user_id: str = "usr_primary"
    ) -> None:
        async with open_sqlite(self._db_path, secure_file=False) as conn:
            await conn.execute("BEGIN IMMEDIATE;")
            try:
                await conn.execute(
                    """
                    INSERT OR IGNORE INTO sessions(id, title, status, user_id)
                    VALUES (?, ?, 'idle', ?)
                    """,
                    (session_id, title, user_id),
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
        async with open_sqlite(self._db_path, secure_file=False) as conn:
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
        async with open_sqlite(self._db_path, secure_file=False) as conn:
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

    async def get_session(self, session_id: str) -> dict[str, Any] | None:
        async with open_sqlite(self._db_path, secure_file=False) as conn:
            async with conn.execute(
                """
                SELECT id, user_id, title, status, last_a2a_task_id,
                       unread_count, created_at, updated_at
                FROM sessions
                WHERE id = ?
                """,
                (session_id,),
            ) as cur:
                row = await cur.fetchone()
                return dict(row) if row is not None else None

    async def list_sessions(
        self, *, limit: int = 25, user_id: str | None = None
    ) -> list[dict[str, Any]]:
        async with open_sqlite(self._db_path, secure_file=False) as conn:
            if user_id is not None:
                sql = """
                    SELECT id, user_id, title, status, last_a2a_task_id,
                       unread_count, created_at, updated_at
                    FROM sessions
                    WHERE user_id = ?
                    ORDER BY updated_at DESC
                    LIMIT ?
                """
                params: tuple[Any, ...] = (user_id, limit)
            else:
                sql = """
                    SELECT id, user_id, title, status, last_a2a_task_id,
                       unread_count, created_at, updated_at
                    FROM sessions
                    ORDER BY updated_at DESC
                    LIMIT ?
                """
                params = (limit,)
            async with conn.execute(sql, params) as cur:
                return [dict(row) for row in await cur.fetchall()]

    async def list_messages(
        self,
        session_id: str,
        *,
        after_id: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        async with open_sqlite(self._db_path, secure_file=False) as conn:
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

    async def get_compaction(self, session_id: str) -> dict[str, Any] | None:
        """Return rolling compaction state for a session, or None if not yet compacted."""
        async with open_sqlite(self._db_path, secure_file=False) as conn:
            async with conn.execute(
                """
                SELECT session_id, summary, compacted_message_count,
                       tokens_before, tokens_after, updated_at
                FROM session_compactions
                WHERE session_id = ?
                """,
                (session_id,),
            ) as cur:
                row = await cur.fetchone()
                return dict(row) if row is not None else None

    async def upsert_compaction(
        self,
        *,
        session_id: str,
        summary: str,
        compacted_message_count: int,
        tokens_before: int = 0,
        tokens_after: int = 0,
    ) -> dict[str, Any]:
        """Persist updated rolling compaction summary without touching raw message history."""
        async with open_sqlite(self._db_path, secure_file=False) as conn:
            await conn.execute("BEGIN IMMEDIATE;")
            try:
                await conn.execute(
                    """
                    INSERT INTO session_compactions(
                        session_id, summary, compacted_message_count,
                        tokens_before, tokens_after, updated_at
                    ) VALUES (?, ?, ?, ?, ?, strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
                    ON CONFLICT(session_id) DO UPDATE SET
                        summary = excluded.summary,
                        compacted_message_count = excluded.compacted_message_count,
                        tokens_before = excluded.tokens_before,
                        tokens_after = excluded.tokens_after,
                        updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                    """,
                    (
                        session_id,
                        summary,
                        int(compacted_message_count),
                        int(tokens_before),
                        int(tokens_after),
                    ),
                )
                await conn.execute("COMMIT;")
            except Exception:
                if conn.in_transaction:
                    await conn.execute("ROLLBACK;")
                raise
        res = await self.get_compaction(session_id)
        return res or {
            "session_id": session_id,
            "summary": summary,
            "compacted_message_count": int(compacted_message_count),
            "tokens_before": int(tokens_before),
            "tokens_after": int(tokens_after),
        }


class UsageLedger:
    """Async repository writing and querying per-turn usage rows in a bot's sessions.db."""

    def __init__(self, sessions_db_path: Path) -> None:
        self._db_path = sessions_db_path

    async def record(self, entry: UsageRecord) -> int:
        """Insert a UsageRecord into usage_ledger and return its row id."""
        async with open_sqlite(self._db_path, secure_file=False) as conn:
            await conn.execute("BEGIN IMMEDIATE;")
            try:
                cur = await conn.execute(
                    """
                    INSERT INTO usage_ledger(
                        session_id,
                        message_id,
                        llm_endpoint_id,
                        model_name,
                        input_tokens,
                        output_tokens,
                        total_tokens,
                        ttft_ms,
                        tokens_per_sec,
                        duration_ms,
                        estimated_cost_usd
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        entry.session_id,
                        entry.message_id,
                        entry.llm_endpoint_id,
                        entry.model_name,
                        entry.input_tokens,
                        entry.output_tokens,
                        entry.total_tokens,
                        entry.ttft_ms,
                        entry.tokens_per_sec,
                        entry.duration_ms,
                        entry.estimated_cost_usd,
                    ),
                )
                row_id = int(cur.lastrowid or 0)
                await conn.execute("COMMIT;")
                return row_id
            except Exception:
                if conn.in_transaction:
                    await conn.execute("ROLLBACK;")
                raise

    async def list_for_session(self, session_id: str) -> list[UsageRecord]:
        """Return all usage_ledger entries for a session ordered newest-first."""
        async with open_sqlite(self._db_path, secure_file=False) as conn:
            async with conn.execute(
                """
                SELECT session_id, message_id, llm_endpoint_id, model_name,
                       input_tokens, output_tokens, total_tokens,
                       ttft_ms, tokens_per_sec, duration_ms, estimated_cost_usd
                FROM usage_ledger
                WHERE session_id = ?
                ORDER BY id DESC
                """,
                (session_id,),
            ) as cur:
                rows = await cur.fetchall()
        return [UsageRecord(**dict(row)) for row in rows]
