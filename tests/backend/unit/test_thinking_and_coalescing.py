"""Unit tests for per-turn enable_thinking toggle and Butler same-agent subtask coalescing."""

from __future__ import annotations

from pydantic import SecretStr

from alberto.agents.butler.master_graph import _coalesce_subtasks
from alberto.models.domain.llm import LLMEndpointConfig
from alberto.models.llm.routing import DelegationSubtask
from alberto.worker.model_factory import (
    ModelFactory,
    enable_thinking_context,
    is_thinking_enabled,
)


def test_openai_compatible_disables_thinking_by_default_and_honors_context() -> None:
    cfg = LLMEndpointConfig(
        endpoint_id="omlx-local",
        provider_type="openai_compatible",
        model_name="Qwen3-8B-4bit",
        base_url="http://127.0.0.1:8001/v1",
        api_key=SecretStr("local-key"),
    )
    model = ModelFactory.build_chat_model(cfg)

    assert is_thinking_enabled() is False
    payload_off = model._get_request_payload([{"role": "user", "content": "hi"}])  # type: ignore[attr-defined]
    assert payload_off["extra_body"]["chat_template_kwargs"]["enable_thinking"] is False

    with enable_thinking_context(True):
        assert is_thinking_enabled() is True
        payload_on = model._get_request_payload([{"role": "user", "content": "hi"}])  # type: ignore[attr-defined]
        assert payload_on["extra_body"]["chat_template_kwargs"]["enable_thinking"] is True

    # Context cleanly resets back to False
    assert is_thinking_enabled() is False
    payload_after = model._get_request_payload([{"role": "user", "content": "hi"}])  # type: ignore[attr-defined]
    assert payload_after["extra_body"]["chat_template_kwargs"]["enable_thinking"] is False


def test_cloud_openai_does_not_inject_chat_template_kwargs() -> None:
    cfg = LLMEndpointConfig(
        endpoint_id="openai-cloud",
        provider_type="openai",
        model_name="gpt-4o-mini",
        api_key=SecretStr("sk-test"),
    )
    model = ModelFactory.build_chat_model(cfg)
    payload = model._get_request_payload([{"role": "user", "content": "hi"}])  # type: ignore[attr-defined]
    assert "extra_body" not in payload


def test_coalesce_subtasks_merges_same_agent_but_preserves_multi_agent_plans() -> None:
    # Two subtasks for the same specialist merge into one combined instruction
    same_bot = [
        DelegationSubtask(agent_id="agt_wx", instruction="Get current weather in Bengaluru"),
        DelegationSubtask(agent_id="agt_wx", instruction="Get air quality in Bengaluru"),
    ]
    merged = _coalesce_subtasks(same_bot)
    assert len(merged) == 1
    assert merged[0].agent_id == "agt_wx"
    assert "1. Get current weather in Bengaluru" in merged[0].instruction
    assert "2. Get air quality in Bengaluru" in merged[0].instruction

    # Cross-specialist plan stays untouched (separate parallel subtasks in original order)
    cross_bot = [
        DelegationSubtask(agent_id="agt_wx", instruction="Check weather"),
        DelegationSubtask(agent_id="agt_cal", instruction="Check calendar"),
        DelegationSubtask(agent_id="agt_wx", instruction="Check AQI"),
    ]
    mixed = _coalesce_subtasks(cross_bot)
    assert [s.agent_id for s in mixed] == ["agt_wx", "agt_cal"]
    assert "1. Check weather" in mixed[0].instruction
    assert "2. Check AQI" in mixed[0].instruction
    assert mixed[1].instruction == "Check calendar"


def test_compact_prior_tool_messages_elides_old_turns_and_preserves_current_turn() -> None:
    from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

    from alberto.worker.adapters import compact_prior_tool_messages

    big_old = "x" * 2_500
    big_cur = "y" * 2_500
    msgs = [
        HumanMessage(content="Budget check"),
        AIMessage(content="", tool_calls=[{"id": "c1", "name": "get_budget_status", "args": {}}]),
        ToolMessage(content=big_old, tool_call_id="c1", name="get_budget_status"),
        AIMessage(content="Summary of turn 1"),
        HumanMessage(content="What about today?"),
        AIMessage(content="", tool_calls=[{"id": "c2", "name": "search_transactions", "args": {}}]),
        ToolMessage(content=big_cur, tool_call_id="c2", name="search_transactions"),
    ]
    out = compact_prior_tool_messages(msgs, max_prior_tool_chars=400)
    # Turn 1 giant ToolMessage is compacted
    assert isinstance(out[2], ToolMessage)
    assert len(str(out[2].content)) < 200
    assert "get_budget_status" in str(out[2].content)
    # Turn 2 (active turn) giant ToolMessage is preserved 100% intact
    assert isinstance(out[6], ToolMessage)
    assert out[6].content == big_cur
    # Original message objects were not mutated in-place
    assert msgs[2].content == big_old


def test_build_roster_for_llm_maps_opaque_ulids_to_readable_aliases() -> None:
    from alberto.agents.butler.master_graph import _build_roster_for_llm

    roster_md, alias_map = _build_roster_for_llm(
        [
            {
                "agent_id": "agt_01M9QAVA9SX8FEAQ22K1H2J956",
                "name": "WealthFam Agent",
                "category": "finance",
                "status": "sleeping",
                "summary": "Household net worth and expenses.",
            },
            {
                "agent_id": "agt_01M9Q65XS0QBX2WKECATJCWCA9",
                "name": "Weather Agent",
                "category": "utility",
                "status": "online",
                "summary": "Live weather and forecasts.",
            },
            {
                "agent_id": "agt_01M9Q5TV1KXVKK1KM3NKJP5D9M",
                "name": "Weather Agent",
                "category": "utility",
                "status": "detached",
                "summary": "Old detached weather bot.",
            },
        ]
    )
    assert "`wealthfam`" in roster_md
    assert "`weather`" in roster_md
    assert "agt_01M9" not in roster_md
    assert alias_map["wealthfam"] == "agt_01M9QAVA9SX8FEAQ22K1H2J956"
    assert alias_map["weather"] == "agt_01M9Q65XS0QBX2WKECATJCWCA9"
    # Raw IDs also remain resolvable
    assert alias_map["agt_01M9QAVA9SX8FEAQ22K1H2J956"] == "agt_01M9QAVA9SX8FEAQ22K1H2J956"


def test_merge_delegation_results_resets_each_turn_and_appends_within_turn() -> None:
    from alberto.agents.butler.master_graph import DelegationResult, _merge_delegation_results

    r1: DelegationResult = {"agent_id": "cal", "status": "ok", "response": "Turn 1"}
    r2: DelegationResult = {
        "agent_id": "cal",
        "status": "ok",
        "response": "Approval ID: `apr_123`",
    }
    # Appends within a turn
    assert _merge_delegation_results([r1], [r2]) == [r1, r2]
    # Empty list resets cleanly at start of a new turn (prevents Turn 1 leaking into Turn 2)
    assert _merge_delegation_results([r1, r2], []) == []
