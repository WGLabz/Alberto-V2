"""Contract guard & fixture unit tests for Deterministic Memory Harvest providers."""

from __future__ import annotations

from typing import Any

import pytest

from alberto.harvest.providers import PROVIDER_REGISTRY, get_provider_harvester
from alberto.harvest.providers.base import HarvestContext
from alberto.harvest.schemas import get_entity_property_schemas, normalize_entity_properties
from alberto.provisioning.catalog import list_provider_presets


class _FakeCaller:
    def __init__(self, responses: dict[str, list[dict[str, Any]]]) -> None:
        self._responses = {k: list(v) for k, v in responses.items()}
        self.called: list[tuple[str, str, dict[str, Any]]] = []

    async def call_tool(
        self, agent_id: str, tool_name: str, args: dict[str, Any]
    ) -> dict[str, Any]:
        self.called.append((agent_id, tool_name, dict(args)))
        q = self._responses.get(tool_name) or []
        if not q:
            return {"ok": True, "parsed": {}}
        return {"ok": True, "parsed": q.pop(0)}


def test_every_catalog_provider_has_harvest_registration() -> None:
    """CI guard: every OOB provider in catalog.py MUST be registered in PROVIDER_REGISTRY."""
    catalog_ids = {p.provider_id for p in list_provider_presets()}
    missing = sorted(catalog_ids - set(PROVIDER_REGISTRY.keys()))
    assert not missing, (
        f"Catalog providers missing deterministic harvest registration (or explicit skip): "
        f"{missing}. See docs/architecture/adding-an-integration.md"
    )
    for pid, harvester in PROVIDER_REGISTRY.items():
        assert harvester.provider_id == pid
        if harvester.mode == "deterministic":
            assert harvester.tools, f"Deterministic provider '{pid}' must declare tools"
        else:
            assert harvester.skip_reason, f"Skipped provider '{pid}' must declare skip_reason"


@pytest.mark.asyncio
async def test_home_assistant_and_iploom_extract_shared_mac_ip_aliases() -> None:
    ha_caller = _FakeCaller(
        {
            "ha_list_floors_areas": [
                {
                    "floors": [{"floor_id": "f1", "name": "Ground Floor"}],
                    "areas": [{"area_id": "lab", "name": "LAB", "floor_id": "f1"}],
                }
            ],
            "ha_get_zone": [
                {"zones": [{"id": "home", "name": "Home", "latitude": 18.5, "longitude": 73.9}]}
            ],
            "ha_get_device": [
                {
                    "devices": [
                        {
                            "id": "ha_dev_1",
                            "name": "LAB Table Lamp",
                            "manufacturer": "Philips",
                            "model": "Wiz Bulb",
                            "area_id": "lab",
                            "connections": [["mac", "AA-BB-CC-DD-EE-FF"]],
                            "configuration_url": "http://192.168.0.45",
                        }
                    ],
                    "has_more": False,
                }
            ],
        }
    )
    ha_ctx = HarvestContext(
        agent_id="home-assistant-1",
        integration_id="int_ha",
        provider_id="home_assistant",
        owner_id="usr_primary",
        owner_name="Bikash",
        scope="user",
        integration_entity_id="integration_home_assistant_1",
        caller=ha_caller,
    )
    ha_harv = get_provider_harvester("home_assistant")
    assert ha_harv is not None
    ha_res = await ha_harv.harvest(ha_ctx)

    # Verify only declared tools called (no logs/services/diagnostics)
    assert {c[1] for c in ha_caller.called} == {
        "ha_list_floors_areas",
        "ha_get_zone",
        "ha_get_device",
    }
    ha_dev = next(e for e in ha_res.entities if e.entity_type == "Device")
    assert ha_dev.aliases["mac"] == "aa:bb:cc:dd:ee:ff"
    assert ha_dev.aliases["ip"] == "192.168.0.45"
    assert ha_dev.item_key == "device:ha_dev_1"
    assert any(ed.predicate == "IN_AREA" for ed in ha_res.edges)

    # Now IPLoom sees the same device under a different hostname with the same MAC
    ip_caller = _FakeCaller(
        {
            "list_groups": [{"groups": [{"id": "g1", "name": "IoT VLAN"}]}],
            "list_devices": [
                {
                    "devices": [
                        {
                            "id": "ip_dev_9",
                            "hostname": "wiz-lamp-01",
                            "mac_address": "aa:bb:cc:dd:ee:ff",
                            "ip_address": "192.168.0.45",
                            "vlan": 20,
                            "group_id": "g1",
                        }
                    ]
                }
            ],
            "list_service_monitors": [{"monitors": []}],
        }
    )
    ip_ctx = HarvestContext(
        agent_id="iploom-1",
        integration_id="int_ip",
        provider_id="iploom",
        owner_id="usr_primary",
        owner_name="Bikash",
        scope="user",
        integration_entity_id="integration_iploom_1",
        caller=ip_caller,
    )
    ip_harv = get_provider_harvester("iploom")
    assert ip_harv is not None
    ip_res = await ip_harv.harvest(ip_ctx)
    ip_dev = next(e for e in ip_res.entities if e.entity_type == "Device")
    assert ip_dev.aliases["mac"] == "aa:bb:cc:dd:ee:ff"
    assert ip_dev.aliases["ip"] == "192.168.0.45"
    props = normalize_entity_properties("Device", ip_dev.properties)
    assert props["vlan"] == "20"
    assert props["ip_address"] == "192.168.0.45"


@pytest.mark.asyncio
async def test_google_calendar_stores_upcoming_events_property_and_skips_gmail_drive() -> None:
    assert get_provider_harvester("gmail").mode == "skip"  # type: ignore[union-attr]
    assert get_provider_harvester("google_drive").mode == "skip"  # type: ignore[union-attr]

    caller = _FakeCaller(
        {
            "list_calendars": [{"items": [{"id": "primary", "summary": "Primary"}]}],
            "list_events": [
                {
                    "items": [
                        {
                            "id": "ev2",
                            "summary": "Dentist",
                            "start": {"dateTime": "2027-01-02T10:00:00Z"},
                            "location": "City Clinic",
                            "status": "confirmed",
                        },
                        {
                            "id": "ev1",
                            "summary": "Standup",
                            "start": {"dateTime": "2027-01-01T09:30:00Z"},
                            "status": "confirmed",
                        },
                        {
                            "id": "ev_cancel",
                            "summary": "Cancelled Sync",
                            "start": {"dateTime": "2027-01-01T12:00:00Z"},
                            "status": "cancelled",
                        },
                    ]
                }
            ],
        }
    )
    ctx = HarvestContext(
        agent_id="google-calendar-1",
        integration_id="int_gcal",
        provider_id="google_calendar",
        owner_id="usr_primary",
        owner_name="Bikash",
        scope="user",
        integration_entity_id="integration_google_calendar_1",
        caller=caller,
    )
    harv = get_provider_harvester("google_calendar")
    assert harv is not None
    res = await harv.harvest(ctx)

    # Single Integration entity with sorted upcoming_events array (no Event node flood)
    assert len(res.entities) == 1
    ent = res.entities[0]
    assert ent.key == "__integration__"
    assert ent.entity_type == "Integration"
    props = normalize_entity_properties("Integration", ent.properties)
    assert props["upcoming_events_count"] == 2
    assert props["upcoming_events"] == [
        "2027-01-01 09:30 — Standup",
        "2027-01-02 10:00 — Dentist @ City Clinic",
    ]
    assert any(
        e.source_key == "__owner__"
        and e.predicate == "USES_INTEGRATION"
        and e.target_key == "__integration__"
        for e in res.edges
    )
    schemas = get_entity_property_schemas()
    assert "Device" in schemas and "Person" in schemas and "Integration" in schemas
    assert any(
        f["key"] == "upcoming_events" and f["kind"] == "list" for f in schemas["Integration"]
    )

