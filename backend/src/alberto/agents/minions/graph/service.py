"""Hub-hosted Graph Minion: non-chat, configurable-LLM structured E-R extractor."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from typing import Any, Literal

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import SecretStr

from alberto.agents.bots.memory import (
    DEFAULT_OWNER_SCOPES,
    GraphRepository,
    MemoryAPI,
    SecretBlockedError,
    VectorRepository,
    canonical_entity_label,
    default_owner_scope_token,
    normalize_entity_id,
)
from alberto.agents.bots.memory.scrubber import SecretScrubber
from alberto.agents.bots.memory.ops_db import (
    ensure_entity_type_registered,
    ensure_predicate_registered,
)
from alberto.stores import learning as learning_store
from alberto.core.bot_files import read_bot_prompt_files
from alberto.core.config import Settings
from alberto.core.ids import new_ulid
from alberto.core.logging import get_logger
from alberto.core.vault import CredentialVault
from alberto.models.domain.llm import LLMEndpointConfig, LLMProviderType
from alberto.models.llm.extraction import GraphExtractionBatch
from alberto.stores.registry import fetch_agent_boot_records, register_agent
from alberto.worker.model_factory import ModelFactory, enable_thinking_context

logger = get_logger(__name__)

GRAPH_MINION_ID = "graph-minion"

_INTERNAL_SYSTEM_ID_PREFIXES = (
    "apr_",
    "msg_",
    "sess_",
    "ctx_",
    "pkt_",
    "cor_",
    "fct_",
    "req_",
    "tsk_",
    "evt_",
)

_GROUNDING_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "from",
        "this",
        "that",
        "has",
        "have",
        "had",
        "are",
        "was",
        "were",
        "tool",
        "device",
        "place",
        "person",
        "project",
        "system",
        "decision",
        "owner",
        "user",
    }
)


_PLACEHOLDER_ID_RE = re.compile(r"^(entity|ent|item|node|obj|rec|id)[_-]?\d+$", re.IGNORECASE)


def _is_internal_system_id(entity_id: str) -> bool:
    """Return True if an entity ID looks like an ephemeral internal ULID (e.g. apr_*, msg_*)."""
    low = entity_id.strip().lower()
    return any(
        low.startswith(prefix) and len(low) >= len(prefix) + 8
        for prefix in _INTERNAL_SYSTEM_ID_PREFIXES
    )


def _text_mentions_entity(text: str, entity_id: str, canonical_name: str) -> bool:
    """Check whether input text plausibly references an existing entity by ID or name tokens."""
    text_low = text.lower()
    eid_low = entity_id.strip().lower()
    if eid_low and len(eid_low) >= 3 and re.search(rf"\b{re.escape(eid_low)}\b", text_low):
        return True
    name_low = canonical_name.strip().lower()
    if name_low and len(name_low) >= 3 and name_low in text_low:
        return True
    tokens = [
        tok
        for tok in re.findall(r"[a-z0-9]+", name_low)
        if len(tok) >= 3 and tok not in _GROUNDING_STOPWORDS
    ]
    return any(re.search(rf"\b{re.escape(tok)}\b", text_low) for tok in tokens)


def _is_speaker_entity(
    entity_id: str,
    *,
    user_id: str | None,
    display_name: str | None,
) -> bool:
    if entity_id == "owner":
        return True
    if user_id:
        speaker_eid = normalize_entity_id(
            "owner",
            speaker_user_id=user_id,
            speaker_display_name=display_name,
        )
        if entity_id == speaker_eid:
            return True
    return False


_FALLBACK_SYSTEM_PROMPT = (
    "You are Graph Minion, a specialized non-chat Entity-Relationship extraction engine. "
    "Extract durable typed entities and relationships; never store secrets."
)


async def seed_builtin_minions(settings: Settings) -> None:
    """Idempotently register built-in Hub-hosted Minions in registry.db."""
    await register_agent(
        agent_id=GRAPH_MINION_ID,
        name="Graph Minion",
        role="specialist",
        kind="llm_agent",
        builtin=True,
        category="minion",
        avatar_style="minion",
        tags=["minion", "no_chat", "graph", "extraction"],
        capabilities=["er_extraction", "graph_builder"],
        summary="Non-chat background Minion extracting typed Entities & Relationships into Memory.",
        trust_zone="trusted_local",
        runtime_type="langgraph_agent",
        settings=settings,
    )
    await register_agent(
        agent_id="synthesis-minion",
        name="Synthesis Minion",
        role="specialist",
        kind="llm_agent",
        builtin=True,
        category="minion",
        avatar_style="minion",
        tags=["minion", "no_chat", "memory", "synthesis", "research"],
        capabilities=["deep_synthesis", "knowledge_compaction"],
        summary=(
            "Non-chat StateBackend Minion for opt-in cross-project research compaction & synthesis."
        ),
        trust_zone="trusted_local",
        runtime_type="deep_agent",
        settings=settings,
    )
    await register_agent(
        agent_id="compaction-minion",
        name="Compaction Minion",
        role="specialist",
        kind="llm_agent",
        builtin=True,
        category="minion",
        avatar_style="minion",
        tags=["minion", "no_chat", "compaction", "summary"],
        capabilities=["conversation_compaction", "context_summary"],
        summary=(
            "Non-chat background Minion compressing long chat histories into crisp rolling "
            "summaries while preserving dates, amounts, IDs, and decisions."
        ),
        trust_zone="trusted_local",
        runtime_type="langgraph_agent",
        settings=settings,
    )
    await register_agent(
        agent_id="briefing-minion",
        name="Briefing Minion",
        role="specialist",
        kind="llm_agent",
        builtin=True,
        category="minion",
        avatar_style="minion",
        tags=["minion", "no_chat", "briefing", "html", "attention", "scouts"],
        capabilities=[
            "format_briefing_html",
            "publish_attention_item",
            "send_push_alert",
            "analyze_scout_prompt",
        ],
        summary=(
            "Non-chat Hub Minion converting Scout/system findings into sanitized HTML, "
            "publishing to the Attention Hub, relaying mobile push alerts, "
            "and auditing Scout prompts."
        ),
        trust_zone="trusted_local",
        runtime_type="langgraph_agent",
        settings=settings,
    )


class GraphMinionService:
    """Executes structured E-R graph extraction using graph-minion's configured LLM & prompt.md."""

    def __init__(
        self,
        *,
        settings: Settings,
        vault: CredentialVault,
        graph: GraphRepository,
        memory_api: MemoryAPI,
        vector: VectorRepository,
        on_event: Callable[[str, dict[str, Any]], Any] | None = None,
        extractor_fn: Callable[[str, str], Any] | None = None,
    ) -> None:
        self._settings = settings
        self._vault = vault
        self._graph = graph
        self._memory_api = memory_api
        self._vector = vector
        self._on_event = on_event
        self._extractor_fn = extractor_fn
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
            self._emit("bot.status_changed", {"agent_id": GRAPH_MINION_ID, "status": "sleeping"})
            return True
        return False

    def _emit(self, ev_type: str, data: dict[str, Any]) -> None:
        if self._on_event is not None:
            self._on_event(ev_type, data)

    def _load_system_prompt(self) -> str:
        files = read_bot_prompt_files(GRAPH_MINION_ID, settings=self._settings)
        parts = [
            str(p).strip() for p in (files["prompt_md"], files["skills_md"]) if p and str(p).strip()
        ]
        return "\n\n".join(parts) if parts else _FALLBACK_SYSTEM_PROMPT

    async def _resolve_llm_config(self) -> LLMEndpointConfig:
        reg_db = self._settings.control_db_path("registry")
        records = await fetch_agent_boot_records(
            reg_db, GRAPH_MINION_ID, self._settings.default_llm_endpoint_id
        )
        if records is None:
            return LLMEndpointConfig(
                endpoint_id=self._settings.default_llm_endpoint_id,
                provider_type=self._settings.default_llm_provider,  # type: ignore[arg-type]
                model_name=self._settings.default_llm_model,
                base_url=self._settings.default_llm_base_url,
                api_key=self._settings.default_llm_api_key,
            )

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

        llm_secret = await self._vault.get_secret("llm_provider", endpoint_id, "LLM_API_KEY")
        if llm_secret is None and endpoint_id == self._settings.default_llm_endpoint_id:
            llm_secret = self._settings.default_llm_api_key.get_secret_value()
        model_params = json.loads(str(rt["model_params_json"] or "{}"))
        return LLMEndpointConfig(
            endpoint_id=endpoint_id,
            provider_type=provider_type,
            model_name=model_name,
            base_url=base_url,
            api_key=SecretStr(llm_secret) if llm_secret else None,
            model_params=model_params,
            read_timeout_sec=120.0,
        )

    async def _run_llm_extraction(self, text: str) -> GraphExtractionBatch:
        system_prompt = self._load_system_prompt()
        if self._extractor_fn is not None:
            res = self._extractor_fn(system_prompt, text)
            if hasattr(res, "__await__"):
                res = await res
            return (
                res
                if isinstance(res, GraphExtractionBatch)
                else GraphExtractionBatch.model_validate(res)
            )

        cfg = await self._resolve_llm_config()
        model = ModelFactory.build_chat_model(cfg)
        structured = model.with_structured_output(GraphExtractionBatch, method="json_schema")
        # Always run background E-R extraction with thinking OFF so it doesn't stall local oMLX
        with enable_thinking_context(False):
            raw = await structured.ainvoke(
                [
                    SystemMessage(content=system_prompt),
                    HumanMessage(content=text),
                ]
            )
        return (
            raw
            if isinstance(raw, GraphExtractionBatch)
            else GraphExtractionBatch.model_validate(raw)
        )

    async def extract_and_persist(
        self,
        *,
        caller_agent_id: str,
        text: str,
        user_id: str | None = None,
        display_name: str | None = None,
        user_role: str = "owner",
    ) -> dict[str, Any]:
        """Extract typed E-R graph nodes/edges via graph-minion and emit live Village events."""
        self._working = True
        self._reported_sleeping = False
        corr_id = new_ulid("cor")
        pkt_id = new_ulid("pkt")
        t0 = time.perf_counter()
        self._emit("bot.status_changed", {"agent_id": GRAPH_MINION_ID, "status": "working"})
        self._emit(
            "mesh.message_routed",
            {
                "packet_id": pkt_id,
                "correlation_id": corr_id,
                "from": caller_agent_id,
                "to": GRAPH_MINION_ID,
                "label": "Extract E-R",
                "phase": "sent",
                "direction": "outbound",
                "active": True,
            },
        )
        target_scope = "user" if user_id else "global"
        target_owner_id = user_id if user_id else "system"
        target_scope_key = f"{target_scope}:{target_owner_id}"
        # Enforce child isolation: never expose adult/owner entities to child extraction prompts
        if user_role == "child" and user_id:
            allowed_scopes: set[str] = {"global:system", target_scope_key}
        else:
            allowed_scopes = set(DEFAULT_OWNER_SCOPES) | {target_scope_key}
        saved_entities: list[str] = []
        saved_facts: list[str] = []
        try:
            all_existing_entities = self._graph.list_entity_index(
                authorized_scope_keys=allowed_scopes,
                limit=50,
            )
            existing_by_id: dict[str, dict[str, str]] = {
                str(e["id"]): e for e in all_existing_entities
            }
            # Only pass speaker + existing entities actually referenced in `text`
            # so small local LLMs never hallucinate edges onto unrelated graph nodes.
            relevant_existing = [
                e
                for e in all_existing_entities
                if _is_speaker_entity(str(e["id"]), user_id=user_id, display_name=display_name)
                or _text_mentions_entity(text, str(e["id"]), str(e["canonical_name"]))
            ]
            if relevant_existing:
                ent_lines = "\n".join(
                    f"- {e['id']} ({e['entity_type']}): {e['canonical_name']}"
                    for e in relevant_existing
                )
                extraction_input = (
                    "Existing Entities:\n"
                    f"{ent_lines}\n"
                    "(ID reference ONLY — do NOT emit, modify, or connect any entity above "
                    "unless explicitly mentioned in Input.)\n\n"
                    f"Input:\n{text}"
                )
            else:
                extraction_input = text

            batch = await self._run_llm_extraction(extraction_input)
            token = default_owner_scope_token(
                GRAPH_MINION_ID,
                scopes=allowed_scopes,
            )

            def _is_grounded_target(eid: str, canonical_name: str = "") -> bool:
                if not eid or _is_internal_system_id(eid):
                    return False
                if _is_speaker_entity(eid, user_id=user_id, display_name=display_name):
                    return True
                existing = existing_by_id.get(eid)
                if existing is not None:
                    return _text_mentions_entity(text, eid, str(existing["canonical_name"]))
                if canonical_name and _is_internal_system_id(canonical_name):
                    return False
                return True

            id_map: dict[str, str] = {}
            rejected_ids: set[str] = set()
            conflicts: list[dict[str, Any]] = []
            write_origin = "harvest" if caller_agent_id.startswith("harvest_") else "chat"
            write_source = caller_agent_id if write_origin == "harvest" else None

            _forbidden_types = frozenset({"relationship", "edge", "link", "concept"})
            for ent in batch.entities:
                raw_id = (ent.id or "").strip()
                if not raw_id or _PLACEHOLDER_ID_RE.match(raw_id):
                    raw_id = ent.canonical_name
                eid = normalize_entity_id(
                    raw_id,
                    speaker_user_id=user_id,
                    speaker_display_name=display_name,
                )
                if (ent.entity_type or "").strip().lower() in _forbidden_types:
                    rejected_ids.add(ent.id)
                    rejected_ids.add(eid)
                    logger.info(
                        "graph_minion_meta_entity_skipped",
                        entity_id=eid,
                        entity_type=ent.entity_type,
                    )
                    continue
                if not _is_grounded_target(eid, ent.canonical_name):
                    rejected_ids.add(ent.id)
                    rejected_ids.add(eid)
                    logger.info(
                        "graph_minion_ungrounded_entity_skipped",
                        entity_id=eid,
                        canonical_name=ent.canonical_name,
                    )
                    continue
                for alias_kind, alias_val in (ent.external_ids or {}).items():
                    matched_eid = self._graph.find_entity_by_alias(
                        alias_kind,
                        alias_val,
                        scope=target_scope,
                        owner_id=target_owner_id,
                    )
                    if matched_eid:
                        eid = matched_eid
                        break
                # Prevent child-extracted entity slugs from colliding with adult/owner entities
                if user_role == "child":
                    existing_scope = self._graph.get_entity_scope(eid)
                    if (
                        existing_scope is not None
                        and f"{existing_scope[0]}:{existing_scope[1]}" not in allowed_scopes
                    ):
                        eid = f"{eid}_{target_owner_id}"
                id_map[ent.id] = eid
                id_map[eid] = eid
                etype = await ensure_entity_type_registered(self._settings, ent.entity_type)
                name = canonical_entity_label(
                    ent.canonical_name, eid, speaker_display_name=display_name
                )
                src_int = str((ent.external_ids or {}).get("source_integration") or "").strip()
                ent_source = f"integration:{src_int}" if src_int else write_source
                await self._graph.upsert_entity(
                    entity_type=etype,
                    canonical_name=name,
                    scope=target_scope,
                    owner_id=target_owner_id,
                    entity_id=eid,
                    summary=ent.summary,
                    properties=dict(ent.properties) if ent.properties else None,
                    origin=write_origin,
                    source=ent_source,
                    conflicts_out=conflicts,
                )
                for alias_kind, alias_val in (ent.external_ids or {}).items():
                    self._graph.add_alias(
                        entity_id=eid,
                        kind=alias_kind,
                        value=alias_val,
                        scope=target_scope,
                        owner_id=target_owner_id,
                    )
                saved_entities.append(eid)

                # Store unary entity attributes directly on this entity (object_id="")
                if ent.attributes:
                    attr_pred = await ensure_predicate_registered(
                        self._settings, "HAS_PROPERTY", cardinality_mode="multi_active"
                    )
                for attr in ent.attributes:
                    clean_attr = attr.strip()
                    if not clean_attr:
                        continue
                    try:
                        res = await self._memory_api.update_memory_fact(
                            token,
                            subject_id=eid,
                            object_id="",
                            predicate=attr_pred,
                            statement=clean_attr,
                            scope=target_scope,
                            owner_id=target_owner_id,
                            source_tier=2,
                            confidence=0.9,
                        )
                        await self._vector.upsert(
                            vec_id=f"vec_{res.fact_id}",
                            source_id=res.fact_id,
                            source_kind="fact",
                            scope_key=target_scope_key,
                            document_text=f"{name}: {clean_attr}",
                            metadata={
                                "subject_id": eid,
                                "object_id": "",
                                "predicate": attr_pred,
                                "source_tier": 2,
                                "user_id": target_owner_id,
                            },
                        )
                        saved_facts.append(res.fact_id)
                    except SecretBlockedError:
                        logger.warning("graph_minion_secret_blocked", subject_id=eid)

            for rel in batch.relationships:
                if rel.source_id in rejected_ids or rel.target_id in rejected_ids:
                    continue
                src_id = id_map.get(
                    rel.source_id,
                    normalize_entity_id(
                        rel.source_id,
                        speaker_user_id=user_id,
                        speaker_display_name=display_name,
                    ),
                )
                dst_id = id_map.get(
                    rel.target_id,
                    normalize_entity_id(
                        rel.target_id,
                        speaker_user_id=user_id,
                        speaker_display_name=display_name,
                    ),
                )
                if (
                    not src_id
                    or not dst_id
                    or src_id == dst_id
                    or src_id in rejected_ids
                    or dst_id in rejected_ids
                    or not _is_grounded_target(src_id)
                    or not _is_grounded_target(dst_id)
                ):
                    logger.info(
                        "graph_minion_ungrounded_relationship_skipped",
                        source_id=src_id,
                        predicate=rel.predicate,
                        target_id=dst_id,
                    )
                    continue
                if user_role == "child":
                    src_scope = self._graph.get_entity_scope(src_id)
                    dst_scope = self._graph.get_entity_scope(dst_id)
                    if (
                        src_scope is not None
                        and f"{src_scope[0]}:{src_scope[1]}" not in allowed_scopes
                    ) or (
                        dst_scope is not None
                        and f"{dst_scope[0]}:{dst_scope[1]}" not in allowed_scopes
                    ):
                        logger.info(
                            "graph_minion_cross_scope_relationship_skipped",
                            source_id=src_id,
                            target_id=dst_id,
                        )
                        continue
                norm_pred = await ensure_predicate_registered(self._settings, rel.predicate)
                try:
                    res = await self._memory_api.update_memory_fact(
                        token,
                        subject_id=src_id,
                        object_id=dst_id,
                        predicate=norm_pred,
                        statement=rel.statement,
                        scope=target_scope,
                        owner_id=target_owner_id,
                        source_tier=2,
                        confidence=rel.confidence,
                        origin=write_origin,
                        source=write_source,
                    )
                    if res.locked_conflict:
                        conflicts.append(res.locked_conflict)
                        continue
                    await self._vector.upsert(
                        vec_id=f"vec_{res.fact_id}",
                        source_id=res.fact_id,
                        source_kind="fact",
                        scope_key=target_scope_key,
                        document_text=rel.statement,
                        metadata={
                            "subject_id": src_id,
                            "user_id": target_owner_id,
                            "object_id": dst_id,
                            "predicate": norm_pred,
                            "source_tier": 2,
                        },
                    )
                    saved_facts.append(res.fact_id)
                except SecretBlockedError:
                    logger.warning("graph_minion_secret_blocked", subject_id=src_id)

            # Route durable agent-behavior feedback (`reflect` rubric) into learning_proposals
            # instead of polluting the Knowledge Graph.
            feedback_saved = 0
            if batch.behavior_feedback:
                scrubber = SecretScrubber()
                auto_db = self._settings.control_db_path("automation")
                fb_scope = (
                    "household"
                    if not user_id or user_id == "usr_primary"
                    else f"user:{user_id}"
                )
                for fb in batch.behavior_feedback:
                    summary_scrub = scrubber.scrub(fb.summary)
                    title_scrub = scrubber.scrub(fb.title)
                    if summary_scrub.blocked_entirely or title_scrub.blocked_entirely:
                        logger.warning("graph_minion_feedback_secret_blocked")
                        continue
                    quotes: list[dict[str, Any]] = []
                    if fb.evidence_quote.strip():
                        q_scrub = scrubber.scrub(fb.evidence_quote.strip())
                        if not q_scrub.blocked_entirely and q_scrub.scrubbed_text:
                            quotes.append({"quote": q_scrub.scrubbed_text})
                    t_kind = "structural_gap" if fb.kind == "structural_gap" else "bot_skills"
                    t_id = (fb.target_agent_id or "").strip() or (
                        None if caller_agent_id.startswith("harvest_") else caller_agent_id
                    )
                    try:
                        await learning_store.create_or_bump_proposal(
                            auto_db,
                            source="reflect",
                            target_kind=t_kind,
                            target_id=t_id,
                            title=title_scrub.scrubbed_text,
                            summary=summary_scrub.scrubbed_text,
                            evidence_quotes=quotes,
                            scope=fb_scope,
                            owner_user_id=None if fb_scope == "household" else user_id,
                        )
                        feedback_saved += 1
                    except Exception as fb_exc:  # noqa: BLE001
                        logger.warning(
                            "graph_minion_feedback_persist_failed",
                            error=str(fb_exc),
                        )

            self._emit(
                "mesh.message_routed",
                {
                    "packet_id": new_ulid("pkt"),
                    "correlation_id": corr_id,
                    "from": GRAPH_MINION_ID,
                    "to": caller_agent_id,
                    "label": f"+{len(saved_entities)}E/{len(saved_facts)}F",
                    "phase": "replied",
                    "direction": "inbound",
                    "active": True,
                    "duration_ms": int(round((time.perf_counter() - t0) * 1000.0)),
                },
            )
            return {
                "ok": True,
                "minion_id": GRAPH_MINION_ID,
                "entities_saved": len(saved_entities),
                "facts_saved": len(saved_facts),
                "feedback_saved": feedback_saved,
                "conflicts": conflicts,
            }
        except Exception as exc:  # noqa: BLE001
            logger.warning("graph_minion_failed", caller=caller_agent_id, error=str(exc))
            return {
                "ok": False,
                "minion_id": GRAPH_MINION_ID,
                "entities_saved": len(saved_entities),
                "facts_saved": len(saved_facts),
                "error": str(exc),
            }
        finally:
            self._working = False
            self._last_used_monotonic = time.monotonic()
            self._emit(
                "mesh.message_routed",
                {
                    "packet_id": pkt_id,
                    "correlation_id": corr_id,
                    "from": caller_agent_id,
                    "to": GRAPH_MINION_ID,
                    "phase": "completed",
                    "active": False,
                },
            )
            self._emit("bot.status_changed", {"agent_id": GRAPH_MINION_ID, "status": "online"})

    async def extract_from_turn(
        self,
        *,
        caller_agent_id: str,
        user_msg: str,
        bot_reply: str,
    ) -> dict[str, Any]:
        """Extract durable E-R memories from a completed chat turn."""
        snippet = f"User: {user_msg}\nAssistant ({caller_agent_id}): {bot_reply[:800]}"
        return await self.extract_and_persist(caller_agent_id=caller_agent_id, text=snippet)
