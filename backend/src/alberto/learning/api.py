"""REST API router (/api/v1/learning/*) and admin inventory summary helper."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from alberto.api.v1.auth import make_require_user
from alberto.core.config import Settings
from alberto.hub.auth import AuthService
from alberto.hub.visibility import session_user
from alberto.learning.meditate import apply_proposal_edit
from alberto.models.api.auth import ClientSessionInfo
from alberto.models.api.learning import (
    MeditateRequest,
    PatchLearningSettingsRequest,
    ResolveProposalRequest,
    RuminateRequest,
)
from alberto.stores import learning as store


def _is_adult(session: ClientSessionInfo) -> bool:
    return session_user(session).role in ("owner", "adult")


def _allowed_scopes(session: ClientSessionInfo) -> list[str]:
    """Enforce adult/child scope isolation in Python."""
    uid = session.user_id
    if _is_adult(session):
        return ["household", f"user:{uid}"]
    return [f"user:{uid}"]


async def build_learning_status_summary(
    *,
    settings: Settings,
    is_running: bool = False,
) -> dict[str, Any]:
    """Sanitized status payload for `GET /internal/admin/inventory` (zero secrets)."""
    auto_db = settings.control_db_path("automation")
    cfg = await store.get_learning_settings(auto_db)
    summary = await store.summarize_proposals(auto_db)
    return {
        "enabled": cfg.get("enabled", "true").lower() == "true",
        "is_running": is_running,
        "schedule_window": "00:30-01:00 local (idle-gated)",
        "last_learning_date": cfg.get("last_learning_date") or None,
        "last_run_at": cfg.get("last_run_at") or None,
        "last_run_summary": cfg.get("last_run_summary") or "",
        "last_error": cfg.get("last_error") or "",
        **summary,
    }


def create_learning_v1_router(
    *,
    settings: Settings,
    auth: AuthService,
    ruminate_fn: Callable[..., Awaitable[dict[str, Any]]],
    meditate_fn: Callable[..., Awaitable[dict[str, Any]]],
    is_running_fn: Callable[[], bool] = lambda: False,
) -> APIRouter:
    """Create `/api/v1/learning` router with Bearer auth and scope isolation."""
    router = APIRouter(prefix="/api/v1/learning", tags=["learning"])
    require_user = make_require_user(auth)
    auto_db = settings.control_db_path("automation")

    @router.get("/status")
    async def learning_status(
        _session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        return await build_learning_status_summary(
            settings=settings,
            is_running=is_running_fn(),
        )

    @router.patch("/settings")
    async def patch_learning_settings(
        body: PatchLearningSettingsRequest,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        if not _is_adult(session):
            raise HTTPException(status_code=403, detail="Adult role required")
        updates: dict[str, Any] = {}
        if body.enabled is not None:
            updates["enabled"] = body.enabled
        await store.set_learning_settings(auto_db, updates)
        return await build_learning_status_summary(
            settings=settings,
            is_running=is_running_fn(),
        )

    @router.get("/proposals")
    async def get_proposals(
        status: str | None = "pending",
        target_id: str | None = None,
        source: str | None = None,
        limit: int = 100,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        items = await store.list_proposals(
            auto_db,
            status=(status or None) if status != "all" else None,
            target_id=target_id or None,
            source=source or None,
            scopes=_allowed_scopes(session),
            limit=limit,
        )
        return {"items": items, "count": len(items)}

    @router.post("/ruminate")
    async def trigger_ruminate(
        body: RuminateRequest,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        if not _is_adult(session):
            raise HTTPException(status_code=403, detail="Adult role required")
        return await ruminate_fn(
            agent_id=body.agent_id,
            days=body.days,
            min_frequency=body.min_frequency,
        )

    @router.post("/meditate")
    async def trigger_meditate(
        body: MeditateRequest,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        if not _is_adult(session):
            raise HTTPException(status_code=403, detail="Adult role required")
        return await meditate_fn(
            agent_id=body.agent_id,
            include_oob=body.include_oob,
            min_evidence=body.min_evidence,
        )

    @router.post("/proposals/{proposal_id}/resolve")
    async def resolve_learning_proposal(
        proposal_id: str,
        body: ResolveProposalRequest,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        if not _is_adult(session):
            raise HTTPException(status_code=403, detail="Adult role required")
        proposal = await store.get_proposal(auto_db, proposal_id)
        if proposal is None:
            raise HTTPException(status_code=404, detail="Learning proposal not found")
        if proposal["scope"] not in _allowed_scopes(session):
            raise HTTPException(status_code=403, detail="Forbidden scope")

        if body.action == "dismiss":
            updated = await store.resolve_proposal(auto_db, proposal_id, status="dismissed")
            return {"proposal": updated, "applied": None}

        applied_info: dict[str, Any] | None = None
        new_status = "approved"
        tkind = str(proposal.get("target_kind") or "")
        has_replacement = bool(
            (body.edited_content and body.edited_content.strip())
            or str(proposal.get("proposed_diff") or "").strip()
        )
        if tkind in ("bot_prompt", "bot_skills", "bot_soul") and has_replacement:
            try:
                applied_info = apply_proposal_edit(
                    settings=settings,
                    proposal=proposal,
                    edited_content=body.edited_content,
                )
                new_status = "applied"
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        elif tkind in ("structural_gap", "memory_prune"):
            applied_info = apply_proposal_edit(
                settings=settings,
                proposal=proposal,
                edited_content=body.edited_content,
            )

        updated = await store.resolve_proposal(
            auto_db,
            proposal_id,
            status=new_status,
            proposed_diff=body.edited_content,
        )
        return {"proposal": updated, "applied": applied_info}

    return router
