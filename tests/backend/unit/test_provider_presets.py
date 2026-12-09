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

    base_cfg = build_preset_server_config(
        ha,
        url_override="http://192.168.1.50:8123/mcp_server/sse",
    )
    assert base_cfg.server_id == "home_assistant"
    assert base_cfg.transport == "http"
    assert base_cfg.url == "http://192.168.1.50:8123/mcp_server/sse"
    assert base_cfg.headers["Authorization"] == "Bearer ${HA_LONG_LIVED_TOKEN}"

    resolved = resolve_secret_placeholders(base_cfg, {"HA_LONG_LIVED_TOKEN": "tok-super-secret"})
    assert resolved.headers["Authorization"] == "Bearer tok-super-secret"
    assert resolved.env["HA_LONG_LIVED_TOKEN"] == "tok-super-secret"
    # Original config MUST remain sanitized for registry.db persistence
    assert "tok-super-secret" not in base_cfg.model_dump_json()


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
