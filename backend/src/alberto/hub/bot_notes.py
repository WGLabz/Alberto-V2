"""Hub-managed per-bot Markdown notes (`agents/<bot_id>/notes.md`).

Stored inside `/data/memory/markdown/` via `MarkdownManager` so notes automatically appear in
Memory Vault UI and Cyber City Library book count (`MemoryLibraryStats.docs`), without waking
or invoking `memory-agent` LLM on every read/write.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Awaitable, Callable
from contextlib import suppress
from typing import Any, Literal

from alberto.agents.bots.memory.markdown import (
    MarkdownManager,
    split_markdown_sections,
)
from alberto.agents.bots.memory.retrieval import RetrievalEngine
from alberto.agents.bots.memory.scopes import agent_private_scope, scope_token_for_agent_private
from alberto.agents.bots.memory.scrubber import SecretScrubber
from alberto.agents.bots.memory.vector import VectorRepository
from alberto.core.ids import new_ulid
from alberto.core.logging import get_logger

logger = get_logger(__name__)

MAX_BOT_NOTE_CHARS = 32_000
COMPACT_THRESHOLD_CHARS = 24_000
DIRECT_INJECT_MAX_CHARS = 1_500
RETRIEVAL_TOKEN_BUDGET = 350

EXCLUDED_SYSTEM_AGENTS: frozenset[str] = frozenset(
    {
        "master",
        "memory-agent",
        "admin-agent",
        "soul-agent",
    }
)

_H2_RE = re.compile(r"^##\s+(.+?)\s*$", re.MULTILINE)
_JSON_OBJ_RE = re.compile(r"\{.*\}", re.DOTALL)


def is_bot_notes_eligible(agent_id: str, *, category: str | None = None) -> bool:
    """Return True for integration/user bots and browser-agent; False for system/minions/scouts."""
    aid = (agent_id or "").strip()
    if not aid or aid in EXCLUDED_SYSTEM_AGENTS:
        return False
    if category in ("minion", "scout", "helper", "butler"):
        return False
    if aid.endswith("-minion") or aid.startswith("scout_"):
        return False
    return True


def bot_note_rel_path(agent_id: str) -> str:
    """Deterministic relative path under /data/memory/markdown/ for a bot's notes."""
    clean = re.sub(r"[^A-Za-z0-9._-]+", "_", agent_id.strip())
    return f"agents/{clean}/notes.md"


def update_heading_section(
    body: str,
    *,
    heading: str,
    content: str,
    mode: Literal["append", "replace_section"] = "append",
) -> str:
    """Update or append a single `## <heading>` section without touching unrelated sections."""
    clean_heading = " ".join(heading.strip().lstrip("#").split()) or "General"
    clean_content = content.strip()
    if not clean_content:
        return body

    matches = list(_H2_RE.finditer(body))
    target_idx: int | None = None
    for idx, m in enumerate(matches):
        if m.group(1).strip().lower() == clean_heading.lower():
            target_idx = idx
            break

    if target_idx is None:
        prefix = body.rstrip()
        sep = "\n\n" if prefix else ""
        return f"{prefix}{sep}## {clean_heading}\n\n{clean_content}\n"

    sec_match = matches[target_idx]
    sec_body_start = sec_match.end()
    sec_body_end = matches[target_idx + 1].start() if target_idx + 1 < len(matches) else len(body)
    existing_sec = body[sec_body_start:sec_body_end].strip()

    if mode == "replace_section" or not existing_sec:
        merged_sec = clean_content
    else:
        merged_sec = f"{existing_sec}\n{clean_content}"

    before = body[:sec_body_start].rstrip("\r\n")
    after = body[sec_body_end:].lstrip("\r\n")
    if after:
        return f"{before}\n\n{merged_sec}\n\n{after}"
    return f"{before}\n\n{merged_sec}\n"


class BotNotesService:
    """Deterministic Hub service for per-bot Markdown notes, indexing, and compaction offload."""

    def __init__(
        self,
        *,
        markdown: MarkdownManager,
        vector: VectorRepository | None = None,
        retrieval: RetrievalEngine | None = None,
        on_event: Callable[[str, dict[str, Any]], Any] | None = None,
        compact_invoker: Callable[[str, str], Awaitable[str]] | None = None,
        on_memory_candidate: Callable[[str, str], Any] | None = None,
        chat_idle_event: asyncio.Event | None = None,
    ) -> None:
        self._markdown = markdown
        self._vector = vector
        self._retrieval = retrieval
        self._on_event = on_event
        self._compact_invoker = compact_invoker
        self._on_memory_candidate = on_memory_candidate
        self._chat_idle_event = chat_idle_event
        self._scrubber = SecretScrubber()
        self._locks: dict[str, asyncio.Lock] = {}
        self._pending_compactions: set[str] = set()
        self._observer_lock = asyncio.Lock()

    def _lock_for(self, agent_id: str) -> asyncio.Lock:
        lock = self._locks.get(agent_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[agent_id] = lock
        return lock

    def _read_or_none(self, rel_path: str) -> Any | None:
        try:
            return self._markdown.read_document(rel_path)
        except FileNotFoundError:
            return None

    async def _reindex_doc(self, doc: Any) -> None:
        if self._vector is None:
            return
        await self._vector.delete_by_source_id(doc.doc_id)
        sections = split_markdown_sections(doc.body, default_heading=doc.title)
        scope_key = agent_private_scope(doc.owner_id)
        for sec in sections:
            await self._vector.upsert(
                vec_id=f"vec_{doc.doc_id}_{sec.anchor}",
                source_id=doc.doc_id,
                source_kind="markdown",
                scope_key=scope_key,
                document_text=f"{doc.title} — {sec.heading}\n{sec.text}",
                metadata={
                    "rel_path": doc.rel_path,
                    "heading": sec.heading,
                    "source_tier": 1,
                },
            )

    async def write_note(
        self,
        agent_id: str,
        *,
        heading: str,
        content: str,
        mode: Literal["append", "replace_section"] = "append",
        display_name: str | None = None,
    ) -> dict[str, Any]:
        """Update a single `## <heading>` section in `agents/<agent_id>/notes.md`."""
        if not is_bot_notes_eligible(agent_id):
            raise PermissionError(f"Agent '{agent_id}' is not eligible for bot notes")

        scrub = self._scrubber.scrub(content)
        clean_content = scrub.scrubbed_text.strip()
        if not clean_content or clean_content == "[REDACTED]":
            raise ValueError("Refused to save note containing only redacted secrets or empty text")

        rel_path = bot_note_rel_path(agent_id)
        async with self._lock_for(agent_id):
            existing = self._read_or_none(rel_path)
            is_new = existing is None
            existing_body = existing.body if existing is not None else ""
            existing_hash = existing.content_hash if existing is not None else None
            doc_id = existing.doc_id if existing is not None else new_ulid("doc")
            title = (
                existing.title
                if existing is not None and existing.title
                else f"{display_name or agent_id} Notes"
            )

            merged = update_heading_section(
                existing_body,
                heading=heading,
                content=clean_content,
                mode=mode,
            )
            if len(merged) > MAX_BOT_NOTE_CHARS:
                return {
                    "status": "overflow",
                    "agent_id": agent_id,
                    "rel_path": rel_path,
                    "chars": len(merged),
                    "max_chars": MAX_BOT_NOTE_CHARS,
                    "message": (
                        f"Bot notes would exceed {MAX_BOT_NOTE_CHARS} chars ({len(merged)}). "
                        "Consolidate an existing section using mode='replace_section'."
                    ),
                }

            doc = self._markdown.write_document(
                rel_path=rel_path,
                title=title,
                scope="agent_private",
                owner_id=agent_id,
                body=merged,
                doc_id=doc_id,
                tags=["bot-notes", agent_id],
                if_match_hash=existing_hash,
            )
            await self._reindex_doc(doc)

        if is_new and self._on_event is not None:
            with suppress(Exception):
                self._on_event(
                    "memory.updated",
                    {"kind": "bot_notes_created", "agent_id": agent_id, "rel_path": rel_path},
                )

        if len(doc.body) > COMPACT_THRESHOLD_CHARS and self._compact_invoker is not None:
            self._schedule_compaction(agent_id)

        return {
            "status": "saved",
            "agent_id": agent_id,
            "doc_id": doc.doc_id,
            "rel_path": doc.rel_path,
            "chars": len(doc.body),
            "scrubbed": scrub.had_secrets,
        }

    async def build_prompt_context(self, agent_id: str, query: str) -> str | None:
        """Return `[Bot Notes]` context for `ask_bot()` (direct <=1500 chars, chunked above)."""
        if not is_bot_notes_eligible(agent_id):
            return None
        rel_path = bot_note_rel_path(agent_id)
        doc = self._read_or_none(rel_path)
        if doc is None or not doc.body.strip():
            return None

        body = doc.body.strip()
        if len(body) <= DIRECT_INJECT_MAX_CHARS:
            return f"[Bot Notes]\n{body}"

        if self._retrieval is not None:
            try:
                token = scope_token_for_agent_private(agent_id)
                res = await self._retrieval.retrieve(
                    token,
                    query=query,
                    max_tokens=RETRIEVAL_TOKEN_BUDGET,
                )
                hits = res.get("items") or res.get("results") or []
                lines = [
                    str(h.get("text") or h.get("document") or h.get("statement") or "").strip()
                    for h in hits
                    if isinstance(h, dict)
                ]
                lines = [ln for ln in lines if ln]
                if lines:
                    return "[Bot Notes]\n" + "\n\n".join(lines)
            except Exception as exc:  # noqa: BLE001
                logger.warning("bot_notes_retrieval_failed", agent_id=agent_id, error=str(exc))

        return f"[Bot Notes]\n{body[:DIRECT_INJECT_MAX_CHARS]}\n...[truncated]"

    async def delete_note(self, agent_id: str) -> bool:
        """Delete `agents/<agent_id>/notes.md` and purge derived Chroma chunks."""
        rel_path = bot_note_rel_path(agent_id)
        async with self._lock_for(agent_id):
            existing = self._read_or_none(rel_path)
            if existing is None:
                return False
            deleted = self._markdown.delete_document(rel_path)
            if self._vector is not None:
                await self._vector.delete_by_source_id(existing.doc_id)
        if deleted and self._on_event is not None:
            with suppress(Exception):
                self._on_event(
                    "memory.updated",
                    {"kind": "bot_notes_deleted", "agent_id": agent_id, "rel_path": rel_path},
                )
        return deleted

    def _schedule_compaction(self, agent_id: str) -> None:
        if agent_id in self._pending_compactions:
            return
        self._pending_compactions.add(agent_id)

        async def _runner() -> None:
            try:
                if self._chat_idle_event is not None:
                    with suppress(TimeoutError):
                        await asyncio.wait_for(self._chat_idle_event.wait(), timeout=60.0)
                await self.compact_note(agent_id)
            except Exception as exc:  # noqa: BLE001
                logger.warning("bot_notes_compaction_failed", agent_id=agent_id, error=str(exc))
            finally:
                self._pending_compactions.discard(agent_id)

        with suppress(RuntimeError):
            asyncio.create_task(_runner(), name=f"bot-notes-compact-{agent_id}")

    async def compact_note(self, agent_id: str) -> dict[str, Any]:
        """Condense oversized bot notes and selectively offload household facts to memory-agent."""
        if self._compact_invoker is None:
            return {"status": "skipped", "reason": "no_compactor"}
        rel_path = bot_note_rel_path(agent_id)
        async with self._lock_for(agent_id):
            existing = self._read_or_none(rel_path)
            if existing is None or not existing.body.strip():
                return {"status": "skipped", "reason": "empty"}

            system_prompt = (
                "You are Compaction Minion condensing a specialist bot's operational Markdown "
                "notes. Output ONLY valid JSON:\n"
                '{"compacted_md": "## Heading\\n- concise bullets...", '
                '"household_memory_candidates": ["durable personal/household fact or empty list"]}\n'
                "Rules:\n"
                "- Keep reusable operational quirks, IDs, mappings, and conventions in "
                "compacted_md organized under ## headings (target <= 12,000 chars).\n"
                "- Put ONLY durable cross-cutting personal/household facts (NOT technical bot "
                "quirks or entity IDs) in household_memory_candidates."
            )
            raw = await self._compact_invoker(system_prompt, existing.body)
            match = _JSON_OBJ_RE.search(raw or "")
            if not match:
                return {"status": "failed", "reason": "invalid_json"}
            try:
                parsed = json.loads(match.group(0))
            except json.JSONDecodeError:
                return {"status": "failed", "reason": "invalid_json"}

            compacted_md = str(parsed.get("compacted_md") or "").strip()
            if not compacted_md:
                return {"status": "skipped", "reason": "empty_compaction"}

            scrub = self._scrubber.scrub(compacted_md)
            final_md = scrub.scrubbed_text[:MAX_BOT_NOTE_CHARS].strip() + "\n"
            doc = self._markdown.write_document(
                rel_path=rel_path,
                title=existing.title,
                scope="agent_private",
                owner_id=agent_id,
                body=final_md,
                doc_id=existing.doc_id,
                tags=list(existing.frontmatter.get("tags") or ["bot-notes", agent_id]),
                if_match_hash=existing.content_hash,
            )
            await self._reindex_doc(doc)

            candidates = [
                str(c).strip()
                for c in (parsed.get("household_memory_candidates") or [])
                if str(c).strip()
            ]
            if candidates and self._on_memory_candidate is not None:
                for cand in candidates[:5]:
                    c_scrub = self._scrubber.scrub(cand)
                    if c_scrub.scrubbed_text.strip():
                        self._on_memory_candidate(agent_id, c_scrub.scrubbed_text.strip())

            return {
                "status": "compacted",
                "agent_id": agent_id,
                "before_chars": len(existing.body),
                "after_chars": len(doc.body),
                "offloaded_candidates": len(candidates[:5]),
            }

    def schedule_observe_delegation(
        self, agent_id: str, instruction: str, reply: str
    ) -> None:
        """Fire-and-forget idle-safe post-delegation operational note extraction."""
        if not is_bot_notes_eligible(agent_id) or self._compact_invoker is None:
            return
        if len(reply.strip()) < 25:
            return
        if instruction.startswith("[Conversation Observer]") or instruction.startswith(
            "[Scout Memory Sync]"
        ):
            return

        async def _runner() -> None:
            try:
                if self._chat_idle_event is not None:
                    with suppress(TimeoutError):
                        await asyncio.wait_for(self._chat_idle_event.wait(), timeout=120.0)
                async with self._observer_lock:
                    if self._chat_idle_event is not None:
                        with suppress(TimeoutError):
                            await asyncio.wait_for(self._chat_idle_event.wait(), timeout=60.0)
                    await self.observe_delegation(agent_id, instruction, reply)
            except Exception as exc:  # noqa: BLE001
                logger.debug("bot_notes_observe_failed", agent_id=agent_id, error=str(exc))

        with suppress(RuntimeError):
            asyncio.create_task(_runner(), name=f"bot-notes-observe-{agent_id}")

    async def observe_delegation(
        self,
        agent_id: str,
        instruction: str,
        reply: str,
        *,
        display_name: str | None = None,
    ) -> dict[str, Any]:
        """Extract reusable bot-operational quirks/IDs from a completed delegation."""
        if not is_bot_notes_eligible(agent_id) or self._compact_invoker is None:
            return {"status": "skipped", "reason": "ineligible"}
        clean_reply = reply.strip()
        if len(clean_reply) < 25:
            return {"status": "skipped", "reason": "too_short"}

        existing = self._read_or_none(bot_note_rel_path(agent_id))
        existing_snippet = (existing.body.strip()[-2500:] if existing else "") or "(none yet)"

        system_prompt = (
            "You maintain a specialist bot's private operational Markdown notes. "
            "Given one completed bot task and its reply, decide if the exchange revealed any "
            "NEW reusable bot-operational detail NOT already in Existing Bot Notes.\n"
            "Output ONLY valid JSON:\n"
            '{"save": false, "heading": "", "content": ""}\n'
            "Rules:\n"
            "- Set save=true ONLY for reusable operational facts for THIS bot: exact entity/device "
            "IDs, paired switches/sensors (e.g. 'Hall TV -> media_player.X + switch.Y'), "
            "folder/label/sender search patterns, repo/branch slugs, site selectors, or API quirks.\n"
            "- Set save=false for transient status/readings ('currently off', '24C', 'no new mail'), "
            "personal/household facts (handled by Household Memory), or facts already in Existing "
            "Bot Notes.\n"
            "- When save=true, heading is a short section name (e.g. 'Device Aliases', "
            "'Search Patterns') and content is 1-3 concise Markdown bullets."
        )
        user_prompt = (
            f"Bot ID: {agent_id}\n\n"
            f"Existing Bot Notes:\n{existing_snippet}\n\n"
            f"Task Instruction:\n{instruction[:1200]}\n\n"
            f"Bot Reply:\n{clean_reply[:2000]}"
        )
        raw = await self._compact_invoker(system_prompt, user_prompt)
        match = _JSON_OBJ_RE.search(raw or "")
        if not match:
            return {"status": "skipped", "reason": "invalid_json"}
        try:
            parsed = json.loads(match.group(0))
        except json.JSONDecodeError:
            return {"status": "skipped", "reason": "invalid_json"}

        if not parsed.get("save"):
            return {"status": "skipped", "reason": "nothing_new"}
        heading = str(parsed.get("heading") or "Operational Notes").strip()[:80]
        content = str(parsed.get("content") or "").strip()[:1200]
        if not content:
            return {"status": "skipped", "reason": "empty_content"}

        return await self.write_note(
            agent_id,
            heading=heading,
            content=content,
            mode="append",
            display_name=display_name,
        )
