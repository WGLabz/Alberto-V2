"""Pydantic v2 schemas for Master-proposed agent configurations and provisioning results."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

ToolPermissionClass = Literal["read", "write", "destructive"]
AgentCategory = Literal[
    "orchestrator",
    "communication",
    "smart_home",
    "calendar",
    "memory",
    "homelab",
    "research",
    "finance",
    "utility",
]


class ProposedToolPolicy(BaseModel):
    """Proposed enable/approval flags for a single discovered MCP tool."""

    tool_name: str
    enabled: bool = True
    requires_approval: bool = True


class ProposedAgentConfig(BaseModel):
    """Structured config proposed by Master LLM (or template fallback) during onboarding."""

    name: str = Field(..., min_length=1, max_length=80)
    category: AgentCategory = "utility"
    summary: str = Field(..., min_length=1, max_length=300)
    tags: list[str] = Field(default_factory=list)
    capabilities: list[str] = Field(default_factory=list)
    layer2_specialist_text: str = Field(..., min_length=1)
    tool_policies: list[ProposedToolPolicy] = Field(default_factory=list)


class ProvisioningResult(BaseModel):
    """Summary returned after staging a newly discovered integration and specialist agent."""

    integration_instance_id: str
    manifest_id: int
    manifest_version: int
    schema_hash: str
    agent_id: str
    prompt_version: int
    discovered_tools: list[str]
    proposal_origin: Literal["master_generated", "template_fallback"]
