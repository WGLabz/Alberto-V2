"""Unit tests for Master prompt hardening, Gemma 12B tool-call recovery, and ADR-014."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from alberto.agents.butler.master_graph import (
    MASTER_LAYER1_PROMPT,
    MASTER_SYNTHESIS_PROMPT,
    _parse_gemma_master_tool_calls,
    _split_turn_context,
    build_master_graph,
)
from alberto.models.domain.worker import CandidateAgentMeta
from alberto.worker.server import _ToolCallTagFilter
from langchain_core.messages import AIMessage, HumanMessage


def test_master_prompts_unified_identity_and_required_routing_terms() -> None:
    assert "Alberto" in MASTER_LAYER1_PROMPT
    assert "Alberto" in MASTER_SYNTHESIS_PROMPT
    assert "admin-agent" in MASTER_LAYER1_PROMPT
    assert "memory-agent" in MASTER_LAYER1_PROMPT


def test_split_turn_context() -> None:
    raw = (
        "[Current date/time: Fri 2027-01-01]\n"
        "[Relevant Memory Context]\n- Fact A\n\n"
        "[Speaker: Owner (user_id=usr_primary, role=owner)]\n\n"
        "[User Message]\nWhat is my weather today?"
    )
    ctx, clean = _split_turn_context(raw)
    assert "[Relevant Memory Context]" in ctx
    assert clean == "What is my weather today?"
    assert _split_turn_context("plain text") == ("", "plain text")


def test_parse_gemma_master_tool_calls_nested_and_flat() -> None:
    nested = (
        'Thinking briefly '
        '<|tool_call>call:delegate_to_specialists{'
        'subtasks:[{agent_id:<|"|>calendar-bot<|"|>,instruction:<|"|>check today<|"|>},'
        '{agent_id:"mail-bot",instruction:"unread count"}]}<tool_call|>'
    )
    calls, cleaned = _parse_gemma_master_tool_calls(nested)
    assert cleaned == "Thinking briefly"
    assert len(calls) == 1
    assert calls[0]["name"] == "delegate_to_specialists"
    assert calls[0]["args"]["subtasks"] == [
        {"agent_id": "calendar-bot", "instruction": "check today"},
        {"agent_id": "mail-bot", "instruction": "unread count"},
    ]

    flat = '<|tool_call>call:manage_goals{action:"create",title:"Goa Trip",done:false}<tool_call|>'
    calls_flat, cleaned_flat = _parse_gemma_master_tool_calls(flat)
    assert cleaned_flat == ""
    assert calls_flat[0]["name"] == "manage_goals"
    assert calls_flat[0]["args"] == {"action": "create", "title": "Goa Trip", "done": False}


def test_tool_call_tag_filter_split_chunks() -> None:
    flt = _ToolCallTagFilter()
    chunks = ["Hello ", "<", "|tool", "_call>call:foo{a:1}<tool_", "call|>", " world!"]
    emitted = "".join(flt.feed(c) for c in chunks) + flt.flush()
    assert emitted == "Hello  world!"
    assert "<|tool_call>" not in emitted


@pytest.mark.asyncio
async def test_master_graph_recovers_raw_gemma_delegation() -> None:
    roster = [
        CandidateAgentMeta(
            agent_id="calendar-bot", name="Calendar", category="calendar", status="online"
        )
    ]
    called: list[tuple[str, str]] = []

    class _RawGemmaModel:
        def bind_tools(self, _tools: Any) -> _RawGemmaModel:
            return self

        async def ainvoke(self, _messages: list[Any]) -> AIMessage:
            return AIMessage(
                content=(
                    '<|tool_call>call:delegate_to_specialists{'
                    'subtasks:[{agent_id:"calendar-bot",instruction:"events today"}]}<tool_call|>'
                )
            )

    async def _discover() -> list[CandidateAgentMeta]:
        return roster

    async def _ask(agent_id: str, instruction: str) -> str:
        called.append((agent_id, instruction))
        return "2 meetings today."

    graph = build_master_graph(
        model=_RawGemmaModel(),  # type: ignore[arg-type]
        discover_agents=_discover,
        ask_bot=_ask,
    )
    out = await graph.ainvoke({"messages": [HumanMessage(content="Any meetings?")]})
    assert called == [("calendar-bot", "events today")]
    assert out["messages"][-1].content == "2 meetings today."


@pytest.mark.asyncio
async def test_master_graph_partial_offline_and_clean_synthesis_user_text() -> None:
    roster = [
        CandidateAgentMeta(agent_id="cal-bot", name="Calendar", category="calendar", status="online"),
        CandidateAgentMeta(agent_id="mail-bot", name="Mail", category="email", status="offline"),
    ]
    synth_prompts: list[str] = []

    class _PartialModel:
        def bind_tools(self, _tools: Any) -> _PartialModel:
            return self

        async def ainvoke(self, messages: list[Any]) -> AIMessage:
            if len(messages) == 2 and "Specialist responses:" in str(messages[1].content):
                synth_prompts.append(str(messages[1].content))
                return AIMessage(content="Calendar has 1 event; Mail is offline.")
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "tc_1",
                        "name": "delegate_to_specialists",
                        "args": {
                            "subtasks": [
                                {"agent_id": "cal-bot", "instruction": "today"},
                                {"agent_id": "mail-bot", "instruction": "inbox"},
                            ]
                        },
                    }
                ],
            )

    async def _discover() -> list[CandidateAgentMeta]:
        return roster

    async def _ask(agent_id: str, _instruction: str) -> str:
        return "1 event at 3pm"

    graph = build_master_graph(
        model=_PartialModel(),  # type: ignore[arg-type]
        discover_agents=_discover,
        ask_bot=_ask,
    )
    wrapped_msg = (
        "[Current date/time: Friday, 2027-01-01]\n"
        "[Relevant Memory Context]\n- secret context\n\n"
        "[User Message]\nCheck calendar and mail"
    )
    out = await graph.ainvoke({"messages": [HumanMessage(content=wrapped_msg)]})
    assert "Mail is offline" in str(out["messages"][-1].content)
    assert len(synth_prompts) == 1
    assert "Check calendar and mail" in synth_prompts[0]
    assert "[Relevant Memory Context]" not in synth_prompts[0]
    assert "mail-bot is offline" in synth_prompts[0]


@pytest.mark.asyncio
async def test_master_graph_all_offline_skips_synthesis_llm() -> None:
    roster = [
        CandidateAgentMeta(agent_id="cal-bot", name="Calendar", category="calendar", status="offline"),
        CandidateAgentMeta(agent_id="mail-bot", name="Mail", category="email", status="offline"),
    ]
    calls = 0

    class _AllOfflineModel:
        def bind_tools(self, _tools: Any) -> _AllOfflineModel:
            return self

        async def ainvoke(self, messages: list[Any]) -> AIMessage:
            nonlocal calls
            calls += 1
            if calls > 1:
                raise AssertionError("Synthesis LLM should not be called when 0 bots succeeded")
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "tc_1",
                        "name": "delegate_to_specialists",
                        "args": {
                            "subtasks": [
                                {"agent_id": "cal-bot", "instruction": "today"},
                                {"agent_id": "mail-bot", "instruction": "inbox"},
                            ]
                        },
                    }
                ],
            )

    async def _discover() -> list[CandidateAgentMeta]:
        return roster

    async def _ask(_aid: str, _instr: str) -> str:
        raise AssertionError("ask_bot must not be called for offline specialists")

    graph = build_master_graph(
        model=_AllOfflineModel(),  # type: ignore[arg-type]
        discover_agents=_discover,
        ask_bot=_ask,
    )
    out = await graph.ainvoke({"messages": [HumanMessage(content="Check both")]})
    text = str(out["messages"][-1].content).lower()
    assert calls == 1
    assert "cal-bot" in text and "mail-bot" in text and "offline" in text


@pytest.mark.asyncio
async def test_master_graph_simultaneous_goals_and_delegation() -> None:
    roster = [
        CandidateAgentMeta(agent_id="cal-bot", name="Calendar", category="calendar", status="online")
    ]
    goal_calls: list[dict[str, Any]] = []
    synth_blobs: list[str] = []

    class _DualToolModel:
        def bind_tools(self, _tools: Any) -> _DualToolModel:
            return self

        async def ainvoke(self, messages: list[Any]) -> AIMessage:
            if len(messages) == 2 and "Specialist responses:" in str(messages[1].content):
                synth_blobs.append(str(messages[1].content))
                return AIMessage(content="Created goal and checked calendar.")
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "tc_goal",
                        "name": "manage_goals",
                        "args": {"action": "create", "title": "Goa Trip"},
                    },
                    {
                        "id": "tc_del",
                        "name": "delegate_to_specialists",
                        "args": {"subtasks": [{"agent_id": "cal-bot", "instruction": "free days"}]},
                    },
                ],
            )

    async def _discover() -> list[CandidateAgentMeta]:
        return roster

    async def _ask(_aid: str, _instr: str) -> str:
        return "Friday is free."

    async def _manage(args: dict[str, Any]) -> str:
        goal_calls.append(args)
        return "Created goal Goa Trip."

    graph = build_master_graph(
        model=_DualToolModel(),  # type: ignore[arg-type]
        discover_agents=_discover,
        ask_bot=_ask,
        manage_goals=_manage,
    )
    out = await graph.ainvoke({"messages": [HumanMessage(content="Track Goa Trip and check dates")]})
    assert goal_calls == [{"action": "create", "title": "Goa Trip"}]
    assert len(synth_blobs) == 1
    assert "Created goal Goa Trip." in synth_blobs[0]
    assert "Friday is free." in synth_blobs[0]
    assert "Created goal and checked calendar." == out["messages"][-1].content


@pytest.mark.asyncio
async def test_master_graph_invalid_tool_call_retries_and_avoids_silent_fallback() -> None:
    calls = 0

    class _InvalidToolModel:
        def bind_tools(self, _tools: Any) -> _InvalidToolModel:
            return self

        async def ainvoke(self, _messages: list[Any]) -> AIMessage:
            nonlocal calls
            calls += 1
            return AIMessage(
                content="",
                invalid_tool_calls=[
                    {"name": "delegate_to_specialists", "args": "{bad", "id": "bad_1", "error": "parse"}
                ],
            )

    async def _discover() -> list[CandidateAgentMeta]:
        return []

    async def _ask(_aid: str, _instr: str) -> str:
        raise AssertionError("Should not call ask_bot")

    graph = build_master_graph(
        model=_InvalidToolModel(),  # type: ignore[arg-type]
        discover_agents=_discover,
        ask_bot=_ask,
    )
    out = await graph.ainvoke({"messages": [HumanMessage(content="Do something")]})
    assert calls == 2
    assert out["messages"][-1].content != "I can help with that."
    assert "rephrase" in str(out["messages"][-1].content).lower()


@pytest.mark.asyncio
async def test_supervisor_preserves_layer2_and_layer3_for_master(tmp_path: Path) -> None:
    from alberto.core.config import Settings
    from alberto.core.db import migrate_control_databases
    from alberto.hub.app import seed_default_control_records
    from alberto.launcher.supervisor import WorkerLauncher
    from alberto.provisioning.prompt_versions import save_prompt_version

    cfg = Settings(data_dir=tmp_path)
    await migrate_control_databases(cfg)
    await seed_default_control_records(cfg)
    reg_db = cfg.control_db_path("registry")
    await save_prompt_version(
        reg_db,
        agent_id="master",
        layer2_specialist_text="Base master persona instructions.",
        layer3_user_text="Keep morning briefings under 5 bullets.",
        origin="user_edited",
    )
    sup = WorkerLauncher(settings=cfg, hub_url="http://127.0.0.1:8000")
    bundle, _, _, _ = await sup.build_boot_bundle("master", 8199)
    assert "Base master persona instructions." in bundle.system_prompt
    assert "Keep morning briefings under 5 bullets." in bundle.system_prompt
    assert "## Owner Preferences" in bundle.system_prompt
