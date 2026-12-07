"""Comprehensive tests for Memory Agent M1 & M2 (P1-M1-01..05 & P1-M2-01..03)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from alberto.agents.bots.memory import (
    REDACTED_SECRET,
    CallerScopeToken,
    DurableJobProcessor,
    GraphRepository,
    LocalHashEmbeddingProvider,
    MarkdownManager,
    MemoryAccessDeniedError,
    MemoryAPI,
    OptimisticConcurrencyError,
    PathTraversalError,
    RetrievalEngine,
    SecretBlockedError,
    SecretScrubber,
    VectorRepository,
    is_tombstoned,
    migrate_memory_ops,
    sign_memory_context,
    verify_memory_context,
)
from alberto.agents.bots.memory.ops_db import tombstones_journal_path
from alberto.core import Settings


async def _setup_memory(
    tmp_path: Path,
) -> tuple[
    Settings,
    GraphRepository,
    MarkdownManager,
    VectorRepository,
    MemoryAPI,
    RetrievalEngine,
]:
    cfg = Settings(_env_file=None, data_dir=tmp_path / "data", backup_dir=tmp_path / "backups")
    versions = await migrate_memory_ops(cfg)
    assert versions == {"meta": 1, "queue": 1, "audit": 1}

    graph = GraphRepository.from_settings(cfg)
    md = MarkdownManager.from_settings(cfg)
    vec = VectorRepository.from_settings(LocalHashEmbeddingProvider(), cfg)
    api = MemoryAPI(
        settings=cfg,
        graph=graph,
        markdown=md,
        hmac_secret="hub-memory-hmac-secret-256",
        vector_delete_fn=vec.delete_by_source_id,
    )
    retrieval = RetrievalEngine(graph=graph, vector=vec, markdown=md)
    return cfg, graph, md, vec, api, retrieval


def test_secret_scrubber_blocks_and_redacts_all_credential_classes() -> None:
    scrubber = SecretScrubber()
    samples = [
        "Use key sk-proj-abcdefghijklmnop1234567890 for OpenAI",
        "GitHub PAT ghp_1234567890abcdef1234567890abcdef1234",
        (
            "JWT eyJhbGciOiJIUzI1NiJ9."
            "eyJzdWIiOiJ1c2VyMTIzIn0."
            "SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"
        ),
        "-----BEGIN RSA PRIVATE KEY-----\nMIIEpAIBAAKCAQEA\n-----END RSA PRIVATE KEY-----",
        "API_KEY=super_secret_value_12345",
        "Connect to https://admin:s3cr3tpass@db.local/prod",
        "Authorization bearer aB3dE5fG7hI9jK1lM3nO5pQ7rS9tU1vW3xY5z",
    ]
    for raw in samples:
        res = scrubber.scrub(raw)
        assert res.had_secrets, f"Failed to detect secret in: {raw}"
        assert REDACTED_SECRET in res.scrubbed_text

    # Pure credential paste is blocked entirely
    pure = scrubber.scrub("ghp_1234567890abcdef1234567890abcdef1234")
    assert pure.blocked_entirely is True


async def test_memory_m1_graph_bitemporal_markdown_hmac_and_tombstone_delete(
    tmp_path: Path,
) -> None:
    cfg, graph, md, vec, api, _ = await _setup_memory(tmp_path)
    try:
        # 1. HMAC Star-Topology enforcement: specialist caller rejected with 403
        spec_hdr = sign_memory_context(
            "hub-memory-hmac-secret-256",
            {
                "caller_role": "specialist",
                "caller_agent_id": "gmail-bot",
                "authorized_scope_keys": ["global:system"],
            },
        )
        with pytest.raises(MemoryAccessDeniedError):
            api.authorize(spec_hdr)

        master_hdr = sign_memory_context(
            "hub-memory-hmac-secret-256",
            {
                "caller_role": "master",
                "caller_agent_id": "master",
                "authorized_scope_keys": ["project:alberto-v2", "user:usr_primary"],
            },
        )
        token = verify_memory_context("hub-memory-hmac-secret-256", master_hdr)
        assert token.caller_role == "master"

        # 2. Type registry enforcement + bi-temporal supersession & CONFLICTS_WITH
        with pytest.raises(ValueError, match="Unregistered"):
            await graph.upsert_entity(
                entity_type="HallucinatedType",
                canonical_name="Bad",
                scope="project",
                owner_id="alberto-v2",
            )

        ent_user = await graph.upsert_entity(
            entity_type="Person",
            canonical_name="Bikash",
            scope="user",
            owner_id="usr_primary",
        )
        # Tier 2 preference
        f1 = await api.update_memory_fact(
            token,
            subject_id=ent_user,
            predicate="PREFERS",
            statement="Bikash prefers light theme",
            value_json='"light"',
            scope="user",
            owner_id="usr_primary",
            source_tier=2,
        )
        # Tier 1 user correction supersedes Tier 2!
        f2 = await api.update_memory_fact(
            token,
            subject_id=ent_user,
            predicate="PREFERS",
            statement="Bikash prefers dark theme",
            value_json='"dark"',
            scope="user",
            owner_id="usr_primary",
            source_tier=1,
        )
        assert f1.fact_id in f2.superseded_ids

        # Lower-trust Tier 5 specialist disagrees with Tier 1 -> disputed CONFLICTS_WITH!
        f3 = await api.update_memory_fact(
            token,
            subject_id=ent_user,
            predicate="PREFERS",
            statement="Bikash prefers solarized theme",
            value_json='"solarized"',
            scope="user",
            owner_id="usr_primary",
            source_tier=5,
        )
        assert f3.status == "disputed"
        assert f2.fact_id in f3.conflict_ids

        # Secret paste blocked before DB write
        with pytest.raises(SecretBlockedError):
            await api.update_memory_fact(
                token,
                subject_id=ent_user,
                predicate="HAS_ATTRIBUTE",
                statement="sk-proj-abcdefghijklmnop1234567890",
                scope="user",
                owner_id="usr_primary",
            )

        # 3. MarkdownManager path jail & optimistic concurrency (if_match_hash)
        with pytest.raises(PathTraversalError):
            md.resolve_jailed_path("../../control/master.key")

        doc = md.write_document(
            rel_path="projects/alberto-v2.md",
            title="Alberto v2 Architecture",
            scope="project",
            owner_id="alberto-v2",
            body="# Overview\nLocal-first personal AI butler.",
        )
        with pytest.raises(OptimisticConcurrencyError):
            md.write_document(
                rel_path="projects/alberto-v2.md",
                title="Alberto v2 Architecture",
                scope="project",
                owner_id="alberto-v2",
                body="Stale write",
                if_match_hash="0" * 64,
            )
        doc2 = md.write_document(
            rel_path="projects/alberto-v2.md",
            title="Alberto v2 Architecture",
            scope="project",
            owner_id="alberto-v2",
            body="# Overview\nUpdated cleanly.",
            doc_id=doc.doc_id,
            if_match_hash=doc.content_hash,
        )
        assert doc2.content_hash != doc.content_hash

        # 4. Tombstone-first irreversible deletion & Entity.summary regeneration
        receipt = await api.delete_memory(
            token,
            target_id=f2.fact_id,
            target_kind="fact",
            scope="user",
            owner_id="usr_primary",
        )
        assert receipt["purged"]["graph"] is True
        assert await is_tombstoned(cfg, target_id=f2.fact_id) is True
        tmb_lines = tombstones_journal_path(cfg).read_text(encoding="utf-8").splitlines()
        assert any(json.loads(line)["target_id"] == f2.fact_id for line in tmb_lines)
        # Deleted statement must NOT bleed in Entity.summary
        detail = graph.get_entity_detail(ent_user)
        assert detail is not None
        assert "dark theme" not in str(detail["summary"])
    finally:
        graph.close()
        vec.close()


async def test_memory_m2_blue_green_rebuild_retrieval_and_sigkill_saga_recovery(
    tmp_path: Path,
) -> None:
    cfg, graph, md, vec, _, retrieval = await _setup_memory(tmp_path)
    try:
        saga = DurableJobProcessor(settings=cfg, graph=graph, markdown=md, vector=vec)
        job_id = await saga.enqueue_capture(
            idempotency_key="cap:req_001",
            ordering_key="scope:project:alberto-v2",
            scope="project",
            owner_id="alberto-v2",
            actor="master",
            facts=[
                {
                    "subject_name": "Alberto v2",
                    "subject_type": "Project",
                    "predicate": "USES_TECHNOLOGY",
                    "statement": "Alberto v2 uses remote Mac mini oMLX for local inference",
                    "source_tier": 1,
                    "confidence": 0.98,
                }
            ],
            markdown_doc={
                "rel_path": "decisions/omlx.md",
                "title": "oMLX Decision",
                "body": "# Inference\nMac mini 16GB runs oMLX over LAN.",
            },
        )
        # Idempotent re-enqueue returns same job_id
        assert (
            await saga.enqueue_capture(
                idempotency_key="cap:req_001",
                ordering_key="scope:project:alberto-v2",
                scope="project",
                owner_id="alberto-v2",
                actor="master",
                facts=[],
            )
            == job_id
        )

        # Simulate SIGKILL right after graph_step (before vector_step!)
        with pytest.raises(RuntimeError, match="Simulated SIGKILL"):
            await saga.process_next(crash_after_step="graph")

        # Boot recovery resets in_progress -> queued and resumes strictly at vector_step
        recovered = await saga.recover_inflight_on_boot()
        assert recovered == 1
        done = await saga.process_next()
        assert done is not None and done["status"] == "completed"
        assert len(done["fact_ids"]) == 1

        # Verify zero duplicate facts in Graph after crash recovery
        facts = graph.query_facts(authorized_scope_keys={"project:alberto-v2"})
        assert len(facts) == 1

        # Hybrid retrieval across Graph + Vector + Markdown with explainable score_breakdown
        token = CallerScopeToken(
            caller_role="master",
            caller_agent_id="master",
            authorized_scope_keys=frozenset({"project:alberto-v2"}),
        )
        resp = await retrieval.retrieve(token, query="Mac mini oMLX inference", max_tokens=1800)
        assert resp["intent"] == "direct_factual"
        assert len(resp["items"]) >= 1
        top = resp["items"][0]
        assert "rrf_score" in top["score_breakdown"]
        assert "final_score" in top["score_breakdown"]

        # Blue/green vector index rebuild swaps collection cleanly
        old_col = vec.active_collection
        new_col = await vec.rebuild_blue_green(
            [
                {
                    "vec_id": f"vec_{facts[0]['id']}",
                    "source_id": str(facts[0]["id"]),
                    "source_kind": "fact",
                    "scope_key": "project:alberto-v2",
                    "document_text": str(facts[0]["statement"]),
                }
            ]
        )
        assert new_col != old_col
        assert vec.active_collection == new_col
    finally:
        graph.close()
        vec.close()
