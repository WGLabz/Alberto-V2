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


async def test_worker_hitl_interrupt_creates_approval_via_hub_internal_api(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """Workers (UID 1003) cannot open /data/control/automation.db; HITL must go via Hub."""
    from fastapi import FastAPI
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.graph import START, StateGraph
    from langgraph.types import interrupt

    from alberto.api.internal.router import create_internal_router
    from alberto.core.config import Settings
    from alberto.core.db import migrate_control_databases
    from alberto.hub.approvals import ApprovalService
    from alberto.hub.mesh import MeshHub

    cfg = Settings(data_dir=tmp_path / "hub_data")
    await migrate_control_databases(cfg)

    events: list[tuple[str, dict[str, Any]]] = []
    approvals_svc = ApprovalService.from_settings(
        cfg, on_event=lambda ev, data: events.append((ev, data))
    )
    hub = MeshHub(cfg)
    hub_token = "hub-worker-token-cal-123"
    hub.register_worker(
        agent_id="google-calendar-abc123",
        role="specialist",
        base_url="http://127.0.0.1:8199",
        worker_bearer_token="worker-bearer-cal",
        hub_token=hub_token,
    )

    hub_app = FastAPI()
    hub_app.include_router(
        create_internal_router(hub, settings=cfg, approvals_svc=approvals_svc)
    )
    hub_transport = httpx.ASGITransport(app=hub_app)

    # 1. Verify /internal/approvals enforces worker bearer auth
    async with httpx.AsyncClient(transport=hub_transport, base_url="http://hub.local") as hub_cli:
        unauth = await hub_cli.post(
            "/internal/approvals",
            json={
                "request_id": "t-0",
                "thread_id": "sess-0",
                "a2a_task_id": "t-0",
                "tool_name": "create_event",
                "tool_args": {"summary": "Test"},
            },
        )
        assert unauth.status_code == 401

    # 2. Build a worker whose checkpoints_db_path has NO control/automation.db sibling
    def _pause_node(_state: dict[str, Any]) -> dict[str, Any]:
        interrupt(
            {
                "tool_name": "create_event",
                "tool_args": {
                    "calendarId": "primary",
                    "summary": "Online Call",
                    "startTime": "2026-12-19T09:00:00+05:30",
                    "endTime": "2026-12-19T09:30:00+05:30",
                },
            }
        )
        return {"messages": [AIMessage(content="Created.")]}

    g = StateGraph(dict)
    g.add_node("pause", _pause_node)
    g.add_edge(START, "pause")
    hitl_graph = g.compile(checkpointer=MemorySaver())

    bundle = WorkerBootBundle(
        agent_id="google-calendar-abc123",
        agent_name="Google Calendar",
        role="specialist",
        runtime_type="langgraph_agent",
        summary="Calendar",
        model_spec=ModelRuntimeSpec(
            primary=LLMEndpointConfig(
                endpoint_id="omlx-mini",
                provider_type="openai_compatible",
                model_name="gemma-4-12B-it-qat-4bit",
                base_url="http://192.168.0.8:8000/v1",
                api_key=SecretStr("apikey"),
            )
        ),
        # Deliberately isolated path with no control/automation.db
        checkpoints_db_path=tmp_path / "isolated_worker" / "bots" / "cal" / "checkpoints.db",
        sessions_db_path=tmp_path / "isolated_worker" / "bots" / "cal" / "sessions.db",
        worker_port=8199,
        hub_url="http://hub.local",
    )

    real_async_client = httpx.AsyncClient

    def _patched_client(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        if "transport" not in kwargs:
            kwargs["transport"] = hub_transport
        return real_async_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", _patched_client)

    worker_token = "worker-bearer-cal"
    worker_app = create_worker_app(
        bundle,
        bearer_token=worker_token,
        hub_token=hub_token,
        graph_override=hitl_graph,
    )

    async with worker_app.router.lifespan_context(worker_app):
        worker_transport = httpx.ASGITransport(app=worker_app)
        async with real_async_client(
            transport=worker_transport, base_url="http://127.0.0.1:8199"
        ) as wcli:
            resp = await wcli.post(
                "/",
                json={
                    "jsonrpc": "2.0",
                    "id": "req-hitl",
                    "method": "SendMessage",
                    "params": {
                        "message": {
                            "messageId": "m-hitl",
                            "contextId": "sess_cal_1",
                            "role": "ROLE_USER",
                            "parts": [{"text": "Set up a call tomorrow at 9 am"}],
                        }
                    },
                },
                headers={"A2A-Version": "1.0", "Authorization": f"Bearer {worker_token}"},
            )
            assert resp.status_code == 200
            task_obj = resp.json()["result"]["task"]
            assert task_obj["status"]["state"] == "TASK_STATE_INPUT_REQUIRED"
            reply_text = task_obj["status"]["message"]["parts"][0]["text"]
            assert "**Approval Required** — `create_event`" in reply_text
            assert "Approval ID: `apr_" in reply_text

    # 3. Verify approval row exists in Hub automation.db and WS events fired
    pending = await approvals_svc.list_approvals(status="pending")
    assert len(pending) == 1
    assert pending[0]["agent_id"] == "google-calendar-abc123"
    assert pending[0]["tool_name"] == "create_event"
    assert pending[0]["id"] in reply_text
    assert any(ev == "approval.created" for ev, _ in events)
    assert any(
        ev == "bot.status_changed" and d.get("status") == "input_required" for ev, d in events
    )
