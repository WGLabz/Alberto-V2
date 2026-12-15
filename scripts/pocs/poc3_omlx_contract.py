"""POC-3: Remote Mac mini 16 GB oMLX Contract Validation.

Validates against live oMLX (/v1/models & /v1/chat/completions):
  1. Model discovery via GET /v1/models
  2. Async streaming via ChatOpenAI(stream_usage=True) with non-null usage_metadata
  3. Structured output via .with_structured_output(RoutingPlan, method="json_schema")
  4. Official MCP 2.3 stdio tool-call round-trip via langchain-mcp-adapters
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import BaseModel, Field

ROOT_DIR = Path(__file__).resolve().parents[2]


class RoutingPlan(BaseModel):
    action: Literal["direct_reply", "delegate", "clarify"]
    target_agents: list[str] = Field(default_factory=list)
    reason: str


@dataclass(frozen=True)
class OmlxPocResult:
    passed: bool
    base_url: str
    model: str
    discovered_models: list[str]
    stream_ttft_sec: float
    stream_total_sec: float
    stream_input_tokens: int
    stream_output_tokens: int
    structured_plan: dict[str, object]
    mcp_tool_called: str
    mcp_final_answer: str


def _run_mcp_server() -> None:
    """Minimal inline stdio MCP 2.3 server for POC-3 tool-calling round-trip."""
    from mcp.server.mcpserver import MCPServer

    server = MCPServer("poc3-tasks-mcp")

    @server.tool()
    def get_open_task_count(project: str) -> str:
        """Return the number of open tasks for a project."""
        counts = {"alberto": 7, "home": 3}
        count = counts.get(project.lower(), 0)
        return json.dumps({"project": project, "open_tasks": count})

    server.run(transport="stdio")


def _load_omlx_config() -> tuple[str, str, str]:
    load_dotenv(ROOT_DIR / ".env", override=False)
    base_url = os.environ.get("ALBERTO_DEFAULT_LLM_BASE_URL", "http://192.168.0.8:8000/v1")
    api_key = os.environ.get("ALBERTO_DEFAULT_LLM_API_KEY", "apikey")
    model = os.environ.get("ALBERTO_DEFAULT_LLM_MODEL", "")
    return base_url.rstrip("/"), api_key, model


async def run_poc3() -> OmlxPocResult:
    import httpx
    from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
    from langchain_openai import ChatOpenAI
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    base_url, api_key, configured_model = _load_omlx_config()

    # 1. Model discovery (/v1/models)
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(
            f"{base_url}/models",
            headers={"Authorization": f"Bearer {api_key}"},
        )
        resp.raise_for_status()
        models_payload = resp.json()
    discovered = [m["id"] for m in models_payload.get("data", []) if "id" in m]
    if not discovered:
        raise RuntimeError(f"No models returned from {base_url}/models")
    _non_chat_tokens = ("embed", "bge-", "rerank", "whisper", "kokoro", "tts", "stt")
    chat_candidates = [
        m for m in discovered if not any(tok in m.lower() for tok in _non_chat_tokens)
    ]
    model = (
        configured_model
        if configured_model in discovered
        else (chat_candidates[0] if chat_candidates else discovered[0])
    )

    llm = ChatOpenAI(
        model=model,
        base_url=base_url,
        api_key=api_key,  # type: ignore[arg-type]
        temperature=0.0,
        stream_usage=True,
        timeout=60.0,
    )

    # 2. Streaming + usage_metadata
    t0 = time.perf_counter()
    ttft: float | None = None
    chunks_text: list[str] = []
    input_tokens = 0
    output_tokens = 0

    async for chunk in llm.astream(
        [HumanMessage(content="Reply with exactly two words: oMLX ready.")]
    ):
        content = chunk.content if isinstance(chunk.content, str) else ""
        if content and ttft is None:
            ttft = time.perf_counter() - t0
        if content:
            chunks_text.append(content)
        usage = getattr(chunk, "usage_metadata", None)
        if isinstance(usage, dict):
            input_tokens = max(input_tokens, int(usage.get("input_tokens") or 0))
            output_tokens = max(output_tokens, int(usage.get("output_tokens") or 0))
    stream_total = time.perf_counter() - t0
    stream_text = "".join(chunks_text).strip()

    # 3. Structured output (method="json_schema")
    structured_llm = llm.with_structured_output(RoutingPlan, method="json_schema")
    raw_plan = await structured_llm.ainvoke(
        [
            SystemMessage(
                content=(
                    "You are a router. Available agents: ['tasks-bot', 'calendar-bot']. "
                    "When the user asks about tasks, set action='delegate' and "
                    "target_agents=['tasks-bot']."
                )
            ),
            HumanMessage(content="List my open tasks for the alberto project."),
        ]
    )
    if not isinstance(raw_plan, RoutingPlan):
        raise TypeError(f"Expected RoutingPlan, got {type(raw_plan).__name__}: {raw_plan}")

    # 4. MCP 2.3 stdio tool-call round-trip (direct ClientSession -> OpenAI tool schema)
    server_params = StdioServerParameters(
        command=sys.executable,
        args=[str(Path(__file__).resolve()), "--mcp-server"],
    )
    tool_called = ""
    final_answer = ""
    async with stdio_client(server_params) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        mcp_tools_resp = await session.list_tools()
        # Sort alphabetically for oMLX KV-cache prefix stability
        sorted_mcp_tools = sorted(mcp_tools_resp.tools, key=lambda t: t.name)
        openai_tools = [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description or "",
                    "parameters": t.input_schema,
                },
            }
            for t in sorted_mcp_tools
        ]
        llm_with_tools = llm.bind_tools(openai_tools)

        messages: list[object] = [
            SystemMessage(
                content="Always use the get_open_task_count tool to answer task count questions."
            ),
            HumanMessage(content="How many open tasks are in project alberto?"),
        ]
        ai_msg = await llm_with_tools.ainvoke(messages)  # type: ignore[arg-type]
        tool_calls = getattr(ai_msg, "tool_calls", None) or []
        if not tool_calls:
            raise RuntimeError(f"Expected MCP tool call, got text: {ai_msg.content!r}")

        first_call = tool_calls[0]
        tool_called = str(first_call["name"])
        call_result = await session.call_tool(tool_called, arguments=dict(first_call["args"]))
        tool_text = "\n".join(
            getattr(block, "text", str(block)) for block in call_result.content
        )
        messages.append(ai_msg)
        messages.append(
            ToolMessage(
                content=tool_text,
                tool_call_id=str(first_call["id"]),
                name=tool_called,
            )
        )
        final_msg = await llm_with_tools.ainvoke(messages)  # type: ignore[arg-type]
        final_answer = str(final_msg.content).strip()

    passed = (
        bool(stream_text)
        and input_tokens > 0
        and output_tokens > 0
        and raw_plan.action == "delegate"
        and "tasks-bot" in raw_plan.target_agents
        and tool_called == "get_open_task_count"
        and "7" in final_answer
    )
    return OmlxPocResult(
        passed=passed,
        base_url=base_url,
        model=model,
        discovered_models=discovered,
        stream_ttft_sec=round(ttft if ttft is not None else stream_total, 3),
        stream_total_sec=round(stream_total, 3),
        stream_input_tokens=input_tokens,
        stream_output_tokens=output_tokens,
        structured_plan=raw_plan.model_dump(),
        mcp_tool_called=tool_called,
        mcp_final_answer=final_answer,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="POC-3: Remote oMLX Contract Validation")
    parser.add_argument("--mcp-server", action="store_true", help="Run inline stdio MCP server")
    parser.add_argument("--json", action="store_true", help="Print JSON output")
    args = parser.parse_args()

    if args.mcp_server:
        _run_mcp_server()
        return 0

    result = asyncio.run(run_poc3())
    if args.json:
        print(json.dumps(asdict(result), indent=2))
    else:
        print(f"POC-3 Remote oMLX Contract ({result.base_url} · {result.model})")
        print(f"  /v1/models       : {result.discovered_models}")
        print(
            f"  stream_usage     : ttft={result.stream_ttft_sec}s total={result.stream_total_sec}s "
            f"in={result.stream_input_tokens} out={result.stream_output_tokens}"
        )
        print(f"  json_schema plan : {result.structured_plan}")
        print(f"  mcp tool round   : {result.mcp_tool_called} -> {result.mcp_final_answer!r}")
        print(f"  RESULT           : {'PASS' if result.passed else 'FAIL'}")
    return 0 if result.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
