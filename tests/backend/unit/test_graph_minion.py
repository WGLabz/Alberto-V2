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
