"""MCP 2.3 Client Manager with alphabetical tool sorting, allowlist, and HITL interrupt gate."""

from __future__ import annotations

import asyncio
import json
import re
import shutil
import sys
from collections.abc import Sequence
from contextlib import AsyncExitStack, suppress
from pathlib import Path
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
from alberto.worker.scratchpad import ToolScratchpad
from alberto.worker.tool_cache import ReadOnlyToolCache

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


_PREFIX_NOISE_RE = re.compile(r"^(?:Optional|Required)\.\s*", re.IGNORECASE)
_DEPRECATED_RE = re.compile(r"^(?:Optional\.\s*)?Deprecated\b", re.IGNORECASE)
_WHITESPACE_RE = re.compile(r"\s+")


def _compact_description(desc: str | None, *, max_len: int = 220) -> str:
    """Trim overly verbose MCP descriptions while keeping format rules and inline enum values."""
    s = _WHITESPACE_RE.sub(" ", (desc or "").strip())
    s = _PREFIX_NOISE_RE.sub("", s)
    if len(s) <= max_len:
        return s
    cut = s.rfind(". ", 0, max_len)
    if cut >= max_len // 2:
        return s[: cut + 1]
    space = s.rfind(" ", 0, max_len - 1)
    if space >= max_len // 2:
        return s[:space].rstrip(",;:") + "…"
    return s[: max_len - 1].rstrip() + "…"


def _resolve_json_type_name(prop_def: dict[str, Any]) -> str:
    raw_type = prop_def.get("type")
    if isinstance(raw_type, str) and raw_type in _JSON_TYPE_MAP:
        return raw_type
    if isinstance(raw_type, list):
        for item in raw_type:
            if isinstance(item, str) and item != "null" and item in _JSON_TYPE_MAP:
                return item
    any_of = prop_def.get("anyOf")
    if isinstance(any_of, list):
        for branch in any_of:
            if isinstance(branch, dict):
                t = branch.get("type")
                if isinstance(t, str) and t != "null" and t in _JSON_TYPE_MAP:
                    return t
    return "string"


def _compact_json_schema(schema: dict[str, Any], *, max_desc_len: int = 220) -> dict[str, Any]:
    """Build a compact JSON Schema dict without Pydantic anyOf/null/title or deprecated fields."""
    props = schema.get("properties")
    if not isinstance(props, dict):
        return {"type": "object", "properties": {}}

    required = [r for r in (schema.get("required") or []) if r in props]
    required_set = set(required)
    out_props: dict[str, Any] = {}
    for prop_name, prop_def in props.items():
        if not isinstance(prop_def, dict):
            out_props[prop_name] = {"type": "string"}
            continue
        raw_desc = str(prop_def.get("description") or "")
        if prop_name not in required_set and _DEPRECATED_RE.match(raw_desc):
            continue
        entry: dict[str, Any] = {"type": _resolve_json_type_name(prop_def)}
        enum_vals = prop_def.get("enum")
        if isinstance(enum_vals, list) and 0 < len(enum_vals) <= 12:
            entry["enum"] = enum_vals
        if entry["type"] == "array" and isinstance(prop_def.get("items"), dict):
            items_def = prop_def["items"]
            item_type = items_def.get("type")
            item_entry: dict[str, Any] = (
                {"type": item_type}
                if isinstance(item_type, str) and item_type in _JSON_TYPE_MAP
                else {"type": "object"}
            )
            item_enum = items_def.get("enum")
            if isinstance(item_enum, list) and 0 < len(item_enum) <= 12:
                item_entry["enum"] = item_enum
            entry["items"] = item_entry
        cd = _compact_description(raw_desc, max_len=max_desc_len)
        if cd:
            entry["description"] = cd
        out_props[prop_name] = entry

    result: dict[str, Any] = {"type": "object", "properties": out_props}
    if required:
        result["required"] = required
    return result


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


def _format_mcp_result(
    call_result: Any,
    *,
    max_chars: int = 6_000,
    scratchpad: ToolScratchpad | None = None,
    preview_chars: int = 2_800,
) -> str:
    blocks = getattr(call_result, "content", None) or []
    parts = [getattr(b, "text", str(b)) for b in blocks]
    text = "\n".join(parts)
    # Compact pretty-printed JSON before truncating so more real data fits in the token budget
    stripped = text.strip()
    if len(stripped) > 256 and stripped[0] in ("{", "["):
        with suppress(Exception):
            text = json.dumps(json.loads(stripped), separators=(",", ":"), ensure_ascii=False)
    if len(text) > max_chars:
        if scratchpad is not None:
            ref_id = scratchpad.put(text)
            cut = min(preview_chars, max_chars)
            return (
                f"{text[:cut]}\n"
                f"...[stored {len(text)} chars as ref={ref_id}; "
                f"call read_tool_output(ref_id=\"{ref_id}\", offset={cut}, query=...) "
                f"to inspect more]"
            )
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
        read_cache_ttl_sec: float = 15.0,
        read_cache_max_entries: int = 64,
        max_result_chars: int = 6_000,
        preview_chars: int = 2_800,
        deferred_threshold: int = 16,
        deferred_schema_bytes: int = 16_000,
        tool_desc_max_len: int = 220,
    ) -> None:
        self._servers = list(servers)
        self._permissions: dict[str, ToolPermission] | None = (
            {p.tool_name: p for p in permissions} if permissions is not None else None
        )
        self._tool_timeout_sec = tool_timeout_sec
        self._max_result_chars = max_result_chars
        self._preview_chars = preview_chars
        self._deferred_threshold = deferred_threshold
        self._deferred_schema_bytes = deferred_schema_bytes
        self._tool_desc_max_len = tool_desc_max_len
        self._read_cache = ReadOnlyToolCache(
            ttl_sec=read_cache_ttl_sec,
            max_entries=read_cache_max_entries,
        )
        self._scratchpad = ToolScratchpad(
            default_read_limit=preview_chars,
            max_read_limit=max_result_chars,
        )
        self._stack: AsyncExitStack | None = None
        self._sessions: dict[str, ClientSession] = {}
        self._discovered: dict[str, DiscoveredMCPTool] = {}

    @property
    def scratchpad(self) -> ToolScratchpad:
        return self._scratchpad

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
            self._read_cache.invalidate()
            raise

    async def close(self) -> None:
        """Cleanly close all MCP client sessions and child stdio processes."""
        self._sessions.clear()
        self._discovered.clear()
        self._read_cache.invalidate()
        if self._stack is not None:
            stack = self._stack
            self._stack = None
            await stack.aclose()

    async def _connect_one(self, stack: AsyncExitStack, cfg: MCPServerConfig) -> ClientSession:
        if cfg.transport == "stdio":
            assert cfg.command is not None  # validated by MCPServerConfig  # noqa: S101
            resolved_cmd = cfg.command
            if shutil.which(resolved_cmd) is None:
                cmd_name = Path(resolved_cmd).name.lower()
                if cmd_name in ("python", "python3", "python3.12", "python3.13"):
                    resolved_cmd = sys.executable
            params = StdioServerParameters(
                command=resolved_cmd,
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
        self._read_cache.invalidate()
        return list(self._discovered.values())

    def discovered_tools(self) -> list[DiscoveredMCPTool]:
        """Return all discovered MCP tools sorted alphabetically by tool_name."""
        return list(self._discovered.values())

    def get_discovered_tool(self, tool_name: str) -> DiscoveredMCPTool | None:
        return self._discovered.get(tool_name)

    def permissions_map(self) -> dict[str, ToolPermission] | None:
        return dict(self._permissions) if self._permissions is not None else None

    def _check_permission(self, tool_name: str) -> ToolPermission | None:
        if self._permissions is None:
            return None
        perm = self._permissions.get(tool_name)
        if perm is None or not perm.enabled or perm.quarantined:
            raise ToolPermissionDeniedError(
                f"Tool '{tool_name}' is denied or quarantined by agent_tool_permissions"
            )
        return perm

    async def call_tool(
        self, tool_name: str, args: dict[str, Any], *, use_cache: bool = True
    ) -> str:
        """Invoke an allowed MCP tool with deterministic allowlist and timeout enforcement."""
        self._check_permission(tool_name)
        meta = self._discovered.get(tool_name)
        if meta is None:
            raise KeyError(f"Unknown MCP tool: {tool_name}")
        session = self._sessions[meta.server_id]
        clean_args = {k: v for k, v in args.items() if v is not None}
        is_read_only = meta.read_only_hint is True
        cache_key: tuple[str, str] | None = None
        if use_cache and is_read_only and self._read_cache.enabled:
            cache_key = self._read_cache.make_key(tool_name, clean_args)
            cached = self._read_cache.get(cache_key)
            if cached is not None:
                return cached
        elif not is_read_only:
            self._read_cache.invalidate()

        read_epoch = self._read_cache.epoch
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
        finally:
            if not is_read_only:
                self._read_cache.invalidate()

        is_tool_error = bool(
            getattr(result, "is_error", False) or getattr(result, "isError", False)
        )
        formatted = _format_mcp_result(
            result,
            max_chars=self._max_result_chars,
            preview_chars=self._preview_chars,
            scratchpad=self._scratchpad,
        )
        if cache_key is not None and not is_tool_error:
            self._read_cache.set(cache_key, formatted, expected_epoch=read_epoch)
        return formatted

    def build_langchain_tools(
        self,
        *,
        deferred_threshold: int | None = None,
        deferred_schema_bytes: int | None = None,
    ) -> list[BaseTool]:
        eff_threshold = (
            deferred_threshold if deferred_threshold is not None else self._deferred_threshold
        )
        eff_schema_bytes = (
            deferred_schema_bytes
            if deferred_schema_bytes is not None
            else self._deferred_schema_bytes
        )
        """Return allowlist-filtered, alphabetically sorted LangChain tools with HITL guards.

        Compacts JSON Schemas losslessly (no Pydantic anyOf/null/title bloat) and automatically
        switches to two compact meta-tools (`search_tools` + `invoke_tool`) whenever an MCP server
        exceeds `deferred_threshold` tools OR `deferred_schema_bytes` of compacted schema payload.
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

        if len(allowed) > eff_threshold:
            return self._build_deferred_tools(allowed)

        compacted: list[tuple[DiscoveredMCPTool, bool, dict[str, Any]]] = [
            (
                meta,
                req_apr,
                _compact_json_schema(meta.input_schema, max_desc_len=self._tool_desc_max_len),
            )
            for meta, req_apr in allowed
        ]
        total_schema_bytes = sum(
            len(json.dumps(schema, separators=(",", ":"), ensure_ascii=False))
            for _, _, schema in compacted
        )
        if total_schema_bytes > eff_schema_bytes and len(compacted) > 2:
            return self._build_deferred_tools(allowed)

        tools: list[BaseTool] = []
        for meta, requires_approval, args_schema in compacted:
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

        async def _search_tools(query: str = "", limit: int = 5) -> str:
            q = query.strip().lower()
            clamped_limit = max(1, min(int(limit), 12))
            matches: list[dict[str, Any]] = []
            for meta, req_apr in allowed:
                hay = f"{meta.tool_name} {meta.description}".lower()
                if not q or any(tok in hay for tok in q.split()):
                    matches.append(
                        {
                            "tool_name": meta.tool_name,
                            "description": _compact_description(meta.description, max_len=160),
                            "requires_approval": req_apr,
                            "input_schema": _compact_json_schema(meta.input_schema),
                        }
                    )
                if len(matches) >= clamped_limit:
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
            if tool_name == "search_tools":
                args = arguments or {}
                return await _search_tools(
                    query=str(args.get("query") or ""),
                    limit=int(args.get("limit") or 8),
                )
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
                    "Search the local tool registry for exact tool schemas "
                    "before calling invoke_tool. "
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
        args_schema: type[BaseModel] | dict[str, Any],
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
            description=_compact_description(meta.description, max_len=160) or tool_name,
            args_schema=args_schema,
        )
