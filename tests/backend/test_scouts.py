"""Tests for Scouts schema, store CRUD, ScoutService (diff-only, 3-strike, dry-run), and Soul venue."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from alberto.agents.scouts.service import ScoutService
from alberto.core.config import Settings
from alberto.core.db import migrate_control_databases
from alberto.events.scheduler import DeterministicScheduler
from alberto.hub.event_bus import AgentEventBus
from alberto.models.soul import KNOWN_VENUES
from alberto.stores.automation import (
    delete_scout,
    get_scout,
    insert_scout,
    list_scout_runs,
    list_scouts,
)
from alberto.stores.registry import register_agent


class _FakeHub:
    def __init__(self, reply: str = "Living Room: Nest Thermostat, Bedroom: AC", fail: bool = False) -> None:
        self.reply = reply
        self.fail = fail
        self.calls: list[dict[str, Any]] = []

    async def resolve_agent_state(self, _agent_id: str) -> str:
        return "offline"

    async def ask_bot(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        if self.fail:
            raise RuntimeError("integration bot unreachable")
        return {"reply": self.reply}


@pytest.mark.asyncio
async def test_scout_lifecycle_and_service(tmp_path: Path) -> None:
    assert "scout_town" in KNOWN_VENUES

    cfg = Settings(
        env="test",
        data_dir=tmp_path / "data",
        default_llm_endpoint_id="ep_test",
        default_llm_model="test-model",
    )
    await migrate_control_databases(cfg)
    auto_db = cfg.control_db_path("automation")

    scheduler = DeterministicScheduler(auto_db)
    job = await scheduler.create_job(
        title="Scout: Home Sentry",
        schedule_kind="cron",
        cron_expr="0 2 * * *",
        timezone="UTC",
        action_mode="dispatch_agent",
        target_agent_id="scout_home-sentry",
        prompt_or_message="List rooms and devices",
        created_by="owner",
    )
    await register_agent(
        agent_id="scout_home-sentry",
        name="Home Sentry",
        role="specialist",
        category="scout",
        avatar_style="scout",
        settings=cfg,
    )
    created = await insert_scout(
        auto_db,
        scout_id="scout_home-sentry",
        name="Home Sentry",
        schedule_job_id=str(job["id"]),
        target_integration_bot_id="smarthome-bot",
        fetch_prompt="List rooms and devices",
        diff_only=True,
    )
    assert created["id"] == "scout_home-sentry"
    assert len(await list_scouts(auto_db)) == 1

    hub = _FakeHub()
    bus = AgentEventBus()
    published: list[tuple[str, dict[str, Any]]] = []
    orig_pub = bus.publish

    def _spy_publish(topic: str, *, publisher_id: str, payload: dict[str, Any], **kw: Any) -> Any:
        published.append((topic, payload))
        return orig_pub(topic, publisher_id=publisher_id, payload=payload, **kw)

    bus.publish = _spy_publish  # type: ignore[method-assign]

    llm_calls = 0

    async def _fake_llm(_sys: str, _usr: str) -> str:
        nonlocal llm_calls
        llm_calls += 1
        return json.dumps(
            {
                "notify_butler": True,
                "butler_summary": "New Nest Thermostat found in Living Room.",
                "memory_candidate": "Living Room has a Nest Thermostat; Bedroom has an AC.",
                "summary": "Synced 2 smart home devices.",
            }
        )

    idle = asyncio.Event()
    idle.set()
    svc = ScoutService(cfg, hub=hub, event_bus=bus, chat_idle_event=idle, llm_invoker=_fake_llm)

    # 1. Dry-run should not record runs or publish events
    dry = await svc.run_scout("scout_home-sentry", dry_run=True)
    assert dry["status"] == "dry_run"
    assert dry["notify_butler"] is True
    assert "Nest Thermostat" in (dry["memory_candidate"] or "")
    assert len(await list_scout_runs(auto_db, "scout_home-sentry")) == 0
    assert len(published) == 0

    # 2. Live run publishes both agent.alert and scout.memory_candidate
    live = await svc.run_scout("scout_home-sentry", dry_run=False)
    assert live["status"] == "ok"
    assert llm_calls == 2
    topics = [t for t, _ in published]
    assert "agent.alert" in topics
    assert "scout.memory_candidate" in topics
    assert len(await list_scout_runs(auto_db, "scout_home-sentry")) == 1

    # 3. Second live run with identical payload skips LLM (diff_only=True)
    unchanged = await svc.run_scout("scout_home-sentry", dry_run=False)
    assert unchanged["status"] == "unchanged"
    assert llm_calls == 2  # LLM was NOT called again

    # 4. 3-strike failure alerting
    hub.fail = True
    published.clear()
    for expected_fails in (1, 2, 3):
        err = await svc.run_scout("scout_home-sentry", dry_run=False)
        assert err["status"] == "error"
        row = await get_scout(auto_db, "scout_home-sentry")
        assert row is not None and row["consecutive_failures"] == expected_fails
    alert_events = [p for t, p in published if t == "agent.alert"]
    assert len(alert_events) == 1
    assert "3 times in a row" in alert_events[0]["summary"]

    # 5. Cleanup
    deleted_job = await delete_scout(auto_db, "scout_home-sentry")
    assert deleted_job == str(job["id"])
    assert await get_scout(auto_db, "scout_home-sentry") is None
