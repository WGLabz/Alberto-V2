"""Phase 1 Section 1.4 tests: OAuth PKCE isolation, OpenAPI SSRF, prompt rollback & Deep Agents."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI, Form

from alberto.core import CredentialVault, Settings, migrate_control_databases, open_sqlite
from alberto.core.ssrf import SSRFBlockedError, validate_outbound_url
from alberto.provisioning.oauth import OAuth2PKCEService, OAuthProviderEndpoints
from alberto.provisioning.openapi import SSRFGuardedHttpToolProxy, parse_openapi_spec
from alberto.provisioning.prompt_versions import (
    list_prompt_versions,
    rollback_prompt_version,
    save_prompt_version,
)
from alberto.worker.deep_adapter import build_deep_agent_graph


async def test_p1_01_oauth2_pkce_dual_gmail_isolation_and_refresh_rotation(
    tmp_path: Path,
) -> None:
    cfg = Settings(_env_file=None, data_dir=tmp_path / "data", backup_dir=tmp_path / "backups")
    await migrate_control_databases(cfg)
    vault = CredentialVault.from_settings(cfg)

    # Mock OAuth 2.1 token server
    oauth_server = FastAPI()

    @oauth_server.post("/token")
    async def token_ep(
        grant_type: str = Form(...),  # noqa: B008
        code: str = Form(default=""),  # noqa: B008
        refresh_token: str = Form(default=""),  # noqa: B008
    ) -> dict[str, Any]:
        if grant_type == "authorization_code":
            return {
                "access_token": f"access_{code}",
                "refresh_token": f"refresh_{code}_v1",
                "expires_in": 3600,
                "scope": "gmail.readonly",
            }
        return {
            "access_token": f"rotated_access_from_{refresh_token}",
            "refresh_token": f"{refresh_token}_v2",
            "expires_in": 3600,
        }

    provider = OAuthProviderEndpoints(
        provider_id="gmail",
        authorize_url="https://accounts.example.com/o/oauth2/v2/auth",
        token_url="http://oauth.test/token",
        client_id="alberto-client",
        scopes=("gmail.readonly",),
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=oauth_server), base_url="http://oauth.test"
    ) as cli:
        svc = OAuth2PKCEService(vault, http_client=cli)

        # Personal Gmail (desktop localhost callback) vs Work Gmail (mobile butler:// callback)
        url_p, st_p = svc.start_authorization(
            provider=provider,
            integration_instance_id="int_gmail_personal",
            redirect_uri="http://localhost:8000/api/v1/oauth/callback",
        )
        url_w, st_w = svc.start_authorization(
            provider=provider,
            integration_instance_id="int_gmail_work",
            redirect_uri="butler://oauth/callback",
        )
        assert "code_challenge_method=S256" in url_p
        assert "butler%3A%2F%2Foauth%2Fcallback" in url_w

        await svc.exchange_code(provider=provider, state=st_p, code="personal_code")
        await svc.exchange_code(provider=provider, state=st_w, code="work_code")

        # Strict multi-instance credential isolation in vault.db
        p_sec = await vault.get_owner_secrets("integration_instance", "int_gmail_personal")
        w_sec = await vault.get_owner_secrets("integration_instance", "int_gmail_work")
        assert p_sec["OAUTH_ACCESS_TOKEN"] == "access_personal_code"
        assert w_sec["OAUTH_ACCESS_TOKEN"] == "access_work_code"

        # Encrypted refresh rotation updates ONLY personal instance
        new_p = await svc.rotate_refresh_token(
            provider=provider, integration_instance_id="int_gmail_personal"
        )
        assert new_p == "rotated_access_from_refresh_personal_code_v1"
        assert (
            await vault.get_secret("integration_instance", "int_gmail_work", "OAUTH_ACCESS_TOKEN")
            == "access_work_code"
        )


async def test_p1_02_openapi_classification_and_ssrf_blocks() -> None:
    spec = {
        "openapi": "3.0.3",
        "paths": {
            "/issues": {
                "get": {"operationId": "listIssues", "summary": "List issues"},
                "post": {"operationId": "createIssue", "summary": "Create issue"},
            },
            "/issues/{id}": {
                "delete": {"operationId": "deleteIssue", "summary": "Delete issue"},
            },
        },
    }
    tools = {t.tool_name: t for t in parse_openapi_spec(spec)}
    assert tools["listissues"].permission_class == "read"
    assert tools["listissues"].quarantined_by_default is False
    assert tools["createissue"].permission_class == "write"
    assert tools["createissue"].quarantined_by_default is True
    assert tools["deleteissue"].permission_class == "destructive"
    assert tools["deleteissue"].quarantined_by_default is True
    assert tools["deleteissue"].requires_approval_by_default is True

    # Deterministic SSRF blocklist (loopback, cloud metadata, RFC1918 Mac mini oMLX, file://)
    for blocked in (
        "http://127.0.0.1:8000/api/v1/health",
        "http://localhost:8000/internal/mcp/master",
        "http://169.254.169.254/latest/meta-data/",
        "http://192.168.0.8:8000/admin",
        "file:///etc/passwd",
    ):
        with pytest.raises(SSRFBlockedError):
            validate_outbound_url(blocked, resolve_dns=False)

    proxy = SSRFGuardedHttpToolProxy(base_url="http://192.168.0.8:8000", resolve_dns=False)
    with pytest.raises(SSRFBlockedError):
        await proxy.invoke(method="GET", path="/admin")


async def test_p1_03_three_layer_prompt_versioning_and_rollback(tmp_path: Path) -> None:
    cfg = Settings(_env_file=None, data_dir=tmp_path / "data", backup_dir=tmp_path / "backups")
    await migrate_control_databases(cfg)
    reg_db = cfg.control_db_path("registry")

    async with open_sqlite(reg_db) as conn:
        await conn.execute(
            "INSERT INTO agents(id, name, role, kind, lifecycle_status, category, "
            "summary, trust_zone, active_prompt_version) VALUES "
            "('agent_tasks', 'Tasks', 'specialist', 'llm_agent', 'active', 'utility', "
            "'Tasks', 'trusted_local', 1)"
        )
        await conn.execute(
            "INSERT INTO agent_prompt_versions(agent_id, version, origin, status, "
            "layer2_specialist_text, layer3_user_text) VALUES "
            "('agent_tasks', 1, 'master_generated', 'active', 'L2 v1', 'Always use bullets.')"
        )

    # Layer 2 regeneration preserves Layer 3 user instructions!
    v2 = await save_prompt_version(
        reg_db,
        agent_id="agent_tasks",
        layer2_specialist_text="L2 v2 updated",
        origin="master_regenerated",
    )
    assert v2["version"] == 2
    assert v2["layer3_preserved"] is True
    assert "-L2 v1" in v2["layer2_diff"] and "+L2 v2 updated" in v2["layer2_diff"]

    # 1-click rollback to v1 creates v3 with origin='rollback' and restores L2 v1 + L3
    v3 = await rollback_prompt_version(reg_db, agent_id="agent_tasks", target_version=1)
    assert v3["version"] == 3
    assert v3["origin"] == "rollback"

    versions = await list_prompt_versions(reg_db, "agent_tasks")
    assert len(versions) == 3
    assert versions[0]["version"] == 3
    assert versions[0]["layer2_specialist_text"] == "L2 v1"
    assert versions[0]["layer3_user_text"] == "Always use bullets."


async def test_p1_04_deep_agents_state_backend_zero_host_disk(tmp_path: Path) -> None:
    import os

    from langchain_core.language_models.chat_models import BaseChatModel
    from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
    from langchain_core.outputs import ChatGeneration, ChatResult
    from langchain_core.runnables import Runnable

    class _WriteModel(BaseChatModel):
        @property
        def _llm_type(self) -> str:
            return "stub-deep"

        def _generate(
            self,
            messages: list[BaseMessage],
            stop: list[str] | None = None,
            run_manager: Any = None,
            **kwargs: Any,
        ) -> ChatResult:
            if any(isinstance(m, ToolMessage) for m in messages):
                return ChatResult(
                    generations=[ChatGeneration(message=AIMessage(content="Saved virtually"))]
                )
            return ChatResult(
                generations=[
                    ChatGeneration(
                        message=AIMessage(
                            content="",
                            tool_calls=[
                                {
                                    "name": "write_file",
                                    "args": {"file_path": "/note.md", "content": "virtual"},
                                    "id": "call_1",
                                    "type": "tool_call",
                                }
                            ],
                        )
                    )
                ]
            )

        def bind_tools(self, tools: Any, **kwargs: Any) -> Runnable[Any, Any]:
            return self

    prev = os.getcwd()
    os.chdir(tmp_path)
    try:
        graph = build_deep_agent_graph(
            model=_WriteModel(),
            tools=[],
            system_prompt="Research bot locked to StateBackend.",
            name="research-bot",
        )
        out = await graph.ainvoke({"messages": [HumanMessage(content="Save a scratch note")]})
        assert "Saved virtually" in str(out["messages"][-1].content)
        # ZERO host disk files touched!
        assert os.listdir(tmp_path) == []
    finally:
        os.chdir(prev)
