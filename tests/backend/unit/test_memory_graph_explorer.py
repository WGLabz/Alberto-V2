"""Unit & API tests for P4-M4-01 Interactive Knowledge Graph & Bi-Temporal Timeline Explorer."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr

from alberto.agents.bots.memory import GraphRepository, migrate_memory_ops
from alberto.core.config import Settings
from alberto.hub.app import create_hub_app


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        backup_dir=tmp_path / "backups",
        auth_username="admin",
        auth_password=SecretStr("secret-pass-123"),
    )


@pytest.mark.asyncio
async def test_graph_snapshot_bitemporal_as_of_and_neighborhood(tmp_path: Path) -> None:
    cfg = _make_settings(tmp_path)
    await migrate_memory_ops(cfg)
    graph = GraphRepository.from_settings(cfg)
    try:
        t1 = datetime(2026, 1, 10, 12, 0, tzinfo=UTC)
        t2 = t1 + timedelta(days=30)

        alice_id = await graph.upsert_entity(
            entity_type="Person",
            canonical_name="Alice",
            scope="global",
            owner_id="system",
            entity_id="ent_alice",
        )
        acme_id = await graph.upsert_entity(
            entity_type="Organization",
            canonical_name="Acme",
            scope="global",
            owner_id="system",
            entity_id="ent_acme",
        )
        other_id = await graph.upsert_entity(
            entity_type="Project",
            canonical_name="Unrelated Project",
            scope="global",
            owner_id="system",
            entity_id="ent_other",
        )

        # Fact v1 at T1: Alice located in Austin (single_active -> superseded by v2 at T2)
        f1 = await graph.upsert_fact(
            subject_id=alice_id,
            predicate="LOCATED_IN",
            statement="Alice lives in Austin",
            scope="global",
            owner_id="system",
            value_json='"Austin"',
            source_tier=1,
            valid_from=t1,
        )
        # Relationship fact at T1: Alice WORKS_ON Acme
        await graph.upsert_fact(
            subject_id=alice_id,
            predicate="WORKS_ON",
            object_id=acme_id,
            statement="Alice works on Acme",
            scope="global",
            owner_id="system",
            source_tier=1,
            valid_from=t1,
        )
        # Fact v2 at T2: Alice located in Bengaluru (supersedes f1)
        f2 = await graph.upsert_fact(
            subject_id=alice_id,
            predicate="LOCATED_IN",
            statement="Alice lives in Bengaluru",
            scope="global",
            owner_id="system",
            value_json='"Bengaluru"',
            source_tier=1,
            valid_from=t2,
        )
        assert f1.fact_id in f2.superseded_ids

        # Snapshot at "Now": f2 active, f1 superseded
        now_snap = graph.get_graph_snapshot(authorized_scope_keys={"global:system"})
        assert len(now_snap["nodes"]) == 3
        assert any(
            e["source"] == alice_id and e["target"] == acme_id and e["predicate"] == "WORKS_ON"
            for e in now_snap["edges"]
        )
        by_id_now = {f["id"]: f for f in now_snap["facts"]}
        assert by_id_now[f2.fact_id]["active_at_as_of"] is True
        assert by_id_now[f1.fact_id]["active_at_as_of"] is False
        assert len(now_snap["timeline_points"]) >= 2

        # Bi-temporal snapshot at T1: f1 active, f2 not yet recorded
        t1_iso = t1.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        t1_snap = graph.get_graph_snapshot(
            authorized_scope_keys={"global:system"},
            as_of=t1_iso,
        )
        by_id_t1 = {f["id"]: f for f in t1_snap["facts"]}
        assert f1.fact_id in by_id_t1
        assert by_id_t1[f1.fact_id]["active_at_as_of"] is True
        assert f2.fact_id not in by_id_t1

        # 1-hop neighborhood filter around Alice excludes unrelated project
        hood = graph.get_graph_snapshot(
            authorized_scope_keys={"global:system"},
            entity_id=alice_id,
        )
        hood_ids = {n["id"] for n in hood["nodes"]}
        assert {alice_id, acme_id} <= hood_ids
        assert other_id not in hood_ids
    finally:
        graph.close()


@pytest.mark.asyncio
async def test_api_v1_memory_graph_endpoint(tmp_path: Path) -> None:
    cfg = _make_settings(tmp_path)
    app = create_hub_app(cfg)

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            login = await client.post(
                "/api/v1/auth/login",
                json={"username": "admin", "password": "secret-pass-123"},
            )
            assert login.status_code == 200
            headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

            # Upsert a fact via /api/v1/memory/facts
            fact_res = await client.post(
                "/api/v1/memory/facts",
                headers=headers,
                json={
                    "subject_id": "owner",
                    "predicate": "PREFERS",
                    "statement": "Owner prefers dark theme",
                },
            )
            assert fact_res.status_code == 200

            # Query /api/v1/memory/graph
            graph_res = await client.get("/api/v1/memory/graph", headers=headers)
            assert graph_res.status_code == 200
            payload = graph_res.json()
            assert any(n["id"] == "owner" for n in payload["nodes"])
            assert any("dark theme" in f["statement"] for f in payload["facts"])
            assert len(payload["timeline_points"]) >= 1

            # Put and fetch a Markdown document via /api/v1/memory/documents/{rel_path}
            put_res = await client.put(
                "/api/v1/memory/documents/doc_profile",
                headers=headers,
                json={
                    "rel_path": "global/profile.md",
                    "title": "Owner Profile",
                    "body": "# Hello\n\nDurable note.",
                },
            )
            assert put_res.status_code == 200
            get_res = await client.get(
                "/api/v1/memory/documents/global/profile.md",
                headers=headers,
            )
            assert get_res.status_code == 200
            assert get_res.json()["title"] == "Owner Profile"
            assert "Durable note." in get_res.json()["body"]


@pytest.mark.asyncio
async def test_upsert_fact_deduplicates_repetitive_active_facts(tmp_path: Path) -> None:
    cfg = _make_settings(tmp_path)
    await migrate_memory_ops(cfg)
    graph = GraphRepository.from_settings(cfg)
    try:
        r1 = await graph.upsert_fact(
            subject_id="owner",
            predicate="WORKS_ON",
            statement="Alberto v2",
            scope="global",
            owner_id="system",
            source_tier=2,
            confidence=0.8,
        )
        r2 = await graph.upsert_fact(
            subject_id="owner",
            predicate="WORKS_ON",
            statement="  alberto   v2 ",
            scope="global",
            owner_id="system",
            source_tier=1,
            confidence=0.95,
        )
        assert r2.fact_id == r1.fact_id
        snap = graph.get_graph_snapshot(authorized_scope_keys={"global:system"})
        assert len(snap["facts"]) == 1
        assert snap["facts"][0]["source_tier"] == 1
        assert snap["facts"][0]["confidence"] == 0.95
    finally:
        graph.close()


@pytest.mark.asyncio
async def test_memory_mcp_remember_fact_creates_typed_entities_and_edge(tmp_path: Path) -> None:
    import importlib.util
    import json

    cfg = _make_settings(tmp_path)
    await migrate_memory_ops(cfg)

    mcp_path = Path(__file__).resolve().parents[3] / "backend" / "mcps" / "memory-mcp" / "server.py"
    spec = importlib.util.spec_from_file_location("memory_mcp_server_test", mcp_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    server = mod.build_memory_mcp_server(cfg.data_dir)
    res = await server.call_tool(
        "remember_fact",
        {
            "subject": "user",
            "predicate": "LOCATED_IN",
            "statement": "Owner lives in Pune",
            "subject_type": "Person",
            "object_name": "Pune",
            "object_type": "Place",
        },
    )
    blocks = res.content if hasattr(res, "content") else res[0]
    payload = json.loads(blocks[0].text)
    assert payload["status"] == "saved"
    assert payload["subject_id"] == "owner"
    assert payload["object_id"] == "pune"

    graph = GraphRepository.from_settings(cfg)
    try:
        snap = graph.get_graph_snapshot(authorized_scope_keys={"global:system"})
        nodes_by_id = {n["id"]: n for n in snap["nodes"]}
        assert nodes_by_id["owner"]["entity_type"] == "Person"
        assert nodes_by_id["pune"]["entity_type"] == "Place"
        assert any(
            e["source"] == "owner" and e["target"] == "pune" and e["predicate"] == "LOCATED_IN"
            for e in snap["edges"]
        )
    finally:
        graph.close()
