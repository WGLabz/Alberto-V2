"""Agent Provisioning Service (MVP): MCP discovery, manifest persistence, proposal & activation."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from alberto.core.config import Settings, get_settings
from alberto.core.db import open_sqlite
from alberto.core.ids import new_ulid
from alberto.core.logging import get_logger
from alberto.core.vault import CredentialVault
from alberto.models.domain.mcp import DiscoveredMCPTool, MCPServerConfig
from alberto.models.llm.provisioning import (
    AgentCategory,
    ProposedAgentConfig,
    ProposedToolPolicy,
    ProvisioningResult,
    ToolPermissionClass,
)
from alberto.provisioning.prompts import (
    classify_tool_permission,
    compute_manifest_schema_hash,
)
from alberto.worker.mcp_manager import MCPClientManager

logger = get_logger(__name__)

_PROPOSAL_SYSTEM_PROMPT = (
    "You are Butler Provisioner. Given a discovered MCP integration manifest, propose a "
    "concise specialist agent configuration (ProposedAgentConfig). Reference ONLY tool_name "
    "values present in the manifest. Never request approval bypass on destructive tools."
)


def deterministic_template_proposal(
    *,
    display_label: str,
    tools: Sequence[DiscoveredMCPTool],
    classes: dict[str, ToolPermissionClass],
    category: AgentCategory = "utility",
) -> ProposedAgentConfig:
    """Zero-LLM deterministic fallback proposal referencing only discovered MCP tools."""
    sorted_tools = sorted(tools, key=lambda t: t.tool_name)
    tool_lines = [
        f"- `{t.tool_name}` ({classes[t.tool_name]}): {t.description or 'No description'}"
        for t in sorted_tools
    ]
    layer2 = (
        f"You manage the '{display_label}' integration.\n"
        "Available discovered tools:\n"
        + ("\n".join(tool_lines) if tool_lines else "- (none)")
    )
    policies = [
        ProposedToolPolicy(
            tool_name=t.tool_name,
            enabled=True,
            requires_approval=(classes[t.tool_name] != "read"),
        )
        for t in sorted_tools
    ]
    return ProposedAgentConfig(
        name=f"{display_label} Agent",
        category=category,
        summary=f"Dedicated specialist for {display_label} ({len(sorted_tools)} tools).",
        tags=[category, display_label.lower().replace(" ", "_")],
        capabilities=[t.tool_name for t in sorted_tools],
        layer2_specialist_text=layer2,
        tool_policies=policies,
    )


def validate_and_clamp_proposal(
    *,
    proposal: ProposedAgentConfig,
    tools: Sequence[DiscoveredMCPTool],
    classes: dict[str, ToolPermissionClass],
) -> tuple[ProposedAgentConfig, list[ProposedToolPolicy]]:
    """Enforce deterministic security floors and strip any hallucinated tool names."""
    valid_names = {t.tool_name for t in tools}
    proposed_by_name = {
        p.tool_name: p for p in proposal.tool_policies if p.tool_name in valid_names
    }

    clamped_policies: list[ProposedToolPolicy] = []
    for tool in sorted(tools, key=lambda t: t.tool_name):
        perm_class = classes[tool.tool_name]
        raw = proposed_by_name.get(tool.tool_name)
        if perm_class == "destructive":
            # Hard security floor: destructive tools ALWAYS require HITL approval
            enabled = raw.enabled if raw is not None else True
            requires_approval = True
        elif perm_class == "write":
            enabled = raw.enabled if raw is not None else True
            requires_approval = raw.requires_approval if raw is not None else True
        else:  # read
            enabled = raw.enabled if raw is not None else True
            requires_approval = raw.requires_approval if raw is not None else False

        clamped_policies.append(
            ProposedToolPolicy(
                tool_name=tool.tool_name,
                enabled=enabled,
                requires_approval=requires_approval,
            )
        )

    cleaned_caps = [c for c in proposal.capabilities if c in valid_names] or sorted(valid_names)
    clamped = proposal.model_copy(
        update={
            "capabilities": cleaned_caps,
            "tool_policies": clamped_policies,
        }
    )
    return clamped, clamped_policies


class ProvisioningService:
    """Discovers MCP manifests, stages specialist agents in registry.db, and manages lifecycle."""

    def __init__(self, registry_db_path: Path) -> None:
        self._registry_db_path = registry_db_path

    @classmethod
    def from_settings(cls, settings: Settings | None = None) -> ProvisioningService:
        cfg = settings or get_settings()
        return cls(registry_db_path=cfg.control_db_path("registry"))

    async def discover_mcp_tools(self, server_cfg: MCPServerConfig) -> list[DiscoveredMCPTool]:
        """Connect temporarily to an MCP server and return its sorted discovered tool list."""
        async with MCPClientManager([server_cfg], permissions=None) as mgr:
            return mgr.discovered_tools()

    async def _propose_config(
        self,
        *,
        display_label: str,
        tools: Sequence[DiscoveredMCPTool],
        classes: dict[str, ToolPermissionClass],
        master_model: BaseChatModel | None,
        category: AgentCategory,
    ) -> tuple[ProposedAgentConfig, Literal["master_generated", "template_fallback"]]:
        if master_model is not None:
            try:
                structured = master_model.with_structured_output(
                    ProposedAgentConfig, method="json_schema"
                )
                manifest_payload = [
                    {
                        "tool_name": t.tool_name,
                        "description": t.description,
                        "permission_class": classes[t.tool_name],
                    }
                    for t in sorted(tools, key=lambda x: x.tool_name)
                ]
                raw = await structured.ainvoke(
                    [
                        SystemMessage(content=_PROPOSAL_SYSTEM_PROMPT),
                        HumanMessage(
                            content=(
                                f"Integration: {display_label}\n"
                                f"Discovered tools:\n{json.dumps(manifest_payload, indent=2)}"
                            )
                        ),
                    ]
                )
                if isinstance(raw, ProposedAgentConfig):
                    return raw, "master_generated"
                if isinstance(raw, dict):
                    return ProposedAgentConfig.model_validate(raw), "master_generated"
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "provisioning_master_proposal_fallback",
                    display_label=display_label,
                    error=type(exc).__name__,
                )

        return (
            deterministic_template_proposal(
                display_label=display_label,
                tools=tools,
                classes=classes,
                category=category,
            ),
            "template_fallback",
        )

    async def provision_mcp_integration(
        self,
        *,
        provider_id: str,
        display_label: str,
        server_cfg: MCPServerConfig,
        llm_endpoint_id: str | None = None,
        model_name: str | None = None,
        master_model: BaseChatModel | None = None,
        category: AgentCategory = "utility",
        trust_zone: Literal[
            "trusted_local", "untrusted_input", "remote_untrusted"
        ] = "trusted_local",
        integration_instance_id: str | None = None,
        agent_id: str | None = None,
    ) -> ProvisioningResult:
        """Discover MCP tools, generate & clamp proposal, and stage everything atomically."""
        discovered = await self.discover_mcp_tools(server_cfg)
        classes = {t.tool_name: classify_tool_permission(t) for t in discovered}
        schema_hash = compute_manifest_schema_hash(discovered, classes)

        raw_proposal, origin = await self._propose_config(
            display_label=display_label,
            tools=discovered,
            classes=classes,
            master_model=master_model,
            category=category,
        )
        clamped, clamped_policies = validate_and_clamp_proposal(
            proposal=raw_proposal,
            tools=discovered,
            classes=classes,
        )
        policy_by_name = {p.tool_name: p for p in clamped_policies}

        int_id = integration_instance_id or new_ulid("int")
        agt_id = agent_id or new_ulid("agt")
        integration_type = "mcp_stdio" if server_cfg.transport == "stdio" else "mcp_http"
        endpoint_cfg_json = server_cfg.model_dump_json()

        async with open_sqlite(self._registry_db_path) as conn:
            await conn.execute("BEGIN IMMEDIATE;")
            try:
                await conn.execute(
                    """
                    INSERT INTO integration_instances(
                        id, provider_id, display_label, integration_type,
                        auth_method, endpoint_config_json, connection_status,
                        active_manifest_version
                    ) VALUES (?, ?, ?, ?, 'none', ?, 'healthy', 1)
                    """,
                    (int_id, provider_id, display_label, integration_type, endpoint_cfg_json),
                )

                cur = await conn.execute(
                    """
                    INSERT INTO integration_manifests(
                        integration_instance_id, manifest_version, schema_hash, capabilities_json
                    ) VALUES (?, 1, ?, ?)
                    """,
                    (int_id, schema_hash, json.dumps(clamped.capabilities)),
                )
                manifest_id = int(cur.lastrowid or 0)

                tool_ids: dict[str, int] = {}
                for tool in discovered:
                    ann_json = json.dumps(
                        {
                            "read_only_hint": tool.read_only_hint,
                            "destructive_hint": tool.destructive_hint,
                            "idempotent_hint": tool.idempotent_hint,
                        }
                    )
                    tcur = await conn.execute(
                        """
                        INSERT INTO integration_tools(
                            manifest_id, tool_name, description, input_schema_json,
                            mcp_annotations_json, permission_class
                        ) VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (
                            manifest_id,
                            tool.tool_name,
                            tool.description,
                            json.dumps(tool.input_schema),
                            ann_json,
                            classes[tool.tool_name],
                        ),
                    )
                    tool_ids[tool.tool_name] = int(tcur.lastrowid or 0)

                await conn.execute(
                    """
                    INSERT INTO agents(
                        id, name, role, kind, integration_instance_id,
                        lifecycle_status, category, tags_json, capabilities_json,
                        summary, trust_zone, allow_shell, allow_host_fs,
                        active_prompt_version, active_runtime_version
                    ) VALUES (
                        ?, ?, 'specialist', 'llm_agent', ?,
                        'pending_review', ?, ?, ?,
                        ?, ?, 0, 0,
                        1, 1
                    )
                    """,
                    (
                        agt_id,
                        clamped.name,
                        int_id,
                        clamped.category,
                        json.dumps(clamped.tags),
                        json.dumps(clamped.capabilities),
                        clamped.summary,
                        trust_zone,
                    ),
                )

                await conn.execute(
                    """
                    INSERT INTO agent_prompt_versions(
                        agent_id, version, manifest_version, origin, status,
                        layer2_specialist_text, layer3_user_text, is_user_modified
                    ) VALUES (?, 1, 1, 'master_generated', 'proposed', ?, '', 0)
                    """,
                    (agt_id, clamped.layer2_specialist_text),
                )

                await conn.execute(
                    """
                    INSERT INTO agent_runtime_configs(
                        agent_id, version, runtime_type, llm_endpoint_id, model_name
                    ) VALUES (?, 1, 'langgraph_agent', ?, ?)
                    """,
                    (agt_id, llm_endpoint_id, model_name),
                )

                for tool_name, tool_id in tool_ids.items():
                    pol = policy_by_name[tool_name]
                    await conn.execute(
                        """
                        INSERT INTO agent_tool_permissions(
                            agent_id, tool_id, tool_name, enabled, requires_approval, quarantined
                        ) VALUES (?, ?, ?, ?, ?, 0)
                        """,
                        (
                            agt_id,
                            tool_id,
                            tool_name,
                            1 if pol.enabled else 0,
                            1 if pol.requires_approval else 0,
                        ),
                    )

                await conn.execute("COMMIT;")
            except Exception:
                if conn.in_transaction:
                    await conn.execute("ROLLBACK;")
                raise

        return ProvisioningResult(
            integration_instance_id=int_id,
            manifest_id=manifest_id,
            manifest_version=1,
            schema_hash=schema_hash,
            agent_id=agt_id,
            prompt_version=1,
            discovered_tools=[t.tool_name for t in discovered],
            proposal_origin=origin,
        )

    async def activate_agent(self, agent_id: str) -> None:
        """Promote a pending_review agent and its proposed prompt version to 'active'."""
        async with open_sqlite(self._registry_db_path) as conn:
            await conn.execute("BEGIN IMMEDIATE;")
            try:
                async with conn.execute(
                    "SELECT active_prompt_version FROM agents WHERE id = ?", (agent_id,)
                ) as cur:
                    row = await cur.fetchone()
                if row is None:
                    raise KeyError(f"Agent not found: {agent_id}")
                prompt_ver = row["active_prompt_version"]
                await conn.execute(
                    """
                    UPDATE agents
                    SET lifecycle_status = 'active',
                        updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                    WHERE id = ?
                    """,
                    (agent_id,),
                )
                if prompt_ver is not None:
                    await conn.execute(
                        """
                        UPDATE agent_prompt_versions
                        SET status = 'active'
                        WHERE agent_id = ? AND version = ?
                        """,
                        (agent_id, prompt_ver),
                    )
                await conn.execute("COMMIT;")
            except Exception:
                if conn.in_transaction:
                    await conn.execute("ROLLBACK;")
                raise

    async def disconnect_integration(
        self,
        integration_instance_id: str,
        *,
        vault: CredentialVault | None = None,
    ) -> str | None:
        """Disconnect integration, wipe vault credentials, and mark specialist 'detached'."""
        if vault is not None:
            await vault.delete_owner_secrets("integration_instance", integration_instance_id)

        async with open_sqlite(self._registry_db_path) as conn:
            await conn.execute("BEGIN IMMEDIATE;")
            try:
                await conn.execute(
                    """
                    UPDATE integration_instances
                    SET connection_status = 'disconnected',
                        updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                    WHERE id = ?
                    """,
                    (integration_instance_id,),
                )
                async with conn.execute(
                    """
                    SELECT id FROM agents
                    WHERE integration_instance_id = ? AND lifecycle_status != 'archived'
                    """,
                    (integration_instance_id,),
                ) as cur:
                    row = await cur.fetchone()
                detached_agent_id = str(row["id"]) if row is not None else None
                if detached_agent_id is not None:
                    await conn.execute(
                        """
                        UPDATE agents
                        SET lifecycle_status = 'detached',
                            updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                        WHERE id = ?
                        """,
                        (detached_agent_id,),
                    )
                await conn.execute("COMMIT;")
                return detached_agent_id
            except Exception:
                if conn.in_transaction:
                    await conn.execute("ROLLBACK;")
                raise
