"""Unit & contract tests for P4-M4-02 Opt-In Deep Knowledge Synthesis (StateBackend-locked)."""

from __future__ import annotations

import asyncio
import json
import os
import secrets
from pathlib import Path
from typing import Any

import httpx
import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable
from pydantic import SecretStr

from alberto.agents.bots.memory import (
    CallerScopeToken,
    DeepKnowledgeSynthesizer,
    GraphRepository,
    LocalHashEmbeddingProvider,
    MarkdownManager,
    MemoryAccessDeniedError,
    MemoryAPI,
    RetrievalEngine,
    SecretBlockedError,
    VectorRepository,
    migrate_memory_ops,
)
from alberto.agents.bots.memory.ops_db import ensure_predicate_registered, memory_ops_db_path
from alberto.core.config import Settings
from alberto.core.db import open_sqlite
from alberto.hub.app import create_hub_app


class _ScriptedSynthesisModel(BaseChatModel):
    """Deterministic multi-step stub chat model exercising tools + StateBackend scratchpad."""

    steps: list[AIMessage]
    observed_tool_messages: list[str] = []

    @property
    def _llm_type(self) -> str:
        return "stub-synthesis"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        tool_msgs = [m for m in messages if isinstance(m, ToolMessage)]
        self.observed_tool_messages = [str(m.content) for m in tool_msgs]
        # Advance step index based on how many AI messages have already been emitted
        ai_count = sum(1 for m in messages if isinstance(m, AIMessage))
        idx = min(ai_count, len(self.steps) - 1)
        return ChatResult(generations=[ChatGeneration(message=self.steps[idx])])

    def bind_tools(self, tools: Any, **kwargs: Any) -> Runnable[Any, Any]:
        return self


class _SlowModel(BaseChatModel):
    @property
    def _llm_type(self) -> str:
        return "stub-slow"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content="late"))])

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        await asyncio.sleep(1.0)
        return self._generate(messages)

    def bind_tools(self, tools: Any, **kwargs: Any) -> Runnable[Any, Any]:
        return self


async def _setup_memory_stack(
    tmp_path: Path,
) -> tuple[
    Settings,
    GraphRepository,
    MarkdownManager,
    VectorRepository,
    MemoryAPI,
    RetrievalEngine,
    DeepKnowledgeSynthesizer,
]:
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
    retrieval = RetrievalEngine(graph=graph, vector=vector, markdown=markdown)
    synthesizer = DeepKnowledgeSynthesizer(
        settings=cfg,
        graph=graph,
        markdown=markdown,
        retrieval=retrieval,
        vector=vector,
    )
    return cfg, graph, markdown, vector, memory_api, retrieval, synthesizer


async def test_deep_synthesis_state_backend_scope_isolation_and_zero_host_disk(
    tmp_path: Path,
) -> None:
    cfg, graph, markdown, vector, memory_api, _, synthesizer = await _setup_memory_stack(tmp_path)

    # Seed authorized project:alpha AND unauthorized project:beta data
    await graph.upsert_entity(
        entity_type="Project",
        canonical_name="Project Alpha",
        scope="project",
        owner_id="alpha",
        entity_id="proj_alpha",
    )
    await graph.upsert_entity(
        entity_type="Project",
        canonical_name="Project Beta",
        scope="project",
        owner_id="beta",
        entity_id="proj_beta",
    )

    admin_token = CallerScopeToken(
        caller_role="owner",
        caller_agent_id="owner",
        authorized_scope_keys=frozenset({"project:alpha", "project:beta"}),
    )
    await ensure_predicate_registered(cfg, "HAS_STATUS")
    f_alpha = await memory_api.update_memory_fact(
        admin_token,
        subject_id="proj_alpha",
        predicate="HAS_STATUS",
        statement="Project Alpha targets Q2 beta release with offline-first sync.",
        scope="project",
        owner_id="alpha",
    )
    await vector.upsert(
        vec_id=f"vec_{f_alpha.fact_id}",
        source_id=f_alpha.fact_id,
        source_kind="fact",
        scope_key="project:alpha",
        document_text="Project Alpha targets Q2 beta release with offline-first sync.",
    )
    f_beta = await memory_api.update_memory_fact(
        admin_token,
        subject_id="proj_beta",
        predicate="HAS_STATUS",
        statement="Project Beta TOP_SECRET_BETA_CODENAME launch.",
        scope="project",
        owner_id="beta",
    )
    await vector.upsert(
        vec_id=f"vec_{f_beta.fact_id}",
        source_id=f_beta.fact_id,
        source_kind="fact",
        scope_key="project:beta",
        document_text="Project Beta TOP_SECRET_BETA_CODENAME launch.",
    )

    markdown.write_document(
        rel_path="projects/alpha/overview.md",
        title="Alpha Overview",
        scope="project",
        owner_id="alpha",
        body="## Architecture\nAlpha uses local SQLite WAL and deterministic sync.",
    )
    markdown.write_document(
        rel_path="projects/beta/secret.md",
        title="Beta Secret",
        scope="project",
        owner_id="beta",
        body="## Confidential\nTOP_SECRET_BETA_PAYLOAD must never leak to Alpha.",
    )

    # Multi-step scripted model:
    # 1. Lists docs, searches memory, and writes a virtual StateBackend scratchpad file
    # 2. Reads authorized alpha doc AND attempts to read unauthorized beta doc + inspects entity
    # 3. Produces final compacted synthesis
    model = _ScriptedSynthesisModel(
        steps=[
            AIMessage(
                content="",
                tool_calls=[
                    {"name": "list_scoped_documents", "args": {}, "id": "c1", "type": "tool_call"},
                    {
                        "name": "search_scoped_memory",
                        "args": {"query": "Project release sync"},
                        "id": "c2",
                        "type": "tool_call",
                    },
                    {
                        "name": "write_file",
                        "args": {
                            "file_path": "/scratch/outline.md",
                            "content": "# Outline\n- Alpha sync\n",
                        },
                        "id": "c3",
                        "type": "tool_call",
                    },
                ],
            ),
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "read_scoped_document",
                        "args": {"rel_path": "projects/alpha/overview.md"},
                        "id": "c4",
                        "type": "tool_call",
                    },
                    {
                        "name": "read_scoped_document",
                        "args": {"rel_path": "projects/beta/secret.md"},
                        "id": "c5",
                        "type": "tool_call",
                    },
                    {
                        "name": "inspect_entity_neighborhood",
                        "args": {"entity_id": "proj_alpha"},
                        "id": "c6",
                        "type": "tool_call",
                    },
                ],
            ),
            AIMessage(
                content=(
                    "# Project Alpha Synthesis\n\n"
                    "- Targets Q2 beta release with offline-first SQLite WAL sync.\n"
                    "- Sources: `projects/alpha/overview.md`, `proj_alpha`."
                )
            ),
        ]
    )

    # Caller is ONLY authorized for project:alpha
    alpha_token = CallerScopeToken(
        caller_role="master",
        caller_agent_id="master",
        authorized_scope_keys=frozenset({"project:alpha"}),
    )

    scratch_cwd = tmp_path / "isolated_cwd"
    scratch_cwd.mkdir()
    prev_cwd = os.getcwd()
    os.chdir(scratch_cwd)
    try:
        result = await synthesizer.synthesize(
            alpha_token,
            topic="Compact Project Alpha architecture and release status",
            save_note=False,
            model_override=model,
        )
        # ZERO host disk writes from StateBackend write_file!
        assert os.listdir(scratch_cwd) == []
    finally:
        os.chdir(prev_cwd)

    assert result.backend == "state"
    assert result.applied_scopes == ("project:alpha",)
    assert "Project Alpha Synthesis" in result.summary
    assert "doc:projects/alpha/overview.md" in result.sources_consulted
    assert "entity:proj_alpha" in result.sources_consulted
    assert result.saved_doc_id is None

    # Verify zero cross-scope leakage across ALL tool responses
    joined_tools = "\n".join(model.observed_tool_messages)
    assert "TOP_SECRET_BETA_CODENAME" not in joined_tools
    assert "TOP_SECRET_BETA_PAYLOAD" not in joined_tools
    assert "access_denied" in joined_tools

    # Verify audit log recorded knowledge_synthesized
    async with open_sqlite(memory_ops_db_path(cfg, "audit")) as conn:
        cur = await conn.execute(
            "SELECT op_type, actor, metadata_json FROM operation_journal "
            "WHERE op_type = 'knowledge_synthesized'"
        )
        row = await cur.fetchone()
        assert row is not None
        assert row["actor"] == "master"
        meta = json.loads(row["metadata_json"])
        assert meta["synthesis_id"] == result.synthesis_id


async def test_deep_synthesis_save_note_secret_scrubbing_and_scope_guard(
    tmp_path: Path,
) -> None:
    _, _, markdown, vector, _, _, synthesizer = await _setup_memory_stack(tmp_path)

    token = CallerScopeToken(
        caller_role="owner",
        caller_agent_id="user:usr_primary",
        authorized_scope_keys=frozenset({"global:system"}),
    )

    # 1. Unauthorized target save scope rejected before LLM execution
    with pytest.raises(MemoryAccessDeniedError):
        await synthesizer.synthesize(
            token,
            topic="Unauthorized save target",
            save_note=True,
            save_scope="project",
            save_owner_id="forbidden",
            model_override=_ScriptedSynthesisModel(steps=[AIMessage(content="should not run")]),
        )

    # 2. Pure-secret output blocked entirely
    secret_only = _ScriptedSynthesisModel(
        steps=[AIMessage(content="ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ1234567890")]
    )
    with pytest.raises(SecretBlockedError):
        await synthesizer.synthesize(
            token,
            topic="Secret leak check",
            save_note=True,
            model_override=secret_only,
        )

    # 3. Mixed content has secret redacted and saves compacted Markdown + vector entry
    mixed_model = _ScriptedSynthesisModel(
        steps=[
            AIMessage(
                content=(
                    "# Compaction\n"
                    "Key takeaway: deploy on Fridays is disabled. "
                    "Accidental token: ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ1234567890"
                )
            )
        ]
    )
    res = await synthesizer.synthesize(
        token,
        topic="Deployment policy compaction",
        save_note=True,
        save_rel_path="synthesis/deploy-policy.md",
        save_scope="global",
        save_owner_id="system",
        model_override=mixed_model,
    )
    assert res.saved_doc_id is not None
    assert res.saved_rel_path == "synthesis/deploy-policy.md"
    assert "ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ1234567890" not in res.summary
    assert "deploy on Fridays is disabled" in res.summary

    saved_doc = markdown.read_document("synthesis/deploy-policy.md")
    assert saved_doc is not None
    assert "ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ1234567890" not in saved_doc.body
    assert "synthesis" in (saved_doc.frontmatter.get("tags") or [])

    vec_hits = await vector.query(
        query_text="deploy on Fridays",
        authorized_scope_keys={"global:system"},
        limit=5,
    )
    assert any(h.source_id == res.saved_doc_id for h in vec_hits)


async def test_deep_synthesis_timeout_enforced(tmp_path: Path) -> None:
    _, _, _, _, _, _, synthesizer = await _setup_memory_stack(tmp_path)
    token = CallerScopeToken(
        caller_role="owner",
        caller_agent_id="owner",
        authorized_scope_keys=frozenset({"global:system"}),
    )
    with pytest.raises(TimeoutError):
        await synthesizer.synthesize(
            token,
            topic="Runaway synthesis",
            timeout_sec=0.05,
            model_override=_SlowModel(),
        )


async def test_hub_v1_and_internal_synthesize_routes(tmp_path: Path) -> None:
    cfg = Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        backup_dir=tmp_path / "backups",
        auth_username="owner",
        auth_password=SecretStr("secret-password-123"),
    )
    app = create_hub_app(cfg)

    async def _stub_resolver() -> BaseChatModel:
        return _ScriptedSynthesisModel(
            steps=[AIMessage(content="# Hub Synthesis\nCompacted summary across scopes.")]
        )

    app.state.memory_synthesizer._model_resolver = _stub_resolver

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://hub.test"
        ) as cli:
            # Login as owner
            login = await cli.post(
                "/api/v1/auth/login",
                json={"username": "owner", "password": "secret-password-123"},
            )
            assert login.status_code == 200
            access_token = login.json()["access_token"]

            # Verify synthesis-minion is seeded as sleeping minion in /api/v1/agents
            agents_before = await cli.get(
                "/api/v1/agents",
                headers={"Authorization": f"Bearer {access_token}"},
            )
            assert agents_before.status_code == 200
            synth_before = next(
                (a for a in agents_before.json()["items"] if a["id"] == "synthesis-minion"),
                None,
            )
            assert synth_before is not None
            assert synth_before["category"] == "minion"
            assert synth_before["avatar_style"] == "minion"
            assert synth_before["status"] == "sleeping"

            # Owner /api/v1/memory/synthesize wakes synthesis-minion & emits Village events
            resp = await cli.post(
                "/api/v1/memory/synthesize",
                headers={"Authorization": f"Bearer {access_token}"},
                json={
                    "topic": "Cross-project Q1 architecture summary",
                    "save_note": True,
                    "save_rel_path": "synthesis/q1-summary.md",
                },
            )
            assert resp.status_code == 200, resp.text
            data = resp.json()
            assert data["backend"] == "state"
            assert data["minion_id"] == "synthesis-minion"
            assert "Compacted summary" in data["summary"]
            assert data["saved_rel_path"] == "synthesis/q1-summary.md"

            # After invoke, synthesis-minion is online until idle timeout
            agents_after = await cli.get(
                "/api/v1/agents",
                headers={"Authorization": f"Bearer {access_token}"},
            )
            synth_after = next(
                a for a in agents_after.json()["items"] if a["id"] == "synthesis-minion"
            )
            assert synth_after["status"] == "online"

            # Idle sleep transitions synthesis-minion back to sleeping
            assert app.state.synthesis_minion.check_idle_sleep(now_monotonic=1e12) is True

            # Register worker token & test /internal/memory/synthesize
            reg = app.state.hub.register_worker(
                agent_id="memory-agent",
                role="specialist",
                base_url="http://127.0.0.1:9999",
                worker_bearer_token="w_tok",
                hub_token="hub_tok_mem",
            )
            assert reg.agent_id == "memory-agent"
            iresp = await cli.post(
                "/internal/memory/synthesize",
                headers={"Authorization": "Bearer hub_tok_mem"},
                json={"topic": "Internal worker synthesis", "save_note": False},
            )
            assert iresp.status_code == 200, iresp.text
            assert iresp.json()["backend"] == "state"
