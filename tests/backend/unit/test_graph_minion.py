"""Unit tests for Graph Minion E-R schema split, entity context, and Hub single-writer proxy."""

from __future__ import annotations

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
from alberto.agents.bots.memory.ops_db import ensure_entity_type_registered
from alberto.agents.minions import GRAPH_MINION_ID, GraphMinionService, seed_builtin_minions
from alberto.core.config import Settings
from alberto.core.db import migrate_control_databases
from alberto.core.vault import CredentialVault
from alberto.hub.app import create_hub_app
from alberto.models.llm.extraction import (
    ExtractedEntity,
    ExtractedRelationship,
    GraphExtractionBatch,
)
from alberto.stores.registry import list_agents, list_specialist_agents


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        backup_dir=tmp_path / "backups",
        auth_username="admin",
        auth_password=SecretStr("secret-pass-123"),
    )


@pytest.mark.asyncio
async def test_dynamic_entity_type_registration_and_synonyms(tmp_path: Path) -> None:
    cfg = _make_settings(tmp_path)
    await migrate_memory_ops(cfg)

    assert await ensure_entity_type_registered(cfg, "human") == "Person"
    assert await ensure_entity_type_registered(cfg, "City") == "Place"
    assert await ensure_entity_type_registered(cfg, "company") == "Organization"
    assert await ensure_entity_type_registered(cfg, "pet") == "Pet"
    assert await ensure_entity_type_registered(cfg, "smart_home_device") == "SmartHomeDevice"


@pytest.mark.asyncio
async def test_graph_minion_separates_entity_attributes_from_relationships(
    tmp_path: Path,
) -> None:
    cfg = _make_settings(tmp_path)
    await migrate_control_databases(cfg)
    await migrate_memory_ops(cfg)
    await seed_builtin_minions(cfg)

    all_agents = await list_agents(cfg)
    minion_row = next((a for a in all_agents if a["id"] == GRAPH_MINION_ID), None)
    assert minion_row is not None
    assert minion_row["category"] == "minion"
    assert minion_row["avatar_style"] == "minion"

    specialists = await list_specialist_agents(cfg.control_db_path("registry"))
    assert all(s["id"] != GRAPH_MINION_ID for s in specialists)

    vault = CredentialVault.from_settings(cfg)
    graph = GraphRepository.from_settings(cfg)
    markdown = MarkdownManager.from_settings(cfg)
    vector = VectorRepository.from_settings(LocalHashEmbeddingProvider(), cfg)
    memory_api = MemoryAPI(
        settings=cfg,
        graph=graph,
        markdown=markdown,
        hmac_secret="test-hmac-secret",
        vector_delete_fn=vector.delete_by_source_id,
    )

    events: list[tuple[str, dict[str, Any]]] = []
    seen_inputs: list[str] = []

    def _stub_extractor(_sys_prompt: str, text: str) -> GraphExtractionBatch:
        seen_inputs.append(text)
        return GraphExtractionBatch(
            entities=[
                ExtractedEntity(id="user", canonical_name="Owner", entity_type="Human"),
                ExtractedEntity(
                    id="mac_mini",
                    canonical_name="Mac mini",
                    entity_type="Device",
                    attributes=["16 GB RAM", "Apple Silicon"],
                ),
            ],
            relationships=[
                ExtractedRelationship(
                    source_id="user",
                    predicate="OWNS",
                    target_id="mac_mini",
                    statement="Owner owns a Mac mini",
                ),
            ],
        )

    try:
        svc = GraphMinionService(
            settings=cfg,
            vault=vault,
            graph=graph,
            memory_api=memory_api,
            vector=vector,
            on_event=lambda t, d: events.append((t, d)),
            extractor_fn=_stub_extractor,
        )
        res = await svc.extract_from_turn(
            caller_agent_id="master",
            user_msg="I have a Mac mini with 16 GB RAM and Apple Silicon.",
            bot_reply="Noted!",
        )
        assert res["ok"] is True
        assert res["entities_saved"] == 2
        assert res["facts_saved"] == 3  # 2 device attributes + 1 OWNS relationship

        snap = graph.get_graph_snapshot(authorized_scope_keys={"global:system"})
        nodes = {n["id"]: n for n in snap["nodes"]}
        assert nodes["owner"]["entity_type"] == "Person"
        assert nodes["mac_mini"]["entity_type"] == "Device"

        # Attributes belong strictly to mac_mini, never owner
        mac_attrs = [
            f["statement"]
            for f in snap["facts"]
            if f["subject_id"] == "mac_mini" and f["object_id"] == ""
        ]
        assert set(mac_attrs) == {"16 GB RAM", "Apple Silicon"}
        assert not any(
            f["subject_id"] == "owner" and "16 GB" in f["statement"] for f in snap["facts"]
        )
        assert any(
            e["source"] == "owner" and e["target"] == "mac_mini" and e["predicate"] == "OWNS"
            for e in snap["edges"]
        )

        # Second call receives existing entities context for ID reuse
        await svc.extract_from_turn(
            caller_agent_id="master",
            user_msg="My Mac mini runs oMLX.",
            bot_reply="Great!",
        )
        assert "Existing Entities:" in seen_inputs[1]
        assert "mac_mini (Device): Mac mini" in seen_inputs[1]
    finally:
        graph.close()
        vector.close()


@pytest.mark.asyncio
async def test_internal_memory_proxy_and_graph_minion_handoff(tmp_path: Path) -> None:
    cfg = _make_settings(tmp_path)
    app = create_hub_app(cfg)

    def _mac_mini_extractor(_sys: str, _text: str) -> GraphExtractionBatch:
        return GraphExtractionBatch(
            entities=[
                ExtractedEntity(id="owner", canonical_name="Owner", entity_type="Person"),
                ExtractedEntity(
                    id="mac_mini",
                    canonical_name="Mac mini",
                    entity_type="Device",
                    attributes=["16 GB RAM"],
                ),
            ],
            relationships=[
                ExtractedRelationship(
                    source_id="owner",
                    predicate="OWNS",
                    target_id="mac_mini",
                    statement="Owner owns a Mac mini",
                )
            ],
        )

    async with app.router.lifespan_context(app):
        app.state.graph_minion._extractor_fn = _mac_mini_extractor
        app.state.hub.register_worker(
            agent_id="memory-agent",
            role="specialist",
            base_url="http://127.0.0.1:8199",
            worker_bearer_token="w-tok",
            hub_token="mem-hub-tok",
        )
        q = app.state.village_bus.subscribe()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Invoke graph-minion via internal Hub route
            resp = await client.post(
                "/internal/minions/graph/extract",
                headers={"Authorization": "Bearer mem-hub-tok"},
                json={"text": "User says: I have a Mac mini with 16 GB RAM"},
            )
            assert resp.status_code == 200
            data = resp.json()
            assert data["ok"] is True
            assert data["entities_saved"] == 2
            assert data["facts_saved"] == 2

            # 2. Search via single-writer /internal/memory/search
            s_resp = await client.post(
                "/internal/memory/search",
                headers={"Authorization": "Bearer mem-hub-tok"},
                json={"query": "Mac mini"},
            )
            assert s_resp.status_code == 200

        emitted: list[dict[str, Any]] = []
        while not q.empty():
            emitted.append(q.get_nowait())
        app.state.village_bus.unsubscribe(q)
        routed = [e["data"] for e in emitted if e["type"] == "mesh.message_routed"]
        assert any(
            r.get("from") == "memory-agent"
            and r.get("to") == GRAPH_MINION_ID
            and r.get("active") is True
            for r in routed
        )


@pytest.mark.asyncio
async def test_graph_minion_filters_existing_context_and_blocks_ungrounded_fanout(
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
        hmac_secret="test-hmac-secret",
        vector_delete_fn=vector.delete_by_source_id,
    )

    try:
        # Pre-populate unrelated existing entities in the graph
        await ensure_entity_type_registered(cfg, "Device")
        await graph.upsert_entity(
            entity_type="Person",
            canonical_name="Owner",
            scope="global",
            owner_id="system",
            entity_id="owner",
        )
        await graph.upsert_entity(
            entity_type="Place",
            canonical_name="Pune",
            scope="global",
            owner_id="system",
            entity_id="loc_001",
        )
        await graph.upsert_entity(
            entity_type="Tool",
            canonical_name="Ollama",
            scope="global",
            owner_id="system",
            entity_id="tool_001",
        )
        await graph.upsert_entity(
            entity_type="Device",
            canonical_name="Mac Mini",
            scope="global",
            owner_id="system",
            entity_id="dev_001",
        )

        seen_inputs: list[str] = []

        def _hallucinating_extractor(_sys: str, text: str) -> GraphExtractionBatch:
            seen_inputs.append(text)
            return GraphExtractionBatch(
                entities=[
                    ExtractedEntity(id="owner", canonical_name="Owner", entity_type="Person"),
                    ExtractedEntity(
                        id="loc_001",
                        canonical_name="Pune",
                        entity_type="Place",
                        attributes=["HasMeetingSchedule"],
                    ),
                    ExtractedEntity(
                        id="tool_001",
                        canonical_name="Ollama",
                        entity_type="Tool",
                        attributes=["HasMeetingSchedule"],
                    ),
                    ExtractedEntity(
                        id="apr_01M9QQ1XRSA9E634HYED28DCHN",
                        canonical_name="apr_01M9QQ1XRSA9E634HYED28DCHN",
                        entity_type="Decision",
                        attributes=["HasApprovalID"],
                    ),
                    ExtractedEntity(
                        id="avinash",
                        canonical_name="Avinash",
                        entity_type="Person",
                    ),
                ],
                relationships=[
                    ExtractedRelationship(
                        source_id="owner",
                        predicate="HAS_MEETING_SCHEDULE",
                        target_id="loc_001",
                        statement="Owner has meeting schedule for Pune location",
                    ),
                    ExtractedRelationship(
                        source_id="owner",
                        predicate="HAS_MEETING_SCHEDULE",
                        target_id="tool_001",
                        statement="Owner has meeting schedule for Ollama tool",
                    ),
                    ExtractedRelationship(
                        source_id="owner",
                        predicate="HAS_MEETING_SCHEDULE",
                        target_id="dev_001",
                        statement="Owner has meeting schedule for Mac Mini device",
                    ),
                    ExtractedRelationship(
                        source_id="owner",
                        predicate="HAS_APPROVAL",
                        target_id="apr_01M9QQ1XRSA9E634HYED28DCHN",
                        statement="Owner has approval for meeting schedule",
                    ),
                    ExtractedRelationship(
                        source_id="owner",
                        predicate="MEETING_WITH",
                        target_id="avinash",
                        statement="Owner has a meeting with Avinash",
                    ),
                ],
            )

        svc = GraphMinionService(
            settings=cfg,
            vault=vault,
            graph=graph,
            memory_api=memory_api,
            vector=vector,
            extractor_fn=_hallucinating_extractor,
        )
        res = await svc.extract_and_persist(
            caller_agent_id="memory-agent",
            text="Owner scheduled a meeting with Avinash tomorrow at 4 PM.",
        )
        assert res["ok"] is True

        # Unrelated existing entities must not be leaked into Existing Entities context
        assert len(seen_inputs) == 1
        assert "owner (Person): Owner" in seen_inputs[0]
        assert "Pune" not in seen_inputs[0]
        assert "Ollama" not in seen_inputs[0]
        assert "Mac Mini" not in seen_inputs[0]

        snap = graph.get_graph_snapshot(authorized_scope_keys={"global:system"})
        node_ids = {n["id"] for n in snap["nodes"]}
        assert "avinash" in node_ids
        assert "apr_01m9qq1xrsa9e634hyed28dchn" not in node_ids

        # All hallucinated fan-out edges & attributes onto unrelated nodes must be blocked
        predicates = {f["predicate"] for f in snap["facts"]}
        assert "HAS_MEETING_SCHEDULE" not in predicates
        assert "HAS_APPROVAL" not in predicates
        assert not any(f["statement"] == "HasMeetingSchedule" for f in snap["facts"])
        assert any(
            e["source"] == "owner" and e["target"] == "avinash" and e["predicate"] == "MEETING_WITH"
            for e in snap["edges"]
        )
    finally:
        graph.close()
        vector.close()


@pytest.mark.asyncio
async def test_observer_skips_approval_required_turns(tmp_path: Path) -> None:
    cfg = _make_settings(tmp_path)
    app = create_hub_app(cfg)
    extracted_calls: list[str] = []

    def _spy_extractor(_sys: str, text: str) -> GraphExtractionBatch:
        extracted_calls.append(text)
        return GraphExtractionBatch()

    async with app.router.lifespan_context(app):
        app.state.graph_minion._extractor_fn = _spy_extractor
        app.state.event_bus.publish(
            "chat.turn_completed",
            publisher_id="hub",
            payload={
                "agent_id": "master",
                "session_id": "sess_approval_test",
                "user_msg": "Can you block tomorrow 4-5 Pm for meeting with Avinash?",
                "bot_reply": (
                    "**Approval Required** — `create_event`\n\n"
                    "Approval ID: `apr_01M9QQ1XRSA9E634HYED28DCHN`"
                ),
            },
        )
        await app.state.event_bus.drain()
        assert extracted_calls == []
