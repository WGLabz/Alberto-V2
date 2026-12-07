"""Protocol tests for P0-16: shared /api/v1 core endpoints, Idempotency-Key, SSE & OpenAPI."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable
from pydantic import SecretStr

from alberto.core import Settings
from alberto.hub import create_hub_app
from alberto.models.domain.llm import LLMEndpointConfig, ModelRuntimeSpec
from alberto.models.domain.worker import WorkerBootBundle
from alberto.worker import build_specialist_graph, create_worker_app


class _EchoChatModel(BaseChatModel):
    reply: str = "Direct SSE reply from tasks-bot"

    @property
    def _llm_type(self) -> str:
        return "echo-chat"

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


async def _login_headers(cli: httpx.AsyncClient) -> dict[str, str]:
    resp = await cli.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "test-owner-password"},
    )
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def test_api_v1_openapi_bootstrap_idempotency_schedules_files_and_models(
    tmp_path: Path,
) -> None:
    # Mock oMLX /v1/models server
    fake_omlx = FastAPI()

    @fake_omlx.get("/v1/models")
    async def fake_models() -> dict[str, Any]:
        return {"object": "list", "data": [{"id": "gemma-4-12B-it-qat-4bit"}]}

    cfg = Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        backup_dir=tmp_path / "backups",
        auth_username="admin",
        auth_password=SecretStr("test-owner-password"),
        default_llm_base_url="http://omlx.local/v1",
        default_llm_model="gemma-4-12B-it-qat-4bit",
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=fake_omlx), base_url="http://omlx.local"
    ) as omlx_cli:
        app = create_hub_app(cfg, http_client=omlx_cli)
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://localhost:8000"
            ) as cli:
                # 1. Unauthenticated /health and /api/v1/openapi.json (excluding /internal/*)
                h = await cli.get("/api/v1/health")
                assert h.status_code == 200 and h.json()["status"] == "ok"

                spec = await cli.get("/api/v1/openapi.json")
                assert spec.status_code == 200
                paths = spec.json()["paths"]
                assert "/api/v1/bootstrap" in paths
                assert not any(p.startswith("/internal") for p in paths)

                headers = await _login_headers(cli)

                # 2. 1-RTT /api/v1/bootstrap
                boot = await cli.get("/api/v1/bootstrap", headers=headers)
                assert boot.status_code == 200
                assert "agents" in boot.json()
                assert "latest_event_id" in boot.json()

                # 3. Live oMLX /v1/models discovery
                models_resp = await cli.get(
                    "/api/v1/llm-endpoints/omlx-mini/models", headers=headers
                )
                assert models_resp.status_code == 200
                assert models_resp.json()["models"] == ["gemma-4-12B-it-qat-4bit"]

                # 4. Idempotency-Key deduplication on POST /api/v1/schedules
                sch_payload = {
                    "title": "Morning Briefing",
                    "schedule_kind": "cron",
                    "cron_expr": "0 8 * * *",
                    "prompt_or_message": "Summarize my day",
                }
                idem_headers = {**headers, "Idempotency-Key": "idem-sch-001"}
                s1 = await cli.post("/api/v1/schedules", json=sch_payload, headers=idem_headers)
                s2 = await cli.post("/api/v1/schedules", json=sch_payload, headers=idem_headers)
                assert s1.status_code == 200 and s2.status_code == 200
                assert s1.json()["id"] == s2.json()["id"]
                assert s2.headers.get("x-idempotency-replay") == "true"

                listed = await cli.get("/api/v1/schedules", headers=headers)
                assert len(listed.json()["items"]) == 1

                # PATCH + DELETE schedule
                sid = s1.json()["id"]
                patched = await cli.patch(
                    f"/api/v1/schedules/{sid}", json={"status": "paused"}, headers=headers
                )
                assert patched.status_code == 200 and patched.json()["status"] == "paused"
                deleted = await cli.delete(f"/api/v1/schedules/{sid}", headers=headers)
                assert deleted.status_code == 200 and deleted.json()["deleted"] is True

                # 5. File upload & authenticated download (/api/v1/files)
                up = await cli.post(
                    "/api/v1/files",
                    headers=headers,
                    files={"file": ("notes.txt", b"hello alberto v2", "text/plain")},
                    data={"purpose": "chat_attachment"},
                )
                assert up.status_code == 200
                file_id = up.json()["file_id"]
                dl = await cli.get(f"/api/v1/files/{file_id}", headers=headers)
                assert dl.status_code == 200 and dl.content == b"hello alberto v2"


async def test_api_v1_chat_sse_and_after_id_catchup(tmp_path: Path) -> None:
    cfg = Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        backup_dir=tmp_path / "backups",
        auth_username="admin",
        auth_password=SecretStr("test-owner-password"),
    )

    specialist_graph = build_specialist_graph(
        model=_EchoChatModel(),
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
        worker_port=8120,
    )
    worker_app = create_worker_app(
        bundle, bearer_token="tok-tasks", graph_override=specialist_graph
    )

    async with worker_app.router.lifespan_context(worker_app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=worker_app), base_url="http://127.0.0.1:8120"
        ) as worker_cli:
            hub_app = create_hub_app(cfg, http_client=worker_cli)
            async with hub_app.router.lifespan_context(hub_app):
                hub_app.state.hub.register_worker(
                    agent_id="tasks-bot",
                    role="specialist",
                    base_url="http://127.0.0.1:8120",
                    worker_bearer_token="tok-tasks",
                    hub_token="hub-tasks",
                )
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=hub_app), base_url="http://localhost:8000"
                ) as cli:
                    headers = await _login_headers(cli)
                    sse = await cli.post(
                        "/api/v1/chat/tasks-bot",
                        headers=headers,
                        json={"message": "List open tasks", "session_id": "sess_mobile_1"},
                    )
                    assert sse.status_code == 200
                    assert "text/event-stream" in sse.headers["content-type"]

                    events: list[dict[str, Any]] = []
                    for line in sse.text.splitlines():
                        if line.startswith("data: "):
                            events.append(json.loads(line[6:]))
                    assert any("Direct SSE reply from tasks-bot" in str(e) for e in events)

                    # Catch-up via ?after_id=
                    all_msgs = await cli.get(
                        "/api/v1/sessions/sess_mobile_1/messages?agent_id=tasks-bot",
                        headers=headers,
                    )
                    items = all_msgs.json()["items"]
                    assert len(items) == 2

                    delta = await cli.get(
                        f"/api/v1/sessions/sess_mobile_1/messages"
                        f"?agent_id=tasks-bot&after_id={items[0]['id']}",
                        headers=headers,
                    )
                    assert len(delta.json()["items"]) == 1
                    assert delta.json()["items"][0]["role"] == "assistant"
