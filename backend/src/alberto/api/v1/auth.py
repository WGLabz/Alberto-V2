"""Household /api/v1/auth & /api/v1/users endpoints."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Request

from alberto.core.ids import new_ulid
from alberto.core.logging import get_logger
from alberto.hub.auth import AuthError, AuthService
from alberto.models.api.auth import (
    AuthTokenResponse,
    ClientSessionInfo,
    LoginRequest,
    PasswordChangeRequest,
    QrPairClaimRequest,
    QrPairCreateRequest,
    QrPairCreateResponse,
    RefreshRequest,
    UserCreateRequest,
    UserInfo,
    UserPersonalityPutRequest,
    UserProfileUpdateRequest,
    UserRelationshipCreateRequest,
    UserRole,
    UserUpdateRequest,
    WsTicketResponse,
)

logger = get_logger(__name__)

_RELATION_PHRASES: dict[str, tuple[str, str | None]] = {
    "parent_of": ("is the parent of", "child_of"),
    "child_of": ("is the child of", "parent_of"),
    "spouse_of": ("is the spouse of", "spouse_of"),
    "partner_of": ("is the partner of", "partner_of"),
    "sibling_of": ("is the sibling of", "sibling_of"),
    "guardian_of": ("is the guardian of", "ward_of"),
    "ward_of": ("is the ward of", "guardian_of"),
}


async def sync_user_profile_to_graph(
    auth: AuthService,
    memory_api: Any,
    graph: Any,
    user: UserInfo,
) -> None:
    """Idempotently mirror a household user's Person entity and profile attributes into Graph."""
    if memory_api is None or graph is None:
        return
    try:
        from alberto.agents.bots.memory.ops_db import ensure_predicate_registered
        from alberto.agents.bots.memory.scopes import normalize_entity_id, scope_token_for_user

        eid = normalize_entity_id(
            "me", speaker_user_id=user.id, speaker_display_name=user.display_name
        )
        profile_props = {
            k: v
            for k, v in {
                "role": user.role.strip(),
                "email": user.email.strip(),
                "birthday": user.dob.strip(),
                "family_role": user.relationship_label.strip(),
            }.items()
            if v
        }
        await graph.upsert_entity(
            entity_type="Person",
            canonical_name=user.display_name,
            scope="user",
            owner_id=user.id,
            entity_id=eid,
            properties=profile_props or None,
        )
        tok = scope_token_for_user(
            user.id, role="owner", caller_agent_id="master", all_user_ids=[user.id]
        )
        attr_specs: list[tuple[str, str, str]] = [
            (
                "HAS_HOUSEHOLD_ROLE",
                user.role.strip(),
                f"{user.display_name} has household role: {user.role.strip()}.",
            ),
            (
                "HAS_FAMILY_ROLE",
                user.relationship_label.strip(),
                f"{user.display_name} is the {user.relationship_label.strip()} in the household.",
            ),
            (
                "HAS_BIRTHDAY",
                user.dob.strip(),
                f"{user.display_name}'s date of birth is {user.dob.strip()}.",
            ),
            (
                "HAS_EMAIL",
                user.email.strip(),
                f"{user.display_name}'s email address is {user.email.strip()}.",
            ),
            (
                "WORKS_OR_STUDIES_AT",
                user.school_or_work.strip(),
                f"{user.display_name}'s school or workplace is {user.school_or_work.strip()}.",
            ),
            (
                "PROFILE_NOTE",
                user.notes.strip(),
                f"{user.display_name}: {user.notes.strip()}",
            ),
        ]
        for raw_pred, val, stmt in attr_specs:
            norm_pred = await ensure_predicate_registered(
                auth._settings, raw_pred, cardinality_mode="single_active"
            )
            if val:
                await memory_api.update_memory_fact(
                    tok,
                    subject_id=eid,
                    predicate=norm_pred,
                    statement=stmt,
                    value_json=val,
                    scope="user",
                    owner_id=user.id,
                    source_tier=1,
                    confidence=1.0,
                )
            else:
                graph.retract_matching_facts(
                    subject_id=eid,
                    predicate=norm_pred,
                    scope="user",
                    owner_id=user.id,
                )
    except Exception as exc:  # noqa: BLE001
        logger.warning("user_profile_graph_sync_failed", user_id=user.id, error=str(exc))


async def sync_user_relationship_to_graph(
    auth: AuthService,
    memory_api: Any,
    graph: Any,
    u1: UserInfo,
    u2: UserInfo,
    relation_type: str,
) -> None:
    """Mirror a household relationship (and its inverse when known) into the Knowledge Graph."""
    if memory_api is None or graph is None:
        return
    try:
        from alberto.agents.bots.memory.ops_db import ensure_predicate_registered
        from alberto.agents.bots.memory.scopes import normalize_entity_id, scope_token_for_user

        eid1 = normalize_entity_id(
            "me", speaker_user_id=u1.id, speaker_display_name=u1.display_name
        )
        eid2 = normalize_entity_id(
            "me", speaker_user_id=u2.id, speaker_display_name=u2.display_name
        )
        await graph.upsert_entity(
            entity_type="Person",
            canonical_name=u1.display_name,
            scope="user",
            owner_id=u1.id,
            entity_id=eid1,
        )
        await graph.upsert_entity(
            entity_type="Person",
            canonical_name=u2.display_name,
            scope="user",
            owner_id=u2.id,
            entity_id=eid2,
        )
        rel_key = relation_type.strip().lower()
        phrase, inverse_rel = _RELATION_PHRASES.get(
            rel_key, (f"is {rel_key.replace('_', ' ')}", None)
        )
        norm_pred = await ensure_predicate_registered(auth._settings, rel_key.upper())
        tok = scope_token_for_user(
            u1.id, role="owner", caller_agent_id="master", all_user_ids=[u1.id, u2.id]
        )
        await memory_api.update_memory_fact(
            tok,
            subject_id=eid1,
            object_id=eid2,
            predicate=norm_pred,
            statement=f"{u1.display_name} {phrase} {u2.display_name}.",
            scope="user",
            owner_id=u1.id,
            source_tier=1,
            confidence=1.0,
        )
        if inverse_rel:
            inv_phrase, _ = _RELATION_PHRASES.get(
                inverse_rel, (f"is {inverse_rel.replace('_', ' ')}", None)
            )
            inv_pred = await ensure_predicate_registered(auth._settings, inverse_rel.upper())
            await memory_api.update_memory_fact(
                tok,
                subject_id=eid2,
                object_id=eid1,
                predicate=inv_pred,
                statement=f"{u2.display_name} {inv_phrase} {u1.display_name}.",
                scope="user",
                owner_id=u2.id,
                source_tier=1,
                confidence=1.0,
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "user_relationship_graph_sync_failed",
            user_id=u1.id,
            related_user_id=u2.id,
            error=str(exc),
        )


async def retract_user_relationship_from_graph(
    auth: AuthService,
    graph: Any,
    u1: UserInfo,
    u2: UserInfo,
    relation_type: str,
) -> None:
    """Retract mirrored Graph facts when a household relationship is removed."""
    if graph is None:
        return
    try:
        from alberto.agents.bots.memory.ops_db import ensure_predicate_registered
        from alberto.agents.bots.memory.scopes import normalize_entity_id

        eid1 = normalize_entity_id(
            "me", speaker_user_id=u1.id, speaker_display_name=u1.display_name
        )
        eid2 = normalize_entity_id(
            "me", speaker_user_id=u2.id, speaker_display_name=u2.display_name
        )
        rel_key = relation_type.strip().lower()
        _, inverse_rel = _RELATION_PHRASES.get(rel_key, ("", None))
        norm_pred = await ensure_predicate_registered(auth._settings, rel_key.upper())
        graph.retract_matching_facts(
            subject_id=eid1,
            predicate=norm_pred,
            scope="user",
            owner_id=u1.id,
            object_id=eid2,
        )
        if inverse_rel:
            inv_pred = await ensure_predicate_registered(auth._settings, inverse_rel.upper())
            graph.retract_matching_facts(
                subject_id=eid2,
                predicate=inv_pred,
                scope="user",
                owner_id=u2.id,
                object_id=eid1,
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning("user_relationship_graph_retract_failed", error=str(exc))


async def sync_all_users_to_graph(auth: AuthService, memory_api: Any, graph: Any) -> None:
    """Idempotently backfill all active household users and relationships into Graph on startup."""
    if memory_api is None or graph is None:
        return
    try:
        users = await auth.list_users()
        users_by_id = {u.id: u for u in users if u.is_active}
        for u in users_by_id.values():
            await sync_user_profile_to_graph(auth, memory_api, graph, u)
        for u in users_by_id.values():
            for rel in u.relationships:
                other = users_by_id.get(rel.related_user_id)
                if other is not None:
                    await sync_user_relationship_to_graph(
                        auth, memory_api, graph, u, other, rel.relation_type
                    )
    except Exception as exc:  # noqa: BLE001
        logger.warning("startup_users_graph_sync_failed", error=str(exc))


def _auth_http_error(exc: AuthError, status_code: int | None = None) -> HTTPException:
    return HTTPException(
        status_code=status_code or exc.status_code or 401,
        detail={
            "error": {
                "code": exc.code,
                "message": exc.message,
                "retryable": False,
                "request_id": new_ulid("req"),
            }
        },
    )


def _make_role_guard(
    auth: AuthService, *, allowed_roles: frozenset[UserRole] | None = None
) -> Callable[..., Awaitable[ClientSessionInfo]]:
    """Build a FastAPI dependency enforcing a valid Bearer token and optional role ceiling."""

    async def _require(
        authorization: str | None = Header(default=None),
    ) -> ClientSessionInfo:
        if not authorization or not authorization.startswith("Bearer "):
            raise _auth_http_error(
                AuthError("UNAUTHORIZED", "Missing Bearer access token"), status_code=401
            )
        token = authorization[7:].strip()
        try:
            session = await auth.verify_access_token(token)
        except AuthError as exc:
            raise _auth_http_error(exc, status_code=exc.status_code) from exc

        if allowed_roles is not None:
            role: UserRole = session.user.role if session.user else "owner"
            if role not in allowed_roles:
                raise _auth_http_error(
                    AuthError(
                        "FORBIDDEN",
                        f"Role '{role}' is not permitted for this action",
                        status_code=403,
                    ),
                    status_code=403,
                )
        return session

    return _require


def make_require_user(auth: AuthService) -> Callable[..., Awaitable[ClientSessionInfo]]:
    """Enforce any active authenticated household user (owner, adult, or child)."""
    return _make_role_guard(auth, allowed_roles=None)


def make_require_adult(auth: AuthService) -> Callable[..., Awaitable[ClientSessionInfo]]:
    """Enforce an active adult or owner user (blocks child accounts with 403)."""
    return _make_role_guard(auth, allowed_roles=frozenset({"owner", "adult"}))


def make_require_owner(auth: AuthService) -> Callable[..., Awaitable[ClientSessionInfo]]:
    """Enforce the primary owner account (blocks adult and child accounts with 403)."""
    return _make_role_guard(auth, allowed_roles=frozenset({"owner"}))


def create_auth_router(
    auth: AuthService,
    *,
    memory_api: Any = None,
    graph: Any = None,
) -> APIRouter:
    """Create /api/v1/auth router (login, refresh, QR pairing, sessions, ws-ticket, me)."""
    router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
    require_user = make_require_user(auth)

    @router.post("/login", response_model=AuthTokenResponse)
    async def login(body: LoginRequest, request: Request) -> AuthTokenResponse:
        client_ip = request.client.host if request.client else "unknown"
        try:
            return await auth.login(
                username=body.username,
                password=body.password,
                device_name=body.device_name,
                platform=body.platform,
                client_key=client_ip,
            )
        except AuthError as exc:
            raise _auth_http_error(exc) from exc

    @router.post("/refresh", response_model=AuthTokenResponse)
    async def refresh(body: RefreshRequest) -> AuthTokenResponse:
        try:
            return await auth.refresh(body.refresh_token)
        except AuthError as exc:
            raise _auth_http_error(exc) from exc

    @router.get("/me", response_model=UserInfo)
    async def me(
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> UserInfo:
        user = await auth.get_user(session.user_id)
        if user is None:
            raise _auth_http_error(AuthError("USER_NOT_FOUND", "User not found"), status_code=404)
        return user

    @router.patch("/me/profile", response_model=UserInfo)
    async def update_my_profile(
        body: UserProfileUpdateRequest,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> UserInfo:
        try:
            updated = await auth.update_user(
                session.user_id,
                display_name=body.display_name,
                email=body.email,
                dob=body.dob,
                relationship_label=body.relationship_label,
                school_or_work=body.school_or_work,
                notes=body.notes,
                avatar_color=body.avatar_color,
                avatar_style=body.avatar_style,
                telegram_user_id=body.telegram_user_id,
            )
        except AuthError as exc:
            raise _auth_http_error(exc) from exc
        if updated is None:
            raise _auth_http_error(AuthError("USER_NOT_FOUND", "User not found"), status_code=404)
        await sync_user_profile_to_graph(auth, memory_api, graph, updated)
        return updated

    @router.post("/me/password")
    async def change_my_password(
        body: PasswordChangeRequest,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        try:
            await auth.change_my_password(
                user_id=session.user_id,
                current_password=body.current_password,
                new_password=body.new_password,
            )
        except AuthError as exc:
            raise _auth_http_error(exc) from exc
        return {"changed": True, "sessions_revoked": True}

    @router.get("/me/personality")
    async def get_my_personality(
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        try:
            content = await auth.get_personality(session.user_id)
        except AuthError as exc:
            raise _auth_http_error(exc) from exc
        return {"user_id": session.user_id, "content": content}

    @router.put("/me/personality")
    async def put_my_personality(
        body: UserPersonalityPutRequest,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        try:
            content = await auth.save_personality(session.user_id, body.content)
        except AuthError as exc:
            raise _auth_http_error(exc) from exc
        return {"user_id": session.user_id, "content": content}

    @router.post("/pair/qr", response_model=QrPairCreateResponse)
    async def create_qr_pair(
        request: Request,
        body: QrPairCreateRequest | None = Body(default=None),  # noqa: B008
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> QrPairCreateResponse:
        actor_role = session.user.role if session.user else "owner"
        target_uid = (body.target_user_id if body else None) or session.user_id
        if target_uid != session.user_id:
            if actor_role != "owner":
                raise _auth_http_error(
                    AuthError(
                        "FORBIDDEN",
                        "Only the owner can generate QR pairing codes for another person",
                        status_code=403,
                    ),
                    status_code=403,
                )
            target_user = await auth.get_user(target_uid)
            if target_user is None or not target_user.is_active:
                raise _auth_http_error(
                    AuthError("USER_NOT_FOUND", f"User '{target_uid}' not found or inactive"),
                    status_code=404,
                )
        base_url = str(request.base_url).rstrip("/")
        return auth.create_qr_pair(base_url=base_url, target_user_id=target_uid)

    @router.post("/pair/claim", response_model=AuthTokenResponse)
    async def claim_qr_pair(body: QrPairClaimRequest, request: Request) -> AuthTokenResponse:
        client_ip = request.client.host if request.client else "unknown"
        try:
            return await auth.claim_qr_pair(
                pair_code=body.pair_code,
                device_name=body.device_name,
                platform=body.platform,
                client_key=client_ip,
            )
        except AuthError as exc:
            raise _auth_http_error(exc) from exc

    @router.get("/sessions")
    async def list_sessions(
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        items = await auth.list_sessions(viewer=session.user)
        return {"items": [s.model_dump() for s in items]}

    @router.delete("/sessions/{session_id}")
    async def revoke_session(
        session_id: str,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        try:
            revoked = await auth.revoke_session(session_id, actor=session.user)
        except AuthError as exc:
            raise _auth_http_error(exc) from exc
        if not revoked:
            raise _auth_http_error(
                AuthError("SESSION_NOT_FOUND", f"Session '{session_id}' not found"),
                status_code=404,
            )
        return {"revoked": True, "session_id": session_id}

    @router.post("/ws-ticket", response_model=WsTicketResponse)
    async def mint_ws_ticket(
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> WsTicketResponse:
        return auth.create_ws_ticket(session_id=session.id)

    return router


def create_users_router(
    auth: AuthService,
    *,
    memory_api: Any = None,
    graph: Any = None,
) -> APIRouter:
    """Create /api/v1/users router (household accounts, profiles, personality & relationships)."""
    router = APIRouter(prefix="/api/v1/users", tags=["users"])
    require_owner = make_require_owner(auth)
    require_user = make_require_user(auth)

    @router.get("/directory")
    async def household_directory(
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        users = await auth.list_users(viewer=session.user)
        return {"items": [u.model_dump() for u in users if u.is_active]}

    @router.get("")
    async def list_household_users(
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        users = await auth.list_users()
        return {"items": [u.model_dump() for u in users]}

    @router.post("", response_model=UserInfo, status_code=201)
    async def create_household_user(
        body: UserCreateRequest,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> UserInfo:
        try:
            created = await auth.create_user(
                username=body.username,
                display_name=body.display_name,
                password=body.password,
                role=body.role,
                email=body.email,
                dob=body.dob,
                relationship_label=body.relationship_label,
                school_or_work=body.school_or_work,
                notes=body.notes,
                avatar_color=body.avatar_color,
                avatar_style=body.avatar_style,
                telegram_user_id=body.telegram_user_id,
            )
        except AuthError as exc:
            raise _auth_http_error(exc) from exc
        await sync_user_profile_to_graph(auth, memory_api, graph, created)
        return created

    @router.patch("/{user_id}", response_model=UserInfo)
    async def update_household_user(
        user_id: str,
        body: UserUpdateRequest,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> UserInfo:
        try:
            updated = await auth.update_user(
                user_id,
                display_name=body.display_name,
                password=body.password,
                role=body.role,
                is_active=body.is_active,
                email=body.email,
                dob=body.dob,
                relationship_label=body.relationship_label,
                school_or_work=body.school_or_work,
                notes=body.notes,
                avatar_color=body.avatar_color,
                avatar_style=body.avatar_style,
                telegram_user_id=body.telegram_user_id,
            )
        except AuthError as exc:
            raise _auth_http_error(exc) from exc
        if updated is None:
            raise _auth_http_error(
                AuthError("USER_NOT_FOUND", f"User '{user_id}' not found"),
                status_code=404,
            )
        await sync_user_profile_to_graph(auth, memory_api, graph, updated)
        return updated

    @router.get("/{user_id}/personality")
    async def get_user_personality(
        user_id: str,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        actor_role = session.user.role if session.user else "owner"
        if actor_role == "child" and session.user_id != user_id:
            raise _auth_http_error(
                AuthError("FORBIDDEN", "Cannot view another user's personality", status_code=403),
                status_code=403,
            )
        try:
            content = await auth.get_personality(user_id)
        except AuthError as exc:
            raise _auth_http_error(exc) from exc
        return {"user_id": user_id, "content": content}

    @router.put("/{user_id}/personality")
    async def put_user_personality(
        user_id: str,
        body: UserPersonalityPutRequest,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        actor_role = session.user.role if session.user else "owner"
        if actor_role != "owner" and session.user_id != user_id:
            raise _auth_http_error(
                AuthError("FORBIDDEN", "Only owner or self can edit personality", status_code=403),
                status_code=403,
            )
        try:
            content = await auth.save_personality(user_id, body.content)
        except AuthError as exc:
            raise _auth_http_error(exc) from exc
        return {"user_id": user_id, "content": content}

    @router.post("/{user_id}/relationships", status_code=201)
    async def add_user_relationship(
        user_id: str,
        body: UserRelationshipCreateRequest,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        actor_role = session.user.role if session.user else "owner"
        if actor_role != "owner" and (actor_role == "child" or session.user_id != user_id):
            raise _auth_http_error(
                AuthError("FORBIDDEN", "Not permitted to edit relationships", status_code=403),
                status_code=403,
            )
        try:
            rel = await auth.add_relationship(
                user_id=user_id,
                related_user_id=body.related_user_id,
                relation_type=body.relation_type,
            )
        except AuthError as exc:
            raise _auth_http_error(exc) from exc

        if memory_api is not None and graph is not None:
            u1 = await auth.get_user(user_id)
            u2 = await auth.get_user(body.related_user_id)
            if u1 is not None and u2 is not None:
                await sync_user_relationship_to_graph(
                    auth, memory_api, graph, u1, u2, body.relation_type
                )
        return rel.model_dump()

    @router.delete("/{user_id}/relationships/{rel_id}")
    async def delete_user_relationship(
        user_id: str,
        rel_id: str,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        actor_role = session.user.role if session.user else "owner"
        if actor_role != "owner" and (actor_role == "child" or session.user_id != user_id):
            raise _auth_http_error(
                AuthError("FORBIDDEN", "Not permitted to edit relationships", status_code=403),
                status_code=403,
            )
        u1 = await auth.get_user(user_id)
        rel_match = (
            next((r for r in u1.relationships if r.id == rel_id), None) if u1 is not None else None
        )
        deleted = await auth.remove_relationship(user_id=user_id, rel_id=rel_id)
        if not deleted:
            raise _auth_http_error(
                AuthError("RELATIONSHIP_NOT_FOUND", "Relationship not found"), status_code=404
            )
        if graph is not None and u1 is not None and rel_match is not None:
            u2 = await auth.get_user(rel_match.related_user_id)
            if u2 is not None:
                await retract_user_relationship_from_graph(
                    auth, graph, u1, u2, rel_match.relation_type
                )
        return {"deleted": True, "id": rel_id}

    @router.delete("/{user_id}")
    async def deactivate_household_user(
        user_id: str,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        try:
            ok = await auth.deactivate_user(user_id)
        except AuthError as exc:
            raise _auth_http_error(exc) from exc
        if not ok:
            raise _auth_http_error(
                AuthError("USER_NOT_FOUND", f"User '{user_id}' not found"),
                status_code=404,
            )
        return {"deactivated": True, "user_id": user_id}

    return router
