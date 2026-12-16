"""OOB clock-mcp stdio server for clock-agent (alarms, timers & reminders in clock.db)."""

from __future__ import annotations

import argparse
import json
import os
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations


def build_clock_mcp_server(
    *,
    hub_url: str | None = None,
    hub_token: str | None = None,
) -> MCPServer:
    """Create MCPServer exposing alarm/timer/reminder tools backed by Hub /internal/clock."""
    eff_hub_url = (hub_url or os.environ.get("ALBERTO_HUB_URL", "")).strip().rstrip("/")
    eff_hub_token = (hub_token or os.environ.get("ALBERTO_HUB_TOKEN", "")).strip()
    headers = {"Authorization": f"Bearer {eff_hub_token}"} if eff_hub_token else {}
    server = MCPServer("clock-mcp")

    def _require_hub() -> str:
        if not eff_hub_url or not eff_hub_token:
            raise RuntimeError("Hub clock connection is not configured (missing hub token).")
        return eff_hub_url

    @server.tool(
        annotations=ToolAnnotations(
            read_only_hint=False, destructive_hint=False, idempotent_hint=False
        )
    )
    async def set_alarm(
        label: str,
        time_hhmm: str,
        repeat_days: str = "",
        spoken_message: str = "",
        date_iso: str = "",
        timezone: str = "Asia/Kolkata",
    ) -> str:
        """Set a one-time or recurring ALARM. Always use this for alarms (never create_reminder).

        Args:
            label: Short alarm name (e.g. 'Wake up', 'Morning Alarm').
            time_hhmm: 24-hour 'HH:MM' (e.g. '07:00' for 7:00 AM, '18:30' for 6:30 PM).
            repeat_days: '' for one-time (today/tomorrow), or 'daily', 'weekdays', 'weekends'.
            spoken_message: Optional text spoken aloud in a loop on mobile when the alarm rings.
            date_iso: Optional 'YYYY-MM-DD' for a specific one-time date (e.g. tomorrow).
            timezone: IANA timezone (default 'Asia/Kolkata').
        """
        base = _require_hub()
        parts = time_hhmm.strip().split(":")
        if len(parts) != 2:
            raise ValueError("time_hhmm must be in 24-hour 'HH:MM' format (e.g. '07:00').")
        hh, mm = int(parts[0]), int(parts[1])
        if not (0 <= hh <= 23 and 0 <= mm <= 59):
            raise ValueError("time_hhmm hour must be 00-23 and minute 00-59.")
        clean_label = label.strip() or "Alarm"
        tz_name = timezone.strip() or "Asia/Kolkata"
        spoken = spoken_message.strip() or f"{clean_label} ({hh:02d}:{mm:02d})"
        rep = repeat_days.strip().lower()
        payload: dict[str, Any] = {
            "kind": "alarm",
            "title": clean_label,
            "spoken_message": spoken,
            "timezone": tz_name,
        }
        if rep:
            dow_map = {"daily": "*", "every day": "*", "weekdays": "1-5", "weekends": "0,6"}
            dow = dow_map.get(rep, rep)
            payload["schedule_kind"] = "cron"
            payload["cron_expr"] = f"{mm} {hh} * * {dow}"
        else:
            tz = ZoneInfo(tz_name)
            now_local = datetime.now(tz)
            if date_iso.strip():
                d = datetime.strptime(date_iso.strip()[:10], "%Y-%m-%d")
                target_local = datetime(d.year, d.month, d.day, hh, mm, tzinfo=tz)
            else:
                target_local = now_local.replace(hour=hh, minute=mm, second=0, microsecond=0)
                if target_local <= now_local:
                    target_local = target_local + timedelta(days=1)
            payload["schedule_kind"] = "once"
            payload["run_at"] = target_local.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")

        async with httpx.AsyncClient(timeout=10.0) as cli:
            resp = await cli.post(f"{base}/internal/clock", headers=headers, json=payload)
            resp.raise_for_status()
            return json.dumps(resp.json())

    @server.tool(
        annotations=ToolAnnotations(
            read_only_hint=False, destructive_hint=False, idempotent_hint=False
        )
    )
    async def set_timer(label: str, duration_seconds: int, message: str = "") -> str:
        """Start a one-shot countdown timer with an optional spoken message when it rings."""
        base = _require_hub()
        secs = max(1, int(duration_seconds))
        clean_label = label.strip() or "Timer"
        spoken = message.strip() or f"{clean_label} timer finished."
        async with httpx.AsyncClient(timeout=10.0) as cli:
            resp = await cli.post(
                f"{base}/internal/clock",
                headers=headers,
                json={
                    "kind": "timer",
                    "title": clean_label,
                    "spoken_message": spoken,
                    "schedule_kind": "once",
                    "delay_seconds": secs,
                },
            )
            resp.raise_for_status()
            return json.dumps(resp.json())

    @server.tool(
        annotations=ToolAnnotations(
            read_only_hint=False, destructive_hint=False, idempotent_hint=False
        )
    )
    async def create_reminder(
        title: str,
        message: str = "",
        run_at_iso: str = "",
        cron_expr: str = "",
        timezone: str = "Asia/Kolkata",
    ) -> str:
        """Create a REMINDER only (never for alarms -> use set_alarm, or timers -> set_timer)."""
        base = _require_hub()
        is_cron = bool(cron_expr.strip())
        payload: dict[str, Any] = {
            "kind": "reminder",
            "title": title.strip() or "Reminder",
            "spoken_message": (message or title).strip() or "Reminder",
            "schedule_kind": "cron" if is_cron else "once",
            "timezone": timezone.strip() or "Asia/Kolkata",
        }
        if is_cron:
            payload["cron_expr"] = cron_expr.strip()
        elif run_at_iso.strip():
            payload["run_at"] = run_at_iso.strip()
        else:
            raise ValueError("Provide either run_at_iso (for one-shot) or cron_expr (recurring).")

        async with httpx.AsyncClient(timeout=10.0) as cli:
            resp = await cli.post(f"{base}/internal/clock", headers=headers, json=payload)
            resp.raise_for_status()
            return json.dumps(resp.json())

    @server.tool(annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False))
    async def list_reminders(kind: str = "", include_completed: bool = False) -> str:
        """List alarms, timers, and reminders (optional kind: 'alarm'|'timer'|'reminder')."""
        base = _require_hub()
        params: dict[str, str] = {"include_completed": str(include_completed).lower()}
        if kind.strip() in ("alarm", "timer", "reminder"):
            params["kind"] = kind.strip()
        async with httpx.AsyncClient(timeout=10.0) as cli:
            resp = await cli.get(
                f"{base}/internal/clock",
                headers=headers,
                params=params,
            )
            resp.raise_for_status()
            return json.dumps(resp.json())

    @server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False))
    async def snooze_reminder(job_id: str, delay_seconds: int = 300) -> str:
        """Snooze an alarm, timer, or reminder by delay_seconds (default 300s = 5 minutes)."""
        base = _require_hub()
        async with httpx.AsyncClient(timeout=10.0) as cli:
            resp = await cli.patch(
                f"{base}/internal/clock/{job_id.strip()}",
                headers=headers,
                json={"delay_seconds": max(1, int(delay_seconds)), "status": "active"},
            )
            resp.raise_for_status()
            return json.dumps(resp.json())

    @server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True))
    async def cancel_reminder(job_id: str) -> str:
        """Cancel and delete an alarm, timer, or reminder by its ID."""
        base = _require_hub()
        async with httpx.AsyncClient(timeout=10.0) as cli:
            resp = await cli.delete(
                f"{base}/internal/clock/{job_id.strip()}",
                headers=headers,
            )
            resp.raise_for_status()
            return json.dumps(resp.json())

    return server


def main() -> int:
    parser = argparse.ArgumentParser(description="Alberto v2 OOB clock-mcp stdio server")
    parser.add_argument("--hub-url", default="")
    args = parser.parse_args()
    server = build_clock_mcp_server(hub_url=args.hub_url or None)
    server.run(transport="stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
