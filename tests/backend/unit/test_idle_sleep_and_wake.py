"""Tests for BKL-03: Idle Auto-Sleep (5 min + cold start) & Wake-on-Demand for Bots & Minions."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from alberto.agents.bots.memory import (
    GraphRepository,
    LocalHashEmbeddingProvider,
    MarkdownManager,
    MemoryAPI,
    VectorRepository,
    migrate_memory_ops,
)
from alberto.agents.minions import GRAPH_MINION_ID, GraphMinionService, seed_builtin_minions
from alberto.core.config import Settings
from alberto.core.db import migrate_control_databases
from alberto.core.vault import CredentialVault
from alberto.hub.mesh import MeshHub, RegisteredWorker
from alberto.models.llm.extraction import GraphExtractionBatch
from alberto.stores.registry import register_agent


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        backup_dir=tmp_path / "backups",
        auth_username="admin",
        auth_password=SecretStr("secret-pass-123"),
        worker_idle_reap_sec=300,
        lazy_boot_specialists=True,
    )


@pytest.mark.asyncio
async def test_graph_minion_starts_sleeping_wakes_on_invoke_and_sleeps_when_idle(
    tmp_path: Path,
) -> None:
    cfg = _make_settings(tmp_path)
    await migrate_control_databases(cfg)
    await migrate_memory_ops(cfg)
    await seed_builtin_minions(cfg)

    vault = CredentialVault.from_settings(cfg)
    graph = GraphRepository.from_settings(cfg)
    markdown = MarkdownManager.from_settings(cfg)
    vector = VectorRepository.from_settings(LocalHashEmbeddingProvider(), cfg)
    memory_api = MemoryAPI(
        settings=cfg,
        graph=graph,
        markdown=markdown,
        hmac_secret="test-secret",
        vector_delete_fn=vector.delete_by_source_id,
    )
    events: list[tuple[str, dict[str, Any]]] = []

    try:
        svc = GraphMinionService(
            settings=cfg,
            vault=vault,
            graph=graph,
            memory_api=memory_api,
            vector=vector,
            on_event=lambda t, d: events.append((t, d)),
            extractor_fn=lambda _s, _t: GraphExtractionBatch(),
        )
        # Cold start: sleeping
        assert svc.status == "sleeping"

        # Invoke -> wakes to working -> online
        await svc.extract_and_persist(caller_agent_id="memory-agent", text="hello")
        assert svc.status == "online"

        # Not idle yet -> stays online
        assert svc.check_idle_sleep(now_monotonic=time.monotonic() + 60.0) is False

        # Past 300s idle -> flips to sleeping and emits WS event
        assert svc.check_idle_sleep(now_monotonic=time.monotonic() + 305.0) is True
        assert any(
            t == "bot.status_changed"
            and d.get("agent_id") == GRAPH_MINION_ID
            and d.get("status") == "sleeping"
            for t, d in events
        )
    finally:
        graph.close()
        vector.close()


@pytest.mark.asyncio
async def test_mesh_hub_wakes_sleeping_specialist_and_reaps_idle_only(tmp_path: Path) -> None:
    cfg = _make_settings(tmp_path)
    await migrate_control_databases(cfg)
    await register_agent(agent_id="master", name="Master", role="master", settings=cfg)
    await register_agent(agent_id="browser-agent", name="Browser", role="specialist", settings=cfg)

    woken_ids: list[str] = []
    stopped_ids: list[str] = []
    events: list[tuple[str, dict[str, Any]]] = []

    def _mock_transport(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": "rpc_1",
                "result": {
                    "task": {
                        "id": "tsk_1",
                        "status": {
                            "state": "TASK_STATE_COMPLETED",
                            "message": {"parts": [{"text": "Woke up and answered!"}]},
                        },
                    }
                },
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(_mock_transport)) as cli:
        hub: MeshHub

        async def _wake(agent_id: str) -> RegisteredWorker | None:
            woken_ids.append(agent_id)
            return hub.register_worker(
                agent_id=agent_id,
                role="specialist",
                base_url="http://127.0.0.1:8198",
                worker_bearer_token="w-tok",
                hub_token="h-tok",
            )

        hub = MeshHub(
            cfg,
            http_client=cli,
            on_event=lambda t, d: events.append((t, d)),
            wake_worker=_wake,
        )
        hub.register_worker(
            agent_id="master",
            role="master",
            base_url="http://127.0.0.1:8100",
            worker_bearer_token="m-tok",
            hub_token="mh-tok",
        )

        # Specialist starts sleeping when not booted
        assert await hub.resolve_agent_state("browser-agent") == "sleeping"

        # Butler asks sleeping specialist -> transparently wakes it
        res = await hub.ask_bot(
            target_agent_id="browser-agent",
            instruction="Check weather",
            caller_agent_id="master",
            caller_role="master",
        )
        assert woken_ids == ["browser-agent"]
        assert res["reply"] == "Woke up and answered!"
        assert await hub.resolve_agent_state("browser-agent") == "online"

        # Idle reap past 300s -> stops browser-agent, NEVER stops master
        async def _stop(agent_id: str) -> None:
            stopped_ids.append(agent_id)

        reaped = await hub.reap_idle_workers(
            idle_sec=300.0,
            stop_worker=_stop,
            now_monotonic=time.monotonic() + 310.0,
        )
        assert reaped == ["browser-agent"]
        assert stopped_ids == ["browser-agent"]
        assert hub.get_registered("master") is not None
        assert await hub.resolve_agent_state("browser-agent") == "sleeping"
        assert any(
            t == "bot.status_changed"
            and d.get("agent_id") == "browser-agent"
            and d.get("status") == "sleeping"
            for t, d in events
        )
