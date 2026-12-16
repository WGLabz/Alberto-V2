"""Unit & API tests for BKL-01 Built-In Provider Presets, catalog ETag, and vault isolation."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr

from alberto.core.config import Settings
from alberto.core.db import migrate_control_databases, open_sqlite
from alberto.core.vault import CredentialVault
from alberto.hub.app import create_hub_app
from alberto.launcher.supervisor import WorkerLauncher
from alberto.models.domain.mcp import DiscoveredMCPTool, MCPServerConfig
from alberto.provisioning.catalog import (
    build_preset_server_config,
    catalog_etag,
    get_provider_preset,
    list_provider_presets,
    resolve_secret_placeholders,
)
from alberto.provisioning.service import ProvisioningService
from alberto.stores.registry import upsert_llm_endpoint


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        backup_dir=tmp_path / "backups",
        auth_username="admin",
        auth_password=SecretStr("secret-pass-123"),
    )


def test_builtin_catalog_covers_all_bkl01_providers_and_trust_zones() -> None:
    presets = list_provider_presets()
    by_id = {p.provider_id: p for p in presets}

    expected_ids = {
        "google_calendar",
        "gmail",
        "github",
        "notion",
        "caldav_imap",
        "home_assistant",
        "custom_mcp",
    }
    assert expected_ids.issubset(by_id.keys())

    # Untrusted external content providers MUST default to untrusted_input zone
    for pid in ("gmail", "github", "notion", "caldav_imap"):
        assert by_id[pid].trust_zone == "untrusted_input"

    assert by_id["home_assistant"].optional is True
    assert by_id["home_assistant"].category == "smart_home"
    assert by_id["google_calendar"].category == "calendar"


def test_build_preset_and_resolve_secret_placeholders_without_mutation() -> None:
    ha = get_provider_preset("home_assistant")
    assert ha is not None
    assert ha.auth_method == "none"

    base_cfg = build_preset_server_config(ha)
    assert base_cfg.server_id == "home_assistant"
    assert base_cfg.transport == "http"
    assert base_cfg.url == "${HA_MCP_URL}"
    assert base_cfg.headers == {}

    secret_url = "http://192.168.1.50:8123/api/webhook/ha_mcp_super_secret_xyz"
    resolved = resolve_secret_placeholders(base_cfg, {"HA_MCP_URL": secret_url})
    assert resolved.url == secret_url
    assert resolved.headers == {}
    assert resolved.env["HA_MCP_URL"] == secret_url
    # Original config MUST remain sanitized for registry.db persistence
    assert "ha_mcp_super_secret_xyz" not in base_cfg.model_dump_json()


@pytest.mark.asyncio
async def test_catalog_endpoint_etag_and_preset_provisioning_vault_isolation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _make_settings(tmp_path)
    await migrate_control_databases(settings)
    await upsert_llm_endpoint(
        endpoint_id=settings.default_llm_endpoint_id,
        display_name="Test oMLX",
        provider_type="openai_compatible",
        base_url="http://127.0.0.1:8001/v1",
        default_model=settings.default_llm_model,
        is_default_master=True,
        is_default_specialist=True,
        settings=settings,
    )

    discovered_cfgs: list[MCPServerConfig] = []

    async def _fake_discover(
        self: ProvisioningService, server_cfg: MCPServerConfig
    ) -> list[DiscoveredMCPTool]:
        discovered_cfgs.append(server_cfg)
        return [
            DiscoveredMCPTool(
                server_id=server_cfg.server_id,
                tool_name="list_issues",
                description="List GitHub issues",
                read_only_hint=True,
            ),
            DiscoveredMCPTool(
                server_id=server_cfg.server_id,
                tool_name="delete_issue",
                description="Delete a GitHub issue",
                destructive_hint=True,
            ),
        ]

    monkeypatch.setattr(ProvisioningService, "discover_mcp_tools", _fake_discover)

    app = create_hub_app(settings)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        login = await client.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "secret-pass-123"},
        )
        assert login.status_code == 200
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        # 1. GET /api/v1/integrations/catalog returns presets + ETag
        cat = await client.get("/api/v1/integrations/catalog", headers=headers)
        assert cat.status_code == 200
        etag = cat.headers["etag"]
        assert etag == catalog_etag()
        ids = {item["provider_id"] for item in cat.json()["items"]}
        expected = {
            "google_calendar",
            "gmail",
            "github",
            "notion",
            "caldav_imap",
            "home_assistant",
        }
        assert expected <= ids

        # 2. Conditional GET with matching If-None-Match returns 304
        not_mod = await client.get(
            "/api/v1/integrations/catalog",
            headers={**headers, "If-None-Match": etag},
        )
        assert not_mod.status_code == 304

        # 3. POST /api/v1/integrations with preset + secret (no explicit server_cfg)
        secret_pat = "github_pat_never_in_registry_123"
        create_resp = await client.post(
            "/api/v1/integrations",
            headers={**headers, "Idempotency-Key": "preset-gh-1"},
            json={
                "provider_id": "github",
                "display_label": "Work GitHub",
                "secrets": {"GITHUB_PERSONAL_ACCESS_TOKEN": secret_pat},
            },
        )
        assert create_resp.status_code == 200, create_resp.text
        created = create_resp.json()
        int_id = created["integration_instance_id"]
        agent_id = created["agent_id"]

        # 4. GET /api/v1/integrations includes 1:1 agent_id and lifecycle status
        listed = await client.get("/api/v1/integrations", headers=headers)
        assert listed.status_code == 200
        rows = listed.json()["items"]
        matched = next(r for r in rows if r["id"] == int_id)
        assert matched["agent_id"] == agent_id
        assert matched["status"] == "pending_review"

        # 5. Activating the provisioned bot transitions status -> active (and unknown -> 404)
        act = await client.post(
            f"/api/v1/provisioning/{agent_id}/activate",
            headers={**headers, "Idempotency-Key": "activate-gh-1"},
        )
        assert act.status_code == 200
        assert act.json()["status"] == "active"

        listed_after = await client.get("/api/v1/integrations", headers=headers)
        matched_after = next(r for r in listed_after.json()["items"] if r["id"] == int_id)
        assert matched_after["status"] == "active"

        missing = await client.post(
            "/api/v1/provisioning/agt_does_not_exist/activate",
            headers={**headers, "Idempotency-Key": "activate-missing-1"},
        )
        assert missing.status_code == 404

    # Discovery received the resolved Bearer token
    assert len(discovered_cfgs) == 1
    assert discovered_cfgs[0].headers["Authorization"] == f"Bearer {secret_pat}"

    # registry.db stores sanitized placeholder config & preset metadata (NEVER raw secret)
    async with open_sqlite(settings.control_db_path("registry")) as conn:
        cur = await conn.execute(
            (
                "SELECT provider_id, auth_method, endpoint_config_json "
                "FROM integration_instances WHERE id = ?"
            ),
            (int_id,),
        )
        int_row = await cur.fetchone()
        assert int_row is not None
        assert int_row["provider_id"] == "github"
        assert int_row["auth_method"] == "bearer"
        assert secret_pat not in str(int_row["endpoint_config_json"])
        assert "${GITHUB_PERSONAL_ACCESS_TOKEN}" in str(int_row["endpoint_config_json"])

        acur = await conn.execute(
            "SELECT category, trust_zone, allow_shell, allow_host_fs FROM agents WHERE id = ?",
            (agent_id,),
        )
        agent_row = await acur.fetchone()
        assert agent_row is not None
        assert agent_row["category"] == "homelab"
        assert agent_row["trust_zone"] == "untrusted_input"
        assert agent_row["allow_shell"] == 0
        assert agent_row["allow_host_fs"] == 0

    # vault.db stores the encrypted secret scoped to integration_instance/<int_id>
    vault = CredentialVault.from_settings(settings)
    stored = await vault.get_secret("integration_instance", int_id, "GITHUB_PERSONAL_ACCESS_TOKEN")
    assert stored == secret_pat

    # WorkerLauncher boot bundle resolves the vault secret into HTTP Authorization header
    launcher = WorkerLauncher(settings=settings, vault=vault)
    bundle, *_ = await launcher.build_boot_bundle(agent_id, port=8200)
    gh_server = next(s for s in bundle.mcp_servers if s.server_id == "github")
    assert gh_server.headers["Authorization"] == f"Bearer {secret_pat}"


@pytest.mark.asyncio
async def test_mcp_oauth2_discovery_dcr_pkce_and_ha_mcp_provisioning(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from alberto.provisioning.oauth import OAuth2PKCEService, discover_mcp_oauth_endpoints

    settings = _make_settings(tmp_path)
    await migrate_control_databases(settings)
    await upsert_llm_endpoint(
        endpoint_id=settings.default_llm_endpoint_id,
        display_name="Test oMLX",
        provider_type="openai_compatible",
        base_url="http://127.0.0.1:8001/v1",
        default_model=settings.default_llm_model,
        is_default_master=True,
        is_default_specialist=True,
        settings=settings,
    )

    dcr_calls: list[dict[str, object]] = []
    token_calls: list[str] = []

    def _mock_oauth_handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/.well-known/oauth-protected-resource/mcp":
            return httpx.Response(
                200,
                json={
                    "authorization_servers": ["https://ha-mcp.example.com"],
                    "scopes_supported": ["ha:read", "ha:write"],
                },
            )
        if path == "/.well-known/oauth-authorization-server":
            return httpx.Response(
                200,
                json={
                    "issuer": "https://ha-mcp.example.com",
                    "authorization_endpoint": "https://ha-mcp.example.com/oauth/authorize",
                    "token_endpoint": "https://ha-mcp.example.com/oauth/token",
                    "registration_endpoint": "https://ha-mcp.example.com/oauth/register",
                },
            )
        if path == "/oauth/register":
            dcr_calls.append({"url": str(request.url)})
            return httpx.Response(
                201,
                json={"client_id": "dcr_client_ha_123"},
            )
        if path == "/oauth/token":
            body_text = request.content.decode("utf-8")
            token_calls.append(body_text)
            if "grant_type=refresh_token" in body_text:
                return httpx.Response(
                    200,
                    json={
                        "access_token": "ha_oauth_refreshed_tok",
                        "refresh_token": "ha_oauth_refresh_2",
                        "expires_in": 3600,
                    },
                )
            return httpx.Response(
                200,
                json={
                    "access_token": "ha_oauth_access_1",
                    "refresh_token": "ha_oauth_refresh_1",
                    "expires_in": 3600,
                },
            )
        return httpx.Response(404)

    vault = CredentialVault.from_settings(settings)
    async with httpx.AsyncClient(transport=httpx.MockTransport(_mock_oauth_handler)) as mock_cli:
        endpoints = await discover_mcp_oauth_endpoints(
            mcp_url="https://ha-mcp.example.com/mcp",
            provider_id="home_assistant",
            redirect_uri="http://localhost:8000/api/v1/oauth/callback",
            http_client=mock_cli,
        )
        assert endpoints.authorize_url == "https://ha-mcp.example.com/oauth/authorize"
        assert endpoints.token_url == "https://ha-mcp.example.com/oauth/token"
        assert endpoints.client_id == "dcr_client_ha_123"
        assert endpoints.include_offline_prompt is False
        assert len(dcr_calls) == 1

        oauth_svc = OAuth2PKCEService(vault, http_client=mock_cli)
        auth_url, state = oauth_svc.start_authorization(
            provider=endpoints,
            integration_instance_id="home-assistant",
            redirect_uri="http://localhost:8000/api/v1/oauth/callback",
        )
        assert "access_type=offline" not in auth_url
        assert "client_id=dcr_client_ha_123" in auth_url

        exchanged = await oauth_svc.exchange_code(state=state, code="auth-code-99")
        assert exchanged["provider_id"] == "home_assistant"

    assert (
        await vault.get_secret("integration_instance", "home-assistant", "OAUTH_TOKEN_URL")
        == "https://ha-mcp.example.com/oauth/token"
    )
    assert (
        await vault.get_secret("integration_instance", "home-assistant", "OAUTH_CLIENT_ID")
        == "dcr_client_ha_123"
    )

    discovered_cfgs: list[MCPServerConfig] = []

    async def _fake_discover(
        self: ProvisioningService, server_cfg: MCPServerConfig
    ) -> list[DiscoveredMCPTool]:
        discovered_cfgs.append(server_cfg)
        return [
            DiscoveredMCPTool(
                server_id=server_cfg.server_id,
                tool_name="ha_get_overview",
                description="Get Home Assistant overview",
                read_only_hint=True,
            ),
        ]

    monkeypatch.setattr(ProvisioningService, "discover_mcp_tools", _fake_discover)

    app = create_hub_app(settings)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        login = await client.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "secret-pass-123"},
        )
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        create_resp = await client.post(
            "/api/v1/integrations",
            headers={**headers, "Idempotency-Key": "preset-ha-oauth-1"},
            json={
                "provider_id": "home_assistant",
                "display_label": "Home Assistant",
                "url_override": "https://ha-mcp.example.com/mcp",
                "config_values": {"OAUTH_STAGING_ID": "home-assistant"},
            },
        )
        assert create_resp.status_code == 200, create_resp.text
        created = create_resp.json()
        int_id = created["integration_instance_id"]
        agent_id = created["agent_id"]

    # Discovery received the staged OAuth access token via auto-attached Authorization header
    assert len(discovered_cfgs) == 1
    assert discovered_cfgs[0].url == "https://ha-mcp.example.com/mcp"
    assert discovered_cfgs[0].headers["Authorization"] == "Bearer ha_oauth_access_1"

    # registry.db marks auth_method='oauth2_pkce' and keeps placeholder sanitized
    async with open_sqlite(settings.control_db_path("registry")) as conn:
        cur = await conn.execute(
            "SELECT auth_method, endpoint_config_json FROM integration_instances WHERE id = ?",
            (int_id,),
        )
        row = await cur.fetchone()
        assert row is not None
        assert row["auth_method"] == "oauth2_pkce"
        assert "ha_oauth_access_1" not in str(row["endpoint_config_json"])
        assert "${OAUTH_ACCESS_TOKEN}" in str(row["endpoint_config_json"])

    # Supervisor auto-refreshes dynamic OAuth token via stored OAUTH_TOKEN_URL
    async def _fake_rotate(
        self: OAuth2PKCEService,
        *,
        provider: object,
        integration_instance_id: str,
    ) -> str:
        assert getattr(provider, "token_url", None) == "https://ha-mcp.example.com/oauth/token"
        assert getattr(provider, "client_id", None) == "dcr_client_ha_123"
        assert integration_instance_id == int_id
        return "ha_oauth_refreshed_tok"

    monkeypatch.setattr(OAuth2PKCEService, "rotate_refresh_token", _fake_rotate)
    launcher = WorkerLauncher(settings=settings, vault=vault)
    bundle, *_ = await launcher.build_boot_bundle(agent_id, port=8201)
    ha_server = next(s for s in bundle.mcp_servers if s.server_id == "home_assistant")
    assert ha_server.url == "https://ha-mcp.example.com/mcp"
    assert ha_server.headers["Authorization"] == "Bearer ha_oauth_refreshed_tok"
