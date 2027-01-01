"""Modular Hub registration entrypoint for the self-learning loop."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter

from alberto.core.config import Settings
from alberto.hub.auth import AuthService
from alberto.learning.api import build_learning_status_summary, create_learning_v1_router
from alberto.learning.llm import LLMInvoker
from alberto.learning.meditate import run_meditate
from alberto.learning.ruminate import run_ruminate
from alberto.learning.scheduler import LearningScheduler


@dataclass
class LearningRuntime:
    scheduler: LearningScheduler
    tick: Callable[[], Awaitable[None]]
    status_summary: Callable[[], Awaitable[dict[str, Any]]]
    ruminate: Callable[..., Awaitable[dict[str, Any]]]
    meditate: Callable[..., Awaitable[dict[str, Any]]]
    v1_router: APIRouter | None = None


def register_learning(
    *,
    settings: Settings,
    chat_idle_event: asyncio.Event | None = None,
    auth: AuthService | None = None,
    llm_invoker: LLMInvoker | None = None,
) -> LearningRuntime:
    """Wire the modular self-learning loop into the Hub app (mirrors `register_harvest`)."""
    auto_db = settings.control_db_path("automation")

    async def _do_ruminate(
        *,
        agent_id: str | None = None,
        days: int = 30,
        min_frequency: int = 2,
        since_iso: str | None = None,
    ) -> dict[str, Any]:
        return await run_ruminate(
            settings=settings,
            agent_id=agent_id,
            days=days,
            min_frequency=min_frequency,
            since_iso=since_iso,
            llm_invoker=llm_invoker,
        )

    async def _do_meditate(
        *,
        agent_id: str | None = None,
        include_oob: bool = False,
        min_evidence: int = 2,
    ) -> dict[str, Any]:
        return await run_meditate(
            settings=settings,
            agent_id=agent_id,
            include_oob=include_oob,
            min_evidence=min_evidence,
            llm_invoker=llm_invoker,
        )

    scheduler = LearningScheduler(
        automation_db=auto_db,
        ruminate_fn=lambda since_iso: _do_ruminate(since_iso=since_iso, min_frequency=2),
        meditate_fn=lambda: _do_meditate(include_oob=False, min_evidence=2),
        chat_idle_event=chat_idle_event,
        house_timezone=settings.house_timezone,
    )

    bg_tasks: set[asyncio.Task[Any]] = set()

    async def _tick() -> None:
        if scheduler.is_running or bg_tasks:
            return
        task = asyncio.create_task(scheduler.tick(), name="learning-midnight-tick")
        bg_tasks.add(task)
        task.add_done_callback(bg_tasks.discard)

    async def _status_summary() -> dict[str, Any]:
        return await build_learning_status_summary(
            settings=settings,
            is_running=scheduler.is_running,
        )

    v1_router = (
        create_learning_v1_router(
            settings=settings,
            auth=auth,
            ruminate_fn=_do_ruminate,
            meditate_fn=_do_meditate,
            is_running_fn=lambda: scheduler.is_running,
        )
        if auth is not None
        else None
    )

    return LearningRuntime(
        scheduler=scheduler,
        tick=_tick,
        status_summary=_status_summary,
        ruminate=_do_ruminate,
        meditate=_do_meditate,
        v1_router=v1_router,
    )
