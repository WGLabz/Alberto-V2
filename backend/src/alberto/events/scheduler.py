"""Deterministic Cron & One-Shot Scheduler (P2-03, zero idle LLM tokens)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from croniter import croniter  # type: ignore[import-untyped]

from alberto.core.config import Settings, get_settings
from alberto.core.ids import new_ulid
from alberto.stores.automation import (
    delete_scheduled_job,
    insert_scheduled_job,
    list_due_scheduled_jobs,
    list_scheduled_jobs,
    mark_scheduled_job_fired,
    patch_scheduled_job,
)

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


def _normalize_run_at_utc(run_at: str | None, timezone: str = "UTC") -> str | None:
    """Normalize any ISO-8601 timestamp (including local offsets) to canonical UTC ISO."""
    if not run_at or not run_at.strip():
        return None
    raw = run_at.strip()
    dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=ZoneInfo(timezone))
    return _iso_utc(dt.astimezone(UTC))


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
        owner_user_id: str | None = None,
        visibility: str = "shared",
        thinking_mode: str = "fast",
    ) -> dict[str, Any]:
        job_id = new_ulid("sch")
        eff_run_at = _normalize_run_at_utc(run_at, timezone) if run_at else None
        if schedule_kind == "cron":
            if not cron_expr:
                raise ValueError("cron schedule requires cron_expr")
            next_run: str | None = compute_next_cron_utc(cron_expr, timezone)
        else:
            if not eff_run_at:
                raise ValueError("once schedule requires run_at")
            next_run = eff_run_at

        return await insert_scheduled_job(
            self._db,
            job_id=job_id,
            title=title,
            schedule_kind=schedule_kind,
            run_at=eff_run_at,
            cron_expr=cron_expr,
            timezone=timezone,
            action_mode=action_mode,
            target_agent_id=target_agent_id,
            prompt_or_message=prompt_or_message,
            created_by=created_by,
            next_run_at=next_run,
            owner_user_id=owner_user_id,
            visibility=visibility,
            thinking_mode=thinking_mode,
        )

    async def list_jobs(
        self, *, status: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        return await list_scheduled_jobs(self._db, status=status, limit=limit)

    async def patch_job(
        self,
        schedule_id: str,
        *,
        title: str | None = None,
        status: str | None = None,
        cron_expr: str | None = None,
        timezone: str | None = None,
        run_at: str | None = None,
        prompt_or_message: str | None = None,
        thinking_mode: str | None = None,
        owner_user_id: str | None = None,
    ) -> dict[str, Any] | None:
        eff_run_at = (
            _normalize_run_at_utc(run_at, timezone or "UTC") if run_at is not None else None
        )
        eff_next_run: str | None = eff_run_at
        if cron_expr is not None or timezone is not None:
            existing = next((j for j in await self.list_jobs() if j["id"] == schedule_id), None)
            eff_cron = (
                cron_expr
                if cron_expr is not None
                else (str(existing["cron_expr"]) if existing and existing.get("cron_expr") else None)
            )
            eff_tz = (
                timezone
                if timezone is not None
                else (str(existing["timezone"]) if existing and existing.get("timezone") else "UTC")
            )
            if eff_cron:
                eff_next_run = compute_next_cron_utc(eff_cron, eff_tz)
        return await patch_scheduled_job(
            self._db,
            schedule_id,
            title=title,
            status=status,
            cron_expr=cron_expr,
            timezone=timezone,
            run_at=eff_run_at,
            next_run_at=eff_next_run,
            prompt_or_message=prompt_or_message,
            thinking_mode=thinking_mode,
            owner_user_id=owner_user_id,
        )

    async def delete_job(self, schedule_id: str) -> bool:
        return await delete_scheduled_job(self._db, schedule_id)

    async def tick_due_jobs(
        self,
        dispatch_fn: ScheduleDispatchFn,
        *,
        now_utc: datetime | None = None,
        misfire_grace_sec: int = 3600,
    ) -> list[str]:
        """Fire all active jobs with next_run_at <= now_utc and advance/complete them.

        Cron jobs overdue by more than ``misfire_grace_sec`` skip stale catch-up dispatch
        and advance directly to their next future cron occurrence.
        """
        now = now_utc or datetime.now(UTC)
        now_iso = _iso_utc(now)
        fired: list[str] = []

        due_rows = await list_due_scheduled_jobs(self._db, now_iso)
        for job in due_rows:
            job_id = str(job["id"])
            if job["schedule_kind"] == "once":
                await dispatch_fn(job)
                fired.append(job_id)
                await mark_scheduled_job_fired(
                    self._db, job_id=job_id, now_iso=now_iso, next_run_at=None, completed=True
                )
            else:
                stale_cron = False
                if misfire_grace_sec > 0 and job.get("next_run_at"):
                    try:
                        due_dt = datetime.fromisoformat(
                            str(job["next_run_at"]).replace("Z", "+00:00")
                        )
                        if (now - due_dt).total_seconds() > float(misfire_grace_sec):
                            stale_cron = True
                    except ValueError:
                        stale_cron = False
                nxt = compute_next_cron_utc(
                    str(job["cron_expr"]), str(job["timezone"]), base_utc=now
                )
                if stale_cron:
                    await mark_scheduled_job_fired(
                        self._db,
                        job_id=job_id,
                        now_iso=str(job.get("last_run_at") or now_iso),
                        next_run_at=nxt,
                        completed=False,
                    )
                    continue
                await dispatch_fn(job)
                fired.append(job_id)
                await mark_scheduled_job_fired(
                    self._db, job_id=job_id, now_iso=now_iso, next_run_at=nxt, completed=False
                )
        return fired
