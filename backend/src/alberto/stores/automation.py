"""SQLite store for data/control/automation.db (approvals, scheduled_jobs, event_rules)."""

from __future__ import annotations

import hmac
from pathlib import Path
from typing import Any

from alberto.core.db import open_sqlite

# --- Approvals ---


async def insert_approval(
    db: Path,
    *,
    approval_id: str,
    request_id: str,
    agent_id: str,
    thread_id: str,
    a2a_task_id: str,
    manifest_version: int | None,
    tool_name: str,
    tool_args_json: str,
    tool_args_hash: str,
    reason: str,
    expires_at_iso: str,
) -> None:
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                """
                INSERT INTO approvals(
                    id, request_id, agent_id, thread_id, a2a_task_id,
                    manifest_version, tool_name, tool_args_json, tool_args_hash,
                    reason, status, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)
                """,
                (
                    approval_id,
                    request_id,
                    agent_id,
                    thread_id,
                    a2a_task_id,
                    manifest_version,
                    tool_name,
                    tool_args_json,
                    tool_args_hash,
                    reason,
                    expires_at_iso,
                ),
            )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


async def list_approvals(db: Path, *, status: str | None = "pending") -> list[dict[str, Any]]:
    async with open_sqlite(db) as conn:
        if status:
            async with conn.execute(
                "SELECT * FROM approvals WHERE status = ? ORDER BY created_at DESC",
                (status,),
            ) as cur:
                return [dict(r) for r in await cur.fetchall()]
        async with conn.execute("SELECT * FROM approvals ORDER BY created_at DESC") as cur:
            return [dict(r) for r in await cur.fetchall()]


async def resolve_approval_atomic(
    db: Path,
    *,
    approval_id: str,
    decision: str,
    supplied_tool_args_hash: str,
    decided_by: str,
    now_iso: str,
) -> tuple[str, dict[str, Any] | None]:
    """Atomically verify & resolve approval.

    Returns (outcome, row):
      'ok' | 'not_found' | 'not_pending' | 'expired' | 'hash_mismatch'
    """
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            async with conn.execute(
                "SELECT * FROM approvals WHERE id = ?", (approval_id,)
            ) as cur:
                row = await cur.fetchone()
            if row is None:
                await conn.execute("ROLLBACK;")
                return "not_found", None

            row_dict = dict(row)
            if str(row_dict["status"]) != "pending":
                await conn.execute("ROLLBACK;")
                return "not_pending", row_dict

            if str(row_dict["expires_at"]) <= now_iso:
                await conn.execute(
                    "UPDATE approvals SET status = 'expired', resolved_at = ? WHERE id = ?",
                    (now_iso, approval_id),
                )
                await conn.execute("COMMIT;")
                return "expired", row_dict

            if not hmac.compare_digest(str(row_dict["tool_args_hash"]), supplied_tool_args_hash):
                await conn.execute("ROLLBACK;")
                return "hash_mismatch", row_dict

            await conn.execute(
                """
                UPDATE approvals
                SET status = ?, decided_by = ?, resolved_at = ?
                WHERE id = ?
                """,
                (decision, decided_by, now_iso, approval_id),
            )
            await conn.execute("COMMIT;")
            return "ok", row_dict
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


async def invalidate_pending_approvals_for_agent(
    db: Path, *, agent_id: str, now_iso: str | None = None
) -> int:
    """Mark all pending approvals for an agent as schema_changed (used on drift)."""
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            if now_iso is not None:
                cur = await conn.execute(
                    """
                    UPDATE approvals
                    SET status = 'schema_changed', resolved_at = ?
                    WHERE agent_id = ? AND status = 'pending'
                    """,
                    (now_iso, agent_id),
                )
            else:
                cur = await conn.execute(
                    """
                    UPDATE approvals
                    SET status = 'schema_changed',
                        resolved_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                    WHERE agent_id = ? AND status = 'pending'
                    """,
                    (agent_id,),
                )
            await conn.execute("COMMIT;")
            return cur.rowcount
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


async def invalidate_stale_approvals_for_tools(
    db: Path,
    *,
    agent_id: str,
    new_manifest_version: int,
    affected_tools: set[str],
) -> int:
    """Invalidate pending approvals for changed/removed tools from older manifest versions."""
    if not affected_tools:
        return 0
    placeholders = ",".join("?" for _ in affected_tools)
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            cur = await conn.execute(
                f"""
                UPDATE approvals
                SET status = 'schema_changed',
                    resolved_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                WHERE agent_id = ?
                  AND status = 'pending'
                  AND COALESCE(manifest_version, 0) < ?
                  AND tool_name IN ({placeholders})
                """,  # noqa: S608
                (agent_id, new_manifest_version, *sorted(affected_tools)),
            )
            await conn.execute("COMMIT;")
            return cur.rowcount
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


# --- Scheduled Jobs ---


async def insert_scheduled_job(
    db: Path,
    *,
    job_id: str,
    title: str,
    schedule_kind: str,
    run_at: str | None,
    cron_expr: str | None,
    timezone: str,
    action_mode: str,
    target_agent_id: str | None,
    prompt_or_message: str,
    created_by: str,
    next_run_at: str | None,
    owner_user_id: str | None = None,
    visibility: str = "shared",
) -> dict[str, Any]:
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                """
                INSERT INTO scheduled_jobs(
                    id, title, schedule_kind, run_at, cron_expr, timezone,
                    action_mode, target_agent_id, prompt_or_message,
                    created_by, status, next_run_at, owner_user_id, visibility
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?)
                """,
                (
                    job_id,
                    title,
                    schedule_kind,
                    run_at,
                    cron_expr,
                    timezone,
                    action_mode,
                    target_agent_id,
                    prompt_or_message,
                    created_by,
                    next_run_at,
                    owner_user_id,
                    visibility,
                ),
            )
            await conn.execute("COMMIT;")
            async with conn.execute(
                "SELECT * FROM scheduled_jobs WHERE id = ?", (job_id,)
            ) as cur:
                row = await cur.fetchone()
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise
    return (
        dict(row)
        if row is not None
        else {"id": job_id, "next_run_at": next_run_at, "status": "active"}
    )


async def list_scheduled_jobs(
    db: Path, *, status: str | None = None, limit: int = 100
) -> list[dict[str, Any]]:
    async with open_sqlite(db) as conn:
        if status:
            async with conn.execute(
                "SELECT * FROM scheduled_jobs WHERE status = ? "
                "ORDER BY created_at DESC LIMIT ?",
                (status, limit),
            ) as cur:
                return [dict(r) for r in await cur.fetchall()]
        async with conn.execute(
            "SELECT * FROM scheduled_jobs ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]


async def patch_scheduled_job(
    db: Path,
    schedule_id: str,
    *,
    title: str | None = None,
    status: str | None = None,
    cron_expr: str | None = None,
    run_at: str | None = None,
    prompt_or_message: str | None = None,
) -> dict[str, Any] | None:
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            async with conn.execute(
                "SELECT * FROM scheduled_jobs WHERE id = ?", (schedule_id,)
            ) as cur:
                existing = await cur.fetchone()
            if existing is None:
                await conn.execute("ROLLBACK;")
                return None
            await conn.execute(
                """
                UPDATE scheduled_jobs
                SET title = ?, status = ?, cron_expr = ?, run_at = ?, prompt_or_message = ?,
                    updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                WHERE id = ?
                """,
                (
                    title if title is not None else existing["title"],
                    status if status is not None else existing["status"],
                    cron_expr if cron_expr is not None else existing["cron_expr"],
                    run_at if run_at is not None else existing["run_at"],
                    (
                        prompt_or_message
                        if prompt_or_message is not None
                        else existing["prompt_or_message"]
                    ),
                    schedule_id,
                ),
            )
            await conn.execute("COMMIT;")
            async with conn.execute(
                "SELECT * FROM scheduled_jobs WHERE id = ?", (schedule_id,)
            ) as cur:
                row = await cur.fetchone()
            return dict(row) if row is not None else {"id": schedule_id}
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


async def delete_scheduled_job(db: Path, schedule_id: str) -> bool:
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            cur = await conn.execute("DELETE FROM scheduled_jobs WHERE id = ?", (schedule_id,))
            await conn.execute("COMMIT;")
            return cur.rowcount > 0
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


async def list_due_scheduled_jobs(db: Path, now_iso: str) -> list[dict[str, Any]]:
    async with open_sqlite(db) as conn:
        async with conn.execute(
            """
            SELECT * FROM scheduled_jobs
            WHERE status = 'active' AND next_run_at IS NOT NULL AND next_run_at <= ?
            ORDER BY next_run_at ASC
            """,
            (now_iso,),
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]


async def mark_scheduled_job_fired(
    db: Path, *, job_id: str, now_iso: str, next_run_at: str | None, completed: bool
) -> None:
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            if completed:
                await conn.execute(
                    "UPDATE scheduled_jobs SET status = 'completed', last_run_at = ?, "
                    "next_run_at = NULL, updated_at = ? WHERE id = ?",
                    (now_iso, now_iso, job_id),
                )
            else:
                await conn.execute(
                    "UPDATE scheduled_jobs SET last_run_at = ?, next_run_at = ?, "
                    "updated_at = ? WHERE id = ?",
                    (now_iso, next_run_at, now_iso, job_id),
                )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


# --- Event Rules ---


async def list_enabled_event_rules(db: Path, source: str) -> list[dict[str, Any]]:
    async with open_sqlite(db) as conn:
        async with conn.execute(
            "SELECT * FROM event_rules WHERE source = ? AND enabled = 1", (source,)
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]
