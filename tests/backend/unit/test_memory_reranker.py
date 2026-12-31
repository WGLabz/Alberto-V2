"""Unit & HTTP contract tests for BKL-02 Neural Reranker (oMLX POST /v1/rerank)."""

from __future__ import annotations

import secrets
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI
from pydantic import SecretStr

from alberto.agents.bots.memory import (
    CallerScopeToken,
    GraphRepository,
    LocalHashEmbeddingProvider,
    MarkdownManager,
    MemoryAPI,
    OmlxRerankerProvider,
    RetrievalEngine,
    VectorRepository,
    migrate_memory_ops,
)
from alberto.agents.bots.memory.ops_db import ensure_predicate_registered
from alberto.core.config import Settings
from alberto.hub.app import create_hub_app


async def test_omlx_reranker_promotes_relevant_hit_and_preserves_explainability(
    tmp_path: Path,
) -> None:
    cfg = Settings(_env_file=None, data_dir=tmp_path / "data", backup_dir=tmp_path / "backups")
    await migrate_memory_ops(cfg)
    graph = GraphRepository.from_settings(cfg)
    markdown = MarkdownManager.from_settings(cfg)
    vector = VectorRepository.from_settings(LocalHashEmbeddingProvider(), cfg)
    memory_api = MemoryAPI(
        settings=cfg,
        graph=graph,
        markdown=markdown,
        hmac_secret=secrets.token_urlsafe(32),
        vector_delete_fn=vector.delete_by_source_id,
    )

    await graph.upsert_entity(
        entity_type="Project",
        canonical_name="Research Notes",
        scope="global",
        owner_id="system",
        entity_id="research_notes",
    )
    await ensure_predicate_registered(cfg, "HAS_NOTE", cardinality_mode="multi_active")
    token = CallerScopeToken(
        caller_role="owner",
        caller_agent_id="owner",
        authorized_scope_keys=frozenset({"global:system"}),
    )

    f1 = await memory_api.update_memory_fact(
        token,
        subject_id="research_notes",
        predicate="HAS_NOTE",
        statement="General deployment checklist for staging servers and release steps.",
        scope="global",
        owner_id="system",
    )
    f2 = await memory_api.update_memory_fact(
        token,
        subject_id="research_notes",
        predicate="HAS_NOTE",
        statement="Exact backup encryption key rotation cadence is every 90 days.",
        scope="global",
        owner_id="system",
    )
    await vector.upsert(
        vec_id=f"vec_{f1.fact_id}",
        source_id=f1.fact_id,
        source_kind="fact",
        scope_key="global:system",
        document_text="General deployment checklist for staging servers and release steps.",
    )
    await vector.upsert(
        vec_id=f"vec_{f2.fact_id}",
        source_id=f2.fact_id,
        source_kind="fact",
        scope_key="global:system",
        document_text="Exact backup encryption key rotation cadence is every 90 days.",
    )

    # Mock oMLX /v1/rerank favoring the key-rotation document
    fake_omlx = FastAPI()
    called_payloads: list[dict[str, Any]] = []

    @fake_omlx.post("/v1/rerank")
    async def fake_rerank(body: dict[str, Any]) -> dict[str, Any]:
        called_payloads.append(body)
        docs = body.get("documents") or []
        results = []
        for idx, text in enumerate(docs):
            score = 0.97 if "90 days" in str(text) else 0.12
            results.append({"index": idx, "relevance_score": score})
        return {"model": body.get("model"), "results": results}

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=fake_omlx), base_url="http://omlx.test"
    ) as cli:
        reranker = OmlxRerankerProvider(
            base_url="http://omlx.test/v1",
            api_key="test-key",
            model="BAAI/bge-reranker-v2-m3",
            enabled=False,  # opt-in by default
            top_k=20,
            http_client=cli,
        )
        retrieval = RetrievalEngine(
            graph=graph, vector=vector, markdown=markdown, reranker=reranker
        )

        # 1. Disabled by default -> zero /v1/rerank calls
        base_res = await retrieval.retrieve(token, query="backup key rotation cadence")
        assert base_res["reranked"] is False
        assert base_res["reranker_model"] is None
        assert len(called_payloads) == 0

        # 2. Explicitly opted in via rerank=True -> promotes key-rotation hit + records breakdown
        reranked_res = await retrieval.retrieve(
            token, query="backup key rotation cadence", rerank=True
        )
        assert reranked_res["reranked"] is True
        assert reranked_res["reranker_model"] == "BAAI/bge-reranker-v2-m3"
        assert len(called_payloads) == 1
        top_item = reranked_res["items"][0]
        assert "90 days" in top_item["text"]
        assert top_item["score_breakdown"]["rerank_score"] == 0.97
        assert top_item["score_breakdown"]["rerank_multiplier"] > 1.4
        # Low-relevance noise (0.12 < 0.25 default min_rerank_score) is filtered out
        assert all("General deployment" not in it["text"] for it in reranked_res["items"])


async def test_omlx_reranker_unreachable_falls_back_cleanly_to_rrf(tmp_path: Path) -> None:
    cfg = Settings(_env_file=None, data_dir=tmp_path / "data", backup_dir=tmp_path / "backups")
    await migrate_memory_ops(cfg)
    graph = GraphRepository.from_settings(cfg)
    markdown = MarkdownManager.from_settings(cfg)
    vector = VectorRepository.from_settings(LocalHashEmbeddingProvider(), cfg)

    markdown.write_document(
        rel_path="notes/a.md",
        title="Note A",
        scope="global",
        owner_id="system",
        body="Alpha release notes for offline sync.",
    )
    markdown.write_document(
        rel_path="notes/b.md",
        title="Note B",
        scope="global",
        owner_id="system",
        body="Beta release notes for offline sync.",
    )

    # Failing oMLX server (503)
    broken_omlx = FastAPI()

    @broken_omlx.post("/v1/rerank")
    async def broken_rerank() -> dict[str, Any]:
        raise RuntimeError("oMLX asleep")

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=broken_omlx, raise_app_exceptions=False),
        base_url="http://omlx.test",
    ) as cli:
        reranker = OmlxRerankerProvider(
            base_url="http://omlx.test/v1",
            api_key="test-key",
            enabled=True,
            http_client=cli,
        )
        retrieval = RetrievalEngine(
            graph=graph, vector=vector, markdown=markdown, reranker=reranker
        )
        token = CallerScopeToken(
            caller_role="owner",
            caller_agent_id="owner",
            authorized_scope_keys=frozenset({"global:system"}),
        )
        res = await retrieval.retrieve(token, query="release notes offline sync")
        # Graceful RRF fallback: still returns results with reranked=False
        assert res["reranked"] is False
        assert len(res["items"]) >= 2


async def test_hub_reranker_config_and_search_param(tmp_path: Path) -> None:
    cfg = Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        backup_dir=tmp_path / "backups",
        auth_username="owner",
        auth_password=SecretStr("secret-password-123"),
    )
    app = create_hub_app(cfg)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://hub.test"
        ) as cli:
            login = await cli.post(
                "/api/v1/auth/login",
                json={"username": "owner", "password": "secret-password-123"},
            )
            assert login.status_code == 200
            headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

            get_cfg = await cli.get("/api/v1/memory/reranker/config", headers=headers)
            assert get_cfg.status_code == 200
            assert get_cfg.json()["enabled"] is False

            put_cfg = await cli.put(
                "/api/v1/memory/reranker/config",
                headers=headers,
                json={"enabled": True, "model_name": "BAAI/bge-reranker-large", "top_k": 15},
            )
            assert put_cfg.status_code == 200
            body = put_cfg.json()
            assert body["enabled"] is True
            assert body["model_name"] == "BAAI/bge-reranker-large"
            assert body["top_k"] == 15
