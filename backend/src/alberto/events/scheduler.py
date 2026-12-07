"""Deterministic Cron & One-Shot Scheduler (P2-03, zero idle LLM tokens)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from croniter import croniter  # type: ignore[import-untyped]

from alberto.core.config import Settings, get_settings
from alberto.core.db import open_sqlite
from alberto.core.ids import new_ulid

ScheduleDispatchFn = Callable[[dict[str, Any]], Awaitable[None]]


def _iso_utc(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def compute_next_cron_utc(
    cron_expr: str,
    timezone: str,
    *,
    base_utc: datetime | None = None,
) -> str:
    """Compute next UTC ISO timestamp for a 5-field cron expression in IANA timezone."""
    tz = ZoneInfo(timezone)
    base_local = (base_utc or datetime.now(UTC)).astimezone(tz)
    nxt_local = croniter(cron_expr, base_local).get_next(datetime)
    return _iso_utc(nxt_local.astimezone(UTC))


class DeterministicScheduler:
    """Polls scheduled_jobs in automation.db and fires due once/cron jobs with 0 idle LLM cost."""

    def __init__(self, automation_db: Path) -> None:
        self._db = automation_db

    @classmethod
    def from_settings(cls, settings: Settings | None = None) -> DeterministicScheduler:
        cfg = settings or get_settings()
        return cls(cfg.control_db_path("automation"))

    async def create_job(
        self,
        *,
        title: str,
        schedule_kind: str,
        prompt_or_message: str,
        run_at: str | None = None,
        cron_expr: str | None = None,
        timezone: str = "Asia/Kolkata",
        action_mode: str = "deterministic_notify",
        target_agent_id: str | None = None,
        created_by: str = "master",
    ) -> dict[str, Any]:
        job_id = new_ulid("sch")
        if schedule_kind == "cron":
            if not cron_expr:
                raise ValueError("cron schedule requires cron_expr")
            next_run = compute_next_cron_utc(cron_expr, timezone)
        else:
            if not run_at:
                raise ValueError("once schedule requires run_at")
            next_run = run_at

        async with open_sqlite(self._db) as conn:
            await conn.execute("BEGIN IMMEDIATE;")
            try:
                await conn.execute(
                    """
                    INSERT INTO scheduled_jobs(
                        id, title, schedule_kind, run_at, cron_expr, timezone,
                        action_mode, target_agent_id, prompt_or_message,
                        created_by, status, next_run_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?)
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
                        next_run,
                    ),
                )
                await conn.execute("COMMIT;")
            except Exception:
                if conn.in_transaction:
                    await conn.execute("ROLLBACK;")
                raise
        return {"id": job_id, "next_run_at": next_run, "status": "active"}

    async def tick_due_jobs(
        self,
        dispatch_fn: ScheduleDispatchFn,
        *,
        now_utc: datetime | None = None,
    ) -> list[str]:
        """Fire all active jobs with next_run_at <= now_utc and advance/complete them."""
        now = now_utc or datetime.now(UTC)
        now_iso = _iso_utc(now)
        fired: list[str] = []

        async with open_sqlite(self._db) as conn:
            async with conn.execute(
                """
                SELECT * FROM scheduled_jobs
                WHERE status = 'active' AND next_run_at IS NOT NULL AND next_run_at <= ?
                ORDER BY next_run_at ASC
                """,
                (now_iso,),
            ) as cur:
                due_rows = [dict(r) for r in await cur.fetchall()]

        for job in due_rows:
            await dispatch_fn(job)
            fired.append(str(job["id"]))
            async with open_sqlite(self._db) as conn:
                await conn.execute("BEGIN IMMEDIATE;")
                try:
                    if job["schedule_kind"] == "once":
                        await conn.execute(
                            "UPDATE scheduled_jobs SET status = 'completed', last_run_at = ?, "
                            "next_run_at = NULL, updated_at = ? WHERE id = ?",
                            (now_iso, now_iso, job["id"]),
                        )
                    else:
                        nxt = compute_next_cron_utc(
                            str(job["cron_expr"]), str(job["timezone"]), base_utc=now
                        )
                        await conn.execute(
                            "UPDATE scheduled_jobs SET last_run_at = ?, next_run_at = ?, "
                            "updated_at = ? WHERE id = ?",
                            (now_iso, nxt, now_iso, job["id"]),
                        )
                    await conn.execute("COMMIT;")
                except Exception:
                    if conn.in_transaction:
                        await conn.execute("ROLLBACK;")
                    raise
        return fired
