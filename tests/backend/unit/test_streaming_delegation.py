"""Unit tests for streaming single-specialist delegation (Hub Mesh -> Master Graph)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
from alberto.agents.butler.master_graph import (
    build_master_graph,
    delegation_stream_emitter_context,
    get_delegation_stream_emitter,
    is_delegation_stream_allowed,
)
from alberto.core.config import Settings
from alberto.hub.mesh import MeshHub
from alberto.models.domain.worker import CandidateAgentMeta
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult


class _FakeDelegatingModel(BaseChatModel):
    """Minimal chat model emitting delegate_to_specialists tool calls for test routing."""

    subtasks: list[dict[str, str]]

    @property
    def _llm_type(self) -> str:
        return "fake-delegating"

    def bind_tools(self, tools: Any, **kwargs: Any) -> _FakeDelegatingModel:
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        msg = AIMessage(
            content="",
            tool_calls=[
                {
                    "id": "call_1",
                    "name": "delegate_to_specialists",
                    "args": {"subtasks": self.subtasks},
                }
            ],
        )
        return ChatResult(generations=[ChatGeneration(message=msg)])


class _FakeSSEStream(httpx.AsyncByteStream):
    def __init__(self, lines: list[str]) -> None:
        self._payload = [f"{line}\n".encode() for line in lines]

    async def __aiter__(self) -> Any:
        for chunk in self._payload:
            yield chunk


async def test_mesh_ask_bot_stream_yields_working_deltas_and_done(tmp_path: Path) -> None:
    sse_events = [
        {
            "jsonrpc": "2.0",
            "id": "rpc_1",
            "result": {
                "statusUpdate": {
                    "taskId": "tsk_1",
                    "status": {
                        "state": "TASK_STATE_WORKING",
                        "message": {"parts": [{"text": "Hello "}]},
                    },
                }
            },
        },
        {
            "jsonrpc": "2.0",
            "id": "rpc_1",
            "result": {
                "statusUpdate": {
                    "taskId": "tsk_1",
                    "status": {
                        "state": "TASK_STATE_WORKING",
                        "message": {"parts": [{"text": "world!"}]},
                    },
                }
            },
        },
        {
            "jsonrpc": "2.0",
            "id": "rpc_1",
            "result": {
                "statusUpdate": {
                    "taskId": "tsk_1",
                    "status": {
                        "state": "TASK_STATE_COMPLETED",
                        "message": {"parts": [{"text": "Hello world!"}]},
                    },
                }
            },
        },
    ]
    sse_lines: list[str] = []
    for ev in sse_events:
        sse_lines.append(f"data: {json.dumps(ev)}")
        sse_lines.append("")

    seen_method: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        seen_method.append(str(body.get("method")))
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            stream=_FakeSSEStream(sse_lines),
        )

    settings = Settings(data_dir=tmp_path / "data")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as cli:
        hub = MeshHub(settings=settings, http_client=cli)
        hub.register_worker(
            agent_id="weather-bot",
            role="specialist",
            base_url="http://127.0.0.1:9999",
            worker_bearer_token="tok_test",
            hub_token="hub_tok",
        )

        async def _online(_agent_id: str) -> str:
            return "online"

        async def _noop_log(**_kwargs: Any) -> None:
            return None

        hub.resolve_agent_state = _online  # type: ignore[method-assign]
        hub._log_activity = _noop_log  # type: ignore[method-assign]
        items = [
            item
            async for item in hub.ask_bot_stream(
                target_agent_id="weather-bot",
                instruction="Weather in Paris?",
                caller_agent_id="master",
                caller_role="master",
            )
        ]

    assert seen_method == ["SendStreamingMessage"]
    deltas = [i["delta"] for i in items if i.get("event") == "delta"]
    done = [i["result"] for i in items if i.get("event") == "done"]
    assert deltas == ["Hello ", "world!"]
    assert len(done) == 1
    assert done[0]["reply"] == "Hello world!"
    assert done[0]["a2a_state"] == "TASK_STATE_COMPLETED"
    assert done[0]["task_id"] == "tsk_1"


async def test_master_graph_allows_stream_only_for_single_specialist() -> None:
    candidates = [
        CandidateAgentMeta(
            agent_id="weather-bot",
            name="Weather Bot",
            category="bot",
            status="online",
        ),
        CandidateAgentMeta(
            agent_id="calendar-bot",
            name="Calendar Bot",
            category="bot",
            status="online",
        ),
    ]

    async def discover() -> list[CandidateAgentMeta]:
        return candidates

    observed: list[tuple[str, bool]] = []
    emitted: list[str] = []

    async def ask(agent_id: str, instruction: str) -> str:
        allowed = is_delegation_stream_allowed()
        observed.append((agent_id, allowed))
        emitter = get_delegation_stream_emitter()
        if allowed and emitter is not None:
            await emitter("Sunny and ")
            await emitter("72 degrees.")
        return "Sunny and 72 degrees."

    async def _emit(chunk: str) -> None:
        emitted.append(chunk)

    single_graph = build_master_graph(
        model=_FakeDelegatingModel(
            subtasks=[{"agent_id": "weather-bot", "instruction": "Weather today?"}]
        ),
        discover_agents=discover,
        ask_bot=ask,
    )
    with delegation_stream_emitter_context(_emit):
        out = await single_graph.ainvoke(
            {"messages": [HumanMessage(content="What is the weather today?")]}
        )
    assert observed == [("weather-bot", True)]
    assert emitted == ["Sunny and ", "72 degrees."]
    assert out["messages"][-1].content == "Sunny and 72 degrees."

    observed.clear()
    emitted.clear()
    multi_graph = build_master_graph(
        model=_FakeDelegatingModel(
            subtasks=[
                {"agent_id": "weather-bot", "instruction": "Weather today?"},
                {"agent_id": "calendar-bot", "instruction": "Events today?"},
            ]
        ),
        discover_agents=discover,
        ask_bot=ask,
    )
    with delegation_stream_emitter_context(_emit):
        await multi_graph.ainvoke(
            {"messages": [HumanMessage(content="Weather and events today?")]}
        )
    assert len(observed) == 2
    assert all(allowed is False for _, allowed in observed)
    assert emitted == []
