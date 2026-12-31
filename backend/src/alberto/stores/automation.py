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


async def expire_overdue_approvals(db: Path, *, now_iso: str) -> int:
    """Transition pending approvals whose expires_at has passed to 'expired'."""
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            cur = await conn.execute(
                """
                UPDATE approvals
                SET status = 'expired',
                    resolved_at = COALESCE(resolved_at, expires_at, ?)
                WHERE status = 'pending' AND expires_at <= ?
                """,
                (now_iso, now_iso),
            )
            await conn.execute("COMMIT;")
            return cur.rowcount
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
    thinking_mode: str = "fast",
) -> dict[str, Any]:
    eff_mode = thinking_mode if thinking_mode in ("fast", "butler", "deep") else "fast"
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                """
                INSERT INTO scheduled_jobs(
                    id, title, schedule_kind, run_at, cron_expr, timezone,
                    action_mode, target_agent_id, prompt_or_message,
                    created_by, status, next_run_at, owner_user_id, visibility, thinking_mode
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?, ?)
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
                    eff_mode,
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
    next_run_at: str | None = None,
    prompt_or_message: str | None = None,
    thinking_mode: str | None = None,
    owner_user_id: str | None = None,
    timezone: str | None = None,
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
            eff_mode = (
                thinking_mode
                if thinking_mode in ("fast", "butler", "deep")
                else existing["thinking_mode"]
            )
            eff_run_at = run_at if run_at is not None else existing["run_at"]
            eff_next_run = (
                next_run_at
                if next_run_at is not None
                else (run_at if run_at is not None else existing["next_run_at"])
            )
            await conn.execute(
                """
                UPDATE scheduled_jobs
                SET title = ?, status = ?, cron_expr = ?, timezone = ?, run_at = ?, next_run_at = ?,
                    prompt_or_message = ?, thinking_mode = ?, owner_user_id = ?,
                    updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                WHERE id = ?
                """,
                (
                    title if title is not None else existing["title"],
                    status if status is not None else existing["status"],
                    cron_expr if cron_expr is not None else existing["cron_expr"],
                    timezone if timezone is not None else existing["timezone"],
                    eff_run_at,
                    eff_next_run,
                    (
                        prompt_or_message
                        if prompt_or_message is not None
                        else existing["prompt_or_message"]
                    ),
                    eff_mode,
                    owner_user_id if owner_user_id is not None else existing["owner_user_id"],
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


# --- Scouts & Scout Runs ---


async def insert_scout(
    db: Path,
    *,
    scout_id: str,
    name: str,
    schedule_job_id: str,
    target_integration_bot_id: str = "",
    target_bot_ids_json: str = "[]",
    fetch_prompt: str = "",
    diff_only: bool = True,
    quiet_hours_json: str | None = None,
    enabled: bool = True,
    owner_user_id: str | None = None,
    visibility: str = "shared",
    thinking_mode: str = "fast",
) -> dict[str, Any]:
    eff_mode = thinking_mode if thinking_mode in ("fast", "butler", "deep") else "fast"
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                """
                INSERT INTO scouts(
                    id, name, schedule_job_id, target_integration_bot_id,
                    target_bot_ids_json, fetch_prompt, diff_only, quiet_hours_json,
                    enabled, owner_user_id, visibility, thinking_mode
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    scout_id,
                    name,
                    schedule_job_id,
                    target_integration_bot_id,
                    target_bot_ids_json,
                    fetch_prompt,
                    1 if diff_only else 0,
                    quiet_hours_json,
                    1 if enabled else 0,
                    owner_user_id,
                    visibility,
                    eff_mode,
                ),
            )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise
        async with conn.execute("SELECT * FROM scouts WHERE id = ?", (scout_id,)) as cur:
            row = await cur.fetchone()
            if row is None:
                raise RuntimeError(f"Scout row '{scout_id}' missing after insert")
            return dict(row)


async def list_scouts(db: Path) -> list[dict[str, Any]]:
    async with open_sqlite(db) as conn:
        async with conn.execute(
            """
            SELECT s.*, j.cron_expr, j.timezone, j.next_run_at, j.status AS schedule_status
            FROM scouts s
            LEFT JOIN scheduled_jobs j ON j.id = s.schedule_job_id
            ORDER BY s.created_at ASC
            """
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]


async def get_scout(db: Path, scout_id: str) -> dict[str, Any] | None:
    async with open_sqlite(db) as conn:
        async with conn.execute(
            """
            SELECT s.*, j.cron_expr, j.timezone, j.next_run_at, j.status AS schedule_status
            FROM scouts s
            LEFT JOIN scheduled_jobs j ON j.id = s.schedule_job_id
            WHERE s.id = ?
            """,
            (scout_id,),
        ) as cur:
            row = await cur.fetchone()
            return dict(row) if row is not None else None


async def get_scout_by_name(db: Path, name: str) -> dict[str, Any] | None:
    async with open_sqlite(db) as conn:
        async with conn.execute(
            "SELECT * FROM scouts WHERE LOWER(name) = LOWER(?)", (name.strip(),)
        ) as cur:
            row = await cur.fetchone()
            return dict(row) if row is not None else None


async def update_scout(
    db: Path,
    scout_id: str,
    *,
    name: str | None = None,
    target_integration_bot_id: str | None = None,
    target_bot_ids_json: str | None = None,
    fetch_prompt: str | None = None,
    diff_only: bool | None = None,
    quiet_hours_json: str | None = None,
    clear_quiet_hours: bool = False,
    enabled: bool | None = None,
    owner_user_id: str | None = None,
    thinking_mode: str | None = None,
    last_payload_hash: str | None = None,
    last_run_at: str | None = None,
    last_run_status: str | None = None,
    last_run_summary: str | None = None,
    consecutive_failures: int | None = None,
    working_state_md: str | None = None,
    working_state_updated_at: str | None = None,
) -> dict[str, Any] | None:
    sets: list[str] = ["updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')"]
    params: list[Any] = []
    if name is not None:
        sets.append("name = ?")
        params.append(name)
    if target_integration_bot_id is not None:
        sets.append("target_integration_bot_id = ?")
        params.append(target_integration_bot_id)
    if target_bot_ids_json is not None:
        sets.append("target_bot_ids_json = ?")
        params.append(target_bot_ids_json)
    if fetch_prompt is not None:
        sets.append("fetch_prompt = ?")
        params.append(fetch_prompt)
    if diff_only is not None:
        sets.append("diff_only = ?")
        params.append(1 if diff_only else 0)
    if clear_quiet_hours:
        sets.append("quiet_hours_json = NULL")
    elif quiet_hours_json is not None:
        sets.append("quiet_hours_json = ?")
        params.append(quiet_hours_json)
    if enabled is not None:
        sets.append("enabled = ?")
        params.append(1 if enabled else 0)
    if owner_user_id is not None:
        sets.append("owner_user_id = ?")
        params.append(owner_user_id)
    if thinking_mode is not None and thinking_mode in ("fast", "butler", "deep"):
        sets.append("thinking_mode = ?")
        params.append(thinking_mode)
    if last_payload_hash is not None:
        sets.append("last_payload_hash = ?")
        params.append(last_payload_hash)
    if last_run_at is not None:
        sets.append("last_run_at = ?")
        params.append(last_run_at)
    if last_run_status is not None:
        sets.append("last_run_status = ?")
        params.append(last_run_status)
    if last_run_summary is not None:
        sets.append("last_run_summary = ?")
        params.append(last_run_summary)
    if consecutive_failures is not None:
        sets.append("consecutive_failures = ?")
        params.append(consecutive_failures)
    if working_state_md is not None:
        sets.append("working_state_md = ?")
        params.append(working_state_md)
        if working_state_updated_at is not None:
            sets.append("working_state_updated_at = ?")
            params.append(working_state_updated_at)
        else:
            sets.append("working_state_updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')")
    params.append(scout_id)
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                f"UPDATE scouts SET {', '.join(sets)} WHERE id = ?",  # noqa: S608
                tuple(params),
            )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise
    return await get_scout(db, scout_id)


async def delete_scout(db: Path, scout_id: str) -> str | None:
    """Delete scout (cascades scout_runs) and return its schedule_job_id if found."""
    async with open_sqlite(db) as conn:
        async with conn.execute(
            "SELECT schedule_job_id FROM scouts WHERE id = ?", (scout_id,)
        ) as cur:
            row = await cur.fetchone()
            if row is None:
                return None
            job_id = str(row["schedule_job_id"])
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute("DELETE FROM scouts WHERE id = ?", (scout_id,))
            await conn.execute("DELETE FROM scheduled_jobs WHERE id = ?", (job_id,))
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise
        return job_id


async def record_scout_run(
    db: Path,
    *,
    run_id: str,
    scout_id: str,
    started_at: str,
    duration_ms: int,
    status: str,
    diff_changed: bool,
    butler_notified: bool,
    memory_submitted: bool,
    summary: str,
    error: str | None = None,
    keep_last: int = 20,
) -> dict[str, Any]:
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                """
                INSERT INTO scout_runs(
                    id, scout_id, started_at, duration_ms, status,
                    diff_changed, butler_notified, memory_submitted, summary, error
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    scout_id,
                    started_at,
                    max(0, int(duration_ms)),
                    status,
                    1 if diff_changed else 0,
                    1 if butler_notified else 0,
                    1 if memory_submitted else 0,
                    summary,
                    error,
                ),
            )
            await conn.execute(
                """
                DELETE FROM scout_runs
                WHERE scout_id = ?
                  AND id NOT IN (
                      SELECT id FROM scout_runs
                      WHERE scout_id = ?
                      ORDER BY started_at DESC
                      LIMIT ?
                  )
                """,
                (scout_id, scout_id, keep_last),
            )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise
        async with conn.execute("SELECT * FROM scout_runs WHERE id = ?", (run_id,)) as cur:
            row = await cur.fetchone()
            if row is None:
                raise RuntimeError(f"Scout run row '{run_id}' missing after insert")
            return dict(row)


async def list_scout_runs(db: Path, scout_id: str, *, limit: int = 20) -> list[dict[str, Any]]:
    async with open_sqlite(db) as conn:
        async with conn.execute(
            """
            SELECT * FROM scout_runs
            WHERE scout_id = ?
            ORDER BY started_at DESC
            LIMIT ?
            """,
            (scout_id, limit),
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]


# --- Attention Hub ---


async def insert_attention_item(
    db: Path,
    *,
    item_id: str,
    source_type: str,
    source_id: str,
    source_name: str,
    title: str,
    summary: str,
    details_md: str = "",
    details_html: str = "",
    severity: str = "info",
    owner_user_id: str | None = None,
    visibility: str = "shared",
    metadata_json: str = "{}",
) -> dict[str, Any]:
    eff_src = source_type if source_type in ("scout", "schedule", "agent", "system") else "agent"
    eff_sev = severity if severity in ("info", "warning", "urgent") else "info"
    eff_vis = visibility if visibility in ("shared", "adults", "owner_only") else "shared"
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                """
                INSERT INTO attention_items(
                    id, source_type, source_id, source_name, title, summary,
                    details_md, details_html, severity, status, pinned,
                    owner_user_id, visibility, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'unread', 0, ?, ?, ?)
                """,
                (
                    item_id,
                    eff_src,
                    source_id,
                    source_name,
                    title,
                    summary,
                    details_md,
                    details_html,
                    eff_sev,
                    owner_user_id,
                    eff_vis,
                    metadata_json,
                ),
            )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise
        async with conn.execute("SELECT * FROM attention_items WHERE id = ?", (item_id,)) as cur:
            row = await cur.fetchone()
            if row is None:
                raise RuntimeError(f"Attention item '{item_id}' missing after insert")
            return dict(row)


async def list_attention_items(
    db: Path,
    *,
    status: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    async with open_sqlite(db) as conn:
        if status in ("unread", "read", "archived"):
            async with conn.execute(
                """
                SELECT * FROM attention_items
                WHERE status = ?
                ORDER BY pinned DESC, created_at DESC
                LIMIT ?
                """,
                (status, limit),
            ) as cur:
                return [dict(r) for r in await cur.fetchall()]
        async with conn.execute(
            """
            SELECT * FROM attention_items
            WHERE status != 'archived'
            ORDER BY pinned DESC, created_at DESC
            LIMIT ?
            """,
            (limit,),
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]


async def list_recent_attention_by_source(
    db: Path,
    source_id: str,
    *,
    limit: int = 3,
) -> list[dict[str, Any]]:
    async with open_sqlite(db) as conn:
        async with conn.execute(
            """
            SELECT id, title, summary, severity, created_at
            FROM attention_items
            WHERE source_id = ?
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (source_id, limit),
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]


async def get_attention_item(db: Path, item_id: str) -> dict[str, Any] | None:
    async with open_sqlite(db) as conn:
        async with conn.execute("SELECT * FROM attention_items WHERE id = ?", (item_id,)) as cur:
            row = await cur.fetchone()
            return dict(row) if row is not None else None


async def count_unread_attention(db: Path) -> int:
    async with open_sqlite(db) as conn:
        async with conn.execute(
            "SELECT COUNT(*) AS cnt FROM attention_items WHERE status = 'unread'"
        ) as cur:
            row = await cur.fetchone()
            return int(row["cnt"]) if row is not None else 0


async def update_attention_item(
    db: Path,
    item_id: str,
    *,
    status: str | None = None,
    pinned: bool | None = None,
) -> dict[str, Any] | None:
    sets: list[str] = []
    params: list[Any] = []
    if status in ("unread", "read", "archived"):
        sets.append("status = ?")
        params.append(status)
        if status == "read":
            sets.append("read_at = COALESCE(read_at, strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))")
    if pinned is not None:
        sets.append("pinned = ?")
        params.append(1 if pinned else 0)
    if not sets:
        return await get_attention_item(db, item_id)
    params.append(item_id)
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                f"UPDATE attention_items SET {', '.join(sets)} WHERE id = ?",  # noqa: S608
                tuple(params),
            )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise
    return await get_attention_item(db, item_id)


async def mark_all_attention_read(db: Path) -> int:
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            cur = await conn.execute(
                """
                UPDATE attention_items
                SET status = 'read',
                    read_at = COALESCE(read_at, strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
                WHERE status = 'unread'
                """
            )
            await conn.execute("COMMIT;")
            return cur.rowcount
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


async def delete_attention_item(db: Path, item_id: str) -> bool:
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            cur = await conn.execute("DELETE FROM attention_items WHERE id = ?", (item_id,))
            await conn.execute("COMMIT;")
            return cur.rowcount > 0
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


async def prune_old_attention_items(db: Path, *, days: int = 30) -> int:
    """Prune unpinned read/archived attention items older than `days` days."""
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            cur = await conn.execute(
                """
                DELETE FROM attention_items
                WHERE pinned = 0
                  AND status IN ('read', 'archived')
                  AND created_at < strftime('%Y-%m-%dT%H:%M:%fZ', 'now', ?)
                """,
                (f"-{max(1, int(days))} days",),
            )
            await conn.execute("COMMIT;")
            return cur.rowcount
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


# --- Master Butler Goals & Checklists ---


async def insert_goal(
    db: Path,
    *,
    goal_id: str,
    user_id: str = "usr_primary",
    visibility: str = "shared",
    title: str,
    status: str = "active",
    notes_md: str = "",
    checklist_json: str = "[]",
    target_date: str | None = None,
) -> dict[str, Any]:
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                """
                INSERT INTO goals (
                    id, user_id, visibility, title, status, notes_md, checklist_json, target_date
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    goal_id,
                    user_id,
                    visibility,
                    title.strip(),
                    status,
                    notes_md,
                    checklist_json,
                    target_date,
                ),
            )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise
    row = await get_goal(db, goal_id)
    if row is None:
        raise RuntimeError(f"Inserted goal '{goal_id}' could not be read back")
    return row


async def get_goal(db: Path, goal_id: str) -> dict[str, Any] | None:
    async with open_sqlite(db) as conn:
        async with conn.execute("SELECT * FROM goals WHERE id = ?", (goal_id,)) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None


async def list_goals(
    db: Path,
    *,
    user_id: str = "usr_primary",
    role: str = "owner",
    status: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if role == "child":
        clauses.append("user_id = ?")
        params.append(user_id)
    else:
        clauses.append("(visibility = 'shared' OR user_id = ?)")
        params.append(user_id)
    if status is not None and status != "all":
        clauses.append("status = ?")
        params.append(status)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(max(1, min(limit, 200)))
    async with open_sqlite(db) as conn:
        async with conn.execute(
            f"""
            SELECT * FROM goals
            {where}
            ORDER BY
                CASE status WHEN 'active' THEN 0 WHEN 'paused' THEN 1 WHEN 'completed' THEN 2 ELSE 3 END,
                COALESCE(target_date, '9999-12-31') ASC,
                updated_at DESC
            LIMIT ?
            """,  # noqa: S608
            tuple(params),
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]


async def update_goal(
    db: Path,
    goal_id: str,
    *,
    title: str | None = None,
    status: str | None = None,
    notes_md: str | None = None,
    checklist_json: str | None = None,
    target_date: str | None = None,
    clear_target_date: bool = False,
    reminded_at: str | None = None,
    clear_reminded_at: bool = False,
) -> dict[str, Any] | None:
    sets: list[str] = ["updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')"]
    params: list[Any] = []
    if title is not None:
        sets.append("title = ?")
        params.append(title.strip())
    if status is not None and status in ("active", "paused", "completed", "archived"):
        sets.append("status = ?")
        params.append(status)
    if notes_md is not None:
        sets.append("notes_md = ?")
        params.append(notes_md)
    if checklist_json is not None:
        sets.append("checklist_json = ?")
        params.append(checklist_json)
    if clear_target_date:
        sets.append("target_date = NULL")
        sets.append("reminded_at = NULL")
    elif target_date is not None:
        sets.append("target_date = ?")
        params.append(target_date)
    if clear_reminded_at:
        sets.append("reminded_at = NULL")
    elif reminded_at is not None:
        sets.append("reminded_at = ?")
        params.append(reminded_at)
    params.append(goal_id)
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                f"UPDATE goals SET {', '.join(sets)} WHERE id = ?",  # noqa: S608
                tuple(params),
            )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise
    return await get_goal(db, goal_id)


async def delete_goal(db: Path, goal_id: str) -> bool:
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            cur = await conn.execute("DELETE FROM goals WHERE id = ?", (goal_id,))
            await conn.execute("COMMIT;")
            return cur.rowcount > 0
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


async def list_due_goals_for_reminder(
    db: Path, *, now_iso: str, horizon_iso: str
) -> list[dict[str, Any]]:
    """Return active goals with target_date <= horizon_iso that have not been reminded yet."""
    async with open_sqlite(db) as conn:
        async with conn.execute(
            """
            SELECT * FROM goals
            WHERE status = 'active'
              AND target_date IS NOT NULL
              AND target_date != ''
              AND reminded_at IS NULL
              AND target_date <= ?
            ORDER BY target_date ASC
            LIMIT 20
            """,
            (horizon_iso,),
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]


async def mark_goal_reminded(db: Path, goal_id: str, *, reminded_at: str) -> None:
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                "UPDATE goals SET reminded_at = ? WHERE id = ?",
                (reminded_at, goal_id),
            )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise
