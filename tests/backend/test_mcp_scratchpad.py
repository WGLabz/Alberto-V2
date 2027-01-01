"""Tests for ephemeral >24k MCP tool-output scratchpad."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from alberto.worker.mcp_manager import _format_mcp_result
from alberto.worker.scratchpad import ToolScratchpad


def _fake_result(text: str) -> SimpleNamespace:
    return SimpleNamespace(content=[SimpleNamespace(text=text)])


def test_format_mcp_result_passthrough_under_24k() -> None:
    pad = ToolScratchpad()
    small = "hello world " * 100
    out = _format_mcp_result(_fake_result(small), scratchpad=pad)
    assert out == small
    assert len(pad) == 0


def test_format_mcp_result_spills_over_24k_to_scratchpad() -> None:
    pad = ToolScratchpad()
    lines = [f"line-{i}: sensor_office_temp={20 + (i % 10)}" for i in range(1200)]
    big = "\n".join(lines)
    assert len(big) > 24_000

    out = _format_mcp_result(_fake_result(big), scratchpad=pad)
    assert len(pad) == 1
    assert "stored " in out
    assert "read_tool_output" in out

    # Extract ref_id
    ref_id = out.split("ref=", 1)[1].split(";", 1)[0]
    slice_out = pad.read(ref_id, offset=4000, limit=500)
    assert slice_out.startswith(big[4000:4050])
    assert "chars 4000..4500" in slice_out

    # Query search across lines
    found = pad.read(ref_id, query="line-999")
    assert "line-999" in found
    assert "line-998" in found


def test_scratchpad_single_line_json_search() -> None:
    pad = ToolScratchpad()
    payload = json.dumps([{"id": i, "name": f"device_{i}"} for i in range(1500)], separators=(",", ":"))
    assert len(payload) > 24_000
    ref_id = pad.put(payload)
    res = pad.read(ref_id, query="device_1234")
    assert "device_1234" in res
    assert "[offset " in res


def test_scratchpad_lru_eviction_and_missing_ref() -> None:
    pad = ToolScratchpad(max_entries=3, max_total_bytes=4096)
    r1 = pad.put("a" * 1500)
    r2 = pad.put("b" * 1500)
    # Touch r1 so r2 becomes LRU
    assert "aaaa" in pad.read(r1, limit=20)
    r3 = pad.put("c" * 1500)
    assert len(pad) == 2
    assert pad.total_bytes <= 4096

    # r2 should have been evicted
    missing = json.loads(pad.read(r2))
    assert "not found" in missing["error"]
    assert r1 in missing["available_refs"]
    assert r3 in missing["available_refs"]


@pytest.mark.asyncio
async def test_scratchpad_langchain_tool() -> None:
    pad = ToolScratchpad()
    ref_id = pad.put("alpha\nbeta\ngamma\ndelta\nepsilon")
    tool = pad.build_read_tool()
    assert tool.name == "read_tool_output"
    res = await tool.ainvoke({"ref_id": ref_id, "query": "gamma"})
    assert "gamma" in res


def test_scratchpad_respects_budget_read_limits() -> None:
    pad = ToolScratchpad(default_read_limit=500, max_read_limit=1000)
    big = "x" * 5000
    ref_id = pad.put(big)

    default_slice = pad.read(ref_id)
    assert "chars 0..500 of 5000" in default_slice

    clamped_slice = pad.read(ref_id, limit=9999)
    assert "chars 0..1000 of 5000" in clamped_slice

    tool = pad.build_read_tool()
    schema = tool.args_schema.model_json_schema()  # type: ignore[union-attr]
    assert schema["properties"]["limit"]["default"] == 500
    assert schema["properties"]["limit"]["maximum"] == 1000


def test_compact_active_tool_messages_preserves_latest() -> None:
    from langchain_core.messages import HumanMessage, ToolMessage

    from alberto.worker.adapters import compact_active_tool_messages

    msgs = [
        HumanMessage(content="count online devices"),
        ToolMessage(content="a" * 3000, tool_call_id="c1", name="invoke_tool"),
        ToolMessage(content="b" * 3000, tool_call_id="c2", name="read_tool_output"),
        ToolMessage(content="c" * 2500, tool_call_id="c3", name="read_tool_output"),
    ]
    out = compact_active_tool_messages(msgs, max_active_tool_chars=5000)
    assert isinstance(out[1], ToolMessage) and "omitted" in str(out[1].content)
    assert isinstance(out[2], ToolMessage) and "omitted" in str(out[2].content)
    assert isinstance(out[3], ToolMessage) and str(out[3].content) == "c" * 2500


def test_gemma_raw_tool_call_recovery_and_invoke_tool_arg_nesting() -> None:
    from langchain.agents.middleware import ModelResponse
    from langchain_core.messages import AIMessage

    from alberto.worker.adapters import _rewrite_deferred_tool_calls

    raw = (
        '<|tool_call>call:invoke_tool{entity_id:<|"|>media_player.swtv_24ae_4k_nf<|"|>,'
        'tool_name:<|"|>ha_get_state<|"|>}<tool_call|>'
    )
    req = SimpleNamespace(tools=[SimpleNamespace(name="invoke_tool")])
    resp = ModelResponse(result=[AIMessage(content=raw)], structured_response=None)
    fixed = _rewrite_deferred_tool_calls(req, resp)  # type: ignore[arg-type]
    msg = fixed.result[0]
    assert isinstance(msg, AIMessage)
    assert msg.content == ""
    assert len(msg.tool_calls) == 1
    assert msg.tool_calls[0]["name"] == "invoke_tool"
    assert msg.tool_calls[0]["args"] == {
        "tool_name": "ha_get_state",
        "arguments": {"entity_id": "media_player.swtv_24ae_4k_nf"},
    }

    # Also works when request.tools contains OpenAI dict schemas (not BaseTool objects)
    raw2 = '<|tool_call>call:invoke_tool{query:<|"|>Hall TV<|"|>,tool_name:<|"|>ha_search<|"|>}<tool_call|>'
    req_dicts = SimpleNamespace(tools=[{"type": "function", "function": {"name": "invoke_tool"}}])
    resp2 = ModelResponse(result=[AIMessage(content=raw2)], structured_response=None)
    fixed2 = _rewrite_deferred_tool_calls(req_dicts, resp2)  # type: ignore[arg-type]
    msg2 = fixed2.result[0]
    assert isinstance(msg2, AIMessage)
    assert msg2.tool_calls[0]["args"] == {
        "tool_name": "ha_search",
        "arguments": {"query": "Hall TV"},
    }
    assert msg2.tool_calls[0]["id"] != msg.tool_calls[0]["id"]
