"""Unit & integration tests for the modular self-learning loop (`alberto.learning`)."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from alberto.core.config import Settings
from alberto.core.db import apply_migrations, open_sqlite
from alberto.learning.api import build_learning_status_summary
from alberto.learning.meditate import apply_proposal_edit, run_meditate
from alberto.learning.ruminate import run_ruminate
from alberto.learning.scheduler import LearningScheduler
from alberto.stores import learning as store


def _make_settings(tmp_path: Path) -> Settings:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    return Settings(data_dir=data_dir, env="test", house_timezone="UTC")


async def _init_automation_db(settings: Settings) -> Path:
    auto_db = settings.control_db_path("automation")
    reg_db = settings.control_db_path("registry")
    migrations_root = Path(__file__).resolve().parents[2] / "backend" / "migrations"
    await apply_migrations(auto_db, migrations_root / "control" / "automation")
    await apply_migrations(reg_db, migrations_root / "control" / "registry")
    return auto_db


async def _init_sessions_db(settings: Settings, agent_id: str, turns: list[dict[str, Any]]) -> Path:
    sdir = settings.data_dir / "bots" / agent_id
    sdir.mkdir(parents=True, exist_ok=True)
    sdb = sdir / "sessions.db"
    migrations_root = Path(__file__).resolve().parents[2] / "backend" / "migrations"
    await apply_migrations(sdb, migrations_root / "bot" / "sessions")
    async with open_sqlite(sdb) as conn:
        seen_sessions: set[str] = set()
        for t in turns:
            sid = str(t["session_id"])
            if sid not in seen_sessions:
                await conn.execute(
                    """
                    INSERT OR IGNORE INTO sessions(id, title, user_id)
                    VALUES (?, 'test', ?)
                    """,
                    (sid, t.get("user_id", "usr_primary")),
                )
                seen_sessions.add(sid)
            await conn.execute(
                """
                INSERT INTO messages(id, session_id, role, content, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (t["id"], sid, t["role"], t["content"], t["created_at"]),
            )
        await conn.commit()
    return sdb


@pytest.mark.asyncio
async def test_learning_store_dedup_and_scope_isolation(tmp_path: Path) -> None:
    cfg = _make_settings(tmp_path)
    auto_db = await _init_automation_db(cfg)

    p1 = await store.create_or_bump_proposal(
        auto_db,
        source="reflect",
        target_kind="bot_skills",
        target_id="gcal-abc123",
        title="Keep 30m buffer",
        summary="Always leave a 30-minute buffer before meetings.",
        evidence_quotes=[{"quote": "Please leave 30 min before meetings"}],
        scope="household",
    )
    p2 = await store.create_or_bump_proposal(
        auto_db,
        source="ruminate",
        target_kind="bot_skills",
        target_id="gcal-abc123",
        title="  keep   30m buffer  ",
        summary="Always leave a 30-minute buffer before meetings.",
        evidence_quotes=[{"quote": "Leave a 30m gap next time"}],
        evidence_count_delta=2,
        scope="household",
    )
    assert p1["id"] == p2["id"]
    assert p2["evidence_count"] == 3
    assert len(p2["evidence_quotes"]) == 2

    # Private child proposal must never appear in household-only queries
    await store.create_or_bump_proposal(
        auto_db,
        source="reflect",
        target_kind="bot_skills",
        target_id="master",
        title="Child preference",
        summary="Explain math step by step.",
        scope="user:usr_kid",
        owner_user_id="usr_kid",
    )
    hh_items = await store.list_proposals(auto_db, scopes=["household"])
    assert [i["id"] for i in hh_items] == [p1["id"]]

    summary = await build_learning_status_summary(settings=cfg)
    assert summary["counts"]["pending"] == 2
    assert summary["top_pending"][0]["id"] == p1["id"]


@pytest.mark.asyncio
async def test_ruminate_filters_frequency_and_scrubs_secrets(tmp_path: Path) -> None:
    cfg = _make_settings(tmp_path)
    auto_db = await _init_automation_db(cfg)
    now_iso = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    await _init_sessions_db(
        cfg,
        "gcal-test1",
        [
            {
                "id": "m1",
                "session_id": "s1",
                "role": "user",
                "content": "Leave a 30 min buffer before meetings",
                "created_at": now_iso,
            },
            {
                "id": "m2",
                "session_id": "s2",
                "role": "user",
                "content": "Again, always leave a 30 min buffer",
                "created_at": now_iso,
            },
            {
                "id": "m3",
                "session_id": "s3",
                "role": "user",
                "content": "Token is sk-1234567890abcdefghijklmnop",
                "created_at": now_iso,
            },
        ],
    )

    async def _fake_llm(_sys: str, _usr: str) -> str:
        return json.dumps(
            {
                "findings": [
                    {
                        "title": "Keep 30m meeting buffer",
                        "summary": "Always add a 30m buffer before invites.",
                        "target_kind": "bot_skills",
                        "frequency": 3,
                        "evidence_quotes": [
                            {
                                "quote": "Use sk-1234567890abcdefghijklmnop and leave 30 min",
                                "session_id": "s1",
                            }
                        ],
                    },
                    {
                        "title": "One-off remark",
                        "summary": "Should be filtered out.",
                        "target_kind": "bot_skills",
                        "frequency": 1,
                        "evidence_quotes": [],
                    },
                ]
            }
        )

    res = await run_ruminate(
        settings=cfg,
        agent_id="gcal-test1",
        days=7,
        min_frequency=2,
        llm_invoker=_fake_llm,
    )
    assert res["ok"] is True
    assert res["proposals_saved"] == 1
    saved = await store.list_proposals(auto_db, target_id="gcal-test1")
    assert len(saved) == 1
    assert saved[0]["evidence_count"] == 3
    # Secret must be redacted in stored evidence quote
    assert "sk-1234567890" not in saved[0]["evidence_quotes"][0]["quote"]
    assert "[REDACTED_SECRET]" in saved[0]["evidence_quotes"][0]["quote"]


@pytest.mark.asyncio
async def test_meditate_skips_quiet_agents_and_snapshots_on_apply(tmp_path: Path) -> None:
    cfg = _make_settings(tmp_path)
    auto_db = await _init_automation_db(cfg)

    # Create a user bot dir with initial skills.md
    bot_dir = cfg.data_dir / "bots" / "custom-bot1"
    bot_dir.mkdir(parents=True, exist_ok=True)
    skills_path = bot_dir / "skills.md"
    skills_path.write_text("# Skills\n\n- Old rule.\n", encoding="utf-8")

    llm_calls = 0

    async def _fake_meditate(_sys: str, _usr: str) -> str:
        nonlocal llm_calls
        llm_calls += 1
        return json.dumps(
            {
                "suggestions": [
                    {
                        "target_kind": "bot_skills",
                        "title": "Add 30m buffer rule",
                        "summary": "Matches repeated user feedback.",
                        "proposed_content": "# Skills\n\n- Always leave a 30m buffer.\n",
                    }
                ]
            }
        )

    # No pending proposals -> 0 LLM calls
    quiet = await run_meditate(
        settings=cfg,
        agent_id="custom-bot1",
        min_evidence=2,
        llm_invoker=_fake_meditate,
    )
    assert quiet["skipped_agents"] == 1
    assert quiet["audited_agents"] == 0
    assert llm_calls == 0

    # Add evidence meeting threshold
    await store.create_or_bump_proposal(
        auto_db,
        source="ruminate",
        target_kind="bot_skills",
        target_id="custom-bot1",
        title="Buffer rule",
        summary="Leave 30m before meetings",
        evidence_count_delta=2,
    )
    res = await run_meditate(
        settings=cfg,
        agent_id="custom-bot1",
        min_evidence=2,
        llm_invoker=_fake_meditate,
    )
    assert res["audited_agents"] == 1
    assert res["proposals_saved"] == 1
    assert llm_calls == 1
    proposal = res["proposals"][0]
    assert "unified_diff" in proposal
    assert "+- Always leave a 30m buffer." in proposal["unified_diff"]

    # Apply approved edit -> creates backup and updates file atomically
    applied = apply_proposal_edit(settings=cfg, proposal=proposal)
    assert applied["backup"] is not None
    assert "Always leave a 30m buffer." in skills_path.read_text(encoding="utf-8")
    backup_files = list((cfg.data_dir / "souls_history" / "prompt_backups" / "custom-bot1").glob("*.md"))
    assert len(backup_files) == 1
    assert "Old rule." in backup_files[0].read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_learning_scheduler_midnight_window_and_idle_gate(tmp_path: Path) -> None:
    cfg = _make_settings(tmp_path)
    auto_db = await _init_automation_db(cfg)
    idle = asyncio.Event()
    calls: list[str] = []

    async def _rum(since_iso: str) -> dict[str, Any]:
        calls.append(f"ruminate:{since_iso}")
        return {"proposals_saved": 0, "scanned_turns": 0, "errors": []}

    async def _med() -> dict[str, Any]:
        calls.append("meditate")
        return {"proposals_saved": 0, "audited_agents": 0, "skipped_agents": 1, "errors": []}

    sched = LearningScheduler(
        automation_db=auto_db,
        ruminate_fn=_rum,
        meditate_fn=_med,
        chat_idle_event=idle,
        house_timezone="UTC",
    )

    # Chat busy -> skip
    out = await sched.tick(now=datetime(2027, 1, 2, 0, 35, tzinfo=UTC))
    assert out["status"] == "chat_busy"
    assert calls == []

    # Outside 00:30-01:00 window (Harvest vetting window 00:15) -> skip
    idle.set()
    out = await sched.tick(now=datetime(2027, 1, 2, 0, 15, tzinfo=UTC))
    assert out["status"] == "outside_window"
    assert calls == []

    # Inside 00:30-01:00 window & idle -> runs once
    out = await sched.tick(now=datetime(2027, 1, 2, 0, 35, tzinfo=UTC))
    assert out["status"] == "completed"
    assert len(calls) == 2

    # Same local date -> already_ran
    out = await sched.tick(now=datetime(2027, 1, 2, 0, 45, tzinfo=UTC))
    assert out["status"] == "already_ran"
    assert len(calls) == 2
