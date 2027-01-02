"""Opt-in Deep Knowledge Synthesis (P4-M4-02) locked strictly to StateBackend.

Runs a multi-step `deepagents` research compaction workflow inside `memory-agent`
over strictly scoped, read-only Memory tools (Graph, Vector, Markdown). All working
scratchpads stay in virtual LangGraph `StateBackend` memory (zero host disk writes),
and optional persisted synthesis notes pass through `SecretScrubber` + `MarkdownManager`.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage
from langchain_core.tools import BaseTool, StructuredTool
from pydantic import SecretStr

from alberto.agents.bots.memory.api import (
    CallerScopeToken,
    MemoryAccessDeniedError,
    SecretBlockedError,
)
from alberto.agents.bots.memory.graph import GraphRepository
from alberto.agents.bots.memory.markdown import MarkdownManager, PathTraversalError
from alberto.agents.bots.memory.ops_db import record_operation
from alberto.agents.bots.memory.retrieval import RetrievalEngine
from alberto.agents.bots.memory.scrubber import SecretScrubber
from alberto.agents.bots.memory.vector import VectorRepository
from alberto.core.bot_files import read_bot_prompt_files
from alberto.core.config import Settings
from alberto.core.ids import new_ulid
from alberto.core.vault import CredentialVault
from alberto.models.domain.llm import LLMEndpointConfig, LLMProviderType
from alberto.stores.registry import fetch_agent_boot_records
from alberto.worker.deep_adapter import build_deep_agent_graph
from alberto.worker.model_factory import ModelFactory

SYNTHESIS_MINION_ID = "synthesis-minion"
MEMORY_AGENT_ID = "memory-agent"

_SYNTHESIS_SYSTEM_PROMPT = (
    "You are the Alberto v2 Memory Deep Knowledge Synthesizer.\n"
    "Your job is to perform thorough, cross-project research compaction over the user's "
    "authorized durable memories (Knowledge Graph, Vector index, and Markdown notes).\n\n"
    "Rules:\n"
    "1. Gather evidence using your read-only memory tools before writing the final synthesis.\n"
    "2. Use your virtual scratchpad (write_file/read_file) to organize outlines and "
    "intermediate notes for large topics; it lives purely in ephemeral StateBackend memory.\n"
    "3. Surface conflicting or superseded facts explicitly with provenance instead of "
    "silently dropping disagreements.\n"
    "4. Never include API keys, passwords, tokens, or raw secrets in your output.\n"
    "5. Produce a concise, structured Markdown synthesis report citing source IDs or paths."
)

_MAX_DOC_CHARS = 16000


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return (slug[:48] or "synthesis").strip("-")


def _extract_message_text(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and isinstance(block.get("text"), str):
                parts.append(block["text"])
        return "\n".join(p.strip() for p in parts if p.strip()).strip()
    return str(content or "").strip()


@dataclass(frozen=True)
class SynthesisResult:
    synthesis_id: str
    topic: str
    summary: str
    applied_scopes: tuple[str, ...]
    sources_consulted: tuple[str, ...]
    saved_doc_id: str | None = None
    saved_rel_path: str | None = None
    minion_id: str = SYNTHESIS_MINION_ID
    backend: Literal["state"] = "state"
    duration_ms: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "synthesis_id": self.synthesis_id,
            "minion_id": self.minion_id,
            "topic": self.topic,
            "summary": self.summary,
            "applied_scopes": list(self.applied_scopes),
            "sources_consulted": list(self.sources_consulted),
            "saved_doc_id": self.saved_doc_id,
            "saved_rel_path": self.saved_rel_path,
            "backend": self.backend,
            "duration_ms": self.duration_ms,
        }


class DeepKnowledgeSynthesizer:
    """Hub-hosted Synthesis Minion: opt-in StateBackend-locked deep_agent compaction."""

    def __init__(
        self,
        *,
        settings: Settings,
        graph: GraphRepository,
        markdown: MarkdownManager,
        retrieval: RetrievalEngine,
        vector: VectorRepository | None = None,
        vault: CredentialVault | None = None,
        on_event: Callable[[str, dict[str, Any]], Any] | None = None,
        model_resolver: Callable[[], Awaitable[BaseChatModel]] | None = None,
    ) -> None:
        self._settings = settings
        self._graph = graph
        self._markdown = markdown
        self._retrieval = retrieval
        self._vector = vector
        self._vault = vault
        self._on_event = on_event
        self._model_resolver = model_resolver
        self._scrubber = SecretScrubber()
        self._working = False
        self._last_used_monotonic: float | None = None
        self._reported_sleeping = True

    @property
    def status(self) -> Literal["sleeping", "working", "online"]:
        """Return live minion state: sleeping on boot/idle, working during invoke, else online."""
        if self._working:
            return "working"
        if self._last_used_monotonic is None:
            return "sleeping"
        idle_sec = self._settings.worker_idle_reap_sec
        if idle_sec > 0 and (time.monotonic() - self._last_used_monotonic) > idle_sec:
            return "sleeping"
        return "online"

    def check_idle_sleep(self, *, now_monotonic: float | None = None) -> bool:
        """Emit sleeping status once when an idle minion crosses worker_idle_reap_sec."""
        idle_sec = self._settings.worker_idle_reap_sec
        if idle_sec <= 0 or self._working or self._last_used_monotonic is None:
            return False
        now = now_monotonic if now_monotonic is not None else time.monotonic()
        if not self._reported_sleeping and (now - self._last_used_monotonic) > idle_sec:
            self._reported_sleeping = True
            self._emit(
                "bot.status_changed",
                {"agent_id": SYNTHESIS_MINION_ID, "status": "sleeping"},
            )
            return True
        return False

    def _emit(self, ev_type: str, data: dict[str, Any]) -> None:
        if self._on_event is not None:
            self._on_event(ev_type, data)

    def _load_system_prompt(self) -> str:
        files = read_bot_prompt_files(SYNTHESIS_MINION_ID, settings=self._settings)
        parts = [
            str(p).strip() for p in (files["prompt_md"], files["skills_md"]) if p and str(p).strip()
        ]
        return "\n\n".join(parts) if parts else _SYNTHESIS_SYSTEM_PROMPT

    async def _resolve_model(self) -> BaseChatModel:
        if self._model_resolver is not None:
            return await self._model_resolver()

        reg_db = self._settings.control_db_path("registry")
        records = (
            await fetch_agent_boot_records(
                reg_db, SYNTHESIS_MINION_ID, self._settings.default_llm_endpoint_id
            )
            if reg_db.exists()
            else None
        )
        if records is None:
            cfg = LLMEndpointConfig(
                endpoint_id=self._settings.default_llm_endpoint_id,
                provider_type=self._settings.default_llm_provider,  # type: ignore[arg-type]
                model_name=self._settings.default_llm_model,
                base_url=self._settings.default_llm_base_url,
                api_key=self._settings.default_llm_api_key,
                read_timeout_sec=120.0,
            )
            return ModelFactory.build_chat_model(cfg)

        rt = records["runtime"]
        ep_row = records["endpoint"]
        endpoint_id = str(records["endpoint_id"])
        if ep_row is not None:
            provider_type: LLMProviderType = ep_row["provider_type"]
            base_url = ep_row["base_url"]
            model_name = str(
                rt["model_name"] or ep_row["default_model"] or self._settings.default_llm_model
            )
        else:
            provider_type = "openai_compatible"
            base_url = self._settings.default_llm_base_url
            model_name = str(rt["model_name"] or self._settings.default_llm_model)

        llm_secret: str | None = None
        if self._vault is not None:
            llm_secret = await self._vault.get_secret("llm_provider", endpoint_id, "LLM_API_KEY")
        if llm_secret is None and endpoint_id == self._settings.default_llm_endpoint_id:
            llm_secret = self._settings.default_llm_api_key.get_secret_value()
        model_params = json.loads(str(rt["model_params_json"] or "{}"))
        cfg = LLMEndpointConfig(
            endpoint_id=endpoint_id,
            provider_type=provider_type,
            model_name=model_name,
            base_url=base_url,
            api_key=SecretStr(llm_secret) if llm_secret else None,
            model_params=model_params,
            read_timeout_sec=120.0,
        )
        return ModelFactory.build_chat_model(cfg)

    def _build_scoped_tools(
        self,
        *,
        token: CallerScopeToken,
        include_historical: bool,
        max_tokens_per_query: int,
        consulted: set[str],
    ) -> list[BaseTool]:
        """Build strictly read-only, scope-enforced Memory tools sorted alphabetically."""
        scopes = set(token.authorized_scope_keys)

        def inspect_entity_neighborhood(entity_id: str) -> str:
            """Inspect an entity's 1-hop graph neighborhood within authorized scopes."""
            snap = self._graph.get_graph_snapshot(
                authorized_scope_keys=scopes,
                entity_id=entity_id,
                include_historical=include_historical,
            )
            if snap.get("nodes"):
                consulted.add(f"entity:{entity_id}")
            return json.dumps(snap, default=str)

        def list_scoped_documents() -> str:
            """List Markdown knowledge documents available inside authorized scopes."""
            items = [
                {
                    "doc_id": d.doc_id,
                    "rel_path": d.rel_path,
                    "title": d.title,
                    "scope": d.scope,
                    "owner_id": d.owner_id,
                }
                for d in self._markdown.list_documents()
                if f"{d.scope}:{d.owner_id}" in scopes
            ]
            return json.dumps({"documents": items}, default=str)

        def read_scoped_document(rel_path: str) -> str:
            """Read a Markdown document by relative path if within authorized scopes."""
            try:
                doc = self._markdown.read_document(rel_path)
            except PathTraversalError as exc:
                return json.dumps({"error": str(exc)})
            if doc is None:
                return json.dumps({"error": "not_found", "rel_path": rel_path})
            if f"{doc.scope}:{doc.owner_id}" not in scopes:
                return json.dumps({"error": "access_denied", "rel_path": rel_path})
            consulted.add(f"doc:{doc.rel_path}")
            body = doc.body[:_MAX_DOC_CHARS]
            return json.dumps(
                {
                    "doc_id": doc.doc_id,
                    "rel_path": doc.rel_path,
                    "title": doc.title,
                    "scope": doc.scope,
                    "owner_id": doc.owner_id,
                    "body": body,
                    "truncated": len(doc.body) > _MAX_DOC_CHARS,
                },
                default=str,
            )

        async def search_scoped_memory(query: str, include_history: bool = False) -> str:
            """Run hybrid Graph + Vector + Markdown search locked to authorized scopes."""
            res = await self._retrieval.retrieve(
                token,
                query=query,
                intent="research_synthesis",
                include_historical=include_historical or include_history,
                max_tokens=max_tokens_per_query,
            )
            for item in res.get("items", []):
                iid = str(item.get("item_id") or "")
                if iid:
                    consulted.add(iid)
            return json.dumps(res, default=str)

        # Alphabetical order maximizes KV-cache prefix stability (backend/AGENTS.md §3)
        return [
            StructuredTool.from_function(
                func=inspect_entity_neighborhood,
                name="inspect_entity_neighborhood",
                description="Inspect an entity's graph neighborhood within authorized scopes.",
            ),
            StructuredTool.from_function(
                func=list_scoped_documents,
                name="list_scoped_documents",
                description="List Markdown documents inside authorized memory scopes.",
            ),
            StructuredTool.from_function(
                func=read_scoped_document,
                name="read_scoped_document",
                description="Read a scoped Markdown knowledge document by relative path.",
            ),
            StructuredTool.from_function(
                coroutine=search_scoped_memory,
                name="search_scoped_memory",
                description=(
                    "Hybrid Graph + Vector + Markdown search using research_synthesis ranking."
                ),
            ),
        ]

    async def synthesize(
        self,
        token: CallerScopeToken,
        *,
        topic: str,
        include_historical: bool = True,
        max_tokens_per_query: int = 2000,
        save_note: bool = False,
        save_rel_path: str | None = None,
        save_scope: str = "global",
        save_owner_id: str = "system",
        timeout_sec: float = 120.0,
        model_override: BaseChatModel | None = None,
    ) -> SynthesisResult:
        """Execute opt-in StateBackend-locked deep knowledge synthesis."""
        cleaned_topic = topic.strip()
        if not cleaned_topic:
            raise ValueError("Synthesis topic must be non-empty")
        if not token.authorized_scope_keys:
            raise MemoryAccessDeniedError("Caller has no authorized memory scopes")

        if save_note:
            target_scope_key = f"{save_scope}:{save_owner_id}"
            if target_scope_key not in token.authorized_scope_keys:
                raise MemoryAccessDeniedError(
                    f"Target save scope '{target_scope_key}' not authorized for caller"
                )

        synthesis_id = new_ulid("syn")
        corr_id = new_ulid("cor")
        pkt_id = new_ulid("pkt")
        t0 = time.perf_counter()
        consulted: set[str] = set()
        applied_scopes = tuple(sorted(token.authorized_scope_keys))
        route_caller = (
            token.caller_agent_id
            if token.caller_agent_id and not token.caller_agent_id.startswith("user:")
            else "master"
        )

        self._working = True
        self._reported_sleeping = False
        self._emit("bot.status_changed", {"agent_id": SYNTHESIS_MINION_ID, "status": "working"})
        self._emit(
            "mesh.message_routed",
            {
                "packet_id": pkt_id,
                "correlation_id": corr_id,
                "from": route_caller,
                "to": SYNTHESIS_MINION_ID,
                "label": "Deep Synthesis",
                "phase": "sent",
                "direction": "outbound",
                "active": True,
            },
        )
        try:
            model = model_override if model_override is not None else await self._resolve_model()
            tools = self._build_scoped_tools(
                token=token,
                include_historical=include_historical,
                max_tokens_per_query=max_tokens_per_query,
                consulted=consulted,
            )
            compiled = build_deep_agent_graph(
                model=model,
                tools=tools,
                system_prompt=self._load_system_prompt(),
                name=SYNTHESIS_MINION_ID,
            )

            prompt = (
                f"Synthesize all relevant knowledge across authorized scopes "
                f"({', '.join(applied_scopes)}) for the following research topic:\n\n"
                f"{cleaned_topic}\n\n"
                "Search facts and documents, inspect key entities, resolve or highlight "
                "any contradictions/supersessions, and return a clear Markdown synthesis."
            )
            out = await asyncio.wait_for(
                compiled.ainvoke({"messages": [HumanMessage(content=prompt)]}),
                timeout=timeout_sec,
            )
            messages = out.get("messages") or []
            raw_summary = _extract_message_text(messages[-1].content) if messages else ""
            if not raw_summary:
                raw_summary = "No synthesis output generated."

            scrubbed = self._scrubber.scrub(raw_summary)
            if scrubbed.blocked_entirely:
                await record_operation(
                    self._settings,
                    op_type="secret_blocked",
                    target_id=synthesis_id,
                    scope=save_scope,
                    owner_id=save_owner_id,
                    actor=token.caller_agent_id,
                    metadata={"phase": "deep_synthesis", "findings": list(scrubbed.findings)},
                )
                raise SecretBlockedError("Synthesis output blocked: contains credentials/secrets")

            saved_doc_id: str | None = None
            saved_rel_path: str | None = None
            if save_note:
                rel = (
                    save_rel_path.strip()
                    if save_rel_path and save_rel_path.strip()
                    else f"synthesis/{_slugify(cleaned_topic)}-{synthesis_id[-6:].lower()}.md"
                )
                try:
                    existing_doc = self._markdown.read_document(rel)
                except FileNotFoundError:
                    existing_doc = None
                if (
                    existing_doc is not None
                    and f"{existing_doc.scope}:{existing_doc.owner_id}"
                    not in token.authorized_scope_keys
                ):
                    raise MemoryAccessDeniedError(
                        f"Cannot overwrite document '{rel}' outside authorized scope"
                    )
                doc = self._markdown.write_document(
                    rel_path=rel,
                    title=f"Synthesis: {cleaned_topic[:80]}",
                    scope=save_scope,
                    owner_id=save_owner_id,
                    body=scrubbed.scrubbed_text,
                    tags=["synthesis", "compaction"],
                )
                saved_doc_id = doc.doc_id
                saved_rel_path = doc.rel_path
                if self._vector is not None:
                    await self._vector.upsert(
                        vec_id=f"vec_{doc.doc_id}",
                        source_id=doc.doc_id,
                        source_kind="markdown",
                        scope_key=f"{save_scope}:{save_owner_id}",
                        document_text=f"{doc.title}\n{doc.body}",
                        metadata={
                            "rel_path": doc.rel_path,
                            "source_tier": 2,
                            "synthesis_id": synthesis_id,
                        },
                    )

            duration_ms = int(round((time.perf_counter() - t0) * 1000.0))
            await record_operation(
                self._settings,
                op_type="knowledge_synthesized",
                target_id=saved_doc_id or synthesis_id,
                scope=save_scope,
                owner_id=save_owner_id,
                actor=token.caller_agent_id,
                metadata={
                    "synthesis_id": synthesis_id,
                    "minion_id": SYNTHESIS_MINION_ID,
                    "topic": cleaned_topic[:200],
                    "applied_scopes": list(applied_scopes),
                    "sources_consulted_count": len(consulted),
                    "saved_rel_path": saved_rel_path,
                    "duration_ms": duration_ms,
                },
            )
            self._emit(
                "mesh.message_routed",
                {
                    "packet_id": new_ulid("pkt"),
                    "correlation_id": corr_id,
                    "from": SYNTHESIS_MINION_ID,
                    "to": route_caller,
                    "label": f"{len(consulted)} src",
                    "phase": "replied",
                    "direction": "inbound",
                    "active": True,
                    "duration_ms": duration_ms,
                },
            )
            return SynthesisResult(
                synthesis_id=synthesis_id,
                topic=cleaned_topic,
                summary=scrubbed.scrubbed_text,
                applied_scopes=applied_scopes,
                sources_consulted=tuple(sorted(consulted)),
                saved_doc_id=saved_doc_id,
                saved_rel_path=saved_rel_path,
                duration_ms=duration_ms,
            )
        finally:
            self._working = False
            self._last_used_monotonic = time.monotonic()
            self._emit(
                "mesh.message_routed",
                {
                    "packet_id": pkt_id,
                    "correlation_id": corr_id,
                    "from": route_caller,
                    "to": SYNTHESIS_MINION_ID,
                    "phase": "completed",
                    "active": False,
                },
            )
            self._emit("bot.status_changed", {"agent_id": SYNTHESIS_MINION_ID, "status": "online"})
