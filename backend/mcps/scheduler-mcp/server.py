"""OOB scheduler-mcp stdio server for reminder-agent (timers, reminders & recurring schedules)."""

from __future__ import annotations

import argparse
import json
import os
from typing import Any

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations


def build_scheduler_mcp_server(
    *,
    hub_url: str | None = None,
    hub_token: str | None = None,
) -> MCPServer:
    """Create MCPServer exposing local timer/reminder tools backed by Hub /internal/schedules."""
    eff_hub_url = (hub_url or os.environ.get("ALBERTO_HUB_URL", "")).strip().rstrip("/")
    eff_hub_token = (hub_token or os.environ.get("ALBERTO_HUB_TOKEN", "")).strip()
    headers = {"Authorization": f"Bearer {eff_hub_token}"} if eff_hub_token else {}
    server = MCPServer("scheduler-mcp")

    def _require_hub() -> str:
        if not eff_hub_url or not eff_hub_token:
            raise RuntimeError("Hub scheduler connection is not configured (missing hub token).")
        return eff_hub_url

    @server.tool(
        annotations=ToolAnnotations(
            read_only_hint=False, destructive_hint=False, idempotent_hint=False
        )
    )
    async def set_timer(label: str, duration_seconds: int) -> str:
        """Start a one-shot countdown timer that fires after duration_seconds."""
        base = _require_hub()
        secs = max(1, int(duration_seconds))
        clean_label = label.strip() or "Timer"
        async with httpx.AsyncClient(timeout=10.0) as cli:
            resp = await cli.post(
                f"{base}/internal/schedules",
                headers=headers,
                json={
                    "title": f"Timer: {clean_label}",
                    "schedule_kind": "once",
                    "delay_seconds": secs,
                    "prompt_or_message": f"{clean_label} timer finished ({secs}s).",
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
        """Create a one-shot reminder (run_at_iso) or recurring reminder (5-field cron_expr)."""
        base = _require_hub()
        is_cron = bool(cron_expr.strip())
        payload: dict[str, Any] = {
            "title": title.strip() or "Reminder",
            "schedule_kind": "cron" if is_cron else "once",
            "timezone": timezone.strip() or "Asia/Kolkata",
            "prompt_or_message": (message or title).strip() or "Reminder",
        }
        if is_cron:
            payload["cron_expr"] = cron_expr.strip()
        elif run_at_iso.strip():
            payload["run_at"] = run_at_iso.strip()
        else:
            raise ValueError("Provide either run_at_iso (for one-shot) or cron_expr (recurring).")

        async with httpx.AsyncClient(timeout=10.0) as cli:
            resp = await cli.post(f"{base}/internal/schedules", headers=headers, json=payload)
            resp.raise_for_status()
            return json.dumps(resp.json())

    @server.tool(annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False))
    async def list_reminders(include_completed: bool = False) -> str:
        """List upcoming timers and reminders (excludes internal Scout workflows)."""
        base = _require_hub()
        async with httpx.AsyncClient(timeout=10.0) as cli:
            resp = await cli.get(
                f"{base}/internal/schedules",
                headers=headers,
                params={"include_completed": str(include_completed).lower()},
            )
            resp.raise_for_status()
            return json.dumps(resp.json())

    @server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False))
    async def snooze_reminder(job_id: str, delay_seconds: int = 300) -> str:
        """Snooze an existing timer or reminder by delay_seconds (default 300s = 5 minutes)."""
        base = _require_hub()
        async with httpx.AsyncClient(timeout=10.0) as cli:
            resp = await cli.patch(
                f"{base}/internal/schedules/{job_id.strip()}",
                headers=headers,
                json={"delay_seconds": max(1, int(delay_seconds)), "status": "active"},
            )
            resp.raise_for_status()
            return json.dumps(resp.json())

    @server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True))
    async def cancel_reminder(job_id: str) -> str:
        """Cancel and delete a timer or reminder by its job_id."""
        base = _require_hub()
        async with httpx.AsyncClient(timeout=10.0) as cli:
            resp = await cli.delete(
                f"{base}/internal/schedules/{job_id.strip()}",
                headers=headers,
            )
            resp.raise_for_status()
            return json.dumps(resp.json())

    return server


def main() -> int:
    parser = argparse.ArgumentParser(description="Alberto v2 OOB scheduler-mcp stdio server")
    parser.add_argument("--hub-url", default="")
    args = parser.parse_args()
    server = build_scheduler_mcp_server(hub_url=args.hub_url or None)
    server.run(transport="stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

