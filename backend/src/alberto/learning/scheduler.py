"""Daily midnight maintenance scheduler for the self-learning loop.

Runs once per local calendar day in the 00:30–01:00 window (staggered right after
Harvest's zero-LLM 00:00–00:30 reverse-vetting) and skips whenever chat is busy.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from alberto.core.logging import get_logger
from alberto.stores import learning as store

logger = get_logger(__name__)


class LearningScheduler:
    """Idle-gated daily runner for incremental `ruminate` + conditional `meditate`."""

    def __init__(
        self,
        *,
        automation_db: Path,
        ruminate_fn: Callable[[str], Awaitable[dict[str, Any]]],
        meditate_fn: Callable[[], Awaitable[dict[str, Any]]],
        chat_idle_event: asyncio.Event | None = None,
        house_timezone: str = "UTC",
    ) -> None:
        self._db = automation_db
        self._ruminate_fn = ruminate_fn
        self._meditate_fn = meditate_fn
        self._chat_idle = chat_idle_event
        self._house_tz_name = house_timezone
        self._running = False

    @property
    def is_running(self) -> bool:
        return self._running

    async def tick(self, *, now: datetime | None = None) -> dict[str, Any]:
        """Safe to call periodically from Hub maintenance loop."""
        now_dt = (now or datetime.now(UTC)).astimezone(UTC)
        if self._running:
            return {"status": "busy"}

        cfg = await store.get_learning_settings(self._db)
        if cfg.get("enabled", "true").lower() != "true":
            return {"status": "disabled"}
        if self._chat_idle is not None and not self._chat_idle.is_set():
            return {"status": "chat_busy"}

        try:
            local_dt = now_dt.astimezone(ZoneInfo(self._house_tz_name))
        except Exception:  # noqa: BLE001
            local_dt = now_dt

        local_date = local_dt.strftime("%Y-%m-%d")
        # Staggered right after Harvest reverse-vetting (00:00–00:30)
        if not (local_dt.hour == 0 and 30 <= local_dt.minute < 60):
            return {"status": "outside_window"}
        if cfg.get("last_learning_date") == local_date:
            return {"status": "already_ran"}

        self._running = True
        now_iso = now_dt.isoformat().replace("+00:00", "Z")
        since_24h = (now_dt - timedelta(hours=24)).isoformat().replace("+00:00", "Z")
        try:
            rum = await self._ruminate_fn(since_24h)
            med = await self._meditate_fn()
            summary = (
                f"ruminate: {rum.get('proposals_saved', 0)} saved "
                f"({rum.get('scanned_turns', 0)} turns); "
                f"meditate: {med.get('proposals_saved', 0)} saved "
                f"({med.get('audited_agents', 0)} audited, {med.get('skipped_agents', 0)} skipped)"
            )
            all_errors = list(rum.get("errors") or []) + list(med.get("errors") or [])
            await store.set_learning_settings(
                self._db,
                {
                    "last_learning_date": local_date,
                    "last_run_at": now_iso,
                    "last_run_summary": summary,
                    "last_error": "; ".join(all_errors)[:400],
                },
            )
            return {
                "status": "completed",
                "summary": summary,
                "ruminate": rum,
                "meditate": med,
            }
        except Exception as exc:  # noqa: BLE001
            logger.warning("learning_midnight_run_failed", error=str(exc))
            await store.set_learning_settings(
                self._db,
                {
                    "last_learning_date": local_date,
                    "last_run_at": now_iso,
                    "last_error": str(exc)[:400],
                },
            )
            return {"status": "error", "error": str(exc)}
        finally:
            self._running = False
