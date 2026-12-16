"""Built-in OOB clock-agent registration (local alarms, timers & reminders in clock.db)."""

from __future__ import annotations

from contextlib import suppress

from alberto.core.config import Settings, get_settings
from alberto.stores.registry import delete_agent, register_agent

CLOCK_AGENT_ID = "clock-agent"


async def seed_builtin_clock_agent(settings: Settings | None = None) -> str:
    """Idempotently register the OOB Clock Bot in registry.db and clean up legacy reminder-agent."""
    cfg = settings or get_settings()
    with suppress(Exception):
        await delete_agent(cfg.control_db_path("registry"), "reminder-agent")
    return await register_agent(
        agent_id=CLOCK_AGENT_ID,
        name="Clock Bot",
        role="specialist",
        builtin=True,
        category="utility",
        tags=["clock", "alarm", "timer", "reminder", "countdown"],
        capabilities=[
            "set_alarm",
            "set_timer",
            "create_reminder",
            "list_reminders",
            "snooze_reminder",
            "cancel_reminder",
        ],
        summary=(
            "Local alarms, countdown timers, and reminders stored in clock.db with live WebSocket "
            "and mobile OS alarm/TTS notifications."
        ),
        trust_zone="trusted_local",
        runtime_type="langgraph_agent",
        allow_shell=False,
        allow_host_fs=False,
        settings=settings,
    )
