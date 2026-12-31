"""Base contract & runtime context for deterministic per-provider harvesters."""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field

from alberto.harvest.telemetry import RunRecorder
from alberto.harvest.worker_client import HarvestToolCaller

_VOLATILE_PROP_KEYS: frozenset[str] = frozenset({"synced_at", "as_of"})


class HarvestEntity(BaseModel):
    """Deterministic entity emitted by a ProviderHarvester."""

    key: str = Field(..., min_length=1, max_length=160)
    entity_type: str = Field(..., min_length=1, max_length=64)
    canonical_name: str = Field(..., min_length=1, max_length=200)
    summary: str = Field(default="", max_length=240)
    properties: dict[str, Any] = Field(default_factory=dict)
    aliases: dict[str, str] = Field(default_factory=dict)
    item_key: str | None = None

    def content_sha(self) -> str:
        stable_props = {
            k: v for k, v in self.properties.items() if k not in _VOLATILE_PROP_KEYS
        }
        raw = json.dumps(
            {
                "type": self.entity_type,
                "name": self.canonical_name,
                "summary": self.summary,
                "props": stable_props,
                "aliases": self.aliases,
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class HarvestEdge(BaseModel):
    """Deterministic relationship edge emitted by a ProviderHarvester."""

    source_key: str = Field(..., min_length=1, max_length=160)
    predicate: str = Field(..., min_length=1, max_length=64)
    target_key: str = Field(..., min_length=1, max_length=160)
    statement: str = Field(..., min_length=1, max_length=320)


@dataclass
class ProviderHarvestResult:
    entities: list[HarvestEntity] = field(default_factory=list)
    edges: list[HarvestEdge] = field(default_factory=list)
    item_shas: dict[str, str] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    auth_error: bool = False


def unwrap_mcp_payload(payload: Any) -> Any:
    """Unwrap JSON-encoded text envelopes like {'text': '{...}'}."""
    if (
        isinstance(payload, dict)
        and set(payload.keys()) == {"text"}
        and isinstance(payload.get("text"), str)
    ):
        raw = payload["text"].strip()
        if raw.startswith(("{", "[")):
            try:
                return json.loads(raw)
            except ValueError:
                return payload
    return payload


def is_error_envelope(payload: Any) -> bool:
    if not isinstance(payload, dict):
        return False
    if payload.get("success") is False:
        return True
    if payload.get("error") and not any(isinstance(v, list) and v for v in payload.values()):
        return True
    return False


class HarvestContext:
    """Scoped tool caller & telemetry helper passed to each ProviderHarvester."""

    def __init__(
        self,
        *,
        agent_id: str,
        integration_id: str,
        provider_id: str,
        owner_id: str,
        owner_name: str,
        scope: Literal["user", "global"],
        integration_entity_id: str,
        caller: HarvestToolCaller,
        integration_name: str = "",
        recorder: RunRecorder | None = None,
        allowed_tools: set[str] | None = None,
        max_pages: int = 15,
    ) -> None:
        self.agent_id = agent_id
        self.integration_id = integration_id
        self.provider_id = provider_id
        self.owner_id = owner_id
        self.owner_name = owner_name
        self.scope = scope
        self.integration_entity_id = integration_entity_id
        self.integration_name = integration_name.strip()
        self.owner_entity_id = (
            "owner" if owner_id in ("usr_primary", "system") else f"person_{owner_id.lower()}"
        )
        self._caller = caller
        self._recorder = recorder
        self._allowed = allowed_tools
        self._max_pages = max(1, int(max_pages))
        self.calls = 0
        self.auth_error = False
        self.errors: list[str] = []

    async def call_tool(
        self,
        tool_name: str,
        args: dict[str, Any] | None = None,
        *,
        stage: str = "call",
    ) -> Any | None:
        if self.auth_error:
            return None
        if self._allowed is not None and tool_name not in self._allowed:
            return None
        t0 = time.perf_counter()
        self.calls += 1
        resp = await self._caller.call_tool(self.agent_id, tool_name, dict(args or {}))
        dur_ms = int(round((time.perf_counter() - t0) * 1000.0))

        if not resp.get("ok"):
            err = str(resp.get("error") or "tool_call_failed")
            self.errors.append(f"{tool_name}: {err}")
            if resp.get("auth_error"):
                self.auth_error = True
            if self._recorder is not None:
                await self._recorder.record(
                    stage=stage,
                    status="error",
                    agent_id=self.agent_id,
                    tool_name=tool_name,
                    args=args or {},
                    duration_ms=dur_ms,
                    error=err,
                )
            return None

        payload = resp.get("parsed")
        if payload is None and isinstance(resp.get("result"), str):
            try:
                payload = json.loads(resp["result"])
            except ValueError:
                payload = {"text": resp["result"]}
        payload = unwrap_mcp_payload(payload)
        if is_error_envelope(payload):
            err = str(payload.get("error") or "error_envelope")[:240]
            self.errors.append(f"{tool_name}: {err}")
            if self._recorder is not None:
                await self._recorder.record(
                    stage=stage,
                    status="error",
                    agent_id=self.agent_id,
                    tool_name=tool_name,
                    args=args or {},
                    duration_ms=dur_ms,
                    error=err,
                )
            return None

        if self._recorder is not None:
            await self._recorder.record(
                stage=stage,
                status="ok",
                agent_id=self.agent_id,
                tool_name=tool_name,
                args=args or {},
                duration_ms=dur_ms,
            )
        return payload

    async def call_paginated_list(
        self,
        tool_name: str,
        *,
        list_key: str,
        base_args: dict[str, Any] | None = None,
        offset_arg: str = "offset",
        cursor_key: str | None = None,
        cursor_arg: str | None = None,
    ) -> list[dict[str, Any]]:
        """Call a paginated read-only MCP tool up to `max_pages` and collect list[dict]."""
        items: list[dict[str, Any]] = []
        args = dict(base_args or {})
        seen_tokens: set[str] = set()

        for page_idx in range(self._max_pages):
            payload = await self.call_tool(
                tool_name, args, stage="paginate" if page_idx > 0 else "call"
            )
            if payload is None:
                break
            if isinstance(payload, list):
                items.extend(x for x in payload if isinstance(x, dict))
                break
            if not isinstance(payload, dict):
                break
            raw_list = payload.get(list_key)
            if isinstance(raw_list, list):
                page_items = [x for x in raw_list if isinstance(x, dict)]
            else:
                page_items = as_record_list(payload, list_key, "items", "results", "data")
            items.extend(page_items)
            # Check offset pagination (has_more + next_offset, or total > len(items))
            if payload.get("has_more") is True and payload.get("next_offset") is not None:
                nxt = str(payload["next_offset"])
                if nxt in seen_tokens:
                    break
                seen_tokens.add(nxt)
                args[offset_arg] = payload["next_offset"]
                continue
            total_val = payload.get("total")
            if isinstance(total_val, int) and page_items and len(items) < total_val:
                nxt = str(len(items))
                if nxt in seen_tokens:
                    break
                seen_tokens.add(nxt)
                args[offset_arg] = len(items)
                continue
            # Check cursor/token pagination
            if cursor_key and cursor_arg and payload.get(cursor_key):
                nxt = str(payload[cursor_key])
                if nxt in seen_tokens:
                    break
                seen_tokens.add(nxt)
                args[cursor_arg] = payload[cursor_key]
                continue
            break
        return items


def as_record_list(payload: Any, *keys: str) -> list[dict[str, Any]]:
    """Extract a list of dict records from common MCP list response shapes."""
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)]
    if isinstance(payload, dict):
        for k in keys:
            v = payload.get(k)
            if isinstance(v, list):
                return [x for x in v if isinstance(x, dict)]
        for v in payload.values():
            if isinstance(v, list) and v and isinstance(v[0], dict):
                return [x for x in v if isinstance(x, dict)]
    return []


class ProviderHarvester:
    """Base class for every OOB provider harvester (or explicit `mode='skip'`)."""

    provider_id: str = ""
    mode: Literal["deterministic", "skip"] = "deterministic"
    skip_reason: str = ""
    default_interval_sec: int = 1800
    tools: tuple[str, ...] = ()

    async def harvest(self, ctx: HarvestContext) -> ProviderHarvestResult:
        return ProviderHarvestResult()
