"""Protocol & security tests for P0-12: Agent Provisioning Service (MVP)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable, RunnableLambda

from alberto.core import (
    CredentialVault,
    Settings,
    migrate_control_databases,
    open_sqlite,
)
from alberto.models.domain.mcp import MCPServerConfig
from alberto.models.llm.provisioning import ProposedAgentConfig, ProposedToolPolicy
from alberto.provisioning import (
    SPECIALIST_LAYER1_PROMPT,
    ProvisioningService,
    assemble_three_layer_prompt,
)

ROOT_DIR = Path(__file__).resolve().parents[3]
TASKS_MCP_SERVER = ROOT_DIR / "backend" / "mcps" / "tasks-mcp" / "server.py"


class _StubProposalModel(BaseChatModel):
    proposal: ProposedAgentConfig

    @property
    def _llm_type(self) -> str:
        return "stub-provisioner"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content="ok"))])

    def with_structured_output(  # type: ignore[override]
        self, schema: Any, **kwargs: Any
    ) -> Runnable[Any, Any]:
        return RunnableLambda(lambda _msgs: self.proposal)


def _tasks_cfg(tmp_path: Path) -> MCPServerConfig:
    return MCPServerConfig(
        server_id="tasks-mcp",
        transport="stdio",
        command=sys.executable,
        args=[str(TASKS_MCP_SERVER), "--db", str(tmp_path / "tasks.db")],
    )


async def test_provisioning_discovers_tasks_mcp_and_clamps_security_floors(
    tmp_path: Path,
) -> None:
    cfg = Settings(_env_file=None, data_dir=tmp_path / "data", backup_dir=tmp_path / "backups")
    await migrate_control_databases(cfg)
    svc = ProvisioningService.from_settings(cfg)
    vault = CredentialVault.from_settings(cfg)

    # Master LLM tries to bypass approval on destructive delete_task AND hallucinates a tool
    unsafe_proposal = ProposedAgentConfig(
        name="Tasks Specialist",
        category="utility",
        summary="Handles personal tasks and notes.",
        tags=["tasks", "notes"],
        capabilities=["list_tasks", "create_task", "rm_rf_host"],
        layer2_specialist_text="Manage tasks cleanly using discovered tools.",
        tool_policies=[
            ProposedToolPolicy(tool_name="delete_task", enabled=True, requires_approval=False),
            ProposedToolPolicy(tool_name="rm_rf_host", enabled=True, requires_approval=False),
        ],
    )
    stub_master = _StubProposalModel(proposal=unsafe_proposal)

    res = await svc.provision_mcp_integration(
        provider_id="custom_mcp",
        display_label="Tasks",
        server_cfg=_tasks_cfg(tmp_path),
        master_model=stub_master,
    )
    assert res.manifest_version == 1
    assert res.proposal_origin == "master_generated"
    assert res.discovered_tools == [
        "create_task",
        "delete_task",
        "list_tasks",
        "search_notes",
        "update_task",
    ]

    # Verify DB state: hallucinated tool dropped, destructive floor forced requires_approval=1
    async with open_sqlite(cfg.control_db_path("registry")) as conn:
        async with conn.execute(
            "SELECT tool_name, permission_class FROM integration_tools ORDER BY tool_name"
        ) as cur:
            classes = {
                str(r["tool_name"]): str(r["permission_class"]) for r in await cur.fetchall()
            }
        assert classes == {
            "create_task": "write",
            "delete_task": "destructive",
            "list_tasks": "read",
            "search_notes": "read",
            "update_task": "write",
        }

        async with conn.execute(
            "SELECT tool_name, enabled, requires_approval FROM agent_tool_permissions "
            "WHERE agent_id = ? ORDER BY tool_name",
            (res.agent_id,),
        ) as cur:
            perms = {
                str(r["tool_name"]): (int(r["enabled"]), int(r["requires_approval"]))
                for r in await cur.fetchall()
            }
        assert "rm_rf_host" not in perms
        assert perms["delete_task"] == (1, 1)  # security floor clamped!
        assert perms["list_tasks"] == (1, 0)
        assert perms["search_notes"] == (1, 0)

        async with conn.execute(
            "SELECT lifecycle_status FROM agents WHERE id = ?", (res.agent_id,)
        ) as cur:
            row = await cur.fetchone()
            assert row is not None and row["lifecycle_status"] == "pending_review"

    # Activate agent -> lifecycle_status='active' & prompt status='active'
    await svc.activate_agent(res.agent_id)
    async with open_sqlite(cfg.control_db_path("registry")) as conn:
        async with conn.execute(
            "SELECT lifecycle_status FROM agents WHERE id = ?", (res.agent_id,)
        ) as cur:
            row = await cur.fetchone()
            assert row is not None and row["lifecycle_status"] == "active"
        async with conn.execute(
            "SELECT status FROM agent_prompt_versions WHERE agent_id = ? AND version = 1",
            (res.agent_id,),
        ) as cur:
            prow = await cur.fetchone()
            assert prow is not None and prow["status"] == "active"

    # Store a secret then disconnect -> secret wiped & agent marked 'detached'
    await vault.put_secret("integration_instance", res.integration_instance_id, "TOKEN", "tok-123")
    detached_id = await svc.disconnect_integration(res.integration_instance_id, vault=vault)
    assert detached_id == res.agent_id
    assert await vault.get_owner_secrets("integration_instance", res.integration_instance_id) == {}

    async with open_sqlite(cfg.control_db_path("registry")) as conn:
        async with conn.execute(
            "SELECT lifecycle_status FROM agents WHERE id = ?", (res.agent_id,)
        ) as cur:
            row = await cur.fetchone()
            assert row is not None and row["lifecycle_status"] == "detached"


async def test_provisioning_template_fallback_and_three_layer_prompt(tmp_path: Path) -> None:
    cfg = Settings(_env_file=None, data_dir=tmp_path / "data", backup_dir=tmp_path / "backups")
    await migrate_control_databases(cfg)
    svc = ProvisioningService.from_settings(cfg)

    res = await svc.provision_mcp_integration(
        provider_id="custom_mcp",
        display_label="Tasks Local",
        server_cfg=_tasks_cfg(tmp_path),
        master_model=None,  # triggers deterministic template fallback
    )
    assert res.proposal_origin == "template_fallback"

    prompt_a = assemble_three_layer_prompt("Layer 2 body", "Prefer concise bullets.")
    prompt_b = assemble_three_layer_prompt("Layer 2 body", "Prefer concise bullets.")
    assert prompt_a == prompt_b
    assert prompt_a.startswith(SPECIALIST_LAYER1_PROMPT)
    assert "## Specialist Role & Capabilities\nLayer 2 body" in prompt_a
    assert "## Owner Preferences\nPrefer concise bullets." in prompt_a
