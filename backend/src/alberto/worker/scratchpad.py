"""Ephemeral in-memory LRU scratchpad for oversized MCP tool outputs.

Zero host disk writes; automatically cleared when the worker sleeps or closes.
"""

from __future__ import annotations

import json
import secrets
from collections import OrderedDict

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field

DEFAULT_MAX_ENTRIES = 16
DEFAULT_MAX_TOTAL_BYTES = 512 * 1024
DEFAULT_READ_LIMIT = 2_800
MAX_READ_LIMIT = 6_000


class ToolScratchpad:
    """Bounded in-memory LRU store for oversized MCP tool payloads."""

    def __init__(
        self,
        *,
        max_entries: int = DEFAULT_MAX_ENTRIES,
        max_total_bytes: int = DEFAULT_MAX_TOTAL_BYTES,
        default_read_limit: int = DEFAULT_READ_LIMIT,
        max_read_limit: int = MAX_READ_LIMIT,
    ) -> None:
        self._max_entries = max(1, max_entries)
        self._max_total_bytes = max(1024, max_total_bytes)
        self._max_read_limit = max(256, int(max_read_limit))
        self._default_read_limit = max(1, min(int(default_read_limit), self._max_read_limit))
        self._store: OrderedDict[str, tuple[str, int]] = OrderedDict()
        self._total_bytes = 0

    def __len__(self) -> int:
        return len(self._store)

    @property
    def total_bytes(self) -> int:
        return self._total_bytes

    def clear(self) -> None:
        self._store.clear()
        self._total_bytes = 0

    def put(self, text: str) -> str:
        """Store text and return a short reference ID, evicting LRU entries if needed."""
        encoded_size = len(text.encode("utf-8"))
        if encoded_size > self._max_total_bytes:
            # Trim extreme payloads to fit the memory cap safely
            text = text[: self._max_total_bytes]
            encoded_size = len(text.encode("utf-8"))

        ref_id = f"out_{secrets.token_hex(3)}"
        while ref_id in self._store:
            ref_id = f"out_{secrets.token_hex(3)}"

        while self._store and (
            len(self._store) >= self._max_entries
            or self._total_bytes + encoded_size > self._max_total_bytes
        ):
            _, (_, evicted_size) = self._store.popitem(last=False)
            self._total_bytes = max(0, self._total_bytes - evicted_size)

        self._store[ref_id] = (text, encoded_size)
        self._total_bytes += encoded_size
        return ref_id

    def read(
        self,
        ref_id: str,
        *,
        offset: int = 0,
        limit: int | None = None,
        query: str | None = None,
    ) -> str:
        """Read a slice or search matches from a stored payload."""
        entry = self._store.get(ref_id)
        if entry is None:
            return json.dumps(
                {
                    "error": f"Scratchpad reference '{ref_id}' not found or expired.",
                    "available_refs": list(self._store.keys()),
                },
                ensure_ascii=False,
            )
        self._store.move_to_end(ref_id)
        text, _ = entry
        total = len(text)
        requested_limit = self._default_read_limit if limit is None else int(limit)
        clamped_limit = max(1, min(requested_limit, self._max_read_limit))

        q = (query or "").strip()
        if q:
            return self._search_text(text, ref_id=ref_id, query=q, limit=clamped_limit)

        start = max(0, min(int(offset), total))
        end = min(total, start + clamped_limit)
        chunk = text[start:end]
        if end < total:
            footer = (
                f"\n...[chars {start}..{end} of {total}; "
                f"call read_tool_output(ref_id=\"{ref_id}\", offset={end}) for next slice]"
            )
        else:
            footer = f"\n...[chars {start}..{end} of {total}; end of output]"
        return f"{chunk}{footer}"

    def _search_text(self, text: str, *, ref_id: str, query: str, limit: int) -> str:
        q_low = query.lower()
        lines = text.splitlines()
        if len(lines) > 1:
            matched_ranges: list[tuple[int, int]] = []
            for idx, line in enumerate(lines):
                if q_low in line.lower():
                    lo = max(0, idx - 2)
                    hi = min(len(lines), idx + 3)
                    if matched_ranges and lo <= matched_ranges[-1][1]:
                        matched_ranges[-1] = (matched_ranges[-1][0], max(matched_ranges[-1][1], hi))
                    else:
                        matched_ranges.append((lo, hi))
            if not matched_ranges:
                return f"No matches for '{query}' in {ref_id} ({len(text)} chars)."
            snippets: list[str] = []
            used = 0
            for lo, hi in matched_ranges:
                block = f"[lines {lo + 1}-{hi}]\n" + "\n".join(lines[lo:hi])
                if used + len(block) + 4 > limit and snippets:
                    break
                snippets.append(block[: max(1, limit - used)])
                used += len(block) + 4
            return "\n---\n".join(snippets)

        # Single-line payload (e.g. compacted JSON): return windows around each match
        lower = text.lower()
        pos = 0
        windows: list[str] = []
        used = 0
        while pos < len(text):
            found = lower.find(q_low, pos)
            if found == -1:
                break
            w_start = max(0, found - 200)
            w_end = min(len(text), found + len(query) + 400)
            snippet = f"[offset {w_start}..{w_end}] {text[w_start:w_end]}"
            if used + len(snippet) + 4 > limit and windows:
                break
            windows.append(snippet[: max(1, limit - used)])
            used += len(snippet) + 4
            pos = w_end
        if not windows:
            return f"No matches for '{query}' in {ref_id} ({len(text)} chars)."
        return "\n---\n".join(windows)

    def build_read_tool(self) -> BaseTool:
        """Build a read-only LangChain tool to inspect spilled tool outputs."""
        default_limit = self._default_read_limit
        max_limit = self._max_read_limit

        class _BoundReadToolOutputArgs(BaseModel):
            ref_id: str = Field(..., description="Scratchpad reference ID (e.g. 'out_a1b2c3').")
            offset: int = Field(
                default=0,
                ge=0,
                description="Character offset to start reading from (ignored when query is set).",
            )
            limit: int = Field(
                default=default_limit,
                ge=1,
                le=max_limit,
                description=f"Maximum characters to return (max {max_limit}).",
            )
            query: str | None = Field(
                default=None,
                description=(
                    "Optional case-insensitive substring filter to search inside the stored output."
                ),
            )

        async def _read_tool_output(
            ref_id: str,
            offset: int = 0,
            limit: int = default_limit,
            query: str | None = None,
        ) -> str:
            return self.read(ref_id, offset=offset, limit=limit, query=query)

        return StructuredTool.from_function(
            coroutine=_read_tool_output,
            name="read_tool_output",
            description=(
                "Read slices or search inside an oversized tool output stored in the "
                "ephemeral scratchpad (referenced by ref_id like 'out_a1b2c3')."
            ),
            args_schema=_BoundReadToolOutputArgs,
        )
