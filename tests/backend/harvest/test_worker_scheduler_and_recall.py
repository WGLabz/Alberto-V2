"""Unit tests for Worker Harvest security gate, HarvestScheduler, and Recall formatter."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from alberto.agents.bots.memory.graph import GraphRepository
from alberto.agents.bots.memory.ops_db import (
    ensure_entity_type_registered,
    migrate_memory_ops,
    seed_baseline_type_registry,
)
from alberto.core.config import Settings
from alberto.core.db import migrate_control_databases
from alberto.harvest.recall_format import format_memory_context
from alberto.harvest.scheduler import is_in_paused_hours, select_fair_due_recipes
from alberto.harvest.worker_routes import build_harvest_worker_router
from alberto.models.domain.mcp import DiscoveredMCPTool, ToolPermission


class _FakeMCPManager:
    def __init__(
        self,
        tools: dict[str, DiscoveredMCPTool],
        perms: dict[str, ToolPermission],
    ) -> None:
        self._tools = tools
        self._perms = perms
        self.calls: list[tuple[str, dict[str, Any], bool]] = []

    def get_discovered_tool(self, tool_name: str) -> DiscoveredMCPTool | None:
        return self._tools.get(tool_name)

    def permissions_map(self) -> dict[str, ToolPermission]:
        return dict(self._perms)

    async def call_tool(
        self, tool_name: str, args: dict[str, Any], *, use_cache: bool = True
    ) -> str:
        self.calls.append((tool_name, dict(args), use_cache))
        return '{"ok": true, "items": [1, 2]}'


def test_worker_harvest_call_enforces_read_only_security_gate() -> None:
    tools = {
        "safe_read": DiscoveredMCPTool(
            server_id="srv_1", tool_name="safe_read", read_only_hint=True, destructive_hint=False
        ),
        "unannotated_read": DiscoveredMCPTool(
            server_id="srv_1",
            tool_name="unannotated_read",
            read_only_hint=None,
            destructive_hint=None,
        ),
        "write_tool": DiscoveredMCPTool(
            server_id="srv_1", tool_name="write_tool", read_only_hint=False, destructive_hint=False
        ),
        "destructive_tool": DiscoveredMCPTool(
            server_id="srv_1",
            tool_name="destructive_tool",
            read_only_hint=True,
            destructive_hint=True,
        ),
        "quarantined_read": DiscoveredMCPTool(
            server_id="srv_1",
            tool_name="quarantined_read",
            read_only_hint=True,
            destructive_hint=False,
        ),
        "harvest_off": DiscoveredMCPTool(
            server_id="srv_1", tool_name="harvest_off", read_only_hint=True, destructive_hint=False
        ),
    }
    perms = {
        "safe_read": ToolPermission(
            tool_name="safe_read", enabled=True, quarantined=False, harvest_enabled=True
        ),
        "unannotated_read": ToolPermission(
            tool_name="unannotated_read",
            enabled=True,
            quarantined=False,
            harvest_enabled=True,
            permission_class="read",
        ),
        "write_tool": ToolPermission(
            tool_name="write_tool", enabled=True, quarantined=False, harvest_enabled=True
        ),
        "destructive_tool": ToolPermission(
            tool_name="destructive_tool", enabled=True, quarantined=False, harvest_enabled=True
        ),
        "quarantined_read": ToolPermission(
            tool_name="quarantined_read", enabled=True, quarantined=True, harvest_enabled=True
        ),
        "harvest_off": ToolPermission(
            tool_name="harvest_off", enabled=True, quarantined=False, harvest_enabled=False
        ),
    }
    mgr = _FakeMCPManager(tools, perms)
    app = FastAPI()
    app.include_router(build_harvest_worker_router(lambda: mgr))  # type: ignore[arg-type]
    client = TestClient(app)

    # Allowed: explicit read_only_hint=True (bypasses cache)
    r_ok = client.post("/internal/harvest/call", json={"tool_name": "safe_read", "args": {}})
    assert r_ok.status_code == 200
    assert r_ok.json()["ok"] is True
    assert mgr.calls[-1][2] is False  # use_cache=False

    # Allowed: unannotated with permission_class='read'
    r_un = client.post("/internal/harvest/call", json={"tool_name": "unannotated_read", "args": {}})
    assert r_un.status_code == 200

    # Denied: write, destructive, quarantined, harvest_enabled=False, unknown
    for denied in ("write_tool", "destructive_tool", "quarantined_read", "harvest_off"):
        resp = client.post("/internal/harvest/call", json={"tool_name": denied, "args": {}})
        assert resp.status_code == 403, f"Expected 403 for {denied}, got {resp.status_code}"
    assert client.post("/internal/harvest/call", json={"tool_name": "missing"}).status_code == 404


def test_scheduler_paused_hours_and_fair_round_robin() -> None:
    assert is_in_paused_hours("01:00-06:00", datetime(2026, 12, 31, 3, 30, tzinfo=UTC)) is True
    assert is_in_paused_hours("01:00-06:00", datetime(2026, 12, 31, 9, 0, tzinfo=UTC)) is False
    assert is_in_paused_hours("23:00-06:00", datetime(2026, 12, 31, 23, 30, tzinfo=UTC)) is True
    assert is_in_paused_hours("23:00-06:00", datetime(2026, 12, 31, 5, 59, tzinfo=UTC)) is True

    due = [
        {"recipe_id": "a1", "agent_id": "a", "next_run_at": "2026-01-01T00:00:00Z"},
        {"recipe_id": "a2", "agent_id": "a", "next_run_at": "2026-01-01T00:05:00Z"},
        {"recipe_id": "b1", "agent_id": "b", "next_run_at": "2026-01-01T00:01:00Z"},
        {
            "recipe_id": "c1",
            "agent_id": "c",
            "next_run_at": "2026-01-01T00:02:00Z",
            "wake_policy": "skip_if_sleeping",
        },
    ]
    picked = select_fair_due_recipes(
        due, max_recipes=3, is_worker_awake=lambda aid: aid != "c"
    )
    assert [r["recipe_id"] for r in picked] == ["a1", "b1", "a2"]


@pytest.mark.asyncio
async def test_recall_format_extracts_integration_source_and_entity_card(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    await migrate_control_databases(settings)
    await migrate_memory_ops(settings)
    await seed_baseline_type_registry(settings)
    await ensure_entity_type_registered(settings, "Device")
    graph = GraphRepository.from_settings(settings)

    await graph.upsert_entity(
        entity_type="Device",
        canonical_name="LAB Lamp",
        scope="user",
        owner_id="usr_primary",
        entity_id="dev_lamp",
        properties={"ip_address": "192.168.0.45", "manufacturer": "Philips"},
        origin="harvest",
        source="integration:home-assistant-1",
    )

    lines, had_harvest = format_memory_context(
        [
            {
                "statement": "LAB Lamp is located in LAB",
                "subject_id": "dev_lamp",
                "source_type": "harvest",
                "source_ref": "integration:home-assistant-1",
                "last_confirmed_at": "2026-12-30T10:00:00Z",
            }
        ],
        graph=graph,
    )
    assert had_harvest is True
    assert "[home-assistant-1, as of 2026-12-30]" in lines[0]
    assert any("LAB Lamp (Device):" in ln and "ip_address=192.168.0.45" in ln for ln in lines)

    # Stale source marker appends ', not refreshed'
    stale_lines, _ = format_memory_context(
        [
            {
                "statement": "LAB Lamp is located in LAB",
                "subject_id": "dev_lamp",
                "source_type": "harvest",
                "source_ref": "integration:home-assistant-1",
                "last_confirmed_at": "2026-12-30T10:00:00Z",
            }
        ],
        graph=graph,
        stale_sources={"home-assistant-1"},
    )
    assert "not refreshed" in stale_lines[0]


@pytest.mark.asyncio
async def test_entity_vector_card_tombstone_guard_and_markdown_reconcile(tmp_path: Path) -> None:
    """Verify entity-card vector indexing, tombstone anti-resurrection, and Markdown sync."""
    from alberto.agents.bots.memory.embeddings import LocalHashEmbeddingProvider
    from alberto.agents.bots.memory.markdown import MarkdownManager
    from alberto.agents.bots.memory.ops_db import write_tombstone
    from alberto.agents.bots.memory.reconciler import MarkdownReconciler
    from alberto.agents.bots.memory.vector import VectorRepository
    from alberto.harvest.providers.base import HarvestEntity, ProviderHarvestResult
    from alberto.harvest.writer import HarvestWriter

    settings = Settings(data_dir=tmp_path)
    await migrate_control_databases(settings)
    await migrate_memory_ops(settings)
    await seed_baseline_type_registry(settings)
    graph = GraphRepository.from_settings(settings)
    vector = VectorRepository.from_settings(LocalHashEmbeddingProvider(), settings=settings)
    writer = HarvestWriter(settings=settings, graph=graph, vector=vector)

    # Tombstone one StorageBox ID so HarvestWriter must skip it
    await write_tombstone(
        settings,
        target_id="storagebox_forgotten_box",
        target_kind="entity",
        scope="user",
        owner_id="usr_primary",
    )

    res = ProviderHarvestResult(
        entities=[
            HarvestEntity(
                key="box:1",
                entity_type="StorageBox",
                canonical_name="Antennas and Related",
                summary="Storage box XL-118",
                properties={"label": "XL-118", "item_count": 3},
                item_key="box:1",
            ),
            HarvestEntity(
                key="box:2",
                entity_type="StorageBox",
                canonical_name="Forgotten Box",
                summary="Should stay tombstoned",
                properties={"label": "XL-999"},
                item_key="box:2",
            ),
        ]
    )
    out = await writer.write_result(res, agent_id="invento-1", scope="user", owner_id="usr_primary")
    assert out.entities_saved == 1
    assert graph.get_entity_detail("storagebox_forgotten_box") is None

    # Entity card was indexed into VectorRepository for pure-property recall
    ov = vector.get_vector_overview(limit=20)
    assert any(
        e["source_kind"] == "entity" and "Antennas and Related" in e["document_text"]
        for e in ov["entries"]
    )

    # Direct on-disk Markdown note is discovered and indexed by MarkdownReconciler.reconcile_all()
    md = MarkdownManager.from_settings(settings)
    md_dir = settings.data_dir / "memory" / "markdown"
    md_dir.mkdir(parents=True, exist_ok=True)
    (md_dir / "router_guide.md").write_text(
        "---\ntitle: Router Guide\nscope: global\nowner_id: system\n---\n\nReset via 192.168.0.1\n",
        encoding="utf-8",
    )
    reconciler = MarkdownReconciler(settings=settings, markdown=md, vector=vector)
    sync_res = await reconciler.reconcile_all()
    assert sync_res["synced"] == 1
    ov2 = vector.get_vector_overview(limit=20)
    assert any("192.168.0.1" in e["document_text"] for e in ov2["entries"])
