"""End-to-end tests for Deterministic HarvestWriter, HarvestPipeline, Locks & Midnight Vetting."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from alberto.agents.bots.memory.graph import GraphRepository
from alberto.agents.bots.memory.ops_db import (
    ensure_entity_type_registered,
    ensure_predicate_registered,
    migrate_memory_ops,
    seed_baseline_type_registry,
)
from alberto.core.config import Settings
from alberto.core.db import migrate_control_databases
from alberto.harvest.pipeline import HarvestPipeline
from alberto.harvest.providers import get_provider_harvester
from alberto.harvest.providers.base import HarvestContext
from alberto.harvest.vetting import run_reverse_vetting
from alberto.harvest.writer import HarvestWriter
from alberto.stores import harvest as store


class _StubCaller:
    def __init__(self, responses: dict[tuple[str, str], dict[str, Any]]) -> None:
        self._responses = responses

    async def call_tool(
        self, agent_id: str, tool_name: str, args: dict[str, Any]
    ) -> dict[str, Any]:
        _ = args
        return {"ok": True, "parsed": self._responses.get((agent_id, tool_name), {})}


@pytest.mark.asyncio
async def test_cross_integration_device_fusion_user_locks_and_midnight_vetting(
    tmp_path: Path,
) -> None:
    settings = Settings(data_dir=tmp_path)
    await migrate_control_databases(settings)
    await migrate_memory_ops(settings)
    await seed_baseline_type_registry(settings)
    await ensure_entity_type_registered(settings, "Integration")
    await ensure_entity_type_registered(settings, "Device")
    await ensure_predicate_registered(settings, "TRACKED_BY")
    auto_db = settings.control_db_path("automation")
    graph = GraphRepository.from_settings(settings)
    writer = HarvestWriter(settings=settings, graph=graph)

    # Seed owner & integration nodes
    await graph.upsert_entity(
        entity_type="Person",
        canonical_name="Bikash",
        scope="user",
        owner_id="usr_primary",
        entity_id="owner",
    )
    await graph.upsert_entity(
        entity_type="Integration",
        canonical_name="Home Assistant",
        scope="user",
        owner_id="usr_primary",
        entity_id="int_ha",
    )
    await graph.upsert_entity(
        entity_type="Integration",
        canonical_name="IPLoom Network",
        scope="user",
        owner_id="usr_primary",
        entity_id="int_ip",
    )

    caller = _StubCaller(
        {
            ("ha-1", "ha_list_floors_areas"): {
                "areas": [{"area_id": "lab", "name": "LAB"}],
                "floors": [],
            },
            ("ha-1", "ha_get_zone"): {"zones": []},
            ("ha-1", "ha_get_device"): {
                "devices": [
                    {
                        "id": "d_lamp",
                        "name": "LAB Table Lamp",
                        "manufacturer": "Philips",
                        "model": "Wiz",
                        "area_id": "lab",
                        "connections": [["mac", "aa:bb:cc:dd:ee:ff"]],
                    }
                ],
                "has_more": False,
            },
            ("ip-1", "list_groups"): {"groups": []},
            ("ip-1", "list_devices"): {
                "devices": [
                    {
                        "id": "ip_99",
                        "hostname": "wiz-lamp",
                        "mac_address": "aa:bb:cc:dd:ee:ff",
                        "ip_address": "192.168.0.45",
                        "vlan": 20,
                    }
                ]
            },
            ("ip-1", "list_service_monitors"): {"monitors": []},
        }
    )

    # 1. Harvest HA -> writes Device with manufacturer/model/area + IN_AREA edge (0 PROP_* facts)
    ha_ctx = HarvestContext(
        agent_id="ha-1",
        integration_id="int_ha",
        provider_id="home_assistant",
        owner_id="usr_primary",
        owner_name="Bikash",
        scope="user",
        integration_entity_id="int_ha",
        caller=caller,
    )
    ha_res = await get_provider_harvester("home_assistant").harvest(ha_ctx)  # type: ignore[union-attr]
    ha_out = await writer.write_result(
        ha_res,
        agent_id="ha-1",
        scope="user",
        owner_id="usr_primary",
        builtin_keys={"__owner__": "owner", "__integration__": "int_ha"},
    )
    assert ha_out.entities_saved == 2  # Area + Device
    assert ha_out.facts_saved == 2  # IN_AREA + MONITORED_BY (zero PROP_* facts!)

    # 2. User manually overrides ip_address on that Device -> locks properties.ip_address
    lamp_eid = ha_out.key_to_entity_id["ha_device:d_lamp"]
    await graph.upsert_entity(
        entity_type="Device",
        canonical_name="LAB Table Lamp",
        scope="user",
        owner_id="usr_primary",
        entity_id=lamp_eid,
        properties={"ip_address": "192.168.0.99"},
        origin="user",
    )

    # 3. Harvest IPLoom -> fuses onto the EXACT same lamp_eid via MAC!
    #    Adds vlan='20' & hostname='wiz-lamp', but preserves locked ip_address='192.168.0.99'!
    ip_ctx = HarvestContext(
        agent_id="ip-1",
        integration_id="int_ip",
        provider_id="iploom",
        owner_id="usr_primary",
        owner_name="Bikash",
        scope="user",
        integration_entity_id="int_ip",
        caller=caller,
    )
    ip_res = await get_provider_harvester("iploom").harvest(ip_ctx)  # type: ignore[union-attr]
    ip_out = await writer.write_result(
        ip_res,
        agent_id="ip-1",
        scope="user",
        owner_id="usr_primary",
        builtin_keys={"__owner__": "owner", "__integration__": "int_ip"},
    )
    assert ip_out.key_to_entity_id["iploom_device:ip_99"] == lamp_eid
    assert len(ip_out.conflicts) == 1  # ip_address was user-locked!

    detail = graph.get_entity_detail(lamp_eid)
    assert detail is not None
    import json

    props = json.loads(detail["properties_json"])
    assert props["manufacturer"] == "Philips"
    assert props["vlan"] == "20"
    assert props["ip_address"] == "192.168.0.99"  # User lock won!

    # 4. Midnight reverse-vetting: active recipe with only OTHER item -> closes stale lamp facts
    await store.upsert_recipe(
        auto_db,
        recipe_id="hrec_ha",
        agent_id="ha-1",
        tool_name="ha_get_device",
        source="template",
        spec_json="{}",
        interval_sec=1800,
        volatility="slow",
        wake_policy="wake",
        scope="user",
        owner_id="usr_primary",
        enabled=True,
        status="active",
        schema_hash="det",
    )
    await store.apply_item_deltas(
        auto_db,
        recipe_id="hrec_ha",
        upserts=[("device:other_device", "sha_other", "{}")],
        deletes=[],
        now_iso="2026-12-31T00:05:00Z",
    )
    pipeline = HarvestPipeline(settings=settings, caller=caller, writer=writer)
    vet = await run_reverse_vetting(
        automation_db=auto_db,
        graph=graph,
        pipeline=pipeline,
        local_date_str="2026-12-31",
    )
    assert vet["status"] == "ok"
    assert vet["stale_entities"] == 1
    assert vet["facts_closed"] == 2  # Only HA's IN_AREA + MONITORED_BY closed; IPLoom preserved!

    # Verify IPLoom's TRACKED_BY fact is still active on the fused lamp entity
    active_preds = {
        str(r["predicate"])
        for r in graph._conn.execute(
            "SELECT predicate FROM Fact WHERE subject_id = ? AND status = 'active'",
            (lamp_eid,),
        ).fetchall()
    }
    assert "TRACKED_BY" in active_preds
    assert "IN_AREA" not in active_preds


@pytest.mark.asyncio
async def test_pipeline_run_once_delta_suppression_locks_and_scope_preservation(
    tmp_path: Path,
) -> None:
    """Verify HarvestPipeline.run_once(): delta no_delta, locked-fact conflict, global scope."""
    settings = Settings(data_dir=tmp_path)
    await migrate_control_databases(settings)
    await migrate_memory_ops(settings)
    await seed_baseline_type_registry(settings)
    await ensure_entity_type_registered(settings, "Integration")
    await ensure_entity_type_registered(settings, "Device")
    await ensure_predicate_registered(settings, "TRACKED_BY")
    auto_db = settings.control_db_path("automation")
    graph = GraphRepository.from_settings(settings)
    writer = HarvestWriter(settings=settings, graph=graph)

    # Seed a global Device with MAC so user-scoped harvest fuses without hijacking scope
    global_dev_id = await graph.upsert_entity(
        entity_type="Device",
        canonical_name="Shared NAS",
        scope="global",
        owner_id="system",
        entity_id="device_shared_nas",
        properties={"hostname": "nas-01"},
        origin="user",
    )
    graph.add_alias(
        entity_id=global_dev_id,
        kind="mac",
        value="11:22:33:44:55:66",
        scope="global",
        owner_id="system",
    )

    # Seed user-locked TRACKED_BY fact on the NAS to verify locked_conflict reporting
    await graph.upsert_fact(
        predicate="TRACKED_BY",
        subject_id=global_dev_id,
        object_id="int_ip",
        statement="Shared NAS is manually tracked",
        scope="user",
        owner_id="usr_primary",
        origin="user",
    )

    await store.upsert_recipe(
        auto_db,
        recipe_id="hrec_gcal",
        agent_id="gcal-1",
        tool_name="list_calendars",
        source="template",
        spec_json="{}",
        interval_sec=900,
        scope="user",
        owner_id="usr_primary",
    )
    await store.upsert_recipe(
        auto_db,
        recipe_id="hrec_gcal_ev",
        agent_id="gcal-1",
        tool_name="list_events",
        source="template",
        spec_json="{}",
        interval_sec=900,
        scope="user",
        owner_id="usr_primary",
    )
    await store.upsert_recipe(
        auto_db,
        recipe_id="hrec_ip",
        agent_id="ip-1",
        tool_name="list_devices",
        source="template",
        spec_json="{}",
        interval_sec=1800,
        scope="user",
        owner_id="usr_primary",
    )

    caller = _StubCaller(
        {
            ("gcal-1", "list_calendars"): {"items": [{"id": "primary", "summary": "Work"}]},
            ("gcal-1", "list_events"): {
                "items": [
                    {
                        "id": "e1",
                        "summary": "Review",
                        "start": {"dateTime": "2027-01-03T10:00:00Z"},
                    }
                ]
            },
            ("ip-1", "list_devices"): {
                "devices": [
                    {
                        "id": "nas1",
                        "hostname": "nas-01",
                        "mac_address": "11:22:33:44:55:66",
                        "ip_address": "192.168.0.10",
                    }
                ]
            },
        }
    )

    meta = {
        "gcal-1": {
            "provider_id": "google_calendar",
            "integration_id": "int_gcal",
            "integration_entity_id": "int_gcal",
            "integration_name": "Work Calendar",
            "owner_id": "usr_primary",
            "owner_name": "Bikash",
            "scope": "user",
        },
        "ip-1": {
            "provider_id": "iploom",
            "integration_id": "int_ip",
            "integration_entity_id": "int_ip",
            "integration_name": "IPLoom",
            "owner_id": "usr_primary",
            "owner_name": "Bikash",
            "scope": "user",
        },
    }
    pipeline = HarvestPipeline(
        settings=settings,
        caller=caller,
        writer=writer,
        agent_meta_lookup=lambda: meta,
    )

    # First run: saves entities, reports locked_conflict, preserves global scope & custom name
    r1 = await pipeline.run_once(trigger="manual")
    assert r1["status"] == "ok"
    assert r1["entities_saved"] >= 2
    assert r1["conflicts"] >= 1  # user-locked TRACKED_BY conflict surfaced!

    nas = graph.get_entity_detail(global_dev_id)
    assert nas is not None
    assert nas["scope"] == "global"
    assert nas["owner_id"] == "system"

    cal_ent = graph.get_entity_detail("int_gcal")
    assert cal_ent is not None
    assert cal_ent["canonical_name"] == "Work Calendar"

    # Second run with identical data: volatile synced_at excluded -> clean no_delta!
    r2 = await pipeline.run_once(trigger="manual")
    assert r2["status"] == "no_delta"
    assert r2["added"] == 0
    assert r2["changed"] == 0
    assert r2["entities_saved"] == 0

    # Delete single recipe works cleanly via store.delete_recipe
    assert await store.delete_recipe(auto_db, "hrec_ip") == 1
    assert await store.get_recipe(auto_db, "hrec_ip") is None


@pytest.mark.asyncio
async def test_partial_tool_failure_preserves_harvest_items_and_global_scope_visible(
    tmp_path: Path,
) -> None:
    """Partial tool error must not wipe prior harvest_items; global scope uses global:system."""
    settings = Settings(data_dir=tmp_path)
    await migrate_control_databases(settings)
    await migrate_memory_ops(settings)
    await seed_baseline_type_registry(settings)
    await ensure_entity_type_registered(settings, "Integration")
    auto_db = settings.control_db_path("automation")
    graph = GraphRepository.from_settings(settings)
    writer = HarvestWriter(settings=settings, graph=graph)

    for idx, tool in enumerate(("ha_list_floors_areas", "ha_get_zone", "ha_get_device")):
        await store.upsert_recipe(
            auto_db,
            recipe_id=f"hrec_ha_{idx}",
            agent_id="ha-1",
            tool_name=tool,
            source="template",
            spec_json="{}",
            interval_sec=1800,
            scope="global",
            owner_id=None,
        )

    class _FlakyCaller:
        fail_devices = False

        async def call_tool(
            self, agent_id: str, tool_name: str, args: dict[str, Any]
        ) -> dict[str, Any]:
            _ = (agent_id, args)
            if tool_name == "ha_list_floors_areas":
                return {"ok": True, "parsed": {"areas": [{"area_id": "lab", "name": "LAB"}]}}
            if tool_name == "ha_get_zone":
                return {"ok": True, "parsed": {"zones": []}}
            if tool_name == "ha_get_device":
                if self.fail_devices:
                    return {"ok": False, "error": "timeout"}
                return {
                    "ok": True,
                    "parsed": {"devices": [{"id": "d1", "name": "Desk Lamp", "area_id": "lab"}]},
                }
            return {"ok": True, "parsed": {}}

    caller = _FlakyCaller()
    meta = {
        "ha-1": {
            "provider_id": "home_assistant",
            "integration_id": "int_ha",
            "integration_entity_id": "int_ha",
            "integration_name": "Home Assistant",
            "owner_id": "system",
            "owner_name": "Bikash",
            "scope": "global",
        }
    }
    pipeline = HarvestPipeline(
        settings=settings,
        caller=caller,
        writer=writer,
        agent_meta_lookup=lambda: meta,
    )

    # Run 1 (only pass 1 recipe_id to verify sibling tools still run, and global:system visibility)
    r1 = await pipeline.run_once(trigger="schedule", recipe_ids=["hrec_ha_0"])
    assert r1["status"] == "ok"
    assert r1["entities_saved"] == 2
    snap = graph.get_graph_snapshot(authorized_scope_keys={"global:system"})
    assert any(n["label"] == "Desk Lamp" for n in snap["nodes"])

    # Run 2: ha_get_device times out while ha_list_floors_areas succeeds -> d1 must NOT be deleted!
    caller.fail_devices = True
    r2 = await pipeline.run_once(trigger="schedule")
    assert r2["removed"] == 0
    active_keys = await store.list_active_item_keys_by_agent(auto_db)
    assert "device:d1" in active_keys.get("ha-1", set())

    # Rebuild: lock one property on Desk Lamp, then rebuild -> purges & re-sweeps while keeping lock
    caller.fail_devices = False
    lamp = next(n for n in snap["nodes"] if n["label"] == "Desk Lamp")
    await graph.upsert_entity(
        entity_type="Device",
        canonical_name="Desk Lamp",
        scope="global",
        owner_id="system",
        entity_id=lamp["id"],
        properties={"ip_address": "192.168.0.250"},
        origin="user",
    )
    reb = await pipeline.rebuild()
    assert reb["status"] == "ok"
    assert reb["purged_facts"] >= 2
    assert reb["cleared_items"] >= 2
    assert reb["entities_saved"] == 2
    import json

    lamp_after = graph.get_entity_detail(lamp["id"])
    assert lamp_after is not None
    assert json.loads(lamp_after["properties_json"])["ip_address"] == "192.168.0.250"
