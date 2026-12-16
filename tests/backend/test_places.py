"""Tests for Graph Place CRUD via MemoryAPI, /api/v1/places, Maps-Bot injection & Pelias focus."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from alberto.agents.bots.memory import (
    GraphRepository,
    MarkdownManager,
    MemoryAPI,
    migrate_memory_ops,
    scope_token_for_user,
)
from alberto.core.config import Settings
from alberto.core.db import migrate_control_databases
from alberto.core.vault import CredentialVault
from alberto.hub.auth import AuthService
from alberto.hub.mesh import MeshHub
from alberto.api.internal.router import create_internal_router
from alberto.api.v1.places import create_places_v1_router
from alberto.mcps import maps_mcp


async def _init_memory(tmp_path: Path) -> tuple[Settings, GraphRepository, MemoryAPI]:
    cfg = Settings(data_dir=tmp_path)
    await migrate_control_databases(cfg)
    await migrate_memory_ops(cfg)
    graph = GraphRepository.from_settings(cfg)
    md = MarkdownManager.from_settings(cfg)
    api = MemoryAPI(settings=cfg, graph=graph, markdown=md, hmac_secret="test-secret")
    return cfg, graph, api


@pytest.mark.asyncio
async def test_memory_api_place_crud_scopes_and_default_origin(tmp_path: Path) -> None:
    cfg, graph, memory_api = await _init_memory(tmp_path)
    try:
        owner_tok = scope_token_for_user(
            "usr_primary",
            role="owner",
            caller_agent_id="user:usr_primary",
            all_user_ids=["usr_primary", "usr_kid"],
        )
        kid_tok = scope_token_for_user(
            "usr_kid",
            role="child",
            caller_agent_id="user:usr_kid",
            all_user_ids=["usr_kid"],
        )

        # Unpinned Graph Place extracted by conversation
        dentist_id = await graph.upsert_entity(
            entity_type="Place",
            canonical_name="Dentist Clinic",
            scope="global",
            owner_id="system",
            summary="Near Main Street",
        )

        # Pinning "Dentist Clinic" upgrades the existing unpinned node in place (no duplicate)
        dentist_pinned = await memory_api.upsert_place(
            owner_tok,
            name="Dentist Clinic",
            lat=18.55,
            lon=73.82,
            scope="global",
            owner_id="system",
        )
        assert dentist_pinned["id"] == dentist_id
        assert dentist_pinned["pinned"] is True
        await memory_api.delete_place(owner_tok, entity_id=dentist_id)

        # Re-add unpinned Dentist Clinic for remaining assertions
        await graph.upsert_entity(
            entity_type="Place",
            canonical_name="Dentist Clinic",
            scope="global",
            owner_id="system",
            summary="Near Main Street",
        )

        # Create Household Home (default origin) & Personal Office
        home = await memory_api.upsert_place(
            owner_tok,
            name="Home",
            lat=18.6041,
            lon=73.8174,
            aliases=["house"],
            address="Wakad, Pune",
            category="home",
            is_default_origin=True,
            scope="global",
            owner_id="system",
        )
        office = await memory_api.upsert_place(
            owner_tok,
            name="Office",
            lat=18.5912,
            lon=73.7389,
            aliases=["work", "desk"],
            category="work",
            scope="user",
            owner_id="usr_primary",
        )
        assert home["pinned"] is True
        assert home["is_default_origin"] is True
        assert office["aliases"] == ["work", "desk"]

        # Owner sees all 3 (Home, Office, unpinned Dentist Clinic)
        owner_places = memory_api.list_places(owner_tok, include_unpinned=True)
        assert [p["name"] for p in owner_places] == ["Home", "Office", "Dentist Clinic"]

        # Child sees Household Home + Dentist Clinic, NOT owner's personal Office
        kid_places = memory_api.list_places(kid_tok, include_unpinned=True)
        assert [p["name"] for p in kid_places] == ["Home", "Dentist Clinic"]

        # Format context for Maps Bot (default origin = Home)
        ctx = memory_api.format_places_context(owner_tok)
        assert "[Saved Places]" in ctx
        assert "Home (default origin; aliases: house): 18.60410, 73.81740" in ctx
        assert "Office (aliases: work, desk): 18.59120, 73.73890" in ctx
        assert "Dentist Clinic" not in ctx  # unpinned excluded from Maps Bot prompt

        # Transient mobile GPS overrides default origin marker
        ctx_gps = memory_api.format_places_context(
            owner_tok, client_location={"lat": 18.5204, "lon": 73.8567}
        )
        assert "Current GPS (default origin): 18.52040, 73.85670" in ctx_gps
        assert "Home (default origin" not in ctx_gps

        # Tombstone delete
        deleted = await memory_api.delete_place(owner_tok, entity_id=office["id"])
        assert deleted["purged"]["graph"] is True
        assert memory_api.get_place(owner_tok, office["id"]) is None
    finally:
        graph.close()


@pytest.mark.asyncio
async def test_places_v1_router_and_route_preview(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg, graph, memory_api = await _init_memory(tmp_path)
    try:
        auth = AuthService(cfg)
        await auth.ensure_primary_owner()
        vault = CredentialVault.from_settings(cfg)
        monkeypatch.setenv("ORS_API_KEY", "test-ors-key")

        captured_params: list[dict[str, Any]] = []

        async def _fake_get(self: httpx.AsyncClient, url: str, **kwargs: Any) -> httpx.Response:
            captured_params.append(dict(kwargs.get("params") or {}))
            return httpx.Response(
                200,
                json={
                    "features": [
                        {
                            "geometry": {"coordinates": [73.9197, 18.5822]},
                            "properties": {
                                "label": "Pune Airport, Pune, India",
                                "name": "Pune Airport",
                                "country": "India",
                            },
                        }
                    ]
                },
                request=httpx.Request("GET", url),
            )

        async def _fake_post(self: httpx.AsyncClient, url: str, **kwargs: Any) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "features": [
                        {
                            "geometry": {
                                "type": "LineString",
                                "coordinates": [[73.8174, 18.6041], [73.9197, 18.5822]],
                            },
                            "properties": {
                                "summary": {"distance": 15400.0, "duration": 1860.0},
                                "segments": [
                                    {"steps": [{"instruction": "Head east on Wakad Rd"}]}
                                ],
                            },
                        }
                    ]
                },
                request=httpx.Request("POST", url),
            )

        monkeypatch.setattr(httpx.AsyncClient, "get", _fake_get)
        monkeypatch.setattr(httpx.AsyncClient, "post", _fake_post)

        app = FastAPI()
        app.include_router(
            create_places_v1_router(settings=cfg, auth=auth, memory_api=memory_api, vault=vault)
        )
        tokens = await auth.login(
            username=cfg.auth_username,
            password=cfg.auth_password.get_secret_value(),
            device_name="pytest",
            platform="web",
        )
        headers = {"Authorization": f"Bearer {tokens.access_token}"}

        client = TestClient(app)
        # Create Home + Airport
        r_home = client.post(
            "/api/v1/places",
            headers=headers,
            json={
                "name": "Home",
                "lat": 18.6041,
                "lon": 73.8174,
                "category": "home",
                "is_default_origin": True,
            },
        )
        assert r_home.status_code == 201
        r_dest = client.post(
            "/api/v1/places",
            headers=headers,
            json={"name": "Airport", "lat": 18.5822, "lon": 73.9197, "category": "other"},
        )
        assert r_dest.status_code == 201
        dest_id = r_dest.json()["id"]

        # Search biases Pelias using Home focus.point
        r_search = client.get("/api/v1/places/search?q=Airport", headers=headers)
        assert r_search.status_code == 200
        assert r_search.json()["matches"][0]["name"] == "Pune Airport"
        assert captured_params[0]["focus.point.lat"] == pytest.approx(18.6041)
        assert captured_params[0]["focus.point.lon"] == pytest.approx(73.8174)

        # Route preview with omitted origin defaults to Home and returns Leaflet [lat, lon]
        r_route = client.post(
            "/api/v1/places/route",
            headers=headers,
            json={"destination_place_id": dest_id, "profile": "driving-car"},
        )
        assert r_route.status_code == 200
        body = r_route.json()
        assert body["origin"]["label"] == "Home"
        assert body["destination"]["label"] == "Airport"
        assert body["distance_km"] == 15.4
        assert body["duration_minutes"] == 31.0
        assert body["geometry"] == [[18.6041, 73.8174], [18.5822, 73.9197]]

        # PATCH visibility Household -> Personal persists scope & owner_id in Graph
        r_patch = client.patch(
            f"/api/v1/places/{dest_id}",
            headers=headers,
            json={"visibility": "personal"},
        )
        assert r_patch.status_code == 200
        assert r_patch.json()["scope"] == "user"
        assert r_patch.json()["owner_id"] == "usr_primary"

        # Child cannot PATCH or DELETE shared Household Home (403)
        home_id = r_home.json()["id"]
        await auth.create_user(
            username="kiddo",
            password="child-password-123",
            display_name="Kiddo",
            role="child",
        )
        kid_tokens = await auth.login(
            username="kiddo",
            password="child-password-123",
            device_name="pytest-kid",
            platform="web",
        )
        kid_headers = {"Authorization": f"Bearer {kid_tokens.access_token}"}
        assert (
            client.patch(
                f"/api/v1/places/{home_id}",
                headers=kid_headers,
                json={"name": "Hijacked"},
            ).status_code
            == 403
        )
        assert client.delete(f"/api/v1/places/{home_id}", headers=kid_headers).status_code == 403
    finally:
        graph.close()


@pytest.mark.asyncio
async def test_maps_only_injection_in_internal_master_ask_bot(tmp_path: Path) -> None:
    cfg, graph, memory_api = await _init_memory(tmp_path)
    try:
        tok = scope_token_for_user("usr_primary", role="owner", caller_agent_id="user:usr_primary")
        await memory_api.upsert_place(
            tok,
            name="Home",
            lat=18.6041,
            lon=73.8174,
            is_default_origin=True,
            scope="global",
            owner_id="system",
        )

        dispatched: list[dict[str, Any]] = []

        class _RecordingHub(MeshHub):
            async def ask_bot(self, **kwargs: Any) -> dict[str, Any]:
                dispatched.append(kwargs)
                return {"status": "online", "reply": "ok"}

        hub = _RecordingHub(cfg)
        hub.register_worker(
            agent_id="master",
            role="master",
            base_url="http://127.0.0.1:9001",
            worker_bearer_token="wb",
            hub_token="hub-master-tok",
        )
        app = FastAPI()
        app.include_router(create_internal_router(hub, settings=cfg, memory_api=memory_api))
        client = TestClient(app)
        headers = {"Authorization": "Bearer hub-master-tok"}

        # 1. Maps Bot receives [Saved Places]
        r1 = client.post(
            "/internal/mcp/master",
            headers=headers,
            json={
                "tool": "ask_bot",
                "arguments": {
                    "agent_id": "maps-abc123",
                    "instruction": "How far is the airport?",
                },
            },
        )
        assert r1.status_code == 200
        assert "[Saved Places]" in dispatched[0]["instruction"]
        assert "18.60410, 73.81740" in dispatched[0]["instruction"]

        # 2. Weather Bot (open_meteo) also receives [Saved Places]
        r_wx = client.post(
            "/internal/mcp/master",
            headers=headers,
            json={
                "tool": "ask_bot",
                "arguments": {
                    "agent_id": "open_meteo-wx001",
                    "instruction": "What is the weather at Home?",
                },
            },
        )
        assert r_wx.status_code == 200
        assert "[Saved Places]" in dispatched[1]["instruction"]

        # 3. Non-location bot does NOT get [Saved Places] bloated into its instruction
        r2 = client.post(
            "/internal/mcp/master",
            headers=headers,
            json={
                "tool": "ask_bot",
                "arguments": {
                    "agent_id": "github-def456",
                    "instruction": "List open PRs",
                },
            },
        )
        assert r2.status_code == 200
        assert dispatched[2]["instruction"] == "List open PRs"
    finally:
        graph.close()


@pytest.mark.asyncio
async def test_maps_mcp_focus_point_params(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ORS_API_KEY", "test-key")
    seen_params: list[dict[str, Any]] = []

    async def _fake_get(self: httpx.AsyncClient, url: str, **kwargs: Any) -> httpx.Response:
        seen_params.append(dict(kwargs.get("params") or {}))
        return httpx.Response(
            200,
            json={
                "features": [
                    {
                        "geometry": {"coordinates": [73.9197, 18.5822]},
                        "properties": {"label": "Pune Airport", "country": "India"},
                    }
                ]
            },
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "get", _fake_get)
    res = await maps_mcp.geocode_place(
        "Airport", limit=2, focus_lat=18.6041, focus_lon=73.8174
    )
    assert res["matches"][0]["label"] == "Pune Airport"
    assert res["matches"][0]["map_url"].startswith("/map?lat=18.582200&lon=73.919700&label=")
    assert seen_params[0]["focus.point.lat"] == pytest.approx(18.6041)
    assert seen_params[0]["focus.point.lon"] == pytest.approx(73.8174)


def test_mesh_hub_active_location_isolates_concurrent_users(tmp_path: Path) -> None:
    hub = MeshHub(Settings(data_dir=tmp_path))
    hub.set_active_location("sess_a", {"lat": 18.6041, "lon": 73.8174}, user_id="usr_a")
    assert hub.get_active_location("sess_a", user_id="usr_a") == {"lat": 18.6041, "lon": 73.8174}
    assert hub.get_active_location(None, user_id="usr_a") == {"lat": 18.6041, "lon": 73.8174}
    # User B must NEVER inherit User A's GPS
    assert hub.get_active_location("sess_b", user_id="usr_b") is None
    assert hub.get_active_location(None, user_id="usr_b") is None


@pytest.mark.asyncio
async def test_fused_maps_mcp_tomtom_live_traffic_and_ors_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TOMTOM_API_KEY", "tt-key")
    monkeypatch.setenv("ORS_API_KEY", "ors-key")

    async def _fake_tomtom_get(self: httpx.AsyncClient, url: str, **kwargs: Any) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "routes": [
                    {
                        "summary": {
                            "lengthInMeters": 14200,
                            "travelTimeInSeconds": 2040,
                            "noTrafficTravelTimeInSeconds": 1380,
                            "trafficDelayInSeconds": 660,
                        },
                        "guidance": {"instructions": [{"message": "Merge onto Baner Rd"}]},
                    }
                ]
            },
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "get", _fake_tomtom_get)
    res = await maps_mcp.get_route(
        "Home, 18.6041, 73.8174", "Office, 18.5912, 73.7389"
    )
    assert res["provider"] == "tomtom"
    assert res["live_traffic"] is True
    assert res["distance_km"] == 14.2
    assert res["duration_minutes"] == 34.0
    assert res["no_traffic_minutes"] == 23.0
    assert res["traffic_delay_minutes"] == 11.0
    assert res["traffic_status"] == "heavy"
    assert res["map_url"].startswith("/map?o_lat=18.604100")

    # If TomTom fails, transparently falls back to OpenRouteService
    async def _fail_get(self: httpx.AsyncClient, url: str, **kwargs: Any) -> httpx.Response:
        raise httpx.ConnectError("tomtom down")

    async def _fake_ors_post(self: httpx.AsyncClient, url: str, **kwargs: Any) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "routes": [
                    {
                        "summary": {"distance": 14000, "duration": 1440},
                        "segments": [{"steps": [{"instruction": "Turn left"}]}],
                    }
                ]
            },
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "get", _fail_get)
    monkeypatch.setattr(httpx.AsyncClient, "post", _fake_ors_post)
    fb = await maps_mcp.get_route(
        "Home, 18.6041, 73.8174", "Office, 18.5912, 73.7389"
    )
    assert fb["provider"] == "openrouteservice"
    assert fb["live_traffic"] is False
    assert fb["duration_minutes"] == 24.0


@pytest.mark.asyncio
async def test_patch_integration_updates_secrets_and_label(tmp_path: Path) -> None:
    from alberto.api.v1.core import create_core_v1_router
    from alberto.models.domain.mcp import DiscoveredMCPTool
    from alberto.models.llm.provisioning import ProposedAgentConfig, ProposedToolPolicy
    from alberto.provisioning.service import ProvisioningService
    from alberto.stores.provisioning import stage_mcp_integration_atomic

    cfg, graph, memory_api = await _init_memory(tmp_path)
    try:
        auth = AuthService(cfg)
        await auth.ensure_primary_owner()
        vault = CredentialVault.from_settings(cfg)
        hub = MeshHub(cfg)
        provisioning = ProvisioningService(cfg)

        await stage_mcp_integration_atomic(
            cfg.control_db_path("registry"),
            integration_instance_id="int_maps_1",
            provider_id="maps",
            display_label="Old Maps",
            integration_type="mcp_stdio",
            endpoint_cfg_json='{"transport":"stdio","command":"python","args":["-m","alberto.mcps.maps_mcp"],"env":{}}',
            schema_hash="h1",
            discovered=[
                DiscoveredMCPTool(server_id="maps", tool_name="get_route", description="Route")
            ],
            classes={"get_route": "read"},
            clamped=ProposedAgentConfig(
                name="Old Maps",
                summary="Maps",
                capabilities=["routing"],
                tags=["maps"],
                layer2_specialist_text="Prompt",
            ),
            policy_by_name={
                "get_route": ProposedToolPolicy(tool_name="get_route", permission_class="read")
            },
            agent_id="maps-111111",
            trust_zone="trusted_local",
            llm_endpoint_id=None,
            model_name=None,
            owner_user_id="usr_primary",
        )
        await vault.put_secret("integration_instance", "int_maps_1", "ORS_API_KEY", "ors-orig")

        app = FastAPI()
        app.include_router(
            create_core_v1_router(
                settings=cfg,
                auth=auth,
                hub=hub,
                vault=vault,
                provisioning=provisioning,
                memory_api=memory_api,
            )
        )
        tokens = await auth.login(
            username=cfg.auth_username,
            password=cfg.auth_password.get_secret_value(),
            device_name="pytest",
            platform="web",
        )
        headers = {"Authorization": f"Bearer {tokens.access_token}"}
        client = TestClient(app)

        # GET detail shows configured secret keys (never plaintext)
        r_get = client.get("/api/v1/integrations/int_maps_1", headers=headers)
        assert r_get.status_code == 200
        assert r_get.json()["configured_secret_keys"] == ["ORS_API_KEY"]

        # PATCH adds TOMTOM_API_KEY and renames label while keeping ORS_API_KEY intact
        r_patch = client.patch(
            "/api/v1/integrations/int_maps_1",
            headers=headers,
            json={
                "display_label": "Maps Bot",
                "secrets": {"TOMTOM_API_KEY": "tt-new", "ORS_API_KEY": ""},
            },
        )
        assert r_patch.status_code == 200
        body = r_patch.json()
        assert body["display_label"] == "Maps Bot"
        assert body["configured_secret_keys"] == ["ORS_API_KEY", "TOMTOM_API_KEY"]
        assert await vault.get_secret("integration_instance", "int_maps_1", "ORS_API_KEY") == "ors-orig"
        assert await vault.get_secret("integration_instance", "int_maps_1", "TOMTOM_API_KEY") == "tt-new"
    finally:
        graph.close()
