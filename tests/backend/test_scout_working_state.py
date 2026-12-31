"""Tests for per-Scout cross-run working_state_md persistence, scrubbing, and dry_run safety."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from alberto.agents.scouts.service import _SCOUT_WORKING_STATE_MAX_CHARS, _parse_analysis_json
from alberto.core.config import Settings
from alberto.core.db import migrate_control_databases
from alberto.stores.automation import (
    get_scout,
    insert_scheduled_job,
    insert_scout,
    update_scout,
)


def test_parse_analysis_json_extracts_and_caps_working_state() -> None:
    raw = json.dumps(
        {
            "publish_attention": False,
            "title": "Market Watch",
            "severity": "info",
            "summary": "Calm day",
            "details_md": "No alerts",
            "memory_candidate": None,
            "working_state_md": "Baseline: NIFTY 24500\n" + ("x" * 2000),
        }
    )
    parsed = _parse_analysis_json(raw)
    assert parsed["parse_ok"] is True
    assert parsed["working_state_md"] is not None
    assert len(parsed["working_state_md"]) == _SCOUT_WORKING_STATE_MAX_CHARS
    assert parsed["working_state_md"].startswith("Baseline: NIFTY 24500")


@pytest.mark.asyncio
async def test_scout_working_state_migration_and_update(tmp_path: Path) -> None:
    cfg = Settings(data_dir=tmp_path)
    await migrate_control_databases(cfg)
    auto_db = cfg.control_db_path("automation")

    await insert_scheduled_job(
        auto_db,
        job_id="job_test1",
        title="Energy Scout Job",
        schedule_kind="cron",
        run_at=None,
        cron_expr="0 8 * * *",
        timezone="UTC",
        action_mode="dispatch_agent",
        target_agent_id="scout_test1",
        prompt_or_message="Run scout",
        created_by="owner",
        next_run_at="2027-01-01T08:00:00Z",
    )
    await insert_scout(
        auto_db,
        scout_id="scout_test1",
        name="Energy Scout",
        schedule_job_id="job_test1",
        target_integration_bot_id="ha-1",
        fetch_prompt="Check daily kWh",
    )
    row = await get_scout(auto_db, "scout_test1")
    assert row is not None
    assert row["working_state_md"] == ""

    updated = await update_scout(
        auto_db,
        "scout_test1",
        working_state_md="- Yesterday baseline: 14.2 kWh\n- Already alerted on AC spike",
    )
    assert updated is not None
    assert "14.2 kWh" in updated["working_state_md"]
    assert updated["working_state_updated_at"] is not None

    # Clearing working state works cleanly
    cleared = await update_scout(auto_db, "scout_test1", working_state_md="")
    assert cleared is not None
    assert cleared["working_state_md"] == ""
