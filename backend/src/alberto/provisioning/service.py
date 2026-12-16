"""Agent Provisioning Service (MVP): MCP discovery, manifest persistence, proposal & activation."""

from __future__ import annotations

import json
import re
import secrets
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from alberto.agents.templates.loader import render_provider_templates, write_template_meta
from alberto.core.bot_files import ensure_bot_prompt_files
from alberto.core.config import Settings, get_settings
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
from alberto.provisioning.catalog import (
    get_provider_preset,
    resolve_secret_placeholders,
)
from alberto.provisioning.prompts import (
    classify_tool_permission,
    compute_manifest_schema_hash,
)
from alberto.stores.provisioning import (
    activate_agent_atomic,
    disconnect_integration_atomic,
    stage_mcp_integration_atomic,
)
from alberto.worker.mcp_manager import MCPClientManager

logger = get_logger(__name__)

_PROPOSAL_SYSTEM_PROMPT = (
    "You are Butler Provisioner. Given a discovered MCP integration manifest, propose a "
    "concise specialist agent configuration (ProposedAgentConfig). Reference ONLY tool_name "
    "values present in the manifest. Never request approval bypass on destructive tools."
)


_SLUG_CLEAN_RE = re.compile(r"[^a-z0-9]+")


def _new_specialist_agent_id(provider_id: str) -> str:
    """Generate a short, distinct, human-readable specialist agent_id (<slug>-<6hex>)."""
    slug = _SLUG_CLEAN_RE.sub("-", provider_id.strip().lower()).strip("-")[:20] or "bot"
    return f"{slug}-{secrets.token_hex(3)}"


def _compact_tool_summary(description: str | None, *, max_len: int = 140) -> str:
    """Extract a single-line summary from an MCP tool description to keep Layer 2 compact."""
    first_line = next(
        (line.strip() for line in (description or "").splitlines() if line.strip()),
        "",
    )
    if not first_line:
        return "No description"
    if len(first_line) <= max_len:
        return first_line
    return first_line[: max_len - 1].rstrip() + "…"


def deterministic_template_proposal(
    *,
    display_label: str,
    tools: Sequence[DiscoveredMCPTool],
    classes: dict[str, ToolPermissionClass],
    category: AgentCategory = "utility",
    summary_hint: str | None = None,
) -> ProposedAgentConfig:
    """Zero-LLM deterministic fallback proposal referencing only discovered MCP tools."""
    sorted_tools = sorted(tools, key=lambda t: t.tool_name)
    tool_lines = [
        f"- `{t.tool_name}` ({classes[t.tool_name]}): {_compact_tool_summary(t.description)}"
        for t in sorted_tools
    ]
    layer2 = f"You manage the '{display_label}' integration.\nAvailable discovered tools:\n" + (
        "\n".join(tool_lines) if tool_lines else "- (none)"
    )
    policies = [
        ProposedToolPolicy(
            tool_name=t.tool_name,
            enabled=True,
            requires_approval=(classes[t.tool_name] != "read"),
        )
        for t in sorted_tools
    ]
    if summary_hint and summary_hint.strip():
        resolved_summary = summary_hint.strip()[:300]
    elif sorted_tools:
        sample_tools = ", ".join(t.tool_name for t in sorted_tools[:6])
        more = f", +{len(sorted_tools) - 6} more" if len(sorted_tools) > 6 else ""
        resolved_summary = f"Specialist for {display_label} (tools: {sample_tools}{more})."[:300]
    else:
        resolved_summary = f"Dedicated specialist for {display_label}."
    return ProposedAgentConfig(
        name=f"{display_label} Agent",
        category=category,
        summary=resolved_summary,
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
        summary_hint: str | None = None,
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
                summary_hint=summary_hint,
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
        category: AgentCategory | None = None,
        trust_zone: Literal["trusted_local", "untrusted_input", "remote_untrusted"] | None = None,
        auth_method: str | None = None,
        secrets: dict[str, str] | None = None,
        vault: CredentialVault | None = None,
        integration_instance_id: str | None = None,
        agent_id: str | None = None,
        owner_user_id: str | None = None,
        visibility: str = "shared",
    ) -> ProvisioningResult:
        """Discover MCP tools, generate & clamp proposal, and stage everything atomically."""
        preset = get_provider_preset(provider_id)
        resolved_category: AgentCategory = (
            category if category is not None else (preset.category if preset else "utility")
        )
        resolved_trust_zone: Literal["trusted_local", "untrusted_input", "remote_untrusted"] = (
            trust_zone
            if trust_zone is not None
            else (preset.trust_zone if preset else "trusted_local")
        )
        resolved_auth_method = (
            auth_method if auth_method is not None else (preset.auth_method if preset else "none")
        )
        clean_secrets = {k: v for k, v in (secrets or {}).items() if v}

        discovery_cfg = resolve_secret_placeholders(server_cfg, clean_secrets)
        discovered = await self.discover_mcp_tools(discovery_cfg)
        classes = {t.tool_name: classify_tool_permission(t) for t in discovered}
        schema_hash = compute_manifest_schema_hash(discovered, classes)

        raw_proposal, origin = await self._propose_config(
            display_label=display_label,
            tools=discovered,
            classes=classes,
            master_model=master_model,
            category=resolved_category,
            summary_hint=preset.description if preset is not None else None,
        )
        clamped, clamped_policies = validate_and_clamp_proposal(
            proposal=raw_proposal,
            tools=discovered,
            classes=classes,
        )
        policy_by_name = {p.tool_name: p for p in clamped_policies}

        int_id = integration_instance_id or new_ulid("int")
        agt_id = agent_id or _new_specialist_agent_id(provider_id)
        integration_type = "mcp_stdio" if server_cfg.transport == "stdio" else "mcp_http"
        # Persist ONLY sanitized server_cfg (placeholders intact, zero raw secrets in registry.db)
        endpoint_cfg_json = server_cfg.model_dump_json()

        manifest_id = await stage_mcp_integration_atomic(
            self._registry_db_path,
            integration_instance_id=int_id,
            provider_id=provider_id,
            display_label=display_label,
            integration_type=integration_type,
            endpoint_cfg_json=endpoint_cfg_json,
            schema_hash=schema_hash,
            discovered=discovered,
            classes=classes,
            clamped=clamped,
            policy_by_name=policy_by_name,
            agent_id=agt_id,
            trust_zone=resolved_trust_zone,
            llm_endpoint_id=llm_endpoint_id,
            model_name=model_name,
            auth_method=resolved_auth_method,
            owner_user_id=owner_user_id,
            visibility=visibility,
        )

        if vault is not None and clean_secrets:
            for secret_key, secret_val in clean_secrets.items():
                await vault.put_secret("integration_instance", int_id, secret_key, secret_val)

        # Seed rich, workable prompt.md, skills.md (with discovered MCP tools), and soul.md
        tool_bullets = (
            "\n".join(
                f"- `{t.tool_name}`: {(t.description or 'MCP tool').strip().splitlines()[0][:140]}"
                for t in discovered[:25]
            )
            or "- Use the connected MCP tools to fulfill user requests."
        )
        role_summary = (
            getattr(clamped, "role_description", None)
            or f"Dedicated {provider_id} specialist for {display_label}."
        )
        bdir = ensure_bot_prompt_files(
            agt_id,
            name=display_label,
            summary=role_summary,
            settings=Settings(data_dir=self._registry_db_path.parent.parent),
        )
        shipped = render_provider_templates(
            provider_id,
            display_label=display_label,
            tool_bullets=tool_bullets,
        )
        if shipped is not None:
            rendered_files, template_hashes = shipped
            for fname, content in rendered_files.items():
                (bdir / fname).write_text(content, encoding="utf-8")
            write_template_meta(
                bdir,
                provider_id=provider_id,
                display_label=display_label,
                hashes=template_hashes,
            )
        else:
            prompt_md = (
                f"# {display_label} Prompt\n\n"
                f"You are **{display_label}**, a dedicated specialist bot for `{provider_id}`.\n\n"
                f"## Role & Behavior\n"
                f"{role_summary}\n\n"
                "- Always use your connected MCP tools immediately to fetch real data "
                "rather than guessing or explaining tool names to the user.\n"
                "- Never ask for permission before running read-only search/list tools; "
                "just run them and report the results.\n"
                f"- Be concise, accurate, and include dates, times, and titles clearly.\n"
                "- Confirm before destructive actions "
                "(such as deleting files, events, or messages).\n"
            )
            skills_md = (
                f"# {display_label} Skills\n\n"
                f"## Connected MCP Tools ({provider_id})\n"
                f"{tool_bullets}\n\n"
                f"## Playbook\n"
                f"- Prefer read/search tools first to gather context before making changes.\n"
                "- Report exact results and any errors clearly "
                "back to Master Butler or the user.\n"
            )
            (bdir / "prompt.md").write_text(prompt_md, encoding="utf-8")
            (bdir / "skills.md").write_text(skills_md, encoding="utf-8")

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
        await activate_agent_atomic(self._registry_db_path, agent_id)

    async def disconnect_integration(
        self,
        integration_instance_id: str,
        *,
        vault: CredentialVault | None = None,
    ) -> str | None:
        """Disconnect integration, wipe vault credentials, and mark specialist 'detached'."""
        if vault is not None:
            await vault.delete_owner_secrets("integration_instance", integration_instance_id)
        return await disconnect_integration_atomic(self._registry_db_path, integration_instance_id)
