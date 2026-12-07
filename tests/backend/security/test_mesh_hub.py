"""Security & protocol tests for P0-14: MeshHub 4-state routing, 45s heartbeat & star topology."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable
from pydantic import SecretStr

from alberto.api.internal.router import create_internal_router
from alberto.core import Settings, migrate_control_databases, open_sqlite
from alberto.hub import MeshHub
from alberto.models.domain.llm import LLMEndpointConfig, ModelRuntimeSpec
from alberto.models.domain.worker import WorkerBootBundle
from alberto.worker import build_specialist_graph, create_worker_app


class _StaticSpecialistModel(BaseChatModel):
    reply: str = "Tasks Bot reply: 2 tasks due today."

    @property
    def _llm_type(self) -> str:
        return "static-specialist"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=self.reply))])

    def bind_tools(self, tools: Any, **kwargs: Any) -> Runnable[Any, Any]:
        return self


async def _seed_agents(cfg: Settings) -> None:
    async with open_sqlite(cfg.control_db_path("registry")) as conn:
        await conn.execute(
            "INSERT INTO agents(id, name, role, kind, lifecycle_status, category, "
            "tags_json, capabilities_json, summary, trust_zone) VALUES "
            "('tasks-bot', 'Tasks Bot', 'specialist', 'llm_agent', 'active', 'utility', "
            "'[\"tasks\"]', '[\"list_tasks\"]', 'Manages tasks', 'trusted_local')"
        )
        await conn.execute(
            "INSERT INTO agents(id, name, role, kind, lifecycle_status, category, "
            "summary, trust_zone) VALUES "
            "('old-bot', 'Old Bot', 'specialist', 'llm_agent', 'detached', 'utility', "
            "'Disconnected bot', 'trusted_local')"
        )


async def test_mesh_hub_four_state_routing_heartbeat_and_star_security(tmp_path: Path) -> None:
    cfg = Settings(_env_file=None, data_dir=tmp_path / "data", backup_dir=tmp_path / "backups")
    await migrate_control_databases(cfg)
    await _seed_agents(cfg)

    # Spin up an in-process Tasks Specialist A2A 1.4.0 worker app
    specialist_graph = build_specialist_graph(
        model=_StaticSpecialistModel(),
        tools=[],
        system_prompt="You are Tasks Bot.",
        name="tasks-bot",
    )
    bundle = WorkerBootBundle(
        agent_id="tasks-bot",
        agent_name="Tasks Bot",
        role="specialist",
        runtime_type="langgraph_agent",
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
        worker_port=8110,
    )
    worker_token = "worker-bearer-tasks-256"
    worker_app = create_worker_app(
        bundle, bearer_token=worker_token, graph_override=specialist_graph
    )

    async with worker_app.router.lifespan_context(worker_app):
        worker_client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=worker_app),
            base_url="http://127.0.0.1:8110",
        )
        hub = MeshHub(cfg, heartbeat_ttl_sec=45.0, http_client=worker_client)
        hub.register_worker(
            agent_id="master",
            role="master",
            base_url="http://127.0.0.1:8100",
            worker_bearer_token="master-bearer",
            hub_token="hub-token-master",
        )
        hub.register_worker(
            agent_id="tasks-bot",
            role="specialist",
            base_url="http://127.0.0.1:8110",
            worker_bearer_token=worker_token,
            hub_token="hub-token-tasks",
        )

        # Verify 4-state routing
        assert await hub.resolve_agent_state("tasks-bot") == "online"
        assert await hub.resolve_agent_state("old-bot") == "detached"
        assert await hub.resolve_agent_state("ghost-bot") == "unconfigured"

        # Mount /internal router on Hub FastAPI app
        hub_app = FastAPI()
        hub_app.include_router(create_internal_router(hub))
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=hub_app), base_url="http://127.0.0.1:8000"
        ) as hub_cli:
            # 1. Missing token -> 401
            r401 = await hub_cli.post(
                "/internal/mcp/master", json={"tool": "discover_agents", "arguments": {}}
            )
            assert r401.status_code == 401

            # 2. Specialist token -> 403 Forbidden (Star Topology enforcement!)
            r403_spec = await hub_cli.post(
                "/internal/mcp/master",
                headers={"Authorization": "Bearer hub-token-tasks"},
                json={"tool": "discover_agents", "arguments": {}},
            )
            assert r403_spec.status_code == 403

            # 3. Master exceeding max_hops=1 -> 403 Forbidden
            r403_hop = await hub_cli.post(
                "/internal/mcp/master",
                headers={"Authorization": "Bearer hub-token-master"},
                json={
                    "tool": "ask_bot",
                    "arguments": {"agent_id": "tasks-bot", "instruction": "hi"},
                    "hop_count": 1,
                },
            )
            assert r403_hop.status_code == 403

            # 4. Master discover_agents -> lightweight metadata + live statuses
            disc = await hub_cli.post(
                "/internal/mcp/master",
                headers={"Authorization": "Bearer hub-token-master"},
                json={"tool": "discover_agents", "arguments": {"include_unavailable": True}},
            )
            assert disc.status_code == 200
            by_id = {a["agent_id"]: a for a in disc.json()["agents"]}
            assert by_id["tasks-bot"]["status"] == "online"
            assert by_id["old-bot"]["status"] == "detached"

            # 5. Master ask_bot -> real A2A 1.4.0 delegation to tasks-bot + audit_logs.db entry
            asked = await hub_cli.post(
                "/internal/mcp/master",
                headers={"Authorization": "Bearer hub-token-master"},
                json={
                    "tool": "ask_bot",
                    "arguments": {"agent_id": "tasks-bot", "instruction": "List my tasks"},
                },
            )
            assert asked.status_code == 200
            assert "2 tasks due today" in asked.json()["result"]["reply"]

            # 6. 45s heartbeat expiry -> tasks-bot transitions to offline -> graceful message
            expired = await hub.sweep_stale_heartbeats(now_monotonic=time.monotonic() + 50.0)
            assert set(expired) == {"master", "tasks-bot"}
            assert await hub.resolve_agent_state("tasks-bot") == "offline"

            offline_ask = await hub_cli.post(
                "/internal/mcp/master",
                headers={"Authorization": "Bearer hub-token-master"},
                json={
                    "tool": "ask_bot",
                    "arguments": {"agent_id": "tasks-bot", "instruction": "List my tasks"},
                },
            )
            assert offline_ask.status_code == 200
            assert offline_ask.json()["result"]["status"] == "offline"
            assert "offline" in offline_ask.json()["result"]["reply"].lower()

        await worker_client.aclose()

    # Verify delegation audit rows written to audit_logs.db
    async with open_sqlite(cfg.control_db_path("audit_logs")) as conn:
        async with conn.execute(
            "SELECT COUNT(*) FROM activity_log WHERE event_type='delegation'"
        ) as c:
            row = await c.fetchone()
            assert row is not None and int(row[0]) >= 2
