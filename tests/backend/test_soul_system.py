"""Tests for soul.md parsing, file management, and idle-guarded SoulDirector."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from alberto.api.v1.village_ws import VillageEventBus
from alberto.core.bot_files import (
    OOB_AGENT_DIRS,
    read_bot_prompt_files,
    read_bot_soul,
    write_bot_prompt_files,
)
from alberto.core.config import Settings
from alberto.core.db import migrate_control_databases
from alberto.hub.soul_director import SoulDirector
from alberto.models.soul import (
    SoulDirectorConfig,
    format_soul_prompt_block,
    parse_soul_md,
)
from alberto.stores.registry import seed_default_control_records


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        env="test",
        data_dir=tmp_path / "data",
        master_encryption_key="a" * 64,
        owner_username="owner",
        owner_password="test-password-123",
    )


def test_parse_soul_md_valid_and_fallback() -> None:
    raw = """---
archetype: calm-concierge
accent_color: "#38bdf8"
chronotype: early_bird
sociability: 0.8
commute_mode: bike
home_style: neon_loft
accessory: monocle
favorite_venues: [bistro, night_market, invalid_place]
idle_quips:
  - "Espresso time."
---
# Soul
Calm, crisp, and witty.
"""
    doc = parse_soul_md(raw)
    assert doc.traits.archetype == "calm-concierge"
    assert doc.traits.accent_color == "#38BDF8"
    assert doc.traits.chronotype == "early_bird"
    assert doc.traits.commute_mode == "bike"
    assert doc.traits.favorite_venues == ["bistro", "night_market"]
    assert doc.traits.idle_quips == ["Espresso time."]
    assert "Calm, crisp, and witty." in doc.body

    # Malformed YAML should fall back safely without raising
    bad = "---\n: [unclosed\n---\nStill works."
    bad_doc = parse_soul_md(bad)
    assert bad_doc.traits.archetype == "citizen"
    assert "Still works." in bad_doc.body

    # Byte-static prompt formatting is deterministic
    b1 = format_soul_prompt_block(raw)
    b2 = format_soul_prompt_block(raw)
    assert b1 == b2
    assert b1.startswith("<agent_soul>")
    assert b1.endswith("</agent_soul>")


def test_all_oob_soul_files_exist_and_parse(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    for agent_id, folder in OOB_AGENT_DIRS.items():
        soul_path = folder / "soul.md"
        assert soul_path.exists(), f"Missing OOB soul.md for {agent_id}"
        doc = read_bot_soul(agent_id, settings=settings)
        assert doc.traits.archetype
        assert doc.body.strip()


def test_user_bot_soul_read_write_and_traversal_block(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    initial = read_bot_prompt_files("custom-bot-1", settings=settings)
    assert "soul_md" in initial
    assert isinstance(initial["soul"], dict)

    updated_soul = (
        "---\narchetype: night-hacker\naccent_color: \"#EC4899\"\n"
        "chronotype: night_owl\nfavorite_venues: [night_market, cinema]\n---\n"
        "# Custom Soul\nSharp and nocturnal.\n"
    )
    res = write_bot_prompt_files("custom-bot-1", soul_md=updated_soul, settings=settings)
    assert res["soul"]["archetype"] == "night-hacker"  # type: ignore[index]
    assert res["soul"]["chronotype"] == "night_owl"  # type: ignore[index]

    with pytest.raises(ValueError):
        read_bot_prompt_files("../escape", settings=settings)


@pytest.mark.asyncio
async def test_soul_director_zero_viewer_sleep_and_publish(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    await migrate_control_databases(settings)
    await seed_default_control_records(settings)

    bus = VillageEventBus()
    calls = {"n": 0}

    async def fake_llm(_sys: str, _usr: str) -> str:
        calls["n"] += 1
        return json.dumps(
            {
                "intents": [
                    {
                        "agent_id": "master",
                        "mood": "calm",
                        "target_venue": "night_market",
                        "bubble": "Late night ramen check-in.",
                        "stay_sec": 40,
                    }
                ]
            }
        )

    director = SoulDirector(
        settings=settings,
        village_bus=bus,
        config=SoulDirectorConfig(mode="live", tick_interval_sec=45, idle_cooldown_sec=3),
        llm_invoker=fake_llm,
    )

    # 1. Zero viewers -> 0 LLM calls
    intents = await director.tick_once(trigger="ambient")
    assert intents == []
    assert calls["n"] == 0

    # 2. With an active WS viewer -> runs batched call and publishes agent.soul_intent
    q = bus.subscribe()
    try:
        intents = await director.tick_once(trigger="ambient")
        assert calls["n"] == 1
        assert len(intents) == 1
        assert intents[0].agent_id == "master"
        assert intents[0].target_venue == "night_market"

        ev = q.get_nowait()
        assert ev["type"] == "agent.soul_intent"
        assert ev["data"]["bubble"] == "Late night ramen check-in."
        assert "master" in director.last_intents
    finally:
        bus.unsubscribe(q)


@pytest.mark.asyncio
async def test_soul_director_aborts_immediately_on_chat_start(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    await migrate_control_databases(settings)
    await seed_default_control_records(settings)

    bus = VillageEventBus()
    q = bus.subscribe()
    started = asyncio.Event()
    cancelled = {"hit": False}

    async def slow_llm(_sys: str, _usr: str) -> str:
        started.set()
        try:
            await asyncio.sleep(10.0)
        except asyncio.CancelledError:
            cancelled["hit"] = True
            raise
        return '{"intents":[]}'

    director = SoulDirector(
        settings=settings,
        village_bus=bus,
        config=SoulDirectorConfig(mode="live", idle_cooldown_sec=5),
        llm_invoker=slow_llm,
    )

    try:
        task = asyncio.create_task(director.tick_once(trigger="ambient"))
        await asyncio.wait_for(started.wait(), timeout=2.0)

        # User sends a chat -> SoulDirector must cancel the in-flight LLM call immediately
        director.notify_chat_start()
        result = await asyncio.wait_for(task, timeout=2.0)
        assert result == []
        assert cancelled["hit"] is True

        # While chat is active, ticks are blocked
        assert await director.tick_once(trigger="ambient") == []

        # Immediately after chat ends, cooldown still blocks tick
        director.notify_chat_end()
        assert await director.tick_once(trigger="ambient") == []
    finally:
        bus.unsubscribe(q)
