"""Enterprise EventBus (in-memory hot path + retries/timeouts/DLQ/metrics) & Village tests."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from alberto.core.config import Settings
from alberto.core.db import migrate_control_databases
from alberto.hub.app import create_hub_app
from alberto.hub.event_bus import AgentEvent, AgentEventBus
from alberto.hub.mesh import MeshHub
from alberto.stores.control import list_event_dlq, record_event_dlq


@pytest.mark.asyncio
async def test_event_bus_fast_dedupe_retry_timeout_and_dlq(tmp_path: Path) -> None:
    cfg = Settings(data_dir=tmp_path / "data")
    await migrate_control_databases(cfg)
    rt_db = cfg.control_db_path("runtime_state")

    async def dlq_sink(
        ev: AgentEvent,
        subscriber_id: str,
        attempts: int,
        error_type: str,
        error_message: str,
    ) -> None:
        await record_event_dlq(
            rt_db,
            dlq_id=f"dlq_{ev.event_id}_{subscriber_id}",
            event_id=ev.event_id,
            topic=ev.topic,
            publisher_id=ev.publisher_id,
            subscriber_id=subscriber_id,
            correlation_id=ev.correlation_id,
            causation_id=ev.causation_id,
            payload=ev.payload,
            attempts=attempts,
            error_type=error_type,
            error_message=error_message,
        )

    bus = AgentEventBus(dlq_sink=dlq_sink)
    seen_ok: list[AgentEvent] = []
    flaky_calls = 0

    async def flaky_handler(ev: AgentEvent) -> None:
        nonlocal flaky_calls
        flaky_calls += 1
        if flaky_calls == 1:
            raise RuntimeError("transient_network_blip")
        seen_ok.append(ev)

    async def slow_poison_handler(_ev: AgentEvent) -> None:
        await asyncio.sleep(0.5)

    bus.subscribe(
        "agent.alert",
        subscriber_id="flaky-sub",
        handler=flaky_handler,
        timeout_sec=1.0,
        max_retries=2,
        backoff_base_sec=0.01,
    )
    bus.subscribe(
        "agent.alert",
        subscriber_id="slow-sub",
        handler=slow_poison_handler,
        timeout_sec=0.05,
        max_retries=1,
        backoff_base_sec=0.01,
    )
    bus.start()

    # Duplicate idempotency_key must only deliver once
    ev1 = bus.publish(
        "agent.alert",
        publisher_id="master",
        payload={"summary": "hello"},
        correlation_id="cor_test_1",
        idempotency_key="idem_1",
    )
    bus.publish(
        "agent.alert",
        publisher_id="master",
        payload={"summary": "hello"},
        correlation_id="cor_test_1",
        idempotency_key="idem_1",
    )

    await bus.drain()
    await bus.stop()

    assert len(seen_ok) == 1
    assert seen_ok[0].event_id == ev1.event_id
    assert seen_ok[0].correlation_id == "cor_test_1"
    assert flaky_calls == 2

    m = bus.metrics()
    assert m["published"] == 1
    assert m["deduped"] == 1
    assert m["delivered"] == 1
    assert m["failed"] == 1
    assert m["dlq_written"] == 1

    dlq_rows = await list_event_dlq(rt_db)
    assert len(dlq_rows) == 1
    assert dlq_rows[0]["subscriber_id"] == "slow-sub"
    assert dlq_rows[0]["error_type"] == "TimeoutError"
    assert dlq_rows[0]["correlation_id"] == "cor_test_1"


@pytest.mark.asyncio
async def test_mesh_hub_ask_bot_has_no_artificial_sleep_and_emits_packet_ids(
    tmp_path: Path,
) -> None:
    cfg = Settings(data_dir=tmp_path / "data")
    await migrate_control_databases(cfg)

    events: list[tuple[str, dict[str, Any]]] = []

    def handler(_req: httpx.Request) -> httpx.Response:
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
                            "message": {"parts": [{"text": "fast reply"}]},
                        },
                    }
                },
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    hub = MeshHub(cfg, http_client=client, on_event=lambda t, d: events.append((t, d)))
    from alberto.stores.registry import register_agent

    await register_agent(
        agent_id="fast-bot",
        name="Fast Bot",
        role="specialist",
        category="utility",
        settings=cfg,
    )
    hub.register_worker(
        agent_id="fast-bot",
        role="specialist",
        base_url="http://127.0.0.1:9999",
        worker_bearer_token="tok_w",
        hub_token="tok_h",
    )

    t0 = time.perf_counter()
    res = await hub.ask_bot(
        target_agent_id="fast-bot",
        instruction="ping",
        caller_agent_id="master",
        caller_role="master",
    )
    elapsed = time.perf_counter() - t0
    await client.aclose()

    assert res["reply"] == "fast reply"
    # Must NOT have the old 1.1s artificial sleep
    assert elapsed < 0.8

    routed = [d for t, d in events if t == "mesh.message_routed"]
    phases = [d.get("phase") for d in routed]
    assert phases == ["sent", "replied", "completed"]
    assert all(d.get("packet_id") and d.get("correlation_id") for d in routed)
    assert len({d["correlation_id"] for d in routed}) == 1


def test_event_bus_metrics_and_dlq_endpoints(tmp_path: Path) -> None:
    cfg = Settings(
        data_dir=tmp_path / "data",
        auth_username="owner",
        auth_password="test-password-123",
    )
    app = create_hub_app(cfg)
    with TestClient(app) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={"username": "owner", "password": "test-password-123", "device_name": "pytest"},
        )
        assert login.status_code == 200
        tok = login.json()["access_token"]
        headers = {"Authorization": f"Bearer {tok}"}

        metrics_res = client.get("/api/v1/system/events/metrics", headers=headers)
        assert metrics_res.status_code == 200
        body = metrics_res.json()
        assert body["event_bus"]["running"] is True
        assert any(s["topic"] == "agent.alert" for s in body["event_bus"]["subscribers"])

        dlq_res = client.get("/api/v1/system/events/dlq", headers=headers)
        assert dlq_res.status_code == 200
        assert dlq_res.json()["items"] == []


@pytest.mark.asyncio
async def test_discover_agents_accepts_sleeping_state(tmp_path: Path) -> None:
    cfg = Settings(data_dir=tmp_path / "data")
    await migrate_control_databases(cfg)
    from alberto.stores.registry import register_agent

    await register_agent(
        agent_id="lazy-bot",
        name="Lazy Bot",
        role="specialist",
        category="utility",
        settings=cfg,
    )

    async def _dummy_wake(_agent_id: str) -> None:
        return None

    hub = MeshHub(cfg, wake_worker=_dummy_wake)
    found = await hub.discover_agents(include_unavailable=True)
    by_id = {a.agent_id: a for a in found}
    assert by_id["lazy-bot"].status == "sleeping"
