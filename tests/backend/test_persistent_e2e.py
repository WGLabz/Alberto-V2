"""End-to-end Hub API integration tests for bot notes, goals, and internal auth boundaries."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr

from alberto.agents.bots.memory import migrate_memory_ops
from alberto.core.config import Settings
from alberto.core.db import migrate_control_databases
from alberto.hub.app import create_hub_app


@pytest.mark.asyncio
async def test_e2e_bot_notes_and_goals_routes(tmp_path: Path) -> None:
    cfg = Settings(
        data_dir=tmp_path,
        env="test",
        auth_username="owner",
        auth_password=SecretStr("TestPass123!"),
        memory_rerank_enabled=False,
    )
    await migrate_control_databases(cfg)
    await migrate_memory_ops(cfg)
    app = create_hub_app(cfg)
    await app.state.auth.ensure_primary_owner()

    # Register a specialist bot, memory-agent, and master in MeshHub
    hub = app.state.hub
    hub.register_worker(
        agent_id="ha-123",
        role="specialist",
        base_url="http://127.0.0.1:9101",
        worker_bearer_token="wb_ha",
        hub_token="ht_ha",
    )
    hub.register_worker(
        agent_id="memory-agent",
        role="specialist",
        base_url="http://127.0.0.1:9102",
        worker_bearer_token="wb_mem",
        hub_token="ht_mem",
    )
    hub.register_worker(
        agent_id="master",
        role="master",
        base_url="http://127.0.0.1:9100",
        worker_bearer_token="wb_master",
        hub_token="ht_master",
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as cli:
        # 1. Login as owner
        login = await cli.post(
            "/api/v1/auth/login",
            json={"username": "owner", "password": "TestPass123!"},
        )
        assert login.status_code == 200, login.text
        owner_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        # 2. Specialist bot writes its own note via /internal/bots/notes
        r_note = await cli.post(
            "/internal/bots/notes",
            json={"heading": "Aliases", "content": "- bedroom AC = climate.master_ac"},
            headers={"Authorization": "Bearer ht_ha"},
        )
        assert r_note.status_code == 200, r_note.text
        doc_id = r_note.json()["doc_id"]

        # 3. memory-agent is forbidden from /internal/bots/notes
        r_forbid = await cli.post(
            "/internal/bots/notes",
            json={"heading": "X", "content": "nope"},
            headers={"Authorization": "Bearer ht_mem"},
        )
        assert r_forbid.status_code == 403

        # 4. Owner sees bot note in /api/v1/memory/documents (same endpoint Cyber City counts!)
        r_docs = await cli.get("/api/v1/memory/documents", headers=owner_headers)
        assert r_docs.status_code == 200
        items = r_docs.json()["items"]
        ha_doc = next((d for d in items if d["rel_path"] == "agents/ha-123/notes.md"), None)
        assert ha_doc is not None
        assert ha_doc["scope"] == "agent_private"
        assert ha_doc["owner_id"] == "ha-123"

        # 5. Owner reads & edits bot note preserving agent_private scope
        r_get = await cli.get(
            "/api/v1/memory/documents/agents/ha-123/notes.md", headers=owner_headers
        )
        assert r_get.status_code == 200
        assert "climate.master_ac" in r_get.json()["body"]

        r_put = await cli.put(
            f"/api/v1/memory/documents/{doc_id}",
            json={
                "rel_path": "agents/ha-123/notes.md",
                "title": "HA Notes",
                "scope": "agent_private",
                "owner_id": "ha-123",
                "body": "## Aliases\n\n- bedroom AC = climate.master_ac\n- study = light.study\n",
                "if_match_hash": r_get.json()["content_hash"],
            },
            headers=owner_headers,
        )
        assert r_put.status_code == 200, r_put.text

        # 6. Owner deletes bot note cleanly
        r_del = await cli.delete(
            f"/api/v1/memory/records/{doc_id}",
            params={
                "target_kind": "document",
                "scope": "agent_private",
                "owner_id": "ha-123",
                "rel_path": "agents/ha-123/notes.md",
            },
            headers=owner_headers,
        )
        assert r_del.status_code == 200, r_del.text

        # 7. Butler internal goals routes (master allowed, specialist forbidden)
        r_goal_forbid = await cli.get(
            "/internal/goals/active", headers={"Authorization": "Bearer ht_ha"}
        )
        assert r_goal_forbid.status_code == 403

        r_g_create = await cli.post(
            "/internal/goals/manage",
            json={
                "action": "create",
                "title": "Goa Trip",
                "target_date": "2027-02-15",
                "checklist": [{"text": "Book flights", "done": False}],
            },
            headers={"Authorization": "Bearer ht_master"},
        )
        assert r_g_create.status_code == 200, r_g_create.text
        goal_id = r_g_create.json()["goal"]["id"]

        r_g_active = await cli.get(
            "/internal/goals/active", headers={"Authorization": "Bearer ht_master"}
        )
        assert r_g_active.status_code == 200
        assert any(g["id"] == goal_id for g in r_g_active.json()["items"])

        # 8. Public /api/v1/goals CRUD as owner
        r_g_list = await cli.get("/api/v1/goals", headers=owner_headers)
        assert r_g_list.status_code == 200
        assert any(g["id"] == goal_id for g in r_g_list.json()["items"])

        r_g_patch = await cli.patch(
            f"/api/v1/goals/{goal_id}",
            json={"status": "completed"},
            headers=owner_headers,
        )
        assert r_g_patch.status_code == 200
        assert r_g_patch.json()["status"] == "completed"

        r_g_del = await cli.delete(f"/api/v1/goals/{goal_id}", headers=owner_headers)
        assert r_g_del.status_code == 200
        assert r_g_del.json()["deleted"] is True
