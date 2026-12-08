"""Unit & API tests for the shared Hub AgentEventBus (ACL, reactive chain, internal publish)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from alberto.core.config import Settings
from alberto.hub.app import create_hub_app
from alberto.hub.event_bus import AgentEvent, AgentEventBus, TopicPermissionError
from alberto.models.llm.extraction import (
    ExtractedEntity,
    ExtractedRelationship,
    GraphExtractionBatch,
)


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        backup_dir=tmp_path / "backups",
        auth_username="admin",
        auth_password=SecretStr("secret-pass-123"),
    )


@pytest.mark.asyncio
async def test_event_bus_enforces_topic_acls_and_dispatches_to_subscribers() -> None:
    bus = AgentEventBus()
    received: list[AgentEvent] = []

    async def _on_alert(ev: AgentEvent) -> None:
        received.append(ev)

    bus.subscribe("agent.alert", subscriber_id="master", handler=_on_alert)
    bus.start()
    try:
        # Untrusted bot cannot forge chat.turn_completed
        with pytest.raises(TopicPermissionError):
            bus.publish("chat.turn_completed", publisher_id="browser-agent", payload={})

        # Unknown topic is blocked
        with pytest.raises(TopicPermissionError):
            bus.publish("rogue.topic", publisher_id="master", payload={})

        # Any worker can publish agent.alert
        ev = bus.publish(
            "agent.alert",
            publisher_id="browser-agent",
            payload={"severity": "info", "summary": "Page ready"},
        )
        await bus.drain("agent.alert")
        assert len(received) == 1
        assert received[0].event_id == ev.event_id
        assert received[0].payload["summary"] == "Page ready"
    finally:
        await bus.stop()


@pytest.mark.asyncio
async def test_internal_events_publish_triggers_graph_minion_and_emits_graph_updated(
    tmp_path: Path,
) -> None:
    cfg = _make_settings(tmp_path)
    app = create_hub_app(cfg)

    def _stub_extractor(_sys: str, _text: str) -> GraphExtractionBatch:
        return GraphExtractionBatch(
            entities=[
                ExtractedEntity(id="owner", canonical_name="Owner", entity_type="Person"),
                ExtractedEntity(
                    id="mac_mini",
                    canonical_name="Mac mini",
                    entity_type="Device",
                    attributes=["Runs local LLM"],
                ),
            ],
            relationships=[
                ExtractedRelationship(
                    source_id="owner",
                    predicate="USES",
                    target_id="mac_mini",
                    statement="Owner runs local LLM on Mac mini",
                )
            ],
        )

    graph_updates: list[dict[str, Any]] = []

    async def _on_graph_updated(ev: AgentEvent) -> None:
        graph_updates.append(ev.payload)

    async with app.router.lifespan_context(app):
        app.state.graph_minion._extractor_fn = _stub_extractor
        app.state.event_bus.subscribe(
            "memory.graph_updated", subscriber_id="test-listener", handler=_on_graph_updated
        )
        app.state.hub.register_worker(
            agent_id="memory-agent",
            role="specialist",
            base_url="http://127.0.0.1:8197",
            worker_bearer_token="w-tok",
            hub_token="mem-hub-tok",
        )
        app.state.hub.register_worker(
            agent_id="browser-agent",
            role="specialist",
            base_url="http://127.0.0.1:8196",
            worker_bearer_token="b-tok",
            hub_token="brw-hub-tok",
        )

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # Unauthorized publish -> 403
            bad = await client.post(
                "/internal/events/publish",
                headers={"Authorization": "Bearer brw-hub-tok"},
                json={"topic": "memory.graph_requested", "payload": {"text": "spoof"}},
            )
            assert bad.status_code == 403

            # Authorized publish by memory-agent -> triggers graph-minion -> memory.graph_updated
            ok = await client.post(
                "/internal/events/publish",
                headers={"Authorization": "Bearer mem-hub-tok"},
                json={
                    "topic": "memory.graph_requested",
                    "payload": {"text": "Owner runs local LLM on Mac mini"},
                },
            )
            assert ok.status_code == 200
            assert ok.json()["accepted"] is True

        await app.state.event_bus.drain("memory.graph_requested")
        await app.state.event_bus.drain("memory.graph_updated")

        assert len(graph_updates) == 1
        assert graph_updates[0]["entities_saved"] == 2
        assert graph_updates[0]["facts_saved"] == 2
        assert graph_updates[0]["caller_agent_id"] == "memory-agent"
