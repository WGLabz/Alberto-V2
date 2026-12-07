"""OOB Memory Agent MCP 2.3 stdio server exposing MemoryAPI & RetrievalEngine tools."""

from __future__ import annotations

import argparse
import json
import os
import secrets
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from alberto.agents.bots.memory import (
    CallerScopeToken,
    GraphRepository,
    LocalHashEmbeddingProvider,
    MarkdownManager,
    MemoryAPI,
    OmlxEmbeddingProvider,
    RetrievalEngine,
    SecretBlockedError,
    VectorRepository,
)
from alberto.agents.bots.memory.ops_db import ensure_predicate_registered
from alberto.core.config import Settings


def _owner_scope_token() -> CallerScopeToken:
    return CallerScopeToken(
        caller_role="master",
        caller_agent_id="master",
        authorized_scope_keys=frozenset({"global:system", "user:usr_primary"}),
        include_restricted=False,
    )


def build_memory_mcp_server(data_dir: Path) -> MCPServer:
    cfg = Settings(data_dir=data_dir)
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
    server = MCPServer("memory-mcp")

    @server.tool(annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False))
    async def search_memory(query: str, include_historical: bool = False) -> str:
        """Search durable Graph, Markdown, and Vector memories for relevant facts and notes."""
        res = await retrieval.retrieve(
            _owner_scope_token(),
            query=query,
            include_historical=include_historical,
            max_tokens=1200,
        )
        return json.dumps(res, default=str)

    @server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False))
    async def remember_fact(subject: str, predicate: str, statement: str) -> str:
        """Persist a durable fact or user preference (secret-scrubbed) into Graph and Vector."""
        token = _owner_scope_token()
        try:
            norm_pred = await ensure_predicate_registered(cfg, predicate)
            res = await memory_api.update_memory_fact(
                token,
                subject_id=subject,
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
                metadata={"subject_id": subject, "predicate": norm_pred, "source_tier": 1},
            )
            return json.dumps(
                {
                    "status": "saved",
                    "fact_id": res.fact_id,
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
        return json.dumps(
            {"status": "saved", "doc_id": doc.doc_id, "rel_path": doc.rel_path}
        )

    @server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True))
    async def forget_fact(fact_id: str, reason: str = "user_requested") -> str:
        """Permanently delete and tombstone a fact so it never resurrects."""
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
    args = parser.parse_args()
    server = build_memory_mcp_server(Path(args.data_dir))
    server.run(transport="stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
