"""P0.1 Memory Vault security regression tests (MV-S1, MV-S2, MV-S3, MV-S6)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
from pydantic import SecretStr

from alberto.agents.bots.memory.scopes import scope_token_for_user
from alberto.agents.minions.graph.service import GraphExtractionBatch
from alberto.core import Settings
from alberto.hub.app import create_hub_app


def test_mv_s3_scope_ceiling_enforced_for_all_roles() -> None:
    """Owner/adult cannot escalate via requested_scopes to unauthorized agent_private/project."""
    owner_tok = scope_token_for_user(
        "usr_primary",
        role="owner",
        requested_scopes=["agent_private:gmail-work", "project:secret"],
    )
    assert "agent_private:gmail-work" not in owner_tok.authorized_scope_keys
    assert "project:secret" not in owner_tok.authorized_scope_keys
    assert "global:system" in owner_tok.authorized_scope_keys

    narrowed = scope_token_for_user(
        "usr_primary",
        role="owner",
        requested_scopes=["global:system", "agent_private:gmail-work"],
    )
    assert narrowed.authorized_scope_keys == frozenset({"global:system"})


async def test_mv_s2_child_cannot_delete_or_overwrite_adult_records(tmp_path: Path) -> None:
    """Child cannot delete adult facts/entities/docs by spoofing scope params or overwrite paths."""
    cfg = Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        backup_dir=tmp_path / "backups",
        auth_username="owner",
        auth_password=SecretStr("owner-secret-pass-42"),
    )
    app = create_hub_app(cfg)

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost:8000"
        ) as cli:
            owner_login = await cli.post(
                "/api/v1/auth/login",
                json={"username": "owner", "password": "owner-secret-pass-42"},
            )
            assert owner_login.status_code == 200
            owner_hdrs = {"Authorization": f"Bearer {owner_login.json()['access_token']}"}

            child_res = await cli.post(
                "/api/v1/users",
                headers=owner_hdrs,
                json={
                    "username": "kid",
                    "display_name": "Kid",
                    "password": "kid-password-123",
                    "role": "child",
                },
            )
            assert child_res.status_code == 201
            child_id = child_res.json()["id"]

            child_login = await cli.post(
                "/api/v1/auth/login",
                json={"username": "kid", "password": "kid-password-123"},
            )
            assert child_login.status_code == 200
            child_hdrs = {"Authorization": f"Bearer {child_login.json()['access_token']}"}

            graph = app.state.graph_minion._graph
            markdown = app.state.memory_synthesizer._markdown
            # Seed adult-scoped entity, fact, and document
            await graph.upsert_entity(
                entity_type="Project",
                canonical_name="Adult Finance Plan",
                scope="user",
                owner_id="usr_primary",
                entity_id="adult_finance_plan",
            )
            fact_resp = await cli.post(
                "/api/v1/memory/facts",
                headers=owner_hdrs,
                json={
                    "subject_id": "adult_finance_plan",
                    "predicate": "HAS_ATTRIBUTE",
                    "statement": "Adult brokerage allocation is 60/40",
                    "scope": "user",
                    "owner_id": "usr_primary",
                },
            )
            assert fact_resp.status_code == 200, fact_resp.text
            fact_id = fact_resp.json()["fact_id"]

            doc_resp = await cli.put(
                "/api/v1/memory/documents/doc_adult_01",
                headers=owner_hdrs,
                json={
                    "rel_path": "notes/adult-secret.md",
                    "title": "Adult Secret",
                    "scope": "user",
                    "owner_id": "usr_primary",
                    "body": "Private adult note body",
                },
            )
            assert doc_resp.status_code == 200, doc_resp.text

            # 1. Child tries to delete adult fact by spoofing scope=global&owner_id=system
            del_fact = await cli.delete(
                f"/api/v1/memory/records/{fact_id}",
                headers=child_hdrs,
                params={"target_kind": "fact", "scope": "global", "owner_id": "system"},
            )
            assert del_fact.status_code == 403
            assert graph.get_fact_scope(fact_id) == ("user", "usr_primary")

            # 2. Child tries to delete adult entity by spoofing scope=global&owner_id=system
            del_ent = await cli.delete(
                "/api/v1/memory/records/adult_finance_plan",
                headers=child_hdrs,
                params={"target_kind": "entity", "scope": "global", "owner_id": "system"},
            )
            assert del_ent.status_code == 403
            assert graph.get_entity_scope("adult_finance_plan") == ("user", "usr_primary")

            # 3. Child tries to delete adult doc by spoofing scope=global&owner_id=system
            del_doc = await cli.delete(
                "/api/v1/memory/records/doc_adult_01",
                headers=child_hdrs,
                params={
                    "target_kind": "document",
                    "rel_path": "notes/adult-secret.md",
                    "scope": "global",
                    "owner_id": "system",
                },
            )
            assert del_doc.status_code == 403

            # 3b. Child tries to delete adult doc WITHOUT rel_path (vector-only bypass attempt)
            del_doc_no_path = await cli.delete(
                "/api/v1/memory/records/doc_adult_01",
                headers=child_hdrs,
                params={"target_kind": "document", "scope": "global", "owner_id": "system"},
            )
            assert del_doc_no_path.status_code == 403

            # 3c. Child creates own doc then tries target_id/rel_path mismatch spoofing
            own_doc = await cli.put(
                "/api/v1/memory/documents/doc_kid_01",
                headers=child_hdrs,
                json={
                    "rel_path": "notes/kid-own.md",
                    "title": "Kid Note",
                    "scope": "user",
                    "owner_id": child_id,
                    "body": "My homework",
                },
            )
            assert own_doc.status_code == 200
            mismatch_del = await cli.delete(
                "/api/v1/memory/records/doc_adult_01",
                headers=child_hdrs,
                params={
                    "target_kind": "document",
                    "rel_path": "notes/kid-own.md",
                    "scope": "user",
                    "owner_id": child_id,
                },
            )
            assert mismatch_del.status_code == 403

            # 4. Child tries to overwrite adult doc at same rel_path using child scope
            overwrite_doc = await cli.put(
                "/api/v1/memory/documents/doc_spoof",
                headers=child_hdrs,
                json={
                    "rel_path": "notes/adult-secret.md",
                    "title": "Hijacked",
                    "scope": "user",
                    "owner_id": child_id,
                    "body": "Overwritten by child",
                },
            )
            assert overwrite_doc.status_code == 403
            still_intact = markdown.read_document("notes/adult-secret.md")
            assert still_intact.body == "Private adult note body"

            # 5. Missing document returns 404 (not 500)
            missing = await cli.get(
                "/api/v1/memory/documents/notes/does-not-exist.md",
                headers=owner_hdrs,
            )
            assert missing.status_code == 404


async def test_mv_s1_specialist_blocked_from_internal_memory_routes(tmp_path: Path) -> None:
    """Specialist bots are rejected (403) on /internal/memory/* and /internal/minions/graph/extract."""
    cfg = Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        backup_dir=tmp_path / "backups",
        auth_username="owner",
        auth_password=SecretStr("owner-secret-pass-42"),
    )
    app = create_hub_app(cfg)

    async with app.router.lifespan_context(app):
        app.state.hub.register_worker(
            agent_id="gmail-work",
            role="specialist",
            base_url="http://127.0.0.1:8198",
            worker_bearer_token="w-gmail",
            hub_token="hub-gmail-tok",
        )
        app.state.hub.register_worker(
            agent_id="memory-agent",
            role="specialist",
            base_url="http://127.0.0.1:8199",
            worker_bearer_token="w-mem",
            hub_token="hub-mem-tok",
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost:8000"
        ) as cli:
            spec_hdrs = {"Authorization": "Bearer hub-gmail-tok"}
            for path, payload in [
                ("/internal/memory/search", {"query": "test"}),
                (
                    "/internal/memory/facts",
                    {"subject": "Owner", "predicate": "PREFERS", "statement": "Tea"},
                ),
                (
                    "/internal/memory/notes",
                    {"rel_path": "notes/x.md", "title": "X", "body": "Hi"},
                ),
                ("/internal/memory/forget", {"fact_id": "fct_01"}),
                ("/internal/memory/synthesize", {"topic": "summary"}),
                ("/internal/minions/graph/extract", {"text": "Owner likes tea"}),
            ]:
                resp = await cli.post(path, headers=spec_hdrs, json=payload)
                assert resp.status_code == 403, f"Expected 403 for specialist on {path}, got {resp.status_code}"

            # Legitimate memory-agent succeeds on search and is scrubbed on notes
            mem_hdrs = {"Authorization": "Bearer hub-mem-tok"}
            ok_search = await cli.post(
                "/internal/memory/search", headers=mem_hdrs, json={"query": "test"}
            )
            assert ok_search.status_code == 200

            secret_note = await cli.post(
                "/internal/memory/notes",
                headers=mem_hdrs,
                json={
                    "rel_path": "notes/leak.md",
                    "title": "API key",
                    "body": "sk-proj-1234567890abcdefghijklmnopqrstuvwxyz1234",
                },
            )
            assert secret_note.status_code == 200
            assert secret_note.json()["status"] == "blocked_secret"


async def test_mv_s6_graph_minion_child_isolation(tmp_path: Path) -> None:
    """GraphMinionService never exposes adult/owner entity index to child turns."""
    cfg = Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        backup_dir=tmp_path / "backups",
        auth_username="owner",
        auth_password=SecretStr("owner-secret-pass-42"),
    )
    app = create_hub_app(cfg)

    captured_inputs: list[str] = []

    async def _spy_extractor(_system_prompt: str, prompt_text: str) -> GraphExtractionBatch:
        captured_inputs.append(prompt_text)
        return GraphExtractionBatch(entities=[], facts=[])

    async with app.router.lifespan_context(app):
        await app.state.graph_minion._graph.upsert_entity(
            entity_type="Project",
            canonical_name="Adult Mortgage Refinance",
            scope="user",
            owner_id="usr_primary",
            entity_id="adult_mortgage_refinance",
        )
        app.state.graph_minion._extractor_fn = _spy_extractor
        res: dict[str, Any] = await app.state.graph_minion.extract_and_persist(
            caller_agent_id="master",
            text="I heard someone mention Adult Mortgage Refinance today",
            user_id="usr_kid_1",
            display_name="Kid",
            user_role="child",
        )
        assert res["ok"] is True
        assert len(captured_inputs) == 1
        assert "adult_mortgage_refinance" not in captured_inputs[0]
        assert "Existing Entities:" not in captured_inputs[0]
