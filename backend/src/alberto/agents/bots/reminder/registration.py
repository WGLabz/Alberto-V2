"""Built-in OOB reminder-agent registration (local timers, reminders & recurring schedules)."""

from __future__ import annotations

from alberto.core.config import Settings
from alberto.stores.registry import register_agent

REMINDER_AGENT_ID = "reminder-agent"


async def seed_builtin_reminder_agent(settings: Settings | None = None) -> str:
    """Idempotently register the OOB Reminders & Timers Bot in registry.db."""
    return await register_agent(
        agent_id=REMINDER_AGENT_ID,
        name="Reminder Bot",
        role="specialist",
        builtin=True,
        category="utility",
        tags=["timer", "reminder", "alarm", "schedule", "countdown"],
        capabilities=[
            "set_timer",
            "create_reminder",
            "list_reminders",
            "snooze_reminder",
            "cancel_reminder",
        ],
        summary=(
            "Local timers, one-shot reminders, and recurring schedules with live WebSocket "
            "and mobile OS notifications."
        ),
        trust_zone="trusted_local",
        runtime_type="langgraph_agent",
        allow_shell=False,
        allow_host_fs=False,
        settings=settings,
    )

