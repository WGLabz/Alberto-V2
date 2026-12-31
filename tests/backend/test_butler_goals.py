"""Tests for Master Butler persistent Goals ledger, role isolation, tool routing, and 24h nudge."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from alberto.agents.butler.master_graph import build_master_graph
from alberto.core.config import Settings
from alberto.core.db import migrate_control_databases
from alberto.models.domain.worker import CandidateAgentMeta
from alberto.stores.automation import (
    delete_goal,
    insert_goal,
    list_due_goals_for_reminder,
    list_goals,
    mark_goal_reminded,
    update_goal,
)


@pytest.mark.asyncio
async def test_goals_crud_role_isolation_and_reminder_guard(tmp_path: Path) -> None:
    cfg = Settings(data_dir=tmp_path)
    await migrate_control_databases(cfg)
    auto_db = cfg.control_db_path("automation")

    # Adult shared goal + child private goal
    g_adult = await insert_goal(
        auto_db,
        goal_id="gol_adult1",
        user_id="usr_primary",
        visibility="shared",
        title="Plan Goa Trip",
        checklist_json=json.dumps([{"id": "c1", "text": "Book flights", "done": False}]),
        target_date="2027-01-02",
    )
    await insert_goal(
        auto_db,
        goal_id="gol_child1",
        user_id="usr_kid",
        visibility="private",
        title="Science Fair Project",
        target_date="2027-01-10",
    )

    # Child sees ONLY their own goal; adult sees shared + own
    kid_goals = await list_goals(auto_db, user_id="usr_kid", role="child")
    assert [g["id"] for g in kid_goals] == ["gol_child1"]

    adult_goals = await list_goals(auto_db, user_id="usr_adult2", role="adult")
    assert [g["id"] for g in adult_goals] == ["gol_adult1"]

    # 24h due reminder fires once then stops after mark_goal_reminded
    due = await list_due_goals_for_reminder(
        auto_db, now_iso="2027-01-01T10:00:00Z", horizon_iso="2027-01-02"
    )
    assert [g["id"] for g in due] == [g_adult["id"]]

    await mark_goal_reminded(auto_db, g_adult["id"], reminded_at="2027-01-01T10:00:00Z")
    due_after = await list_due_goals_for_reminder(
        auto_db, now_iso="2027-01-01T11:00:00Z", horizon_iso="2027-01-02"
    )
    assert due_after == []

    # Update & delete
    updated = await update_goal(auto_db, g_adult["id"], status="completed")
    assert updated is not None and updated["status"] == "completed"
    assert await delete_goal(auto_db, g_adult["id"]) is True


@pytest.mark.asyncio
async def test_master_graph_invokes_manage_goals_and_injects_summary() -> None:
    captured_systems: list[str] = []

    class _FakeModel:
        def bind_tools(self, _tools: Any) -> _FakeModel:
            return self

        async def ainvoke(self, messages: list[Any]) -> AIMessage:
            captured_systems.append(str(messages[0].content))
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "tc_1",
                        "name": "manage_goals",
                        "args": {"action": "create", "title": "Goa Trip"},
                    }
                ],
            )

    async def _discover() -> list[CandidateAgentMeta]:
        return []

    async def _ask(_aid: str, _instr: str) -> str:
        raise AssertionError("Should not delegate to specialist when managing goals")

    called: list[dict[str, Any]] = []

    async def _manage(args: dict[str, Any]) -> str:
        called.append(args)
        return "Created goal **Goa Trip** (`gol_1`)."

    async def _list_active() -> list[dict[str, Any]]:
        return [{"id": "gol_0", "title": "Home Solar", "done_count": 1, "total_count": 3, "target_date": "2027-02-01"}]

    graph = build_master_graph(
        model=_FakeModel(),  # type: ignore[arg-type]
        discover_agents=_discover,
        ask_bot=_ask,
        manage_goals=_manage,
        list_active_goals=_list_active,
    )
    out = await graph.ainvoke({"messages": [HumanMessage(content="Track my Goa Trip goal")]})
    assert called == [{"action": "create", "title": "Goa Trip"}]
    assert "[Active Goals] gol_0: Home Solar (1/3, due 2027-02-01)" in captured_systems[0]
    assert "Created goal **Goa Trip**" in str(out["messages"][-1].content)
