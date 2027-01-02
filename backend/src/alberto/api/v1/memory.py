"""Owner /api/v1/memory/* routes proxied by Mesh Hub to the first-class Memory Agent."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from alberto.agents.bots.memory import (
    CallerScopeToken,
    DeepKnowledgeSynthesizer,
    GraphRepository,
    MarkdownManager,
    MemoryAccessDeniedError,
    MemoryAPI,
    OmlxRerankerProvider,
    OptimisticConcurrencyError,
    PathTraversalError,
    QueryIntent,
    RetrievalEngine,
    SecretBlockedError,
    VectorRepository,
    scope_token_for_user,
)
from alberto.api.v1.auth import make_require_owner, make_require_user
from alberto.core.ids import new_ulid
from alberto.harvest.schemas import get_entity_property_schemas, normalize_entity_properties
from alberto.hub.auth import AuthService
from alberto.hub.visibility import session_user
from alberto.models.api.auth import ClientSessionInfo
from alberto.models.api.harvest import ReleaseLockRequest


class EntityPropertiesUpdateRequest(BaseModel):
    properties: dict[str, Any] = Field(default_factory=dict)
    summary: str | None = None


class FactUpsertRequest(BaseModel):
    subject_id: str
    predicate: str
    statement: str
    scope: str = "global"
    owner_id: str = "system"
    object_id: str = ""
    value_json: str = ""
    source_tier: int = Field(default=1, ge=1, le=7)
    confidence: float = Field(default=0.95, ge=0.0, le=1.0)


class MarkdownPutRequest(BaseModel):
    rel_path: str
    title: str
    scope: str = "global"
    owner_id: str = "system"
    body: str
    tags: list[str] = Field(default_factory=list)
    if_match_hash: str | None = None


class EmbeddingConfigUpdateRequest(BaseModel):
    base_url: str | None = None
    model_name: str = Field(..., min_length=1, max_length=120)
    dimensions: int = Field(default=1024, ge=64, le=8192)


class RerankerConfigUpdateRequest(BaseModel):
    enabled: bool | None = None
    base_url: str | None = None
    model_name: str | None = Field(default=None, min_length=1, max_length=160)
    top_k: int | None = Field(default=None, ge=1, le=50)


class DeepSynthesisRequest(BaseModel):
    topic: str = Field(..., min_length=1, max_length=4000)
    scopes: list[str] | None = None
    include_historical: bool = True
    max_tokens_per_query: int = Field(default=2000, ge=400, le=8000)
    save_note: bool = False
    save_rel_path: str | None = None
    save_scope: str = "global"
    save_owner_id: str = "system"
    timeout_sec: float = Field(default=120.0, ge=5.0, le=300.0)


def create_memory_v1_router(
    *,
    auth: AuthService,
    memory_api: MemoryAPI,
    graph: GraphRepository,
    markdown: MarkdownManager,
    vector: VectorRepository,
    retrieval: RetrievalEngine,
    synthesizer: DeepKnowledgeSynthesizer | None = None,
    reranker: OmlxRerankerProvider | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api/v1/memory", tags=["memory"])
    require_owner = make_require_owner(auth)
    require_user = make_require_user(auth)

    async def _user_token(
        session: ClientSessionInfo, scopes: list[str] | None = None
    ) -> CallerScopeToken:
        user = session_user(session)
        all_uids = (
            [u.id for u in await auth.list_users()]
            if user.role in ("owner", "adult")
            else [user.id]
        )
        return scope_token_for_user(
            user.id,
            role=user.role,
            caller_agent_id=f"user:{user.id}",
            all_user_ids=all_uids,
            requested_scopes=scopes,
        )

    @router.get("/search")
    async def search_memory(
        q: str,
        scope: str | None = None,
        intent: QueryIntent | None = None,
        include_historical: bool = False,
        max_tokens: int = 1800,
        rerank: bool | None = None,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        scopes = [s.strip() for s in (scope or "").split(",") if s.strip()]
        token = await _user_token(session, scopes or None)
        return await retrieval.retrieve(
            token,
            query=q,
            intent=intent,
            include_historical=include_historical,
            max_tokens=max_tokens,
            rerank=rerank,
        )

    @router.get("/vectors")
    async def get_vectors_overview(
        limit: int = 100,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        return vector.get_vector_overview(limit=max(1, min(limit, 500)))

    @router.put("/embeddings/config")
    async def update_embedding_config(
        body: EmbeddingConfigUpdateRequest,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        embedder = getattr(vector, "_embedder", None)
        if embedder is not None and hasattr(embedder, "configure"):
            embedder.configure(
                base_url=body.base_url,
                model=body.model_name,
                dimensions=body.dimensions,
            )
        return vector.get_vector_overview(limit=1)

    @router.get("/reranker/config")
    async def get_reranker_config(
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        if reranker is None:
            return {"enabled": False, "base_url": "", "model_name": "", "top_k": 20}
        return reranker.config_summary()

    @router.put("/reranker/config")
    async def update_reranker_config(
        body: RerankerConfigUpdateRequest,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        if reranker is None:
            raise HTTPException(status_code=503, detail="Memory reranker unavailable")
        reranker.configure(
            enabled=body.enabled,
            base_url=body.base_url,
            model=body.model_name,
            top_k=body.top_k,
        )
        return reranker.config_summary()

    @router.get("/graph")
    async def get_knowledge_graph(
        as_of: str | None = None,
        entity_id: str | None = None,
        scope: str | None = None,
        include_historical: bool = True,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        req_scopes = [s.strip() for s in (scope or "").split(",") if s.strip()]
        token = await _user_token(session, req_scopes or None)
        return graph.get_graph_snapshot(
            authorized_scope_keys=set(token.authorized_scope_keys),
            as_of=as_of,
            entity_id=entity_id,
            include_historical=include_historical,
        )

    @router.get("/schemas")
    async def get_entity_schemas(
        _session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        return {"schemas": get_entity_property_schemas()}

    @router.get("/entities/{entity_id}")
    async def get_entity(
        entity_id: str,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        token = await _user_token(session)
        detail = graph.get_entity_detail(
            entity_id,
            authorized_scope_keys=set(token.authorized_scope_keys),
        )
        if detail is None:
            raise HTTPException(status_code=404, detail=f"Entity '{entity_id}' not found")
        return detail

    @router.patch("/entities/{entity_id}/properties")
    async def update_entity_properties(
        entity_id: str,
        body: EntityPropertiesUpdateRequest,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        token = await _user_token(session)
        detail = graph.get_entity_detail(
            entity_id,
            authorized_scope_keys=set(token.authorized_scope_keys),
        )
        if detail is None:
            raise HTTPException(status_code=404, detail=f"Entity '{entity_id}' not found")
        etype = str(detail["entity_type"])
        clean_props = normalize_entity_properties(etype, body.properties)
        await graph.upsert_entity(
            entity_type=etype,
            canonical_name=str(detail["canonical_name"]),
            scope=str(detail["scope"]),
            owner_id=str(detail["owner_id"]),
            entity_id=entity_id,
            summary=body.summary if body.summary is not None else detail.get("summary"),
            properties=clean_props,
            origin="user",
            source=f"user:{session_user(session).id}",
        )
        updated = graph.get_entity_detail(
            entity_id,
            authorized_scope_keys=set(token.authorized_scope_keys),
        )
        eff = updated or detail
        from alberto.harvest.recall_format import format_entity_vector_card

        merged_props = graph.get_entity_card_info(entity_id)
        if merged_props is not None:
            card_text = format_entity_vector_card(
                entity_type=etype,
                canonical_name=str(eff["canonical_name"]),
                summary=str(eff.get("summary") or ""),
                properties=merged_props.get("properties") or {},
            )
            await vector.upsert(
                vec_id=f"vec_{entity_id}",
                source_id=entity_id,
                source_kind="entity",
                scope_key=f"{eff['scope']}:{eff['owner_id']}",
                document_text=card_text,
                metadata={
                    "entity_id": entity_id,
                    "entity_type": etype,
                    "source_tier": 1,
                    "source_type": "user",
                },
            )
        return eff

    @router.post("/locks/release")
    async def release_memory_lock(
        body: ReleaseLockRequest,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        viewer = session_user(session)
        if viewer.role not in ("owner", "adult"):
            raise HTTPException(
                status_code=403, detail="Lock release requires adult/owner role"
            )
        released = graph.release_lock(
            target_type=body.target_type,
            target_id=body.target_id,
            field=body.field,
        )
        if not released:
            raise HTTPException(status_code=404, detail="Target entity/fact not found")
        return {"ok": True, "released": True}

    @router.post("/facts")
    async def upsert_fact(
        body: FactUpsertRequest,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        full_token = await _user_token(session)
        token = await _user_token(session, [f"{body.scope}:{body.owner_id}"])
        # Block attaching facts onto existing entities outside caller's authorized scopes
        for ref_eid in (body.subject_id, body.object_id):
            if ref_eid:
                ref_scope = graph.get_entity_scope(ref_eid)
                if (
                    ref_scope is not None
                    and f"{ref_scope[0]}:{ref_scope[1]}" not in full_token.authorized_scope_keys
                ):
                    raise HTTPException(
                        status_code=403,
                        detail=f"Entity '{ref_eid}' is outside authorized scope",
                    )
        try:
            res = await memory_api.update_memory_fact(
                token,
                subject_id=body.subject_id,
                predicate=body.predicate,
                statement=body.statement,
                scope=body.scope,
                owner_id=body.owner_id,
                object_id=body.object_id,
                value_json=body.value_json,
                source_tier=body.source_tier,
                confidence=body.confidence,
            )
        except SecretBlockedError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except (MemoryAccessDeniedError, ValueError) as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        return {
            "fact_id": res.fact_id,
            "status": res.status,
            "superseded_ids": list(res.superseded_ids),
            "conflict_ids": list(res.conflict_ids),
        }

    def _can_access_doc(session: ClientSessionInfo, token: CallerScopeToken, scope: str, owner_id: str) -> bool:
        if scope == "agent_private":
            return session_user(session).role in ("owner", "adult")
        return f"{scope}:{owner_id}" in token.authorized_scope_keys

    @router.get("/documents")
    async def list_documents(
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        token = await _user_token(session)
        docs = [
            d
            for d in markdown.list_documents()
            if _can_access_doc(session, token, d.scope, d.owner_id)
        ]
        return {
            "items": [
                {
                    "doc_id": d.doc_id,
                    "rel_path": d.rel_path,
                    "title": d.title,
                    "scope": d.scope,
                    "owner_id": d.owner_id,
                    "content_hash": d.content_hash,
                }
                for d in docs
            ]
        }

    @router.get("/documents/{rel_path:path}")
    async def get_document(
        rel_path: str,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        try:
            doc = markdown.read_document(rel_path)
        except PathTraversalError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"Document '{rel_path}' not found") from exc
        if doc is None:
            raise HTTPException(status_code=404, detail=f"Document '{rel_path}' not found")
        token = await _user_token(session)
        if not _can_access_doc(session, token, doc.scope, doc.owner_id):
            raise HTTPException(status_code=403, detail="Document scope forbidden for user")
        return {
            "doc_id": doc.doc_id,
            "rel_path": doc.rel_path,
            "title": doc.title,
            "scope": doc.scope,
            "owner_id": doc.owner_id,
            "body": doc.body,
            "tags": list(doc.frontmatter.get("tags") or []),
            "content_hash": doc.content_hash,
        }

    @router.put("/documents/{doc_id}")
    async def put_document(
        doc_id: str,
        body: MarkdownPutRequest,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        token = await _user_token(session)
        if not _can_access_doc(session, token, body.scope, body.owner_id):
            raise HTTPException(status_code=403, detail="Document scope forbidden for user")
        # Prevent cross-scope overwrite of an existing document at rel_path
        try:
            existing_doc = markdown.read_document(body.rel_path)
        except FileNotFoundError:
            existing_doc = None
        except PathTraversalError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if existing_doc is not None and not _can_access_doc(
            session, token, existing_doc.scope, existing_doc.owner_id
        ):
            raise HTTPException(
                status_code=403,
                detail="Cannot overwrite document outside authorized scope",
            )
        try:
            doc = markdown.write_document(
                rel_path=body.rel_path,
                title=body.title,
                scope=body.scope,
                owner_id=body.owner_id,
                body=body.body,
                doc_id=doc_id or new_ulid("doc"),
                tags=body.tags,
                if_match_hash=body.if_match_hash,
            )
        except PathTraversalError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except OptimisticConcurrencyError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        await vector.delete_by_source_id(doc.doc_id)
        from alberto.agents.bots.memory.markdown import split_markdown_sections

        sections = split_markdown_sections(doc.body, default_heading=doc.title)
        for sec in sections:
            await vector.upsert(
                vec_id=f"vec_{doc.doc_id}_{sec.anchor}",
                source_id=doc.doc_id,
                source_kind="markdown",
                scope_key=f"{doc.scope}:{doc.owner_id}",
                document_text=f"{doc.title} — {sec.heading}\n{sec.text}",
                metadata={"rel_path": doc.rel_path, "heading": sec.heading, "source_tier": 1},
            )
        return {
            "doc_id": doc.doc_id,
            "rel_path": doc.rel_path,
            "content_hash": doc.content_hash,
        }

    @router.delete("/records/{target_id}")
    async def delete_record(
        target_id: str,
        target_kind: Literal["fact", "entity", "document"] = "fact",
        scope: str | None = None,
        owner_id: str | None = None,
        rel_path: str | None = None,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        eff_scope = scope or "global"
        eff_owner = owner_id or "system"
        # Always authorize against the stored record's real (scope, owner_id), never client params
        if target_kind == "fact":
            found_scope = graph.get_fact_scope(target_id)
            if found_scope is not None:
                eff_scope, eff_owner = found_scope
        elif target_kind == "entity":
            found_scope = graph.get_entity_scope(target_id)
            if found_scope is not None:
                eff_scope, eff_owner = found_scope
        elif target_kind == "document":
            existing_doc = None
            doc_by_id = next(
                (d for d in markdown.list_documents() if d.doc_id == target_id),
                None,
            )
            if rel_path:
                try:
                    existing_doc = markdown.read_document(rel_path)
                except FileNotFoundError:
                    existing_doc = None
                except PathTraversalError as exc:
                    raise HTTPException(status_code=400, detail=str(exc)) from exc
            else:
                existing_doc = doc_by_id
            # Block target_id/rel_path mismatch spoofing (e.g. adult target_id + child rel_path)
            if (
                doc_by_id is not None
                and existing_doc is not None
                and doc_by_id.doc_id != existing_doc.doc_id
            ):
                raise HTTPException(
                    status_code=403,
                    detail="Document ID does not match target rel_path",
                )
            resolved_doc = doc_by_id or existing_doc
            if resolved_doc is not None:
                eff_scope, eff_owner = resolved_doc.scope, resolved_doc.owner_id
                rel_path = rel_path or resolved_doc.rel_path

        base_token = await _user_token(session)
        if target_kind == "document":
            if not _can_access_doc(session, base_token, eff_scope, eff_owner):
                raise HTTPException(status_code=403, detail="Document scope forbidden for user")
            if eff_scope == "agent_private":
                token = CallerScopeToken(
                    caller_role=base_token.caller_role,
                    caller_agent_id=base_token.caller_agent_id,
                    authorized_scope_keys=base_token.authorized_scope_keys
                    | {f"{eff_scope}:{eff_owner}"},
                    include_restricted=base_token.include_restricted,
                )
            else:
                token = base_token
        else:
            if f"{eff_scope}:{eff_owner}" not in base_token.authorized_scope_keys:
                raise HTTPException(
                    status_code=403,
                    detail=f"Scope '{eff_scope}:{eff_owner}' forbidden for user",
                )
            token = base_token

        try:
            return await memory_api.delete_memory(
                token,
                target_id=target_id,
                target_kind=target_kind,
                scope=eff_scope,
                owner_id=eff_owner,
                rel_path=rel_path,
            )
        except PathTraversalError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except MemoryAccessDeniedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    @router.post("/synthesize")
    async def synthesize_knowledge(
        body: DeepSynthesisRequest,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        if synthesizer is None:
            raise HTTPException(status_code=503, detail="Deep knowledge synthesis unavailable")
        token = await _user_token(session, body.scopes)
        try:
            res = await synthesizer.synthesize(
                token,
                topic=body.topic,
                include_historical=body.include_historical,
                max_tokens_per_query=body.max_tokens_per_query,
                save_note=body.save_note,
                save_rel_path=body.save_rel_path,
                save_scope=body.save_scope,
                save_owner_id=body.save_owner_id,
                timeout_sec=body.timeout_sec,
            )
        except TimeoutError as exc:
            raise HTTPException(status_code=504, detail="Deep synthesis timed out") from exc
        except SecretBlockedError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except PathTraversalError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except MemoryAccessDeniedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return res.to_dict()

    @router.post("/admin/rebuild-vectors")
    async def rebuild_vectors(
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        all_scopes = {"global:system", "household:adults", "user:usr_primary"}
        for u in await auth.list_users():
            all_scopes.add(f"user:{u.id}")
        facts = graph.query_facts(
            authorized_scope_keys=all_scopes,
            include_historical=False,
            include_restricted=True,
            limit=2000,
        )
        records = [
            {
                "vec_id": f"vec_{f['id']}",
                "source_id": str(f["id"]),
                "source_kind": "fact",
                "scope_key": f"{f['scope']}:{f['owner_id']}",
                "document_text": str(f["statement"]),
                "status": str(f["status"]),
                "metadata": {
                    "source_tier": int(f["source_tier"]),
                    "confidence": float(f["confidence"]),
                },
            }
            for f in facts
        ]
        new_col = await vector.rebuild_blue_green(records)
        return {"rebuilt": True, "collection_name": new_col, "vector_count": len(records)}

    return router
