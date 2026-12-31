"""Domain models for MCP server connections and per-agent tool permission policies."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

MCPTransportType = Literal["stdio", "http"]


class MCPServerConfig(BaseModel):
    """Connection specification for a single scoped MCP server."""

    server_id: str
    transport: MCPTransportType = "stdio"
    # stdio fields
    command: str | None = None
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    # streamable HTTP fields
    url: str | None = None
    headers: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_transport_fields(self) -> MCPServerConfig:
        if self.transport == "stdio" and not self.command:
            raise ValueError("stdio MCPServerConfig requires 'command'")
        if self.transport == "http" and not self.url:
            raise ValueError("http MCPServerConfig requires 'url'")
        return self


class ToolPermission(BaseModel):
    """Per-agent tool allowlist & HITL approval rule (mirrors agent_tool_permissions)."""

    tool_name: str
    enabled: bool = False
    requires_approval: bool = True
    quarantined: bool = False
    harvest_enabled: bool = True
    permission_class: str | None = None


class DiscoveredMCPTool(BaseModel):
    """Normalized metadata for a tool discovered via MCP tools/list."""

    server_id: str
    tool_name: str
    description: str = ""
    input_schema: dict[str, Any] = Field(default_factory=dict)
    read_only_hint: bool | None = None
    destructive_hint: bool | None = None
    idempotent_hint: bool | None = None


def canonical_args_hash(tool_name: str, args: dict[str, Any]) -> str:
    """Compute deterministic SHA-256 hash over (tool_name, args) for anti-TOCTOU checks."""
    canonical = json.dumps(
        {"tool_name": tool_name, "args": args},
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
