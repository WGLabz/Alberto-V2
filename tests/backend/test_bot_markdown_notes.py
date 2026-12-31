"""Tests for Hub-managed per-bot Markdown notes, compaction offload, and scoping."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from alberto.agents.bots.memory.markdown import MarkdownManager
from alberto.agents.bots.memory.reconciler import MarkdownReconciler
from alberto.agents.bots.memory.scopes import agent_private_scope, scopes_for_user
from alberto.agents.bots.memory.embeddings import LocalHashEmbeddingProvider
from alberto.agents.bots.memory.vector import VectorRepository
from alberto.core.config import Settings
from alberto.hub.bot_notes import (
    MAX_BOT_NOTE_CHARS,
    BotNotesService,
    is_bot_notes_eligible,
    update_heading_section,
)


def test_eligibility_rules() -> None:
    assert is_bot_notes_eligible("browser-agent") is True
    assert is_bot_notes_eligible("home-assistant-a1b2c3") is True
    assert is_bot_notes_eligible("gmail-9f0e1d") is True
    assert is_bot_notes_eligible("master") is False
    assert is_bot_notes_eligible("memory-agent") is False
    assert is_bot_notes_eligible("admin-agent") is False
    assert is_bot_notes_eligible("soul-agent") is False
    assert is_bot_notes_eligible("compaction-minion") is False
    assert is_bot_notes_eligible("scout_123") is False


def test_update_heading_section_preserves_other_sections() -> None:
    body = "## Devices\n\n- study_light\n\n## Quirks\n\n- slow sensor\n"
    updated = update_heading_section(
        body, heading="Devices", content="- bedroom_ac", mode="append"
    )
    assert "- study_light" in updated
    assert "- bedroom_ac" in updated
    assert "## Quirks" in updated
    assert "- slow sensor" in updated

    replaced = update_heading_section(
        updated, heading="Devices", content="- office_lamp", mode="replace_section"
    )
    assert "- office_lamp" in replaced
    assert "- study_light" not in replaced
    assert "## Quirks" in replaced
    assert "- slow sensor" in replaced


@pytest.mark.asyncio
async def test_bot_notes_write_read_delete_and_concurrency(tmp_path: Path) -> None:
    cfg = Settings(data_dir=tmp_path)
    md = MarkdownManager(tmp_path / "memory" / "markdown")
    vec = VectorRepository.from_settings(LocalHashEmbeddingProvider(), settings=cfg)
    events: list[tuple[str, dict]] = []
    svc = BotNotesService(
        markdown=md,
        vector=vec,
        on_event=lambda t, d: events.append((t, d)),
    )

    # Concurrent appends to same bot must not clobber each other
    await asyncio.gather(
        svc.write_note("ha-111", heading="Aliases", content="- bedroom AC = climate.master_ac"),
        svc.write_note("ha-111", heading="Quirks", content="- ignore sensor.garage_temp"),
    )

    ctx = await svc.build_prompt_context("ha-111", "turn on bedroom AC")
    assert ctx is not None
    assert ctx.startswith("[Bot Notes]")
    assert "climate.master_ac" in ctx
    assert "sensor.garage_temp" in ctx
    assert any(ev[0] == "memory.updated" for ev in events)

    # Excluded from general household scopes
    owner_scopes = scopes_for_user("owner", "usr_primary")
    assert agent_private_scope("ha-111") not in owner_scopes

    # Overflow cap enforcement (>32k)
    res_big = await svc.write_note("ha-111", heading="Huge", content="x" * (MAX_BOT_NOTE_CHARS + 50))
    assert res_big["status"] == "overflow"

    # Delete cleans up file + emits memory.updated
    deleted = await svc.delete_note("ha-111")
    assert deleted is True
    assert await svc.build_prompt_context("ha-111", "bedroom AC") is None
    assert any(ev[1].get("kind") == "bot_notes_deleted" for ev in events)


@pytest.mark.asyncio
async def test_bot_notes_compaction_and_selective_offload(tmp_path: Path) -> None:
    md = MarkdownManager(tmp_path / "memory" / "markdown")
    offloaded: list[tuple[str, str]] = []

    async def _fake_compactor(sys_p: str, usr_p: str) -> str:
        return json.dumps(
            {
                "compacted_md": "## Aliases\n\n- bedroom AC = climate.master_ac\n",
                "household_memory_candidates": ["Owner switched ISP to Airtel Fiber in Dec 2026"],
            }
        )

    svc = BotNotesService(
        markdown=md,
        compact_invoker=_fake_compactor,
        on_memory_candidate=lambda aid, txt: offloaded.append((aid, txt)),
    )
    await svc.write_note("gmail-abc", heading="Notes", content="- raw note\n" * 50)
    res = await svc.compact_note("gmail-abc")
    assert res["status"] == "compacted"
    assert res["offloaded_candidates"] == 1
    assert offloaded == [("gmail-abc", "Owner switched ISP to Airtel Fiber in Dec 2026")]

    # Verify AgentEventBus ACL allows Hub to publish bot.memory_candidate
    from alberto.hub.event_bus import AgentEventBus

    bus = AgentEventBus()
    ev = bus.publish(
        "bot.memory_candidate",
        publisher_id="hub",
        payload={"agent_id": "gmail-abc", "text": offloaded[0][1]},
    )
    assert ev.topic == "bot.memory_candidate"


@pytest.mark.asyncio
async def test_reconciler_preserves_agent_private_scope(tmp_path: Path) -> None:
    from alberto.agents.bots.memory.ops_db import migrate_memory_ops

    cfg = Settings(data_dir=tmp_path)
    await migrate_memory_ops(cfg)
    md = MarkdownManager(tmp_path / "memory" / "markdown")
    vec = VectorRepository.from_settings(LocalHashEmbeddingProvider(), settings=cfg)
    doc = md.write_document(
        rel_path="agents/ha-111/notes.md",
        title="HA Notes",
        scope="agent_private",
        owner_id="ha-111",
        body="## Aliases\n\n- office light = light.study_main\n",
    )
    reconciler = MarkdownReconciler(settings=cfg, markdown=md, vector=vec)
    out = await reconciler.reconcile_file("agents/ha-111/notes.md")
    assert out["status"] == "synced"
    reloaded = md.read_document("agents/ha-111/notes.md")
    assert reloaded is not None
    assert reloaded.scope == "agent_private"
    assert reloaded.owner_id == "ha-111"
    assert reloaded.doc_id == doc.doc_id


@pytest.mark.asyncio
async def test_post_delegation_observer_captures_operational_mappings(tmp_path: Path) -> None:
    md = MarkdownManager(tmp_path / "memory" / "markdown")

    async def _fake_observer(_sys: str, usr: str) -> str:
        reply_part = usr.split("Bot Reply:\n", 1)[-1]
        if "media_player.swtv_24ae_4k_nf" in reply_part and "switch.hall_tv" in reply_part:
            return json.dumps(
                {
                    "save": True,
                    "heading": "Device Aliases",
                    "content": "- Hall TV -> media_player.swtv_24ae_4k_nf (paired with switch.hall_tv)",
                }
            )
        return json.dumps({"save": False, "heading": "", "content": ""})

    svc = BotNotesService(markdown=md, compact_invoker=_fake_observer)

    # Captures reusable device/switch pairing automatically
    res = await svc.observe_delegation(
        "ha-123",
        "Check the hall TV status",
        "Hall TV (media_player.swtv_24ae_4k_nf) is unavailable; associated switch.hall_tv is off.",
    )
    assert res["status"] == "saved"
    ctx = await svc.build_prompt_context("ha-123", "hall TV")
    assert ctx is not None
    assert "media_player.swtv_24ae_4k_nf" in ctx
    assert "switch.hall_tv" in ctx

    # Skips transient-only replies
    res_skip = await svc.observe_delegation(
        "ha-123",
        "What is the weather?",
        "It is currently 26 degrees and sunny outside right now.",
    )
    assert res_skip["status"] == "skipped"
