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
