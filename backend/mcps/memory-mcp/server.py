"""OOB Memory Agent MCP 2.3 stdio server.

When ALBERTO_HUB_URL + ALBERTO_HUB_TOKEN are set (normal worker runtime), all memory
reads/writes proxy through Hub's single-writer /internal/memory/* & /internal/minions/*
endpoints so Chroma/SQLite never face dual-process file locking. Direct local instances
are only created lazily when running standalone without a Hub (e.g. unit tests).
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
from pathlib import Path
from typing import Any

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from alberto.agents.bots.memory import (
    CallerScopeToken,
    DeepKnowledgeSynthesizer,
    GraphRepository,
    LocalHashEmbeddingProvider,
    MarkdownManager,
    MemoryAPI,
    OmlxEmbeddingProvider,
    RetrievalEngine,
    SecretBlockedError,
    VectorRepository,
)
from alberto.agents.bots.memory.ops_db import (
    ensure_entity_type_registered,
    ensure_predicate_registered,
)
from alberto.core.config import Settings

_OWNER_ALIASES = {"user", "me", "i", "we", "owner", "usr_primary"}


def _canonicalize_entity(raw_name: str) -> tuple[str, str]:
    cleaned = " ".join(raw_name.strip().split())
    if not cleaned:
        return "", ""
    lower = cleaned.lower()
    if lower in _OWNER_ALIASES:
        return "owner", "Owner"
    slug = "".join(ch if ch.isalnum() else "_" for ch in lower).strip("_")
    while "__" in slug:
        slug = slug.replace("__", "_")
    return slug or "entity", cleaned


def _owner_scope_token() -> CallerScopeToken:
    return CallerScopeToken(
        caller_role="master",
        caller_agent_id="master",
        authorized_scope_keys=frozenset({"global:system", "user:usr_primary"}),
        include_restricted=False,
    )


def build_memory_mcp_server(
    data_dir: Path,
    *,
    hub_url: str | None = None,
    hub_token: str | None = None,
) -> MCPServer:
    cfg = Settings(data_dir=data_dir)
    resolved_hub_url = (hub_url or os.environ.get("ALBERTO_HUB_URL") or "").rstrip("/")
    resolved_hub_token = hub_token or os.environ.get("ALBERTO_HUB_TOKEN") or ""
    use_hub_proxy = bool(resolved_hub_url and resolved_hub_token)

    # Lazy local stores (only instantiated in standalone mode without Hub)
    local_state: dict[str, Any] = {}

    def _ensure_local() -> tuple[
        GraphRepository, MarkdownManager, VectorRepository, MemoryAPI, RetrievalEngine
    ]:
        if not local_state:
            graph = GraphRepository.from_settings(cfg)
            markdown = MarkdownManager.from_settings(cfg)
            embedder = OmlxEmbeddingProvider(
                base_url=cfg.default_llm_base_url,
                api_key=cfg.default_llm_api_key.get_secret_value(),
                model=cfg.memory_embedding_model,
                dimensions=cfg.memory_embedding_dimensions,
                fallback=LocalHashEmbeddingProvider(),
            )
            vector = VectorRepository.from_settings(embedder, cfg)
            memory_api = MemoryAPI(
                settings=cfg,
                graph=graph,
                markdown=markdown,
                hmac_secret=secrets.token_urlsafe(32),
                vector_delete_fn=vector.delete_by_source_id,
            )
            retrieval = RetrievalEngine(graph=graph, vector=vector, markdown=markdown)
            local_state.update(
                graph=graph,
                markdown=markdown,
                vector=vector,
                memory_api=memory_api,
                retrieval=retrieval,
            )
        return (
            local_state["graph"],
            local_state["markdown"],
            local_state["vector"],
            local_state["memory_api"],
            local_state["retrieval"],
        )

    async def _hub_post(
        path: str, payload: dict[str, Any], *, http_timeout_sec: float = 35.0
    ) -> str:
        async with httpx.AsyncClient(timeout=http_timeout_sec) as client:
            resp = await client.post(
                f"{resolved_hub_url}{path}",
                headers={"Authorization": f"Bearer {resolved_hub_token}"},
                json=payload,
            )
            resp.raise_for_status()
            return json.dumps(resp.json(), default=str)

    server = MCPServer("memory-mcp")

    @server.tool(annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False))
    async def search_memory(query: str, include_historical: bool = False) -> str:
        """Search durable Graph, Markdown, and Vector memories for relevant facts and notes."""
        if use_hub_proxy:
            return await _hub_post(
                "/internal/memory/search",
                {"query": query, "include_historical": include_historical, "max_tokens": 1200},
            )
        _, _, _, _, retrieval = _ensure_local()
        res = await retrieval.retrieve(
            _owner_scope_token(),
            query=query,
            include_historical=include_historical,
            max_tokens=1200,
        )
        return json.dumps(res, default=str)

    @server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False))
    async def remember_fact(
        subject: str,
        predicate: str,
        statement: str,
        subject_type: str = "Person",
        object_name: str = "",
        object_type: str = "Concept",
    ) -> str:
        """Persist a typed entity-relationship fact (secret-scrubbed) into Graph and Vector."""
        if use_hub_proxy:
            return await _hub_post(
                "/internal/memory/facts",
                {
                    "subject": subject,
                    "predicate": predicate,
                    "statement": statement,
                    "subject_type": subject_type,
                    "object_name": object_name,
                    "object_type": object_type,
                },
            )
        graph, _, vector, memory_api, _ = _ensure_local()
        token = _owner_scope_token()
        try:
            subj_id, subj_label = _canonicalize_entity(subject)
            if not subj_id:
                return json.dumps({"status": "error", "error": "subject is required"})
            safe_subj_type = await ensure_entity_type_registered(cfg, subject_type or "Person")
            await graph.upsert_entity(
                entity_type=safe_subj_type,
                canonical_name=subj_label,
                scope="global",
                owner_id="system",
                entity_id=subj_id,
            )
            obj_id = ""
            if object_name.strip():
                obj_id, obj_label = _canonicalize_entity(object_name)
                safe_obj_type = await ensure_entity_type_registered(cfg, object_type or "Concept")
                await graph.upsert_entity(
                    entity_type=safe_obj_type,
                    canonical_name=obj_label,
                    scope="global",
                    owner_id="system",
                    entity_id=obj_id,
                )
            norm_pred = await ensure_predicate_registered(cfg, predicate.strip().upper())
            res = await memory_api.update_memory_fact(
                token,
                subject_id=subj_id,
                object_id=obj_id,
                predicate=norm_pred,
                statement=statement,
                scope="global",
                owner_id="system",
                source_tier=1,
                confidence=0.95,
            )
            await vector.upsert(
                vec_id=f"vec_{res.fact_id}",
                source_id=res.fact_id,
                source_kind="fact",
                scope_key="global:system",
                document_text=statement,
                metadata={
                    "subject_id": subj_id,
                    "object_id": obj_id,
                    "predicate": norm_pred,
                    "source_tier": 1,
                },
            )
            return json.dumps(
                {
                    "status": "saved",
                    "fact_id": res.fact_id,
                    "subject_id": subj_id,
                    "object_id": obj_id,
                    "predicate": norm_pred,
                    "statement": statement,
                }
            )
        except SecretBlockedError as exc:
            return json.dumps({"status": "blocked_secret", "error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            return json.dumps({"status": "error", "error": str(exc)})

    @server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False))
    async def save_note(rel_path: str, title: str, body: str) -> str:
        """Create or update a Markdown memory note under data/memory/markdown/."""
        if use_hub_proxy:
            return await _hub_post(
                "/internal/memory/notes",
                {"rel_path": rel_path, "title": title, "body": body},
            )
        _, markdown, vector, _, _ = _ensure_local()
        doc = markdown.write_document(
            rel_path,
            title=title,
            scope="global",
            owner_id="system",
            body=body,
        )
        await vector.upsert(
            vec_id=f"vec_{doc.doc_id}",
            source_id=doc.doc_id,
            source_kind="markdown",
            scope_key="global:system",
            document_text=f"{doc.title}\n{doc.body}",
            metadata={"rel_path": doc.rel_path, "source_tier": 2},
        )
        return json.dumps({"status": "saved", "doc_id": doc.doc_id, "rel_path": doc.rel_path})

    @server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False))
    async def extract_to_graph(text: str) -> str:
        """Delegate structured Entity-Relationship node & edge extraction to Graph Minion."""
        if not use_hub_proxy:
            return json.dumps(
                {
                    "ok": False,
                    "error": "Hub URL or worker hub token unavailable for Graph Minion handoff.",
                }
            )
        try:
            return await _hub_post("/internal/minions/graph/extract", {"text": text})
        except Exception as exc:  # noqa: BLE001
            return json.dumps({"ok": False, "error": str(exc)})

    @server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False))
    async def synthesize_knowledge(
        topic: str,
        include_historical: bool = True,
        save_note: bool = False,
        save_rel_path: str = "",
    ) -> str:
        """Run opt-in StateBackend-locked deep knowledge synthesis across authorized memories."""
        if use_hub_proxy:
            return await _hub_post(
                "/internal/memory/synthesize",
                {
                    "topic": topic,
                    "include_historical": include_historical,
                    "save_note": save_note,
                    "save_rel_path": save_rel_path or None,
                },
                http_timeout_sec=135.0,
            )
        graph, markdown, vector, _, retrieval = _ensure_local()
        synthesizer = DeepKnowledgeSynthesizer(
            settings=cfg,
            graph=graph,
            markdown=markdown,
            retrieval=retrieval,
            vector=vector,
        )
        try:
            res = await synthesizer.synthesize(
                _owner_scope_token(),
                topic=topic,
                include_historical=include_historical,
                save_note=save_note,
                save_rel_path=save_rel_path or None,
            )
            return json.dumps(res.to_dict(), default=str)
        except Exception as exc:  # noqa: BLE001
            return json.dumps({"ok": False, "error": str(exc)})

    @server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True))
    async def forget_fact(fact_id: str, reason: str = "user_requested") -> str:
        """Permanently delete and tombstone a fact so it never resurrects."""
        if use_hub_proxy:
            return await _hub_post(
                "/internal/memory/forget", {"fact_id": fact_id, "reason": reason}
            )
        _, _, _, memory_api, _ = _ensure_local()
        res = await memory_api.delete_memory(
            _owner_scope_token(),
            target_id=fact_id,
            target_kind="fact",
            scope="global",
            owner_id="system",
            reason=reason,
        )
        return json.dumps(res, default=str)

    return server


def main() -> int:
    parser = argparse.ArgumentParser(description="Alberto v2 OOB memory-mcp stdio server")
    parser.add_argument(
        "--data-dir",
        default=os.environ.get("ALBERTO_DATA_DIR", "./data"),
    )
    parser.add_argument(
        "--hub-url",
        default=os.environ.get("ALBERTO_HUB_URL", ""),
    )
    args = parser.parse_args()
    server = build_memory_mcp_server(Path(args.data_dir), hub_url=args.hub_url or None)
    server.run(transport="stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
