"""Protocol & unit tests for P0-11: master_graph, langgraph_agent & loopback A2A 1.4 server."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable, RunnableLambda
from pydantic import SecretStr

from alberto.agents.butler.master_graph import build_master_graph
from alberto.models.domain.llm import LLMEndpointConfig, ModelRuntimeSpec
from alberto.models.domain.worker import CandidateAgentMeta, WorkerBootBundle
from alberto.models.llm.routing import DelegationSubtask, RoutingPlan
from alberto.worker import build_specialist_graph, create_worker_app


class _StubRouterModel(BaseChatModel):
    """Deterministic chat model returning tool calls for delegation or direct/synthesis text."""

    plan: RoutingPlan
    synth_reply: str = "Synthesized reply"

    @property
    def _llm_type(self) -> str:
        return "stub-router"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=self.synth_reply))])

    def bind_tools(self, tools: Any, **kwargs: Any) -> Runnable[Any, Any]:
        if self.plan.action == "delegate" and self.plan.subtasks:
            tool_msg = AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "call_delegate_1",
                        "name": "delegate_to_specialists",
                        "args": {
                            "subtasks": [s.model_dump() for s in self.plan.subtasks],
                        },
                    }
                ],
            )
            return RunnableLambda(lambda _msgs: tool_msg)
        reply = self.plan.direct_response or self.synth_reply
        return RunnableLambda(lambda _msgs: AIMessage(content=reply))


async def test_master_graph_bounded_parallel_send_and_synthesis() -> None:
    roster = [
        CandidateAgentMeta(agent_id="tasks-bot", name="Tasks", category="utility", status="online"),
        CandidateAgentMeta(
            agent_id="calendar-bot", name="Calendar", category="calendar", status="online"
        ),
        CandidateAgentMeta(agent_id="notes-bot", name="Notes", category="utility", status="online"),
    ]
    called: list[tuple[str, str]] = []

    async def _discover() -> list[CandidateAgentMeta]:
        return roster

    async def _ask(agent_id: str, instruction: str) -> str:
        called.append((agent_id, instruction))
        return f"reply-from-{agent_id}"

    plan = RoutingPlan(
        action="delegate",
        subtasks=[
            DelegationSubtask(agent_id="tasks-bot", instruction="list open tasks"),
            DelegationSubtask(agent_id="calendar-bot", instruction="check today"),
            DelegationSubtask(agent_id="notes-bot", instruction="search notes"),
        ],
        rationale="Morning briefing across bots",
    )
    model = _StubRouterModel(plan=plan, synth_reply="Briefing: 2 tasks + 1 meeting")
    graph = build_master_graph(
        model=model,
        discover_agents=_discover,
        ask_bot=_ask,
        max_parallel_delegations=2,
    )

    out = await graph.ainvoke({"messages": [HumanMessage(content="Give me my morning briefing")]})
    # Capped at max_parallel_delegations=2
    assert len(called) == 2
    assert {a for a, _ in called} == {"tasks-bot", "calendar-bot"}
    assert out["messages"][-1].content == "Briefing: 2 tasks + 1 meeting"


async def test_master_graph_graceful_offline_specialist() -> None:
    roster = [
        CandidateAgentMeta(
            agent_id="tasks-bot", name="Tasks", category="utility", status="offline"
        ),
    ]
    called: list[str] = []

    async def _discover() -> list[CandidateAgentMeta]:
        return roster

    async def _ask(agent_id: str, _instruction: str) -> str:
        called.append(agent_id)
        return "should-not-run"

    plan = RoutingPlan(
        action="delegate",
        subtasks=[DelegationSubtask(agent_id="tasks-bot", instruction="list tasks")],
        rationale="Route to tasks-bot",
    )
    graph = build_master_graph(
        model=_StubRouterModel(plan=plan),
        discover_agents=_discover,
        ask_bot=_ask,
    )

    out = await graph.ainvoke({"messages": [HumanMessage(content="Show my tasks")]})
    assert called == []
    assert "offline" in str(out["messages"][-1].content).lower()


async def test_specialist_adapter_and_a2a_server_bearer_auth(tmp_path: Path) -> None:
    plan = RoutingPlan(action="direct_reply", direct_response="hi", rationale="noop")
    stub_model = _StubRouterModel(plan=plan, synth_reply="Tasks specialist says: 3 open tasks.")
    specialist_graph = build_specialist_graph(
        model=stub_model,
        tools=[],
        system_prompt="You are Tasks Specialist.",
        name="tasks-bot",
    )

    bundle = WorkerBootBundle(
        agent_id="tasks-bot",
        agent_name="Tasks Specialist",
        role="specialist",
        runtime_type="langgraph_agent",
        summary="Manages local tasks",
        model_spec=ModelRuntimeSpec(
            primary=LLMEndpointConfig(
                endpoint_id="omlx-mini",
                provider_type="openai_compatible",
                model_name="gemma-4-12B-it-qat-4bit",
                base_url="http://192.168.0.8:8000/v1",
                api_key=SecretStr("apikey"),
            )
        ),
        checkpoints_db_path=tmp_path / "bots" / "tasks-bot" / "checkpoints.db",
        sessions_db_path=tmp_path / "bots" / "tasks-bot" / "sessions.db",
        worker_port=8101,
    )

    token = "ephemeral-worker-bearer-256bit"
    app = create_worker_app(bundle, bearer_token=token, graph_override=specialist_graph)

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8101") as cli:
            # Public health & A2A card
            h = await cli.get("/health")
            assert h.status_code == 200
            assert h.json()["runtime_ready"] is True

            card = await cli.get("/.well-known/agent-card.json")
            assert card.status_code == 200
            assert card.json()["name"] == "Tasks Specialist"

            rpc_body = {
                "jsonrpc": "2.0",
                "id": "req-1",
                "method": "SendMessage",
                "params": {
                    "message": {
                        "messageId": "m-1",
                        "contextId": "sess_tasks_1",
                        "role": "ROLE_USER",
                        "parts": [{"text": "How many tasks?"}],
                    }
                },
            }

            # Missing/wrong Bearer token -> 401 Unauthorized
            unauth = await cli.post("/", json=rpc_body, headers={"A2A-Version": "1.0"})
            assert unauth.status_code == 401

            wrong = await cli.post(
                "/",
                json=rpc_body,
                headers={"A2A-Version": "1.0", "Authorization": "Bearer wrong-token"},
            )
            assert wrong.status_code == 401

            # Valid Bearer token + A2A-Version: 1.0 -> TASK_STATE_COMPLETED + sessions.db persisted
            ok = await cli.post(
                "/",
                json=rpc_body,
                headers={"A2A-Version": "1.0", "Authorization": f"Bearer {token}"},
            )
            assert ok.status_code == 200
            body = ok.json()
            task_obj = body["result"]["task"]
            assert task_obj["status"]["state"] == "TASK_STATE_COMPLETED"
            assert "3 open tasks" in task_obj["status"]["message"]["parts"][0]["text"]

            # Verify sessions.db message catch-up endpoint
            msgs = await cli.get(
                "/internal/sessions/sess_tasks_1/messages",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert msgs.status_code == 200
            items = msgs.json()["items"]
            assert len(items) == 2
            assert items[0]["role"] == "user"
            assert items[1]["role"] == "assistant"

            # ?after_id= returns only newer messages
            delta = await cli.get(
                f"/internal/sessions/sess_tasks_1/messages?after_id={items[0]['id']}",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert len(delta.json()["items"]) == 1
            assert delta.json()["items"][0]["role"] == "assistant"
