"""Immutable read-only boot bundle injected into each bot-worker process by launcher."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from alberto.models.domain.llm import ModelRuntimeSpec
from alberto.models.domain.mcp import MCPServerConfig, ToolPermission

WorkerRuntimeType = Literal["master_graph", "langgraph_agent"]
AgentRole = Literal["master", "specialist", "helper"]


class CandidateAgentMeta(BaseModel):
    """Lightweight specialist metadata returned by Mesh Hub discover_agents (zero tool schemas)."""

    agent_id: str
    name: str
    category: str
    tags: list[str] = Field(default_factory=list)
    capabilities: list[str] = Field(default_factory=list)
    summary: str = ""
    status: Literal["online", "sleeping", "offline", "unconfigured", "detached"] = "offline"


class WorkerBootBundle(BaseModel):
    """Complete read-only configuration needed to boot a reusable bot-worker process."""

    agent_id: str
    agent_name: str
    role: AgentRole = "specialist"
    runtime_type: WorkerRuntimeType = "langgraph_agent"
    summary: str = ""
    system_prompt: str = ""
    model_spec: ModelRuntimeSpec
    mcp_servers: list[MCPServerConfig] = Field(default_factory=list)
    tool_permissions: list[ToolPermission] | None = None
    max_parallel_delegations: int = Field(default=2, ge=1, le=16)
    task_timeout_sec: int = Field(default=120, ge=5, le=1800)
    max_iterations: int = Field(default=10, ge=1, le=50)
    checkpoints_db_path: Path
    sessions_db_path: Path
    worker_host: str = "127.0.0.1"
    worker_port: int = Field(default=8100, ge=1, le=65535)
    hub_url: str | None = None
