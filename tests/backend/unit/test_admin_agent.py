"""Unit & internal API tests for OOB admin-agent and admin-mcp."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from alberto.agents.bots.admin import ADMIN_AGENT_ID, seed_builtin_admin_agent
from alberto.agents.butler.master_graph import MASTER_LAYER1_PROMPT
from alberto.agents.helpers import seed_builtin_helpers
from alberto.agents.minions import seed_builtin_minions
from alberto.core.bot_files import read_bot_prompt_files
from alberto.core.config import Settings
from alberto.core.db import migrate_control_databases
from alberto.hub.app import create_hub_app, seed_default_control_records
from alberto.launcher.supervisor import WorkerLauncher
from alberto.stores.registry import register_agent


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        backup_dir=tmp_path / "backups",
        auth_username="admin",
        auth_password=SecretStr("secret-pass-123"),
    )


def _load_admin_mcp_module() -> Any:
    mcp_path = Path(__file__).resolve().parents[3] / "backend" / "mcps" / "admin-mcp" / "server.py"
    spec = importlib.util.spec_from_file_location("admin_mcp_server", mcp_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.asyncio
async def test_admin_agent_seeded_discovered_and_has_oob_files(tmp_path: Path) -> None:
    cfg = _make_settings(tmp_path)
    await migrate_control_databases(cfg)
    await seed_default_control_records(cfg)
    agent_id = await seed_builtin_admin_agent(cfg)
    assert agent_id == ADMIN_AGENT_ID

    files = read_bot_prompt_files(ADMIN_AGENT_ID, settings=cfg)
    assert "Admin Agent" in files["prompt_md"]
    assert "admin-mcp" in files["prompt_md"]
    assert "Minions" in files["skills_md"] or "minions" in files["skills_md"]

    app = create_hub_app(settings=cfg)
    candidates = await app.state.hub.discover_agents(include_unavailable=True)
    ids = {c.agent_id for c in candidates}
    assert ADMIN_AGENT_ID in ids


@pytest.mark.asyncio
async def test_internal_admin_inventory_acl_and_payload(tmp_path: Path) -> None:
    cfg = _make_settings(tmp_path)
    app = create_hub_app(settings=cfg)
    async with app.router.lifespan_context(app):
        hub = app.state.hub
        admin_reg = hub.register_worker(
            agent_id=ADMIN_AGENT_ID,
            role="specialist",
            base_url="http://127.0.0.1:8198",
            worker_bearer_token="tok-admin-worker",
            hub_token="tok-admin-hub",
        )
        browser_reg = hub.register_worker(
            agent_id="browser-agent",
            role="specialist",
            base_url="http://127.0.0.1:8199",
            worker_bearer_token="tok-browser-worker",
            hub_token="tok-browser-hub",
        )

        await register_agent(
            agent_id="scout_morning-briefing",
            name="Morning Briefing",
            role="specialist",
            category="scout",
            avatar_style="scout",
            summary="Periodic morning briefing scout.",
            settings=cfg,
        )

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # Non-admin specialist is forbidden
            denied = await client.get(
                "/internal/admin/inventory",
                headers={"Authorization": f"Bearer {browser_reg.hub_token}"},
            )
            assert denied.status_code == 403

            # Admin agent receives full sanitized inventory
            ok = await client.get(
                "/internal/admin/inventory",
                headers={"Authorization": f"Bearer {admin_reg.hub_token}"},
            )
            assert ok.status_code == 200
            data = ok.json()
            assert data["summary"]["total_master"] == 1
            assert data["summary"]["total_minions"] == 4
            assert data["summary"]["total_scouts"] == 1
            assert data["summary"]["total_agents"] == (
                data["summary"]["total_master"]
                + data["summary"]["total_bots"]
                + data["summary"]["total_minions"]
                + data["summary"]["total_scouts"]
            )
            minion_ids = {m["id"] for m in data["minions"]}
            assert minion_ids == {
                "graph-minion",
                "synthesis-minion",
                "compaction-minion",
                "briefing-minion",
            }
            scout_ids = {s["id"] for s in data["scouts"]}
            assert scout_ids == {"scout_morning-briefing"}
            bot_ids = {b["id"] for b in data["bots"]}
            assert ADMIN_AGENT_ID in bot_ids
            assert "scout_morning-briefing" not in bot_ids
            assert data["summary"]["total_helpers"] >= 1
            assert len(data["llm_endpoints"]) >= 1
            assert "reranker" in data["memory"]
            assert "embedding_model" in data["memory"]


@pytest.mark.asyncio
async def test_admin_mcp_tools_and_supervisor_bundle(tmp_path: Path) -> None:
    cfg = _make_settings(tmp_path)
    await migrate_control_databases(cfg)
    await seed_default_control_records(cfg)
    await seed_builtin_admin_agent(cfg)
    await seed_builtin_minions(cfg)
    await seed_builtin_helpers(cfg)
    await register_agent(
        agent_id="scout_morning-briefing",
        name="Morning Briefing",
        role="specialist",
        category="scout",
        avatar_style="scout",
        summary="Periodic morning briefing scout.",
        settings=cfg,
    )

    mod = _load_admin_mcp_module()
    server = mod.build_admin_mcp_server(cfg.data_dir)
    tools = await server.list_tools()
    tool_names = {t.name for t in tools}
    assert tool_names == {
        "get_memory_config",
        "get_system_inventory",
        "list_llm_endpoints",
        "check_mcp_drift",
        "get_harvest_details",
        "summon_harvest",
        "rebuild_harvest",
    }

    # Verify minions & scouts queries
    raw_minions = await server.call_tool("get_system_inventory", {"kind": "minions"})
    parsed_minions = json.loads(raw_minions.content[0].text)
    assert parsed_minions["count"] == 4
    assert {m["id"] for m in parsed_minions["minions"]} == {
        "graph-minion",
        "synthesis-minion",
        "compaction-minion",
        "briefing-minion",
    }

    raw_scouts = await server.call_tool("get_system_inventory", {"kind": "scouts"})
    parsed_scouts = json.loads(raw_scouts.content[0].text)
    assert parsed_scouts["count"] == 1
    assert {s["id"] for s in parsed_scouts["scouts"]} == {"scout_morning-briefing"}

    # Verify LLM endpoints + memory config tools
    raw_llms = await server.call_tool("list_llm_endpoints", {})
    parsed_llms = json.loads(raw_llms.content[0].text)
    assert len(parsed_llms["llm_endpoints"]) >= 1
    assert any(a["id"] == "graph-minion" for a in parsed_llms["agent_models"])
    assert any(a["id"] == "scout_morning-briefing" for a in parsed_llms["agent_models"])
    assert "admin-agent" in MASTER_LAYER1_PROMPT

    raw_mem = await server.call_tool("get_memory_config", {})
    parsed_mem = json.loads(raw_mem.content[0].text)
    assert "reranker" in parsed_mem["memory"]

    # Verify supervisor attaches admin-mcp to admin-agent boot bundle
    sup = WorkerLauncher(settings=cfg, hub_url="http://127.0.0.1:8000")
    bundle, _, _, _ = await sup.build_boot_bundle(ADMIN_AGENT_ID, 8155)
    server_ids = {s.server_id for s in bundle.mcp_servers}
    assert "admin-mcp" in server_ids
    assert bundle.tool_permissions is not None
    perm_names = {p.tool_name for p in bundle.tool_permissions if p.enabled}
    assert {"get_memory_config", "get_system_inventory", "list_llm_endpoints"} <= perm_names
