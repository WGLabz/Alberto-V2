"""Hybrid RetrievalEngine with 6 intent profiles, RRF (k=60), conflict pinning & budget packer."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Literal

from alberto.agents.bots.memory.api import CallerScopeToken
from alberto.agents.bots.memory.graph import GraphRepository
from alberto.agents.bots.memory.markdown import MarkdownManager, split_markdown_sections
from alberto.agents.bots.memory.reranker import RerankerProvider
from alberto.agents.bots.memory.vector import VectorRepository

QueryIntent = Literal[
    "direct_factual",
    "historical_timeline",
    "relationship_neighborhood",
    "project_context",
    "preference_lookup",
    "research_synthesis",
]

# Exact channel weights (w_graph, w_vector, w_markdown) from retrieval-and-ranking.md §3
INTENT_WEIGHTS: dict[QueryIntent, tuple[float, float, float]] = {
    "direct_factual": (1.4, 1.0, 0.8),
    "historical_timeline": (1.5, 0.8, 1.1),
    "relationship_neighborhood": (1.6, 0.7, 0.7),
    "project_context": (1.1, 1.1, 1.3),
    "preference_lookup": (1.3, 1.0, 1.2),
    "research_synthesis": (0.9, 1.4, 1.4),
}

RRF_K = 60


def classify_query_intent(query: str, *, explicit: QueryIntent | None = None) -> QueryIntent:
    if explicit is not None:
        return explicit
    q = query.lower()
    if any(w in q for w in ("used to", "previously", "replaced", "history", "in 202", "before")):
        return "historical_timeline"
    if any(w in q for w in ("prefer", "style", "format", "how should i")):
        return "preference_lookup"
    if any(w in q for w in ("connected", "related", "relationship", "works with")):
        return "relationship_neighborhood"
    if any(w in q for w in ("bring me up to speed", "overview", "project", "roadmap")):
        return "project_context"
    if any(w in q for w in ("synthesize", "compare", "summarize all", "research")):
        return "research_synthesis"
    return "direct_factual"


def _trust_multiplier(source_tier: int) -> float:
    clamped = max(1, min(7, source_tier))
    return round(1.20 - 0.075 * (clamped - 1), 4)


def _conf_multiplier(confidence: float) -> float:
    clamped = max(0.0, min(1.0, confidence))
    return round(0.70 + 0.30 * clamped, 4)


def _temp_multiplier(status: str, intent: QueryIntent) -> float:
    if intent == "historical_timeline":
        return 1.0
    if status in ("superseded", "historical"):
        return 0.60
    return 1.05


@dataclass(frozen=True)
class RankedMemoryItem:
    item_id: str
    kind: Literal["fact", "entity", "markdown_section"]
    text: str
    status: str
    scope_key: str
    score_breakdown: dict[str, Any]


class RetrievalEngine:
    """7-stage hybrid retrieval across Graph, Vector & Markdown with hard token budget."""

    def __init__(
        self,
        *,
        graph: GraphRepository,
        vector: VectorRepository,
        markdown: MarkdownManager,
        reranker: RerankerProvider | None = None,
    ) -> None:
        self._graph = graph
        self._vector = vector
        self._markdown = markdown
        self._reranker = reranker

    async def retrieve(
        self,
        token: CallerScopeToken,
        *,
        query: str,
        intent: QueryIntent | None = None,
        include_historical: bool = False,
        max_tokens: int = 1800,
        rerank: bool | None = None,
        min_vector_score: float = 0.0,
        min_rerank_score: float = 0.25,
    ) -> dict[str, Any]:
        resolved_intent = classify_query_intent(query, explicit=intent)
        hist = include_historical or resolved_intent == "historical_timeline"
        w_g, w_v, w_m = INTENT_WEIGHTS[resolved_intent]
        scopes = set(token.authorized_scope_keys)

        # Parallel candidate fetch across 3 backends
        graph_task = asyncio.to_thread(
            self._graph.query_facts,
            authorized_scope_keys=scopes,
            include_historical=hist,
            include_restricted=token.include_restricted,
            query_text=query,
            limit=30,
        )
        vector_task = self._vector.query(
            query_text=query,
            authorized_scope_keys=scopes,
            include_historical=hist,
            include_restricted=token.include_restricted,
            min_score=min_vector_score,
            limit=30,
        )
        md_task = asyncio.to_thread(self._search_markdown, query, scopes)
        graph_hits, vector_hits, md_hits = await asyncio.gather(graph_task, vector_task, md_task)

        # Canonical deduplication & RRF accumulation
        candidates: dict[str, dict[str, Any]] = {}

        for rank, f in enumerate(graph_hits, start=1):
            fid = str(f["id"])
            entry = candidates.setdefault(
                fid,
                {
                    "item_id": fid,
                    "kind": "fact",
                    "text": str(f["statement"]),
                    "status": str(f["status"]),
                    "scope_key": f"{f['scope']}:{f['owner_id']}",
                    "source_tier": int(f["source_tier"]),
                    "confidence": float(f["confidence"]),
                    "rrf": 0.0,
                    "channels": [],
                },
            )
            entry["rrf"] += w_g / (RRF_K + rank)
            entry["channels"].append("graph")

        for rank, vh in enumerate(vector_hits, start=1):
            cid = vh.source_id
            kind_val = (
                "fact"
                if vh.source_kind == "fact"
                else ("entity" if vh.source_kind == "entity" else "markdown_section")
            )
            default_tier = 2 if vh.source_kind == "entity" else 3
            entry = candidates.setdefault(
                cid,
                {
                    "item_id": cid,
                    "kind": kind_val,
                    "text": vh.document_text,
                    "status": str(vh.metadata.get("status", "active")),
                    "scope_key": vh.scope_key,
                    "source_tier": int(vh.metadata.get("source_tier", default_tier)),
                    "confidence": float(vh.metadata.get("confidence", 0.85)),
                    "rrf": 0.0,
                    "channels": [],
                    "source_type": str(vh.metadata.get("source_type") or ""),
                    "source_ref": str(vh.metadata.get("source_ref") or ""),
                    "entity_id": str(vh.metadata.get("entity_id") or ""),
                },
            )
            entry["rrf"] += w_v / (RRF_K + rank)
            entry["vector_score"] = vh.score
            if "vector" not in entry["channels"]:
                entry["channels"].append("vector")

        for rank, mh in enumerate(md_hits, start=1):
            mid = str(mh["item_id"])
            entry = candidates.setdefault(
                mid,
                {
                    "item_id": mid,
                    "kind": "markdown_section",
                    "text": str(mh["text"]),
                    "status": "active",
                    "scope_key": str(mh["scope_key"]),
                    "source_tier": 2,
                    "confidence": 0.95,
                    "rrf": 0.0,
                    "channels": [],
                },
            )
            entry["rrf"] += w_m / (RRF_K + rank)
            if "markdown" not in entry["channels"]:
                entry["channels"].append("markdown")

        # Explainable calibrated scoring
        ranked: list[RankedMemoryItem] = []
        for c in candidates.values():
            t_mult = _trust_multiplier(int(c["source_tier"]))
            c_mult = _conf_multiplier(float(c["confidence"]))
            tmp_mult = _temp_multiplier(str(c["status"]), resolved_intent)
            final = round(float(c["rrf"]) * t_mult * c_mult * tmp_mult, 6)
            ranked.append(
                RankedMemoryItem(
                    item_id=str(c["item_id"]),
                    kind=c["kind"],
                    text=str(c["text"]),
                    status=str(c["status"]),
                    scope_key=str(c["scope_key"]),
                    score_breakdown={
                        "rrf_score": round(float(c["rrf"]), 6),
                        "matched_channels": list(c["channels"]),
                        "trust_multiplier": t_mult,
                        "conf_multiplier": c_mult,
                        "temp_multiplier": tmp_mult,
                        "final_score": final,
                        **(
                            {"vector_score": round(float(c["vector_score"]), 4)}
                            if "vector_score" in c
                            else {}
                        ),
                    },
                )
            )
        ranked.sort(key=lambda item: float(item.score_breakdown["final_score"]), reverse=True)

        # Optional BKL-02 Neural Reranker over top-K hybrid candidates (falls back cleanly to RRF)
        reranked = False
        reranker_model: str | None = None
        should_rerank = (
            self._reranker is not None
            and len(ranked) > 1
            and (rerank is True or (rerank is None and self._reranker.enabled))
        )
        if should_rerank and self._reranker is not None:
            top_k = max(1, self._reranker.top_k)
            head = ranked[:top_k]
            scores = await self._reranker.rerank(
                query, [item.text for item in head], top_n=len(head)
            )
            if scores:
                score_by_idx = {s.index: s.relevance_score for s in scores}
                rescored_head: list[RankedMemoryItem] = []
                for idx, item in enumerate(head):
                    if idx in score_by_idx:
                        rel = score_by_idx[idx]
                        if min_rerank_score > 0.0 and rel < min_rerank_score:
                            continue
                        r_mult = round(0.75 + 0.75 * rel, 4)
                        base_final = float(item.score_breakdown["final_score"])
                        updated_bd = {
                            **item.score_breakdown,
                            "rerank_score": round(rel, 4),
                            "rerank_multiplier": r_mult,
                            "final_score": round(base_final * r_mult, 6),
                        }
                        rescored_head.append(
                            RankedMemoryItem(
                                item_id=item.item_id,
                                kind=item.kind,
                                text=item.text,
                                status=item.status,
                                scope_key=item.scope_key,
                                score_breakdown=updated_bd,
                            )
                        )
                ranked = rescored_head
                ranked.sort(
                    key=lambda item: float(item.score_breakdown["final_score"]), reverse=True
                )
                reranked = True
                reranker_model = self._reranker.model_name

        # Pin open CONFLICTS_WITH peers so disputed facts are never silently dropped
        fact_ids = [r.item_id for r in ranked if r.kind == "fact"]
        conflicts = self._graph.get_open_conflicts_for(fact_ids)

        # Fetch additive provenance/freshness metadata for fact hits in one batch query
        fact_meta = self._graph.get_facts_provenance_meta(fact_ids)

        # Token-budgeted context packing (~4 chars/token conservative estimate)
        char_budget = max(max_tokens, 200) * 4
        used_chars = 0
        packed_items: list[dict[str, Any]] = []
        for item in ranked:
            cost = len(item.text) + 32
            if used_chars + cost > char_budget and packed_items:
                break
            used_chars += cost
            packed: dict[str, Any] = {
                "item_id": item.item_id,
                "kind": item.kind,
                "text": item.text,
                "status": item.status,
                "scope_key": item.scope_key,
                "score_breakdown": item.score_breakdown,
            }
            if item.item_id in fact_meta:
                packed.update(fact_meta[item.item_id])
            elif item.kind == "entity" and item.item_id in candidates:
                cmeta = candidates[item.item_id]
                for k in ("entity_id", "source_type", "source_ref"):
                    if cmeta.get(k):
                        packed[k] = cmeta[k]
            packed_items.append(packed)

        return {
            "intent": resolved_intent,
            "reranked": reranked,
            "reranker_model": reranker_model,
            "items": packed_items,
            "conflicts": [
                {"id": str(c["id"]), "statement": str(c["statement"]), "status": str(c["status"])}
                for c in conflicts
            ],
            "estimated_tokens": max(1, used_chars // 4),
            "max_tokens": max_tokens,
        }

    def _search_markdown(self, query: str, authorized_scopes: set[str]) -> list[dict[str, Any]]:
        q_tokens = {tok for tok in query.lower().split() if len(tok) >= 3}
        hits: list[dict[str, Any]] = []
        for doc in self._markdown.list_documents():
            scope_key = f"{doc.scope}:{doc.owner_id}"
            if scope_key not in authorized_scopes:
                continue
            for sec in split_markdown_sections(doc.body, default_heading=doc.title):
                haystack = f"{doc.title} {sec.heading} {sec.text}".lower()
                if not q_tokens or any(tok in haystack for tok in q_tokens):
                    hits.append(
                        {
                            "item_id": f"{doc.doc_id}#{sec.anchor}",
                            "scope_key": scope_key,
                            "text": f"[{doc.title} / {sec.heading}] {sec.text}",
                        }
                    )
                    if len(hits) >= 10:
                        return hits
        return hits
