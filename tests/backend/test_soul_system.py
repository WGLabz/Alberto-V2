"""Tests for soul.md parsing, file management, and idle-guarded SoulDirector."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from alberto.api.v1.village_ws import VillageEventBus
from alberto.core.bot_files import (
    OOB_AGENT_DIRS,
    append_bot_journal_entry,
    read_bot_journal,
    read_bot_prompt_files,
    read_bot_soul,
    write_bot_prompt_files,
)
from alberto.core.config import Settings
from alberto.core.db import migrate_control_databases
from alberto.hub import create_hub_app, seed_default_control_records
from alberto.hub.soul_director import SoulDirector
from alberto.models.soul import (
    SoulDirectorConfig,
    format_soul_prompt_block,
    parse_soul_md,
)
from alberto.stores.worker import UsageLedger
from alberto.worker.usage import AsyncUsageCallback


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        env="test",
        data_dir=tmp_path / "data",
        master_encryption_key="a" * 64,
        auth_username="owner",
        auth_password="test-password-123",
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
        '---\narchetype: night-hacker\naccent_color: "#EC4899"\n'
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
    # Pin non-night phase so early_bird `master` is awake regardless of wall-clock cycle
    director.update_city_clock(phase="dusk", season="summer")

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


def test_bot_journal_read_append_cap_and_traversal_block(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    assert read_bot_journal("master", settings=settings) == []

    # Appends must live in runtime data_dir/bots/master/journal.md, never in source tree
    for i in range(5):
        entries = append_bot_journal_entry(
            "master",
            f"[12:0{i} · calm · bistro] Note {i}",
            settings=settings,
            max_entries=3,
        )
    assert len(entries) == 3
    assert entries == [
        "- [12:02 · calm · bistro] Note 2",
        "- [12:03 · calm · bistro] Note 3",
        "- [12:04 · calm · bistro] Note 4",
    ]
    assert (settings.data_dir / "bots" / "master" / "journal.md").exists()
    assert not (OOB_AGENT_DIRS["master"] / "journal.md").exists()

    with pytest.raises(ValueError):
        read_bot_journal("../escape", settings=settings)


@pytest.mark.asyncio
async def test_journal_endpoint_and_memory_graph_forward(tmp_path: Path) -> None:
    import httpx

    settings = _make_settings(tmp_path)
    append_bot_journal_entry(
        "master", "[14:00 · curious · zoo] Watching giraffes.", settings=settings
    )

    app = create_hub_app(settings=settings)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as cli:
            login = await cli.post(
                "/api/v1/auth/login",
                json={"username": "owner", "password": "test-password-123"},
            )
            assert login.status_code == 200
            token = login.json()["access_token"]
            headers = {"Authorization": f"Bearer {token}"}

            resp = await cli.get("/api/v1/agents/master/journal", headers=headers)
            assert resp.status_code == 200
            data = resp.json()
            assert data["agent_id"] == "master"
            assert any("Watching giraffes." in e for e in data["entries"])

            bad = await cli.get("/api/v1/agents/bad!id/journal", headers=headers)
            assert bad.status_code == 422

        # Verify AgentEventBus memory.graph_updated forwards to VillageEventBus
        vbus = app.state.village_bus
        ebus = app.state.event_bus
        q = vbus.subscribe()
        try:
            ebus.publish(
                "memory.graph_updated",
                publisher_id="graph-minion",
                payload={"entities": 3, "relations": 2},
            )
            ev = await asyncio.wait_for(q.get(), timeout=2.0)
            assert ev["type"] == "memory.graph_updated"
            assert ev["data"] == {"entities": 3, "relations": 2}
        finally:
            vbus.unsubscribe(q)


@pytest.mark.asyncio
async def test_usage_callback_accumulates_turn_totals(tmp_path: Path) -> None:
    from uuid import uuid4

    from langchain_core.messages import AIMessage
    from langchain_core.outputs import ChatGeneration, LLMResult

    from alberto.core.db import open_sqlite

    db_path = tmp_path / "sessions.db"
    async with open_sqlite(db_path) as conn:
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS usage_ledger (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                message_id TEXT,
                llm_endpoint_id TEXT NOT NULL,
                model_name TEXT NOT NULL,
                input_tokens INTEGER NOT NULL,
                output_tokens INTEGER NOT NULL,
                total_tokens INTEGER NOT NULL,
                ttft_ms INTEGER,
                tokens_per_sec REAL,
                duration_ms INTEGER NOT NULL,
                estimated_cost_usd REAL,
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            )
            """
        )
        await conn.commit()

    cb = AsyncUsageCallback(
        ledger=UsageLedger(db_path),
        session_id="sess_1",
        llm_endpoint_id="omlx",
        provider_type="openai_compatible",
        model_name="qwen3",
    )

    for inp, out in ((100, 25), (140, 35)):
        rid = uuid4()
        await cb.on_chat_model_start({}, [[]], run_id=rid)
        await cb.on_llm_new_token("hi", run_id=rid)
        msg = AIMessage(
            content="hi",
            usage_metadata={"input_tokens": inp, "output_tokens": out, "total_tokens": inp + out},
        )
        await cb.on_llm_end(LLMResult(generations=[[ChatGeneration(message=msg)]]), run_id=rid)

    assert cb.turn_totals["prompt_tokens"] == 240
    assert cb.turn_totals["completion_tokens"] == 60
    assert cb.turn_totals["total_tokens"] == 300
    assert cb.turn_totals["llm_calls"] == 2
    assert cb.turn_totals["ttft_ms"] is not None


def test_all_shipped_soul_md_templates_have_valid_enums_and_venues() -> None:
    import re

    import yaml

    from alberto.models.soul import KNOWN_VENUES, parse_soul_md

    agents_root = Path(__file__).resolve().parents[2] / "backend" / "src" / "alberto" / "agents"
    soul_files = sorted(agents_root.rglob("soul.md"))
    assert len(soul_files) >= 13

    allowed = {
        "chronotype": {"early_bird", "day_walker", "night_owl"},
        "commute_mode": {"walk", "bike", "scooter", "car"},
        "home_style": {"cyber_townhouse", "neon_loft", "archivist_cottage", "minimal_pod"},
        "accessory": {"none", "monocle", "visor", "shades", "glasses", "headphones", "antenna"},
    }
    for sf in soul_files:
        raw = sf.read_text(encoding="utf-8")
        m = re.match(r"^\s*---\s*\r?\n(.*?)\r?\n---", raw, re.DOTALL)
        assert m is not None, f"{sf} missing YAML frontmatter"
        fm = yaml.safe_load(m.group(1))
        assert isinstance(fm, dict), f"{sf} frontmatter must be a mapping"
        for field, valid_set in allowed.items():
            if field in fm and fm[field] is not None:
                assert fm[field] in valid_set, f"{sf}: invalid {field}={fm[field]!r}"
        for venue in fm.get("favorite_venues") or []:
            assert str(venue).lower() in KNOWN_VENUES, f"{sf}: unknown venue {venue!r}"
        parsed = parse_soul_md(raw)
        assert parsed.traits.archetype == fm.get("archetype")


def test_parse_soul_md_coerces_single_bad_enum_without_wiping_valid_fields() -> None:
    from alberto.models.soul import parse_soul_md

    raw = (
        "---\n"
        "archetype: navigator\n"
        'accent_color: "#8B5CF6"\n'
        "chronotype: night_owl\n"
        "commute_mode: hoverboard\n"
        "home_style: neon_loft\n"
        "accessory: magic_wand\n"
        "favorite_venues: [zoo, nonexistent_spot, bistro]\n"
        "idle_quips:\n"
        '  - "Keeping the routes crisp."\n'
        "---\n"
        "# Navigator\n"
    )
    doc = parse_soul_md(raw)
    assert doc.traits.archetype == "navigator"
    assert doc.traits.accent_color == "#8B5CF6"
    assert doc.traits.chronotype == "night_owl"
    assert doc.traits.home_style == "neon_loft"
    assert doc.traits.commute_mode == "walk"  # coerced fallback
    assert doc.traits.accessory == "none"  # coerced fallback
    assert doc.traits.favorite_venues == ["zoo", "bistro"]
    assert doc.traits.idle_quips == ["Keeping the routes crisp."]


def test_soul_director_client_clock_sync(tmp_path: Path) -> None:
    from alberto.api.v1.village_ws import VillageEventBus
    from alberto.core.config import Settings
    from alberto.hub.soul_director import SoulDirector

    director = SoulDirector(
        settings=Settings(data_dir=tmp_path / "data", backup_dir=tmp_path / "backups"),
        village_bus=VillageEventBus(),
    )
    director.update_city_clock(phase="night", season="winter")
    assert director._resolve_city_phase_and_season() == ("night", "winter")

    director.update_city_clock(phase="day", season="summer")
    assert director._resolve_city_phase_and_season() == ("day", "summer")

