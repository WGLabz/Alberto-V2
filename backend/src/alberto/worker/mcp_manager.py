"""MCP 2.3 Client Manager with alphabetical tool sorting, allowlist, and HITL interrupt gate."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from contextlib import AsyncExitStack
from typing import Any

import httpx2
from langchain_core.tools import BaseTool, StructuredTool
from langgraph.types import interrupt
from mcp import ClientSession, StdioServerParameters
from mcp.client.sse import sse_client
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client
from pydantic import BaseModel, Field, create_model

from alberto.models.domain.mcp import (
    DiscoveredMCPTool,
    MCPServerConfig,
    ToolPermission,
    canonical_args_hash,
)

_JSON_TYPE_MAP: dict[str, type[Any]] = {
    "string": str,
    "integer": int,
    "number": float,
    "boolean": bool,
    "array": list,
    "object": dict,
}


class ToolPermissionDeniedError(PermissionError):
    """Raised when a caller attempts to invoke a tool not permitted by agent_tool_permissions."""


def _json_schema_to_pydantic(tool_name: str, schema: dict[str, Any]) -> type[BaseModel]:
    """Convert an MCP JSON Schema object into a Pydantic v2 model for StructuredTool."""
    props = schema.get("properties")
    if not isinstance(props, dict):
        return create_model(f"{tool_name}_Args")

    required = set(schema.get("required") or [])
    fields: dict[str, Any] = {}
    for prop_name, prop_def in props.items():
        if not isinstance(prop_def, dict):
            fields[prop_name] = (Any, None)
            continue
        py_type = _resolve_json_type(prop_def)
        desc = str(prop_def.get("description") or "")
        if prop_name in required:
            fields[prop_name] = (py_type, Field(..., description=desc))
        else:
            default = prop_def.get("default", None)
            fields[prop_name] = (py_type | None, Field(default=default, description=desc))

    return create_model(f"{tool_name}_Args", **fields)


def _resolve_json_type(prop_def: dict[str, Any]) -> type[Any]:
    raw_type = prop_def.get("type")
    if isinstance(raw_type, str):
        return _JSON_TYPE_MAP.get(raw_type, Any)
    if isinstance(raw_type, list):
        for item in raw_type:
            if isinstance(item, str) and item != "null":
                return _JSON_TYPE_MAP.get(item, Any)
    any_of = prop_def.get("anyOf")
    if isinstance(any_of, list):
        for branch in any_of:
            if isinstance(branch, dict):
                t = branch.get("type")
                if isinstance(t, str) and t != "null":
                    return _JSON_TYPE_MAP.get(t, Any)
    return Any


def _format_mcp_result(call_result: Any, *, max_chars: int = 24_000) -> str:
    blocks = getattr(call_result, "content", None) or []
    parts = [getattr(b, "text", str(b)) for b in blocks]
    text = "\n".join(parts)
    # Compact pretty-printed JSON before truncating so more real data fits in the token budget
    stripped = text.strip()
    if len(stripped) > 256 and stripped[0] in ("{", "["):
        try:
            text = json.dumps(json.loads(stripped), separators=(",", ":"), ensure_ascii=False)
        except Exception:
            pass
    if len(text) > max_chars:
        return f"{text[:max_chars]}\n...[truncated {len(text) - max_chars} chars]"
    return text


class MCPClientManager:
    """Manages scoped MCP 2.3 sessions, alphabetical tool sorting, allowlists, and HITL gates."""

    def __init__(
        self,
        servers: Sequence[MCPServerConfig],
        permissions: Sequence[ToolPermission] | None = None,
        *,
        tool_timeout_sec: float = 30.0,
    ) -> None:
        self._servers = list(servers)
        self._permissions: dict[str, ToolPermission] | None = (
            {p.tool_name: p for p in permissions} if permissions is not None else None
        )
        self._tool_timeout_sec = tool_timeout_sec
        self._stack: AsyncExitStack | None = None
        self._sessions: dict[str, ClientSession] = {}
        self._discovered: dict[str, DiscoveredMCPTool] = {}

    async def __aenter__(self) -> MCPClientManager:
        await self.connect()
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        await self.close()

    async def connect(self) -> None:
        """Connect all configured stdio/HTTP MCP servers and discover their tool catalogs."""
        if self._stack is not None:
            return
        stack = AsyncExitStack()
        await stack.__aenter__()
        try:
            for cfg in self._servers:
                session = await self._connect_one(stack, cfg)
                self._sessions[cfg.server_id] = session
            self._stack = stack
            await self.refresh_tools()
        except Exception:
            await stack.aclose()
            self._sessions.clear()
            self._discovered.clear()
            raise

    async def close(self) -> None:
        """Cleanly close all MCP client sessions and child stdio processes."""
        self._sessions.clear()
        self._discovered.clear()
        if self._stack is not None:
            stack = self._stack
            self._stack = None
            await stack.aclose()

    async def _connect_one(
        self, stack: AsyncExitStack, cfg: MCPServerConfig
    ) -> ClientSession:
        if cfg.transport == "stdio":
            assert cfg.command is not None  # validated by MCPServerConfig  # noqa: S101
            params = StdioServerParameters(
                command=cfg.command,
                args=cfg.args,
                env=cfg.env or None,
            )
            read, write = await stack.enter_async_context(stdio_client(params))
        else:
            assert cfg.url is not None  # validated by MCPServerConfig  # noqa: S101
            if cfg.url.rstrip("/").endswith("/sse"):
                read, write = await stack.enter_async_context(
                    sse_client(
                        cfg.url,
                        headers=cfg.headers or None,
                        timeout=self._tool_timeout_sec,
                    )
                )
            else:
                http_client = await stack.enter_async_context(
                    httpx2.AsyncClient(
                        headers=cfg.headers,
                        timeout=httpx2.Timeout(self._tool_timeout_sec),
                    )
                )
                read, write = await stack.enter_async_context(
                    streamable_http_client(cfg.url, http_client=http_client)
                )

        session = await stack.enter_async_context(ClientSession(read, write))
        await session.initialize()
        return session

    async def refresh_tools(self) -> list[DiscoveredMCPTool]:
        """Query tools/list across all connected servers and sort alphabetically by tool_name."""
        discovered: dict[str, DiscoveredMCPTool] = {}
        for server_id, session in self._sessions.items():
            resp = await session.list_tools()
            for tool in resp.tools:
                ann = tool.annotations
                discovered[tool.name] = DiscoveredMCPTool(
                    server_id=server_id,
                    tool_name=tool.name,
                    description=tool.description or "",
                    input_schema=dict(tool.input_schema or {}),
                    read_only_hint=ann.read_only_hint if ann is not None else None,
                    destructive_hint=ann.destructive_hint if ann is not None else None,
                    idempotent_hint=ann.idempotent_hint if ann is not None else None,
                )
        self._discovered = dict(sorted(discovered.items(), key=lambda kv: kv[0]))
        return list(self._discovered.values())

    def discovered_tools(self) -> list[DiscoveredMCPTool]:
        """Return all discovered MCP tools sorted alphabetically by tool_name."""
        return list(self._discovered.values())

    def _check_permission(self, tool_name: str) -> ToolPermission | None:
        if self._permissions is None:
            return None
        perm = self._permissions.get(tool_name)
        if perm is None or not perm.enabled or perm.quarantined:
            raise ToolPermissionDeniedError(
                f"Tool '{tool_name}' is denied or quarantined by agent_tool_permissions"
            )
        return perm

    async def call_tool(self, tool_name: str, args: dict[str, Any]) -> str:
        """Invoke an allowed MCP tool with deterministic allowlist and timeout enforcement."""
        self._check_permission(tool_name)
        meta = self._discovered.get(tool_name)
        if meta is None:
            raise KeyError(f"Unknown MCP tool: {tool_name}")
        session = self._sessions[meta.server_id]
        clean_args = {k: v for k, v in args.items() if v is not None}
        try:
            result = await asyncio.wait_for(
                session.call_tool(tool_name, arguments=clean_args),
                timeout=self._tool_timeout_sec,
            )
        except TimeoutError:
            return json.dumps(
                {
                    "error": f"Tool '{tool_name}' timed out after {self._tool_timeout_sec}s.",
                    "tool_name": tool_name,
                },
                ensure_ascii=False,
            )
        except Exception as exc:  # noqa: BLE001
            return json.dumps(
                {
                    "error": f"{type(exc).__name__}: {exc}",
                    "tool_name": tool_name,
                },
                ensure_ascii=False,
            )
        return _format_mcp_result(result)

    def build_langchain_tools(self, *, deferred_threshold: int = 16) -> list[BaseTool]:
        """Return allowlist-filtered, alphabetically sorted LangChain tools with HITL guards.

        When an MCP server exposes more than `deferred_threshold` enabled tools (e.g. Gmail MCP),
        exposes two compact meta-tools (`search_tools` + `invoke_tool`) backed by the local
        discovered registry to avoid dumping ~15-20K schema tokens into every LLM turn.
        """
        allowed: list[tuple[DiscoveredMCPTool, bool]] = []
        for tool_name, meta in self._discovered.items():
            perm: ToolPermission | None = None
            if self._permissions is not None:
                perm = self._permissions.get(tool_name)
                if perm is None or not perm.enabled or perm.quarantined:
                    continue
            requires_approval = perm.requires_approval if perm is not None else False
            allowed.append((meta, requires_approval))

        allowed.sort(key=lambda pair: pair[0].tool_name)

        if len(allowed) > deferred_threshold:
            return self._build_deferred_tools(allowed)

        tools: list[BaseTool] = []
        for meta, requires_approval in allowed:
            args_schema = _json_schema_to_pydantic(meta.tool_name, meta.input_schema)
            wrapped = self._make_guarded_tool(
                meta=meta,
                args_schema=args_schema,
                requires_approval=requires_approval,
            )
            tools.append(wrapped)
        return tools

    def _build_deferred_tools(
        self,
        allowed: list[tuple[DiscoveredMCPTool, bool]],
    ) -> list[BaseTool]:
        by_name = {meta.tool_name: (meta, req_apr) for meta, req_apr in allowed}
        catalog_names = ", ".join(m.tool_name for m, _ in allowed)

        class _SearchToolsArgs(BaseModel):
            query: str = Field(
                default="",
                description="Keyword or tool name to inspect (e.g. 'message', 'list', 'send').",
            )

        class _InvokeToolArgs(BaseModel):
            tool_name: str = Field(..., description="Exact tool name from search_tools.")
            arguments: dict[str, Any] = Field(
                default_factory=dict,
                description="JSON arguments object matching the tool's input_schema.",
            )

        async def _search_tools(query: str = "") -> str:
            q = query.strip().lower()
            matches: list[dict[str, Any]] = []
            for meta, req_apr in allowed:
                hay = f"{meta.tool_name} {meta.description}".lower()
                if not q or any(tok in hay for tok in q.split()):
                    matches.append(
                        {
                            "tool_name": meta.tool_name,
                            "description": (meta.description or "")[:240],
                            "requires_approval": req_apr,
                            "input_schema": meta.input_schema,
                        }
                    )
                if len(matches) >= 5:
                    break
            return json.dumps(
                {
                    "matches": matches,
                    "total_tools": len(allowed),
                    "how_to_call": (
                        "Call invoke_tool(tool_name='<tool_name>', arguments={...}). "
                        "Do NOT call the matched tool_name directly."
                    ),
                },
                ensure_ascii=False,
            )

        async def _invoke_tool(tool_name: str, arguments: dict[str, Any] | None = None) -> str:
            entry = by_name.get(tool_name)
            if entry is None:
                return json.dumps(
                    {
                        "error": f"Unknown or disallowed tool '{tool_name}'.",
                        "hint": "Call search_tools first to find a valid tool_name.",
                    }
                )
            _, requires_approval = entry
            clean_args = {k: v for k, v in (arguments or {}).items() if v is not None}
            if requires_approval:
                expected_hash = canonical_args_hash(tool_name, clean_args)
                decision = interrupt(
                    {
                        "type": "approval_required",
                        "tool_name": tool_name,
                        "tool_args": clean_args,
                        "tool_args_hash": expected_hash,
                    }
                )
                if not isinstance(decision, dict) or decision.get("approved") is not True:
                    return json.dumps(
                        {
                            "status": "denied",
                            "tool_name": tool_name,
                            "message": "Action rejected by user",
                        }
                    )
                supplied_hash = decision.get("tool_args_hash")
                if supplied_hash is not None and supplied_hash != expected_hash:
                    return json.dumps(
                        {
                            "status": "denied",
                            "tool_name": tool_name,
                            "message": "Approval hash mismatch (TOCTOU)",
                        }
                    )
            return await self.call_tool(tool_name, clean_args)

        return [
            StructuredTool.from_function(
                coroutine=_search_tools,
                name="search_tools",
                description=(
                    f"Search the local tool registry for exact tool schemas before calling invoke_tool. "
                    f"Available tools ({len(allowed)}): {catalog_names}"
                ),
                args_schema=_SearchToolsArgs,
            ),
            StructuredTool.from_function(
                coroutine=_invoke_tool,
                name="invoke_tool",
                description="Execute a single tool by exact tool_name with its JSON arguments.",
                args_schema=_InvokeToolArgs,
            ),
        ]

    def _make_guarded_tool(
        self,
        *,
        meta: DiscoveredMCPTool,
        args_schema: type[BaseModel],
        requires_approval: bool,
    ) -> BaseTool:
        tool_name = meta.tool_name

        async def _guarded_exec(**kwargs: Any) -> str:
            clean_args = {k: v for k, v in kwargs.items() if v is not None}
            if requires_approval:
                expected_hash = canonical_args_hash(tool_name, clean_args)
                decision = interrupt(
                    {
                        "type": "approval_required",
                        "tool_name": tool_name,
                        "tool_args": clean_args,
                        "tool_args_hash": expected_hash,
                    }
                )
                if not isinstance(decision, dict) or decision.get("approved") is not True:
                    return json.dumps(
                        {
                            "status": "denied",
                            "tool_name": tool_name,
                            "message": "Action rejected by user",
                        }
                    )
                supplied_hash = decision.get("tool_args_hash")
                if supplied_hash is not None and supplied_hash != expected_hash:
                    return json.dumps(
                        {
                            "status": "denied",
                            "tool_name": tool_name,
                            "message": "Approval hash mismatch (TOCTOU)",
                        }
                    )
            return await self.call_tool(tool_name, clean_args)

        return StructuredTool.from_function(
            coroutine=_guarded_exec,
            name=tool_name,
            description=meta.description or tool_name,
            args_schema=args_schema,
        )
