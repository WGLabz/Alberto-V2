"""HarvestScheduler: paused_hours, idle gating, fair round-robin budget & wake_policy."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from alberto.harvest.pipeline import HarvestBusyError, HarvestPipeline
from alberto.stores import harvest as store


def is_in_paused_hours(paused_hours: str, now: datetime) -> bool:
    """Return True if `now` falls within a 'HH:MM-HH:MM' pause window (supports overnight)."""
    spec = (paused_hours or "").strip()
    if not spec or "-" not in spec:
        return False
    try:
        start_s, end_s = [p.strip() for p in spec.split("-", 1)]
        sh, sm = [int(x) for x in start_s.split(":", 1)]
        eh, em = [int(x) for x in end_s.split(":", 1)]
    except ValueError:
        return False
    cur_min = now.hour * 60 + now.minute
    start_min = sh * 60 + sm
    end_min = eh * 60 + em
    if start_min == end_min:
        return False
    if start_min < end_min:
        return start_min <= cur_min < end_min
    # Overnight wrap (e.g. 23:00-06:00 or 01:00-06:00)
    return cur_min >= start_min or cur_min < end_min


def select_fair_due_recipes(
    due_recipes: list[dict[str, Any]],
    *,
    max_recipes: int = 20,
    is_worker_awake: Callable[[str], bool] | None = None,
) -> list[dict[str, Any]]:
    """Select due recipes fairly across N integration instances (round-robin, oldest due first).

    Respects `wake_policy == 'skip_if_sleeping'` when `is_worker_awake` is supplied.
    """
    by_agent: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in due_recipes:
        agt = str(r["agent_id"])
        if (
            str(r.get("wake_policy") or "wake") == "skip_if_sleeping"
            and is_worker_awake is not None
            and not is_worker_awake(agt)
        ):
            continue
        by_agent[agt].append(r)

    if not by_agent:
        return []

    # Sort agents by their oldest due recipe so starved integrations always go first
    ordered_agents = sorted(
        by_agent.keys(),
        key=lambda a: str(by_agent[a][0].get("next_run_at") or ""),
    )

    selected: list[dict[str, Any]] = []
    idx = 0
    while len(selected) < max_recipes:
        progressed = False
        for agt in ordered_agents:
            bucket = by_agent[agt]
            if idx < len(bucket):
                selected.append(bucket[idx])
                progressed = True
                if len(selected) >= max_recipes:
                    break
        if not progressed:
            break
        idx += 1
    return selected


class HarvestScheduler:
    """Periodic tick driver for Memory Harvest (ships disabled; dry_run always allowed)."""

    def __init__(
        self,
        *,
        automation_db: Path,
        pipeline: HarvestPipeline,
        chat_idle_event: asyncio.Event | None = None,
        is_worker_awake: Callable[[str], bool] | None = None,
        on_retention_prune: Callable[[], Any] | None = None,
        vetting_fn: Callable[[str], Awaitable[dict[str, Any]]] | None = None,
        house_timezone: str = "UTC",
    ) -> None:
        self._db = automation_db
        self._pipeline = pipeline
        self._chat_idle = chat_idle_event
        self._is_worker_awake = is_worker_awake
        self._on_retention_prune = on_retention_prune
        self._vetting_fn = vetting_fn
        self._house_tz_name = house_timezone
        self._tick_count = 0

    async def tick(self, *, now: datetime | None = None) -> dict[str, Any]:
        """Run one scheduler tick. Safe to call every ~15s from Hub maintenance loop."""
        now_dt = (now or datetime.now(UTC)).astimezone(UTC)
        self._tick_count += 1

        cfg = await store.get_harvest_settings(self._db)
        if cfg.get("enabled", "false").lower() != "true":
            return {"status": "disabled"}
        if self._chat_idle is not None and not self._chat_idle.is_set():
            return {"status": "chat_busy"}
        if self._pipeline.is_running:
            return {"status": "busy"}

        try:
            local_dt = now_dt.astimezone(ZoneInfo(self._house_tz_name))
        except Exception:  # noqa: BLE001
            local_dt = now_dt

        # Daily midnight reverse-vetting (00:00-00:30 local time, once/day, blocks harvest)
        if self._vetting_fn is not None:
            local_date = local_dt.strftime("%Y-%m-%d")
            if (
                local_dt.hour == 0
                and local_dt.minute < 30
                and cfg.get("last_vet_date") != local_date
            ):
                return await self._vetting_fn(local_date)

        if is_in_paused_hours(cfg.get("paused_hours", ""), local_dt):
            return {"status": "paused_hours"}

        now_iso = now_dt.isoformat().replace("+00:00", "Z")
        due = await store.list_due_recipes(self._db, now_iso=now_iso)
        selected = select_fair_due_recipes(
            due,
            max_recipes=max(1, int(cfg.get("max_recipes_per_tick", "20"))),
            is_worker_awake=self._is_worker_awake,
        )
        if not selected:
            return {"status": "none_due"}

        try:
            res = await self._pipeline.run_once(
                trigger="schedule",
                dry_run=False,
                recipe_ids=[str(r["recipe_id"]) for r in selected],
                now=now_dt,
            )
        except HarvestBusyError:
            return {"status": "busy"}

        # Periodic telemetry + 180-day low-importance retention prune (every ~20 ticks)
        if self._tick_count % 20 == 0:
            await store.prune_old_runs(
                self._db,
                retention_days=int(cfg.get("telemetry_retention_days", "14")),
                max_runs=int(cfg.get("telemetry_max_runs", "500")),
            )
            if self._on_retention_prune is not None:
                self._on_retention_prune()

        return res
