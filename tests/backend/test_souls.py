"""Tests for decoupled Town Planner (soul-agent), read-only town_registry.json, and A2A isolation."""

from __future__ import annotations

from pathlib import Path

import pytest

from alberto.agents.bots.soul import (
    SoulPlannerService,
    read_town_registry_json,
    seed_builtin_soul_agent,
    write_town_registry_json,
)
from alberto.core.config import Settings
from alberto.core.db import migrate_control_databases
from alberto.hub.mesh import MeshHub, StarTopologyViolationError


@pytest.mark.asyncio
async def test_town_registry_and_soul_planner_isolation(tmp_path: Path) -> None:
    cfg = Settings(
        env="test",
        data_dir=tmp_path / "data",
        default_llm_endpoint_id="ep_test",
        default_llm_model="test-model",
    )
    await migrate_control_databases(cfg)

    # 1. Seeding writes read-only town_registry.json and registers soul-agent
    aid = await seed_builtin_soul_agent(cfg)
    assert aid == "soul-agent"
    reg_path = write_town_registry_json(cfg)
    assert reg_path.exists()
    reg = read_town_registry_json(cfg)
    assert reg["read_only"] is True
    assert "scout_town" in reg["visitable_venue_ids"]
    assert "town_planning_office" in reg["visitable_venue_ids"]

    # 2. Hard A2A isolation: Master cannot call soul-agent, soul-agent cannot call anyone
    hub = MeshHub(cfg)
    with pytest.raises(StarTopologyViolationError):
        await hub.ask_bot(
            target_agent_id="soul-agent",
            instruction="hello",
            caller_agent_id="master",
            caller_role="master",
        )
    with pytest.raises(StarTopologyViolationError):
        await hub.ask_bot(
            target_agent_id="memory-agent",
            instruction="hello",
            caller_agent_id="soul-agent",
            caller_role="specialist",
        )

    # 3. SoulPlannerService chat extracts fenced markdown draft cleanly
    async def _fake_llm(_sys: str, _usr: str) -> str:
        assert "scout_town" in _sys
        return (
            "Here is a draft for Home Sentry:\n"
            "```markdown\n"
            "---\n"
            "archetype: scout\n"
            "---\n"
            "Vigilant night-owl scout.\n"
            "```"
        )

    svc = SoulPlannerService(cfg, llm_invoker=_fake_llm)
    res = await svc.chat(
        message="Make Home Sentry a night owl",
        target_id="scout_home-sentry",
        target_name="Home Sentry",
        target_kind="scout",
    )
    assert res["suggested_content"] is not None
    assert "archetype: scout" in res["suggested_content"]


def test_known_venues_matches_town_registry_and_soul_director_prompt() -> None:
    from alberto.agents.bots.soul.town_registry import build_town_registry_payload
    from alberto.hub.soul_director import _SOUL_DIRECTOR_SYSTEM_PROMPT
    from alberto.models.soul import KNOWN_VENUES

    payload = build_town_registry_payload()
    visitable = set(payload["visitable_venue_ids"])
    assert set(KNOWN_VENUES) == visitable
    assert len(KNOWN_VENUES) == 25
    for venue in KNOWN_VENUES:
        assert venue in _SOUL_DIRECTOR_SYSTEM_PROMPT
