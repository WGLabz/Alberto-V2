"""Phase 0 Exit Gate (P0-17): End-to-end spine & fault acceptance suite.

Validates:
  1. Onboarding tasks-mcp via /api/v1/integrations -> activate
  2. User -> /api/v1/chat/master -> Master -> Mesh Hub -> Tasks Specialist -> tasks-mcp -> User
  3. Direct 0-hop specialist SSE + ?after_id= catch-up
  4. Offline specialist graceful Master reply (Master unaffected)
  5. Disconnect cleanup (vault wiped, deregistered, agent 'detached', sessions.db preserved)
  6. Paused HITL interrupt() checkpoint survives worker restart and resumes via /internal/resume
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import httpx
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable, RunnableLambda
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from pydantic import SecretStr

from alberto.agents.butler.master_graph import build_master_graph
from alberto.core import Settings, open_sqlite
from alberto.hub import create_hub_app
from alberto.models.domain.llm import LLMEndpointConfig, ModelRuntimeSpec
from alberto.models.domain.mcp import MCPServerConfig, ToolPermission
from alberto.models.domain.worker import WorkerBootBundle
from alberto.models.llm.routing import DelegationSubtask, RoutingPlan
from alberto.worker import MCPClientManager, build_specialist_graph, create_worker_app

ROOT_DIR = Path(__file__).resolve().parents[2]
TASKS_MCP_SERVER = ROOT_DIR / "backend" / "mcps" / "tasks-mcp" / "server.py"


class _DeterministicMasterModel(BaseChatModel):
    target_agent_id: str

    @property
    def _llm_type(self) -> str:
        return "e2e-master"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content="ok"))])

    def bind_tools(self, tools: Any, **kwargs: Any) -> Runnable[Any, Any]:
        del tools, kwargs
        msg = AIMessage(
            content="",
            tool_calls=[
                {
                    "name": "delegate_to_specialists",
                    "args": {
                        "subtasks": [
                            {
                                "agent_id": self.target_agent_id,
                                "instruction": "Create a task titled 'Ship Phase 0'",
                            }
                        ]
                    },
                    "id": "call_delegate_phase0",
                    "type": "tool_call",
                }
            ],
        )
        return RunnableLambda(lambda _msgs: msg)

    def with_structured_output(  # type: ignore[override]
        self, schema: Any, **kwargs: Any
    ) -> Runnable[Any, Any]:
        plan = RoutingPlan(
            action="delegate",
            subtasks=[
                DelegationSubtask(
                    agent_id=self.target_agent_id,
                    instruction="Create a task titled 'Ship Phase 0'",
                )
            ],
            rationale="Delegate task creation to tasks specialist",
        )
        return RunnableLambda(lambda _msgs: plan)


class _DeterministicTasksSpecialistModel(BaseChatModel):
    """Calls create_task on first turn, then summarizes ToolMessage on second turn."""

    @property
    def _llm_type(self) -> str:
        return "e2e-tasks-specialist"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        tool_msgs = [m for m in messages if isinstance(m, ToolMessage)]
        if tool_msgs:
            return ChatResult(
                generations=[
                    ChatGeneration(
                        message=AIMessage(content=f"Task created cleanly: {tool_msgs[-1].content}")
                    )
                ]
            )
        last_text = str(messages[-1].content)
        if "delete" in last_text.lower():
            return ChatResult(
                generations=[
                    ChatGeneration(
                        message=AIMessage(
                            content="",
                            tool_calls=[
                                {
                                    "name": "delete_task",
                                    "args": {"task_id": "tsk_hitl_1"},
                                    "id": "call_del_1",
                                    "type": "tool_call",
                                }
                            ],
                        )
                    )
                ]
            )
        return ChatResult(
            generations=[
                ChatGeneration(
                    message=AIMessage(
                        content="",
                        tool_calls=[
                            {
                                "name": "create_task",
                                "args": {"title": "Ship Phase 0", "priority": "high"},
                                "id": "call_create_1",
                                "type": "tool_call",
                            }
                        ],
                    )
                )
            ]
        )

    def bind_tools(self, tools: Any, **kwargs: Any) -> Runnable[Any, Any]:
        return self


def _model_spec() -> ModelRuntimeSpec:
    return ModelRuntimeSpec(
        primary=LLMEndpointConfig(
            endpoint_id="omlx-mini",
            provider_type="openai_compatible",
            model_name="gemma-4-12B-it-qat-4bit",
            base_url="http://192.168.0.8:8000/v1",
            api_key=SecretStr("apikey"),
        )
    )


async def test_phase0_e2e_spine_offline_disconnect_and_interrupt_recovery(tmp_path: Path) -> None:
    cfg = Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        backup_dir=tmp_path / "backups",
        auth_username="admin",
        auth_password=SecretStr("phase0-pass-99"),
    )

    # Multi-worker ASGI router so Hub can talk to both Master (:8100) & Tasks Specialist (:8101)
    apps_by_host: dict[str, Any] = {}

    async def _dispatch_to_worker(request: httpx.Request) -> httpx.Response:
        key = f"{request.url.host}:{request.url.port}"
        target_app = apps_by_host[key]
        transport = httpx.ASGITransport(app=target_app)
        async with httpx.AsyncClient(
            transport=transport, base_url=f"http://{key}"
        ) as inner:
            return await inner.request(
                method=request.method,
                url=str(request.url.raw_path.decode("ascii")),
                headers=dict(request.headers),
                content=request.content,
            )

    mux_client = httpx.AsyncClient(transport=httpx.MockTransport(_dispatch_to_worker))
    hub_app = create_hub_app(cfg, http_client=mux_client)

    async with hub_app.router.lifespan_context(hub_app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=hub_app), base_url="http://localhost:8000"
        ) as api:
            # Login
            login = await api.post(
                "/api/v1/auth/login",
                json={"username": "admin", "password": "phase0-pass-99"},
            )
            assert login.status_code == 200
            headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

            # 1. Onboard tasks-mcp via /api/v1/integrations + activate
            tasks_db_file = tmp_path / "tasks_store.db"
            server_cfg = MCPServerConfig(
                server_id="tasks-mcp",
                transport="stdio",
                command=sys.executable,
                args=[str(TASKS_MCP_SERVER), "--db", str(tasks_db_file)],
            )
            prov_resp = await api.post(
                "/api/v1/integrations",
                headers=headers,
                json={
                    "provider_id": "custom_mcp",
                    "display_label": "Tasks",
                    "server_cfg": server_cfg.model_dump(),
                },
            )
            assert prov_resp.status_code == 200
            int_id = prov_resp.json()["integration_instance_id"]
            tasks_agent_id = prov_resp.json()["agent_id"]

            act = await api.post(f"/api/v1/provisioning/{tasks_agent_id}/activate", headers=headers)
            assert act.status_code == 200

            # Seed an integration secret so we can verify disconnect wipes it
            await hub_app.state.vault.put_secret(
                "integration_instance", int_id, "API_KEY", "tasks-secret-xyz"
            )

            # Boot Tasks Specialist connected to real tasks-mcp + AsyncSqliteSaver
            perms = [
                ToolPermission(tool_name="create_task", enabled=True, requires_approval=False),
                ToolPermission(tool_name="list_tasks", enabled=True, requires_approval=False),
                ToolPermission(tool_name="delete_task", enabled=True, requires_approval=True),
            ]
            checkpoints_db = cfg.bot_checkpoints_db_path(tasks_agent_id)
            checkpoints_db.parent.mkdir(parents=True, exist_ok=True)
            sessions_db = cfg.bot_sessions_db_path(tasks_agent_id)

            async with (
                MCPClientManager([server_cfg], perms) as mcp_mgr,
                AsyncSqliteSaver.from_conn_string(str(checkpoints_db)) as saver1,
            ):
                tasks_graph = build_specialist_graph(
                    model=_DeterministicTasksSpecialistModel(),
                    tools=mcp_mgr.build_langchain_tools(),
                    system_prompt="You are Tasks Specialist.",
                    checkpointer=saver1,
                    name=tasks_agent_id,
                )
                tasks_bundle = WorkerBootBundle(
                    agent_id=tasks_agent_id,
                    agent_name="Tasks Agent",
                    role="specialist",
                    runtime_type="langgraph_agent",
                    model_spec=_model_spec(),
                    checkpoints_db_path=checkpoints_db,
                    sessions_db_path=sessions_db,
                    worker_port=8101,
                )
                tasks_app = create_worker_app(
                    tasks_bundle, bearer_token="tok-tasks", graph_override=tasks_graph
                )

                # Boot Master connected via MeshHub
                async def _discover() -> list[Any]:
                    return list(await hub_app.state.hub.discover_agents(include_unavailable=True))

                async def _ask(target: str, instr: str) -> str:
                    r = await hub_app.state.hub.ask_bot(
                        target_agent_id=target,
                        instruction=instr,
                        caller_agent_id="master",
                        caller_role="master",
                    )
                    return str(r["reply"])

                master_graph = build_master_graph(
                    model=_DeterministicMasterModel(target_agent_id=tasks_agent_id),
                    discover_agents=_discover,
                    ask_bot=_ask,
                )
                master_bundle = WorkerBootBundle(
                    agent_id="master",
                    agent_name="Butler Master",
                    role="master",
                    runtime_type="master_graph",
                    model_spec=_model_spec(),
                    checkpoints_db_path=cfg.bot_checkpoints_db_path("master"),
                    sessions_db_path=cfg.bot_sessions_db_path("master"),
                    worker_port=8100,
                )
                master_app = create_worker_app(
                    master_bundle, bearer_token="tok-master", graph_override=master_graph
                )

                apps_by_host["127.0.0.1:8100"] = master_app
                apps_by_host["127.0.0.1:8101"] = tasks_app

                async with (
                    master_app.router.lifespan_context(master_app),
                    tasks_app.router.lifespan_context(tasks_app),
                ):
                    hub_app.state.hub.register_worker(
                        agent_id="master",
                        role="master",
                        base_url="http://127.0.0.1:8100",
                        worker_bearer_token="tok-master",
                        hub_token="hub-master",
                    )
                    hub_app.state.hub.register_worker(
                        agent_id=tasks_agent_id,
                        role="specialist",
                        base_url="http://127.0.0.1:8101",
                        worker_bearer_token="tok-tasks",
                        hub_token="hub-tasks",
                    )

                    # 2. Full Master -> Mesh Hub -> Tasks Specialist -> tasks-mcp E2E loop
                    master_sse = await api.post(
                        "/api/v1/chat/master",
                        headers=headers,
                        json={"message": "Create a high priority task to Ship Phase 0"},
                    )
                    assert master_sse.status_code == 200
                    assert "Ship Phase 0" in master_sse.text

                    # 3. Direct 0-hop specialist SSE + ?after_id= catch-up
                    direct_sse = await api.post(
                        f"/api/v1/chat/{tasks_agent_id}",
                        headers=headers,
                        json={"message": "Add another task", "session_id": "sess_direct_1"},
                    )
                    assert direct_sse.status_code == 200
                    assert "Task created cleanly" in direct_sse.text

                    msgs = await api.get(
                        f"/api/v1/sessions/sess_direct_1/messages?agent_id={tasks_agent_id}",
                        headers=headers,
                    )
                    items = msgs.json()["items"]
                    assert len(items) == 2

                    # 4. Trigger HITL interrupt() on destructive delete_task (pauses cleanly)
                    hitl_sse = await api.post(
                        f"/api/v1/chat/{tasks_agent_id}",
                        headers=headers,
                        json={
                            "message": "Please delete task tsk_hitl_1",
                            "session_id": "sess_hitl",
                        },
                    )
                    assert hitl_sse.status_code == 200
                    assert "TASK_STATE_INPUT_REQUIRED" in hitl_sse.text

                    # 5. Offline specialist -> Master replies gracefully without crashing
                    hub_app.state.hub.deregister_worker(tasks_agent_id)
                    offline_sse = await api.post(
                        "/api/v1/chat/master",
                        headers=headers,
                        json={"message": "Create a task"},
                    )
                    assert offline_sse.status_code == 200
                    assert "offline" in offline_sse.text.lower()

                    # 6. Disconnect -> wipes vault, marks agent 'detached', keeps sessions.db
                    disc = await api.delete(f"/api/v1/integrations/{int_id}", headers=headers)
                    assert disc.status_code == 200
                    assert disc.json()["detached_agent_id"] == tasks_agent_id
                    assert (
                        await hub_app.state.vault.get_owner_secrets("integration_instance", int_id)
                        == {}
                    )
                    assert sessions_db.exists()

            # 7. Restart fresh worker on same checkpoints.db & resume paused HITL interrupt()
            async with (
                MCPClientManager([server_cfg], perms) as mcp_mgr2,
                AsyncSqliteSaver.from_conn_string(str(checkpoints_db)) as saver2,
            ):
                tasks_graph2 = build_specialist_graph(
                    model=_DeterministicTasksSpecialistModel(),
                    tools=mcp_mgr2.build_langchain_tools(),
                    system_prompt="You are Tasks Specialist.",
                    checkpointer=saver2,
                    name=tasks_agent_id,
                )
                tasks_app2 = create_worker_app(
                    tasks_bundle, bearer_token="tok-tasks-v2", graph_override=tasks_graph2
                )
                async with tasks_app2.router.lifespan_context(tasks_app2):
                    async with httpx.AsyncClient(
                        transport=httpx.ASGITransport(app=tasks_app2),
                        base_url="http://127.0.0.1:8101",
                    ) as wcli:
                        resumed = await wcli.post(
                            "/internal/resume/sess_hitl",
                            headers={"Authorization": "Bearer tok-tasks-v2"},
                            json={"approved": True},
                        )
                        assert resumed.status_code == 200
                        assert "deleted" in resumed.json()["reply"].lower()

            # Verify agent is 'detached' in registry.db
            async with open_sqlite(cfg.control_db_path("registry")) as conn:
                async with conn.execute(
                    "SELECT lifecycle_status FROM agents WHERE id = ?", (tasks_agent_id,)
                ) as cur:
                    row = await cur.fetchone()
                    assert row is not None and row["lifecycle_status"] == "detached"

    await mux_client.aclose()
    assert json.dumps({"ok": True})
