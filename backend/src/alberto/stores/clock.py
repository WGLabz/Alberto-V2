"""Typed SQLite store for clock.db (alarms, timers, and reminders)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from alberto.core.db import open_sqlite


async def insert_clock_item(
    db: Path,
    *,
    item_id: str,
    kind: str,
    title: str,
    spoken_message: str,
    schedule_kind: str,
    run_at: str | None,
    cron_expr: str | None,
    timezone: str,
    next_run_at: str | None,
    owner_user_id: str = "usr_primary",
    visibility: str = "shared",
) -> dict[str, Any]:
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                """
                INSERT INTO clock_items (
                    id, kind, title, spoken_message, schedule_kind,
                    run_at, cron_expr, timezone, status, next_run_at,
                    owner_user_id, visibility
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?)
                """,
                (
                    item_id,
                    kind,
                    title,
                    spoken_message,
                    schedule_kind,
                    run_at,
                    cron_expr,
                    timezone,
                    next_run_at,
                    owner_user_id,
                    visibility,
                ),
            )
            await conn.execute("COMMIT;")
            async with conn.execute(
                "SELECT * FROM clock_items WHERE id = ?", (item_id,)
            ) as cur:
                row = await cur.fetchone()
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise
    return dict(row) if row is not None else {"id": item_id, "kind": kind, "status": "active"}


async def list_clock_items(
    db: Path,
    *,
    kind: str | None = None,
    status: str | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if kind:
        clauses.append("kind = ?")
        params.append(kind)
    if status:
        clauses.append("status = ?")
        params.append(status)
    where = f"WHERE {' AND '.join(clauses)} " if clauses else ""
    params.append(limit)
    async with open_sqlite(db) as conn:
        async with conn.execute(
            f"SELECT * FROM clock_items {where}ORDER BY created_at DESC LIMIT ?",  # noqa: S608
            tuple(params),
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]


async def get_clock_item(db: Path, item_id: str) -> dict[str, Any] | None:
    async with open_sqlite(db) as conn:
        async with conn.execute("SELECT * FROM clock_items WHERE id = ?", (item_id,)) as cur:
            row = await cur.fetchone()
            return dict(row) if row is not None else None


async def patch_clock_item(
    db: Path,
    item_id: str,
    *,
    title: str | None = None,
    spoken_message: str | None = None,
    status: str | None = None,
    cron_expr: str | None = None,
    run_at: str | None = None,
    next_run_at: str | None = None,
) -> dict[str, Any] | None:
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            async with conn.execute(
                "SELECT * FROM clock_items WHERE id = ?", (item_id,)
            ) as cur:
                existing = await cur.fetchone()
            if existing is None:
                await conn.execute("ROLLBACK;")
                return None
            eff_run_at = run_at if run_at is not None else existing["run_at"]
            eff_next_run = (
                next_run_at
                if next_run_at is not None
                else (run_at if run_at is not None else existing["next_run_at"])
            )
            await conn.execute(
                """
                UPDATE clock_items
                SET title = ?, spoken_message = ?, status = ?, cron_expr = ?,
                    run_at = ?, next_run_at = ?,
                    updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                WHERE id = ?
                """,
                (
                    title if title is not None else existing["title"],
                    spoken_message if spoken_message is not None else existing["spoken_message"],
                    status if status is not None else existing["status"],
                    cron_expr if cron_expr is not None else existing["cron_expr"],
                    eff_run_at,
                    eff_next_run,
                    item_id,
                ),
            )
            await conn.execute("COMMIT;")
            async with conn.execute(
                "SELECT * FROM clock_items WHERE id = ?", (item_id,)
            ) as cur:
                row = await cur.fetchone()
            return dict(row) if row is not None else {"id": item_id}
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


async def delete_clock_item(db: Path, item_id: str) -> bool:
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            cur = await conn.execute("DELETE FROM clock_items WHERE id = ?", (item_id,))
            await conn.execute("COMMIT;")
            return cur.rowcount > 0
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


async def list_due_clock_items(db: Path, now_iso: str) -> list[dict[str, Any]]:
    async with open_sqlite(db) as conn:
        async with conn.execute(
            """
            SELECT * FROM clock_items
            WHERE status = 'active' AND next_run_at IS NOT NULL AND next_run_at <= ?
            ORDER BY next_run_at ASC
            """,
            (now_iso,),
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]


async def mark_clock_item_fired(
    db: Path,
    *,
    item_id: str,
    now_iso: str,
    next_run_at: str | None,
    completed: bool,
) -> None:
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            if completed:
                await conn.execute(
                    """
                    UPDATE clock_items
                    SET status = 'completed', last_run_at = ?, next_run_at = NULL,
                        updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                    WHERE id = ?
                    """,
                    (now_iso, item_id),
                )
            else:
                await conn.execute(
                    """
                    UPDATE clock_items
                    SET last_run_at = ?, next_run_at = ?,
                        updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                    WHERE id = ?
                    """,
                    (now_iso, next_run_at, item_id),
                )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise
