"""Hermetic E2E integration tests for Marketplace presets, templates, vault, and deferred tools."""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from pydantic import SecretStr

from alberto.agents.templates.loader import (
    check_template_update,
    render_provider_templates,
    template_dir_for,
)
from alberto.core.config import Settings
from alberto.core.db import migrate_control_databases, open_sqlite
from alberto.core.vault import CredentialVault
from alberto.hub.app import create_hub_app
from alberto.models.domain.mcp import DiscoveredMCPTool, MCPServerConfig
from alberto.provisioning.catalog import list_provider_presets
from alberto.provisioning.service import ProvisioningService
from alberto.stores.registry import upsert_llm_endpoint
from alberto.worker.mcp_manager import MCPClientManager, _format_mcp_result

_UNRENDERED_RE = re.compile(r"\{\{[^}]+\}\}")


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        backup_dir=tmp_path / "backups",
        auth_username="admin",
        auth_password=SecretStr("secret-pass-123"),
    )


def test_every_non_custom_marketplace_preset_has_complete_shipped_templates() -> None:
    presets = [p for p in list_provider_presets() if p.provider_id != "custom_mcp"]
    assert len(presets) >= 9

    for preset in presets:
        tdir = template_dir_for(preset.provider_id)
        assert tdir is not None, f"Missing shipped template directory for '{preset.provider_id}'"
        rendered_res = render_provider_templates(
            preset.provider_id,
            display_label=preset.default_display_label,
            tool_bullets="- `sample_tool`: Sample tool description.",
        )
        assert rendered_res is not None
        rendered, hashes = rendered_res
        assert set(rendered.keys()) == {"prompt.md", "skills.md", "soul.md"}
        assert set(hashes.keys()) == {"prompt.md", "skills.md", "soul.md"}
        for fname, content in rendered.items():
            assert content.strip(), f"Empty rendered {fname} for {preset.provider_id}"
            assert not _UNRENDERED_RE.search(content), (
                f"Unrendered placeholder left in {preset.provider_id}/{fname}"
            )
            assert preset.default_display_label in content


@pytest.mark.asyncio
async def test_e2e_openmeteo_provisioning_template_update_and_multi_preset_isolation(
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

    real_discover = ProvisioningService.discover_mcp_tools

    async def _selective_discover(
        self: ProvisioningService, server_cfg: MCPServerConfig
    ) -> list[DiscoveredMCPTool]:
        if server_cfg.server_id == "open_meteo":
            # Run real local stdio discovery for Open-Meteo (zero network)
            return await real_discover(self, server_cfg)
        return [
            DiscoveredMCPTool(
                server_id=server_cfg.server_id,
                tool_name=f"{server_cfg.server_id}_read",
                description=f"Read data from {server_cfg.server_id}",
                read_only_hint=True,
            ),
            DiscoveredMCPTool(
                server_id=server_cfg.server_id,
                tool_name=f"{server_cfg.server_id}_write",
                description=f"Mutate data in {server_cfg.server_id}",
                destructive_hint=True,
            ),
        ]

    monkeypatch.setattr(ProvisioningService, "discover_mcp_tools", _selective_discover)

    app = create_hub_app(settings)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        login = await client.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "secret-pass-123"},
        )
        assert login.status_code == 200
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        # 1. Provision zero-secret Open-Meteo Weather bot with real stdio discovery
        wx_resp = await client.post(
            "/api/v1/integrations",
            headers={**headers, "Idempotency-Key": "e2e-open-meteo"},
            json={
                "provider_id": "open_meteo",
                "display_label": "Home Weather",
                "config_values": {
                    "DEFAULT_LOCATION": "Zurich",
                    "TEMPERATURE_UNIT": "celsius",
                },
            },
        )
        assert wx_resp.status_code == 200, wx_resp.text
        wx_agent_id = wx_resp.json()["agent_id"]

        # Verify shipped template files & clean update status
        bot_dir = settings.data_dir / "bots" / wx_agent_id
        assert (bot_dir / "prompt.md").is_file()
        assert (bot_dir / "skills.md").is_file()
        assert (bot_dir / "soul.md").is_file()
        assert "Home Weather" in (bot_dir / "prompt.md").read_text(encoding="utf-8")
        assert check_template_update(bot_dir)["update_available"] is False

        # Simulate stale template hash -> /api/v1/souls flags update -> preview shows diff
        # -> apply-template snapshots & clears it
        meta_path = bot_dir / ".template_meta.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        meta["hashes"]["prompt.md"] = "0000000000000000"
        meta["hashes"]["soul.md"] = "0000000000000000"
        meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")

        souls_before = await client.get("/api/v1/souls", headers=headers)
        assert souls_before.status_code == 200
        wx_soul = next(s for s in souls_before.json()["items"] if s["id"] == wx_agent_id)
        assert wx_soul["template_update_available"] is True
        assert "prompt.md" in wx_soul["template_updated_files"]
        assert "soul.md" in wx_soul["template_updated_files"]

        preview_resp = await client.get(
            f"/api/v1/souls/{wx_agent_id}/template-preview",
            headers=headers,
        )
        assert preview_resp.status_code == 200, preview_resp.text
        preview_data = preview_resp.json()
        assert "prompt.md" in preview_data["template"]
        assert "soul.md" in preview_data["current"]
        # Preview must not write to disk or clear update_available
        assert check_template_update(bot_dir)["update_available"] is True

        apply_resp = await client.post(
            f"/api/v1/souls/{wx_agent_id}/apply-template",
            headers=headers,
            json={"files": ["prompt.md", "soul.md"]},
        )
        assert apply_resp.status_code == 200, apply_resp.text
        assert apply_resp.json()["version"] is not None
        assert check_template_update(bot_dir)["update_available"] is False

        versions_resp = await client.get(
            f"/api/v1/souls/agent/{wx_agent_id}/versions",
            headers=headers,
        )
        assert versions_resp.status_code == 200
        assert len(versions_resp.json()["items"]) >= 2

        # Verify PATCH /api/v1/agents/{id} renames agent + syncs integration label & souls
        rename_resp = await client.patch(
            f"/api/v1/agents/{wx_agent_id}",
            headers=headers,
            json={"name": "Sky Watcher"},
        )
        assert rename_resp.status_code == 200, rename_resp.text
        assert rename_resp.json()["name"] == "Sky Watcher"

        souls_after_rename = await client.get("/api/v1/souls", headers=headers)
        renamed_soul = next(s for s in souls_after_rename.json()["items"] if s["id"] == wx_agent_id)
        assert renamed_soul["name"] == "Sky Watcher"
        assert renamed_soul["is_oob"] is False

        # Built-in OOB agents cannot be renamed (403)
        for oob_id in (
            "master",
            "memory-agent",
            "browser-agent",
            "admin-agent",
            "soul-agent",
            "graph-minion",
            "synthesis-minion",
        ):
            oob_resp = await client.patch(
                f"/api/v1/agents/{oob_id}",
                headers=headers,
                json={"name": "Custom Name"},
            )
            assert oob_resp.status_code == 403

        ints_after_rename = await client.get("/api/v1/integrations", headers=headers)
        renamed_int = next(
            i for i in ints_after_rename.json()["items"] if i["agent_id"] == wx_agent_id
        )
        assert renamed_int["display_label"] == "Sky Watcher"

        # Blank name -> 422; unknown agent -> 404
        bad_rename = await client.patch(
            f"/api/v1/agents/{wx_agent_id}",
            headers=headers,
            json={"name": "   "},
        )
        assert bad_rename.status_code == 422

        missing_rename = await client.patch(
            "/api/v1/agents/agt_missing_rename",
            headers=headers,
            json={"name": "Ghost"},
        )
        assert missing_rename.status_code == 404

        # 2. Provision Notion, Home Assistant, and CalDAV/IMAP; check trust zones & vault isolation
        presets_to_test = [
            (
                "notion",
                "Team Notion",
                {"NOTION_API_KEY": "ntn_secret_isolation_test"},
                "untrusted_input",
            ),
            (
                "home_assistant",
                "Living Room HA",
                {
                    "HA_MCP_URL": (
                        "http://homeassistant.local:8123/api/webhook/ha_secret_isolation_test"
                    )
                },
                "trusted_local",
            ),
            (
                "wealthfam",
                "Family WealthFam",
                {"WEALTHFAM_MCP_TOKEN": "wfam_mcp_secret_isolation_test"},
                "trusted_local",
            ),
            (
                "iploom",
                "Home IPLoom",
                {"IPLOOM_API_KEY": "iplm_secret_isolation_test"},
                "trusted_local",
            ),
            (
                "invento",
                "Lab Invento",
                {"INVENTO_API_KEY": "inv_secret_isolation_test"},
                "trusted_local",
            ),
            (
                "caldav_imap",
                "Fastmail",
                {"PASSWORD": "imap_app_password_secret"},
                "untrusted_input",
            ),
        ]

        vault = CredentialVault.from_settings(settings)
        for pid, label, secrets, expected_zone in presets_to_test:
            payload: dict[str, object] = {
                "provider_id": pid,
                "display_label": label,
                "secrets": secrets,
            }
            if pid == "caldav_imap":
                payload["config_values"] = {"USERNAME": "family@example.com"}

            res = await client.post(
                "/api/v1/integrations",
                headers={**headers, "Idempotency-Key": f"e2e-{pid}"},
                json=payload,
            )
            assert res.status_code == 200, res.text
            data = res.json()
            int_id = data["integration_instance_id"]
            agt_id = data["agent_id"]

            # Activate bot
            act = await client.post(
                f"/api/v1/provisioning/{agt_id}/activate",
                headers={**headers, "Idempotency-Key": f"activate-{pid}"},
            )
            assert act.status_code == 200
            assert act.json()["status"] == "active"

            # Check DB trust zone + zero raw secret leakage in registry.db
            async with open_sqlite(settings.control_db_path("registry")) as conn:
                cur = await conn.execute(
                    "SELECT endpoint_config_json FROM integration_instances WHERE id = ?",
                    (int_id,),
                )
                row = await cur.fetchone()
                assert row is not None
                for secret_val in secrets.values():
                    assert secret_val not in str(row["endpoint_config_json"])

                acur = await conn.execute(
                    "SELECT trust_zone FROM agents WHERE id = ?",
                    (agt_id,),
                )
                arow = await acur.fetchone()
                assert arow is not None
                assert arow["trust_zone"] == expected_zone

            # Verify secret is retrievable from vault
            for skey, sval in secrets.items():
                assert await vault.get_secret("integration_instance", int_id, skey) == sval


@pytest.mark.asyncio
async def test_deferred_tool_search_and_result_truncation_cap() -> None:
    """Verify MCPClientManager uses search_tools + invoke_tool above threshold and caps output."""
    mgr = MCPClientManager(servers=[])
    # Seed 12 discovered tools (> default threshold of 10)
    for i in range(12):
        tname = f"tool_{i:02d}"
        mgr._discovered[tname] = DiscoveredMCPTool(
            server_id="big_mcp",
            tool_name=tname,
            description=f"Performs action {i} on calendar/mail",
            input_schema={"type": "object", "properties": {"id": {"type": "string"}}},
            read_only_hint=(i != 11),
            destructive_hint=(i == 11),
        )

    lc_tools = mgr.build_langchain_tools(deferred_threshold=10)
    assert [t.name for t in lc_tools] == ["search_tools", "invoke_tool"]

    search_tool, invoke_tool = lc_tools
    search_raw = await search_tool.ainvoke({"query": "tool_05"})
    search_data = json.loads(search_raw)
    assert search_data["total_tools"] == 12
    assert any(m["tool_name"] == "tool_05" for m in search_data["matches"])

    unknown_raw = await invoke_tool.ainvoke({"tool_name": "nonexistent_tool", "arguments": {}})
    assert "Unknown or disallowed tool" in unknown_raw

    # Verify pretty-printed JSON is compacted before applying the 12,000-char cap
    pretty_json = json.dumps({"items": [{"k": i, "v": "val"} for i in range(120)]}, indent=4)
    assert len(pretty_json) > 5000
    compacted = _format_mcp_result(
        SimpleNamespace(content=[SimpleNamespace(text=pretty_json)]),
        max_chars=12_000,
    )
    assert len(compacted) < len(pretty_json)
    assert json.loads(compacted)["items"][-1]["k"] == 119

    # Verify 12,000-char MCP output truncation cap
    huge = SimpleNamespace(content=[SimpleNamespace(text="x" * 15_000)])
    formatted = _format_mcp_result(huge, max_chars=12_000)
    assert len(formatted) < 12_200
    assert "truncated" in formatted.lower()

    # Verify downstream MCP errors return structured JSON to the LLM instead of crashing the turn
    class _BrokenSession:
        async def call_tool(self, _name: str, arguments: dict[str, object]) -> object:
            del arguments
            raise RuntimeError("Server returned an error response")

    mgr._sessions["big_mcp"] = _BrokenSession()  # type: ignore[assignment]
    err_json = await mgr.call_tool("tool_00", {})
    err_payload = json.loads(err_json)
    assert err_payload["tool_name"] == "tool_00"
    assert "Server returned an error response" in err_payload["error"]

    # Verify direct calls to deferred tools are transparently routed through invoke_tool
    from langchain.agents.middleware import ModelResponse
    from langchain_core.messages import AIMessage

    from alberto.worker.adapters import _rewrite_deferred_tool_calls

    direct_ai = AIMessage(
        content="",
        tool_calls=[
            {"name": "tool_05", "args": {"id": "abc"}, "id": "call_1", "type": "tool_call"}
        ],
    )
    rewritten = _rewrite_deferred_tool_calls(
        SimpleNamespace(tools=lc_tools),  # type: ignore[arg-type]
        ModelResponse(result=[direct_ai]),
    )
    out_msg = rewritten.result[0]
    assert isinstance(out_msg, AIMessage)
    assert out_msg.tool_calls == [
        {
            "name": "invoke_tool",
            "args": {"tool_name": "tool_05", "arguments": {"id": "abc"}},
            "id": "call_1",
            "type": "tool_call",
        }
    ]
