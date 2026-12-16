"""Dedicated ClockService backed by clock.db (alarms, timers, and reminders)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

from alberto.core.config import Settings, get_settings
from alberto.core.ids import new_ulid
from alberto.events.scheduler import _iso_utc, _normalize_run_at_utc, compute_next_cron_utc
from alberto.stores.clock import (
    delete_clock_item,
    get_clock_item,
    insert_clock_item,
    list_clock_items,
    list_due_clock_items,
    mark_clock_item_fired,
    patch_clock_item,
)

ClockKind = Literal["alarm", "timer", "reminder"]
ClockDispatchFn = Callable[[dict[str, Any]], Awaitable[None]]


class ClockService:
    """Zero-LLM deterministic clock store & due-item dispatcher for clock.db."""

    def __init__(self, db_path: Path) -> None:
        self._db = db_path

    @classmethod
    def from_settings(cls, settings: Settings | None = None) -> ClockService:
        cfg = settings or get_settings()
        return cls(cfg.control_db_path("clock"))

    async def create_item(
        self,
        *,
        kind: ClockKind,
        title: str,
        spoken_message: str = "",
        schedule_kind: str = "once",
        run_at: str | None = None,
        delay_seconds: int | None = None,
        cron_expr: str | None = None,
        timezone: str = "Asia/Kolkata",
        owner_user_id: str = "usr_primary",
        visibility: str = "shared",
    ) -> dict[str, Any]:
        if kind not in ("alarm", "timer", "reminder"):
            raise ValueError(f"Unsupported clock kind: {kind}")
        item_id = new_ulid("clk")
        eff_run_at = run_at
        if delay_seconds is not None:
            eff_run_at = _iso_utc(datetime.now(UTC) + timedelta(seconds=max(1, int(delay_seconds))))
        elif eff_run_at:
            eff_run_at = _normalize_run_at_utc(eff_run_at, timezone)

        if schedule_kind == "cron":
            if not cron_expr:
                raise ValueError("cron schedule requires cron_expr")
            next_run: str | None = compute_next_cron_utc(cron_expr, timezone)
        else:
            if not eff_run_at:
                raise ValueError("once schedule requires run_at or delay_seconds")
            next_run = eff_run_at

        return await insert_clock_item(
            self._db,
            item_id=item_id,
            kind=kind,
            title=title.strip() or kind.title(),
            spoken_message=spoken_message.strip(),
            schedule_kind=schedule_kind,
            run_at=eff_run_at,
            cron_expr=cron_expr.strip() if cron_expr else None,
            timezone=timezone.strip() or "Asia/Kolkata",
            next_run_at=next_run,
            owner_user_id=owner_user_id,
            visibility=visibility,
        )

    async def list_items(
        self,
        *,
        kind: str | None = None,
        status: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        return await list_clock_items(self._db, kind=kind, status=status, limit=limit)

    async def get_item(self, item_id: str) -> dict[str, Any] | None:
        return await get_clock_item(self._db, item_id)

    async def patch_item(
        self,
        item_id: str,
        *,
        title: str | None = None,
        spoken_message: str | None = None,
        status: str | None = None,
        cron_expr: str | None = None,
        run_at: str | None = None,
        delay_seconds: int | None = None,
    ) -> dict[str, Any] | None:
        existing = await get_clock_item(self._db, item_id)
        if existing is None:
            return None
        tz = str(existing.get("timezone") or "Asia/Kolkata")
        eff_run_at = run_at
        eff_status = status
        if delay_seconds is not None:
            eff_run_at = _iso_utc(datetime.now(UTC) + timedelta(seconds=max(1, int(delay_seconds))))
            if eff_status is None:
                eff_status = "active"
        elif eff_run_at is not None:
            eff_run_at = _normalize_run_at_utc(eff_run_at, tz)

        eff_next_run: str | None = eff_run_at
        if cron_expr is not None:
            eff_next_run = compute_next_cron_utc(cron_expr, tz)
        elif (
            eff_status == "active"
            and existing.get("schedule_kind") == "cron"
            and existing.get("cron_expr")
        ):
            eff_next_run = compute_next_cron_utc(str(existing["cron_expr"]), tz)
        elif (
            eff_status == "active"
            and existing.get("schedule_kind") == "once"
            and eff_run_at is None
        ):
            cur_next = str(existing.get("next_run_at") or "").strip()
            now_utc = datetime.now(UTC)
            needs_reschedule = not cur_next
            if cur_next:
                try:
                    dt_next = datetime.fromisoformat(cur_next.replace("Z", "+00:00"))
                    if dt_next.tzinfo is None:
                        dt_next = dt_next.replace(tzinfo=UTC)
                    needs_reschedule = dt_next <= now_utc
                except ValueError:
                    needs_reschedule = True
            if needs_reschedule and existing.get("run_at"):
                with suppress(ValueError, KeyError):
                    orig = datetime.fromisoformat(str(existing["run_at"]).replace("Z", "+00:00"))
                    if orig.tzinfo is None:
                        orig = orig.replace(tzinfo=UTC)
                    z = ZoneInfo(tz)
                    orig_local = orig.astimezone(z)
                    now_local = now_utc.astimezone(z)
                    nxt_local = now_local.replace(
                        hour=orig_local.hour,
                        minute=orig_local.minute,
                        second=0,
                        microsecond=0,
                    )
                    if nxt_local <= now_local:
                        nxt_local = nxt_local + timedelta(days=1)
                    eff_run_at = _iso_utc(nxt_local.astimezone(UTC))
                    eff_next_run = eff_run_at

        return await patch_clock_item(
            self._db,
            item_id,
            title=title,
            spoken_message=spoken_message,
            status=eff_status,
            cron_expr=cron_expr,
            run_at=eff_run_at,
            next_run_at=eff_next_run,
        )

    async def delete_item(self, item_id: str) -> bool:
        return await delete_clock_item(self._db, item_id)

    async def tick_due_items(
        self,
        dispatch_fn: ClockDispatchFn,
        *,
        now_utc: datetime | None = None,
    ) -> list[str]:
        now = now_utc or datetime.now(UTC)
        now_iso = _iso_utc(now)
        fired: list[str] = []

        due_rows = await list_due_clock_items(self._db, now_iso)
        for item in due_rows:
            await dispatch_fn(item)
            item_id = str(item["id"])
            fired.append(item_id)
            if item["schedule_kind"] == "once":
                await mark_clock_item_fired(
                    self._db, item_id=item_id, now_iso=now_iso, next_run_at=None, completed=True
                )
            else:
                nxt = compute_next_cron_utc(
                    str(item["cron_expr"]), str(item["timezone"]), base_utc=now
                )
                await mark_clock_item_fired(
                    self._db, item_id=item_id, now_iso=now_iso, next_run_at=nxt, completed=False
                )
        return fired
