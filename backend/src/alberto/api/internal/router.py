"""Internal machine-to-machine routes (/internal/*) — excluded from client /api/v1 OpenAPI."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable
from contextlib import suppress
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from alberto.agents.bots.memory import (
    CallerScopeToken,
    DeepKnowledgeSynthesizer,
    GraphRepository,
    MarkdownManager,
    MemoryAccessDeniedError,
    MemoryAPI,
    PathTraversalError,
    RetrievalEngine,
    SecretBlockedError,
    VectorRepository,
    canonical_entity_label,
    default_owner_scope_token,
    normalize_entity_id,
    scope_token_for_user,
)
from alberto.agents.bots.memory.ops_db import (
    ensure_entity_type_registered,
    ensure_predicate_registered,
)
from alberto.agents.minions import CompactionMinionService, GraphMinionService
from alberto.core.config import Settings
from alberto.events.bridge import EventBridge, verify_webhook_signature
from alberto.hub.approvals import ApprovalService
from alberto.hub.event_bus import AgentEventBus, TopicPermissionError
from alberto.hub.mesh import MeshHub, RegisteredWorker, StarTopologyViolationError
from alberto.hub.visibility import can_access_record
from alberto.provisioning.drift import (
    MaintenanceTracker,
    run_all_integrations_drift_check,
    run_integration_refresh,
)
from alberto.stores.automation import count_unread_attention
from alberto.stores.control import list_event_dlq
from alberto.stores.registry import (
    get_helper as repo_get_helper,
)
from alberto.stores.registry import list_agents as repo_list_agents
from alberto.stores.registry import (
    list_helpers as repo_list_helpers,
)
from alberto.stores.registry import (
    list_integrations as repo_list_integrations,
)
from alberto.stores.registry import (
    list_llm_endpoints as repo_list_llm_endpoints,
)


class MasterToolCallRequest(BaseModel):
    tool: Literal["discover_agents", "ask_bot"]
    arguments: dict[str, Any] = Field(default_factory=dict)
    hop_count: int = Field(default=0, ge=0)


class GraphMinionInvokeRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=16000)


class CompactionMinionTurn(BaseModel):
    role: str = Field(..., min_length=1, max_length=32)
    content: str = Field(default="")


class CompactionMinionInvokeRequest(BaseModel):
    turns: list[CompactionMinionTurn] = Field(default_factory=list)
    existing_summary: str = Field(default="")
    max_summary_chars: int = Field(default=2400, ge=200, le=8000)


class InternalMemorySearchRequest(BaseModel):
    query: str
    include_historical: bool = False
    max_tokens: int = 1200


class InternalMemoryFactRequest(BaseModel):
    subject: str
    predicate: str
    statement: str
    subject_type: str = "Person"
    object_name: str = ""
    object_type: str = "Concept"


class InternalMemoryNoteRequest(BaseModel):
    rel_path: str
    title: str
    body: str


class InternalMemoryForgetRequest(BaseModel):
    fact_id: str
    reason: str = "user_requested"


class InternalMemorySynthesizeRequest(BaseModel):
    topic: str = Field(..., min_length=1, max_length=4000)
    include_historical: bool = True
    save_note: bool = False
    save_rel_path: str | None = None
    timeout_sec: float = Field(default=120.0, ge=5.0, le=300.0)


class InternalEventPublishRequest(BaseModel):
    topic: str = Field(..., min_length=1, max_length=64)
    payload: dict[str, Any] = Field(default_factory=dict)


class InternalEventDispatchRequest(BaseModel):
    source: str = Field(..., min_length=1, max_length=64)
    payload: dict[str, Any] = Field(default_factory=dict)


class BriefingMinionPublishRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=180)
    summary: str = Field(..., min_length=1, max_length=500)
    details_md: str = ""
    severity: str = "info"
    source_type: str = "agent"
    source_name: str = ""
    owner_user_id: str | None = None
    visibility: str = "shared"
    suppress_push: bool = False


class InternalClockCreateRequest(BaseModel):
    kind: Literal["alarm", "timer", "reminder"] = "reminder"
    title: str = Field(..., min_length=1, max_length=120)
    spoken_message: str = Field(default="", max_length=1000)
    schedule_kind: Literal["once", "cron"] = "once"
    run_at: str | None = None
    delay_seconds: int | None = Field(default=None, ge=1, le=2_592_000)
    cron_expr: str | None = None
    timezone: str = "Asia/Kolkata"


class InternalClockPatchRequest(BaseModel):
    title: str | None = None
    spoken_message: str | None = None
    status: Literal["active", "paused", "completed", "cancelled"] | None = None
    run_at: str | None = None
    delay_seconds: int | None = Field(default=None, ge=1, le=2_592_000)
    cron_expr: str | None = None


class InternalApprovalCreateRequest(BaseModel):
    request_id: str = Field(..., min_length=1, max_length=128)
    thread_id: str = Field(..., min_length=1, max_length=128)
    a2a_task_id: str = Field(..., min_length=1, max_length=128)
    tool_name: str = Field(..., min_length=1, max_length=256)
    tool_args: dict[str, Any] = Field(default_factory=dict)
    manifest_version: int | None = None
    reason: str = Field(default="", max_length=500)


def create_internal_router(
    hub: MeshHub,
    *,
    settings: Settings | None = None,
    graph_minion: GraphMinionService | None = None,
    compaction_minion: CompactionMinionService | None = None,
    briefing_minion: Any | None = None,
    graph: GraphRepository | None = None,
    markdown: MarkdownManager | None = None,
    vector: VectorRepository | None = None,
    memory_api: MemoryAPI | None = None,
    retrieval: RetrievalEngine | None = None,
    synthesizer: DeepKnowledgeSynthesizer | None = None,
    event_bus: AgentEventBus | None = None,
    event_bridge: EventBridge | None = None,
    minions: dict[str, Any] | None = None,
    reranker: Any = None,
    js_runner: Any = None,
    clock_service: Any = None,
    on_clock_changed: Callable[[], None] | None = None,
    maintenance_tracker: MaintenanceTracker | None = None,
    notification_engine: Any = None,
    vault: Any = None,
    provisioning: Any = None,
    launcher: Any = None,
    approvals_svc: ApprovalService | None = None,
    harvest_status_fn: Callable[[], Any] | None = None,
    harvest_pipeline: Any = None,
    learning_status_fn: Callable[[], Any] | None = None,
    bot_notes_svc: Any = None,
) -> APIRouter:
    """Build /internal router with worker heartbeat & Master-only /internal/mcp/master."""
    router = APIRouter(prefix="/internal", include_in_schema=False)

    def _require_worker(authorization: str | None = Header(default=None)) -> RegisteredWorker:
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(status_code=401, detail="Missing worker hub token")
        token = authorization[7:]
        reg = hub.verify_hub_token(token)
        if reg is None:
            raise HTTPException(status_code=401, detail="Invalid worker hub token")
        return reg

    def _require_master(
        worker: RegisteredWorker = Depends(_require_worker),  # noqa: B008
    ) -> RegisteredWorker:
        if worker.role != "master" or worker.agent_id != "master":
            raise HTTPException(
                status_code=403,
                detail="Specialist bots are forbidden from accessing /internal/mcp/master",
            )
        return worker

    def _require_admin(
        worker: RegisteredWorker = Depends(_require_worker),  # noqa: B008
    ) -> RegisteredWorker:
        if worker.agent_id not in ("admin-agent", "master"):
            raise HTTPException(
                status_code=403,
                detail="Only admin-agent or master may access /internal/admin/*",
            )
        return worker

    def _require_memory_caller(
        worker: RegisteredWorker = Depends(_require_worker),  # noqa: B008
    ) -> RegisteredWorker:
        """Enforce Star Topology: only master or memory-agent may access internal memory routes."""
        if worker.agent_id not in ("memory-agent", "master"):
            raise HTTPException(
                status_code=403,
                detail="Specialist bots are forbidden from direct /internal/memory/* access",
            )
        return worker

    def _require_clock_bot(
        worker: RegisteredWorker = Depends(_require_worker),  # noqa: B008
    ) -> RegisteredWorker:
        if worker.agent_id not in ("clock-agent", "master"):
            raise HTTPException(
                status_code=403,
                detail="Only clock-agent or master may access /internal/clock/*",
            )
        return worker

    @router.post("/workers/heartbeat")
    async def worker_heartbeat(
        worker: RegisteredWorker = Depends(_require_worker),  # noqa: B008
    ) -> dict[str, Any]:
        ok = await hub.record_heartbeat(worker.agent_id)
        return {"ok": ok, "agent_id": worker.agent_id}

    @router.post("/bots/notes")
    async def internal_save_bot_note(
        body: dict[str, Any],
        worker: RegisteredWorker = Depends(_require_worker),  # noqa: B008
    ) -> dict[str, Any]:
        if bot_notes_svc is None:
            raise HTTPException(status_code=503, detail="Bot notes service unavailable")
        heading = str(body.get("heading") or "General").strip()
        content = str(body.get("content") or "").strip()
        mode = str(body.get("mode") or "append").strip()
        if mode not in ("append", "replace_section"):
            raise HTTPException(
                status_code=422, detail="mode must be 'append' or 'replace_section'"
            )
        if not content:
            raise HTTPException(status_code=422, detail="content is required")
        try:
            return await bot_notes_svc.write_note(
                worker.agent_id,
                heading=heading,
                content=content,
                mode=mode,
            )
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.get("/goals/active")
    async def internal_list_active_goals(
        _master: RegisteredWorker = Depends(_require_master),  # noqa: B008
    ) -> dict[str, Any]:
        if settings is None:
            return {"items": []}
        from alberto.api.v1.goals import serialize_goal
        from alberto.stores.automation import list_goals as repo_list_goals

        speaker = hub.get_active_speaker()
        uid = str(getattr(speaker, "id", None) or "usr_primary")
        role = str(getattr(speaker, "role", None) or "owner")
        rows = await repo_list_goals(
            settings.control_db_path("automation"),
            user_id=uid,
            role=role,
            status="active",
            limit=5,
        )
        return {"items": [serialize_goal(r) for r in rows]}

    @router.post("/goals/manage")
    async def internal_manage_goals(
        body: dict[str, Any],
        _master: RegisteredWorker = Depends(_require_master),  # noqa: B008
    ) -> dict[str, Any]:
        if settings is None:
            raise HTTPException(status_code=503, detail="Goals store unavailable")
        from alberto.api.v1.goals import serialize_goal
        from alberto.core.ids import new_ulid
        from alberto.stores.automation import (
            get_goal as repo_get_goal,
        )
        from alberto.stores.automation import (
            insert_goal as repo_insert_goal,
        )
        from alberto.stores.automation import (
            list_goals as repo_list_goals,
        )
        from alberto.stores.automation import (
            update_goal as repo_update_goal,
        )

        auto_db = settings.control_db_path("automation")
        speaker = hub.get_active_speaker()
        uid = str(getattr(speaker, "id", None) or "usr_primary")
        role = str(getattr(speaker, "role", None) or "owner")
        action = str(body.get("action") or "list").strip().lower()

        if action == "list":
            rows = await repo_list_goals(auto_db, user_id=uid, role=role, status="active", limit=20)
            items = [serialize_goal(r) for r in rows]
            if not items:
                return {"message": "You have no active goals right now.", "items": []}
            lines = [
                f"- **{g['title']}** (`{g['id']}`) — {g['done_count']}/{g['total_count']} done"
                + (f" (due {g['target_date']})" if g.get("target_date") else "")
                for g in items
            ]
            return {"message": "Active goals:\n" + "\n".join(lines), "items": items}

        if action == "create":
            title = str(body.get("title") or "").strip()
            if not title:
                raise HTTPException(status_code=422, detail="title is required for create")
            raw_chk = body.get("checklist") or []
            norm_chk = [
                {
                    "id": str(c.get("id") or new_ulid("chk")),
                    "text": str(c.get("text") or "").strip(),
                    "done": bool(c.get("done", False)),
                }
                for c in raw_chk
                if isinstance(c, dict) and str(c.get("text") or "").strip()
            ]
            row = await repo_insert_goal(
                auto_db,
                goal_id=new_ulid("gol"),
                user_id=uid,
                visibility="private" if role == "child" else "shared",
                title=title,
                notes_md=str(body.get("notes_md") or "").strip(),
                checklist_json=json.dumps(norm_chk, ensure_ascii=False),
                target_date=str(body.get("target_date") or "").strip() or None,
            )
            g = serialize_goal(row)
            return {
                "message": (
                    f"Created goal **{g['title']}** (`{g['id']}`)"
                    + (f" with {g['total_count']} checklist item(s)" if g["total_count"] else "")
                    + (f", target {g['target_date']}" if g.get("target_date") else "")
                    + "."
                ),
                "goal": g,
            }

        goal_id = str(body.get("goal_id") or "").strip()
        if not goal_id:
            raise HTTPException(status_code=422, detail="goal_id is required")
        existing = await repo_get_goal(auto_db, goal_id)
        if existing is None:
            return {"message": f"Goal `{goal_id}` was not found."}
        if role == "child" and existing["user_id"] != uid:
            raise HTTPException(status_code=403, detail="Goal access forbidden")

        if action in ("complete", "archive"):
            new_status = "completed" if action == "complete" else "archived"
            updated = await repo_update_goal(auto_db, goal_id, status=new_status)
            if updated is None:
                return {"message": f"Goal `{goal_id}` was not found."}
            g = serialize_goal(updated)
            return {"message": f"Marked goal **{g['title']}** as {new_status}.", "goal": g}

        if action == "update":
            raw_chk = body.get("checklist")
            chk_json: str | None = None
            if isinstance(raw_chk, list):
                norm_chk = [
                    {
                        "id": str(c.get("id") or new_ulid("chk")),
                        "text": str(c.get("text") or "").strip(),
                        "done": bool(c.get("done", False)),
                    }
                    for c in raw_chk
                    if isinstance(c, dict) and str(c.get("text") or "").strip()
                ]
                chk_json = json.dumps(norm_chk, ensure_ascii=False)
            updated = await repo_update_goal(
                auto_db,
                goal_id,
                title=str(body["title"]).strip() if body.get("title") else None,
                notes_md=(
                    str(body["notes_md"]).strip() if body.get("notes_md") is not None else None
                ),
                checklist_json=chk_json,
                target_date=(
                    str(body["target_date"]).strip() or None
                    if body.get("target_date") is not None
                    else None
                ),
            )
            if updated is None:
                return {"message": f"Goal `{goal_id}` was not found."}
            g = serialize_goal(updated)
            return {
                "message": (
                    f"Updated goal **{g['title']}** "
                    f"({g['done_count']}/{g['total_count']} done)."
                ),
                "goal": g,
            }
        raise HTTPException(status_code=422, detail=f"Unsupported goal action '{action}'")

    @router.post("/approvals")
    async def internal_create_approval(
        body: InternalApprovalCreateRequest,
        worker: RegisteredWorker = Depends(_require_worker),  # noqa: B008
    ) -> dict[str, Any]:
        svc = approvals_svc
        if svc is None:
            if settings is None:
                raise HTTPException(status_code=503, detail="Approval service unavailable")
            svc = ApprovalService.from_settings(settings)
        return await svc.create_approval(
            request_id=body.request_id,
            agent_id=worker.agent_id,
            thread_id=body.thread_id,
            a2a_task_id=body.a2a_task_id,
            tool_name=body.tool_name,
            tool_args=body.tool_args,
            manifest_version=body.manifest_version,
            reason=body.reason or f"Tool '{body.tool_name}' requires user approval.",
        )

    @router.post("/mcp/master")
    async def master_registry_mcp(
        body: MasterToolCallRequest,
        caller: RegisteredWorker = Depends(_require_master),  # noqa: B008
    ) -> dict[str, Any]:
        speaker = hub.get_active_speaker(body.arguments.get("context_id"))
        if body.tool == "discover_agents":
            agents = await hub.discover_agents(
                category=body.arguments.get("category"),
                tags=body.arguments.get("tags"),
                capability=body.arguments.get("capability"),
                include_unavailable=bool(body.arguments.get("include_unavailable", True)),
            )
            if (
                speaker is not None
                and getattr(speaker, "role", None) == "child"
                and settings is not None
            ):
                rows = await repo_list_agents(settings, include_helpers=True)
                allowed_ids = {
                    str(r["id"])
                    for r in rows
                    if can_access_record(
                        speaker,
                        owner_user_id=r.get("owner_user_id"),
                        visibility=str(r.get("visibility") or "shared"),
                    )
                }
                agents = [a for a in agents if a.agent_id in allowed_ids]
            return {"tool": "discover_agents", "agents": [a.model_dump() for a in agents]}

        target = str(body.arguments.get("agent_id", "")).strip()
        instruction = str(body.arguments.get("instruction", "")).strip()
        if not target or not instruction:
            raise HTTPException(
                status_code=422, detail="ask_bot requires 'agent_id' and 'instruction'"
            )
        if (
            speaker is not None
            and getattr(speaker, "role", None) == "child"
            and settings is not None
        ):
            rows = await repo_list_agents(settings, include_helpers=True)
            match = next((r for r in rows if r["id"] == target), None)
            if match is not None and not can_access_record(
                speaker,
                owner_user_id=match.get("owner_user_id"),
                visibility=str(match.get("visibility") or "shared"),
            ):
                raise HTTPException(
                    status_code=403,
                    detail=f"Agent '{target}' is not accessible to child speaker",
                )

        # Inject speaker-scoped [Saved Places] ONLY for location-aware bots (Maps, Weather)
        effective_instruction = instruction
        if memory_api is not None and target.lower().startswith(
            ("maps", "openrouteservice", "open_meteo", "open-meteo")
        ):
            with suppress(Exception):
                if speaker is not None:
                    place_tok = scope_token_for_user(
                        str(getattr(speaker, "id", "usr_primary")),
                        role=str(getattr(speaker, "role", "owner")),
                        caller_agent_id="master",
                    )
                else:
                    place_tok = default_owner_scope_token("master")
                ctx_id = body.arguments.get("context_id")
                speaker_uid = (
                    (str(getattr(speaker, "id", "")) or None) if speaker is not None else None
                )
                places_block = memory_api.format_places_context(
                    place_tok,
                    client_location=hub.get_active_location(ctx_id, user_id=speaker_uid),
                )
                if places_block:
                    effective_instruction = f"{places_block}\n\n{instruction}"

        try:
            raw_think = body.arguments.get("enable_thinking")
            raw_voice = body.arguments.get("voice_mode")
            result = await hub.ask_bot(
                target_agent_id=target,
                instruction=effective_instruction,
                caller_agent_id=caller.agent_id,
                caller_role=caller.role,
                hop_count=body.hop_count,
                context_id=body.arguments.get("context_id"),
                enable_thinking=bool(raw_think) if raw_think is not None else None,
                voice_mode=bool(raw_voice) if raw_voice is not None else None,
            )
        except StarTopologyViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        return {"tool": "ask_bot", "result": result}

    @router.post("/mcp/master/stream")
    async def master_registry_mcp_stream(
        body: MasterToolCallRequest,
        caller: RegisteredWorker = Depends(_require_master),  # noqa: B008
    ) -> StreamingResponse:
        """Streaming SSE variant of `ask_bot` for low-latency single-specialist pass-through."""
        speaker = hub.get_active_speaker(body.arguments.get("context_id"))
        target = str(body.arguments.get("agent_id", "")).strip()
        instruction = str(body.arguments.get("instruction", "")).strip()
        if not target or not instruction:
            raise HTTPException(
                status_code=422, detail="ask_bot requires 'agent_id' and 'instruction'"
            )
        if (
            speaker is not None
            and getattr(speaker, "role", None) == "child"
            and settings is not None
        ):
            rows = await repo_list_agents(settings, include_helpers=True)
            match = next((r for r in rows if r["id"] == target), None)
            if match is not None and not can_access_record(
                speaker,
                owner_user_id=match.get("owner_user_id"),
                visibility=str(match.get("visibility") or "shared"),
            ):
                raise HTTPException(
                    status_code=403,
                    detail=f"Agent '{target}' is not accessible to child speaker",
                )

        effective_instruction = instruction
        if memory_api is not None and target.lower().startswith(
            ("maps", "openrouteservice", "open_meteo", "open-meteo")
        ):
            with suppress(Exception):
                if speaker is not None:
                    place_tok = scope_token_for_user(
                        str(getattr(speaker, "id", "usr_primary")),
                        role=str(getattr(speaker, "role", "owner")),
                        caller_agent_id="master",
                    )
                else:
                    place_tok = default_owner_scope_token("master")
                ctx_id = body.arguments.get("context_id")
                speaker_uid = (
                    (str(getattr(speaker, "id", "")) or None) if speaker is not None else None
                )
                places_block = memory_api.format_places_context(
                    place_tok,
                    client_location=hub.get_active_location(ctx_id, user_id=speaker_uid),
                )
                if places_block:
                    effective_instruction = f"{places_block}\n\n{instruction}"

        raw_think = body.arguments.get("enable_thinking")
        enable_thinking = bool(raw_think) if raw_think is not None else None
        raw_voice = body.arguments.get("voice_mode")
        voice_mode = bool(raw_voice) if raw_voice is not None else None

        async def _iter_sse() -> AsyncIterator[str]:
            try:
                async for item in hub.ask_bot_stream(
                    target_agent_id=target,
                    instruction=effective_instruction,
                    caller_agent_id=caller.agent_id,
                    caller_role=caller.role,
                    hop_count=body.hop_count,
                    context_id=body.arguments.get("context_id"),
                    enable_thinking=enable_thinking,
                    voice_mode=voice_mode,
                ):
                    yield f"data: {json.dumps(item)}\n\n"
            except StarTopologyViolationError as exc:
                err_payload = {"event": "error", "error": str(exc)}
                yield f"data: {json.dumps(err_payload)}\n\n"

        return StreamingResponse(
            _iter_sse(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @router.post("/minions/graph/extract")
    async def invoke_graph_minion(
        body: GraphMinionInvokeRequest,
        caller: RegisteredWorker = Depends(_require_memory_caller),  # noqa: B008
    ) -> dict[str, Any]:
        """Hub-mediated E-R graph extraction restricted to master/memory-agent (Star Topology)."""
        if graph_minion is None:
            raise HTTPException(status_code=503, detail="Graph Minion service unavailable")
        speaker = hub.get_active_speaker()
        speaker_uid = str(getattr(speaker, "id", "") or "") or None
        speaker_name = str(getattr(speaker, "display_name", "") or "") or None
        speaker_role = str(getattr(speaker, "role", "owner") or "owner")
        res = await graph_minion.extract_and_persist(
            caller_agent_id=caller.agent_id,
            text=body.text,
            user_id=speaker_uid,
            display_name=speaker_name,
            user_role=speaker_role,
        )
        if (
            event_bus is not None
            and res.get("ok")
            and (res.get("entities_saved", 0) or res.get("facts_saved", 0))
        ):
            event_bus.publish(
                "memory.graph_updated",
                publisher_id="graph-minion",
                payload={
                    "caller_agent_id": caller.agent_id,
                    "entities_saved": res["entities_saved"],
                    "facts_saved": res["facts_saved"],
                },
            )
        return res

    @router.post("/minions/compaction/compact")
    async def invoke_compaction_minion(
        body: CompactionMinionInvokeRequest,
        caller: RegisteredWorker = Depends(_require_worker),  # noqa: B008
    ) -> dict[str, Any]:
        """Hub-mediated rolling conversation compaction for Master Butler and Specialist Bots."""
        if compaction_minion is None:
            raise HTTPException(status_code=503, detail="Compaction Minion service unavailable")
        res = await compaction_minion.compact_turns(
            caller_agent_id=caller.agent_id,
            turns=[{"role": t.role, "content": t.content} for t in body.turns],
            existing_summary=body.existing_summary,
            max_summary_chars=body.max_summary_chars,
        )
        return res

    @router.post("/minions/briefing/publish")
    async def invoke_briefing_minion(
        body: BriefingMinionPublishRequest,
        caller: RegisteredWorker = Depends(_require_worker),  # noqa: B008
    ) -> dict[str, Any]:
        """Hub-mediated HTML briefing formatter & Attention Hub publisher."""
        if briefing_minion is None:
            raise HTTPException(status_code=503, detail="Briefing Minion service unavailable")
        res = await briefing_minion.format_and_publish(
            source_type=body.source_type,
            source_id=caller.agent_id,
            source_name=body.source_name or caller.agent_id,
            title=body.title,
            summary=body.summary,
            details_md=body.details_md,
            severity=body.severity,
            owner_user_id=body.owner_user_id,
            visibility=body.visibility,
            suppress_push=body.suppress_push,
            caller_agent_id=caller.agent_id,
        )
        return dict(res)

    @router.post("/events/publish")
    async def internal_publish_event(
        body: InternalEventPublishRequest,
        caller: RegisteredWorker = Depends(_require_worker),  # noqa: B008
    ) -> dict[str, Any]:
        """Publish an async event onto the shared Hub AgentEventBus (ACL-enforced)."""
        if event_bus is None:
            raise HTTPException(status_code=503, detail="Event bus unavailable")
        try:
            ev = event_bus.publish(
                body.topic,
                publisher_id=caller.agent_id,
                payload=body.payload,
            )
        except TopicPermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        return {"accepted": True, "event_id": ev.event_id, "topic": ev.topic}

    @router.post("/events/dispatch")
    async def internal_dispatch_event(
        request: Request,
        body: InternalEventDispatchRequest,
        x_hub_signature_256: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        """Signed webhook / worker event bridge entrypoint evaluating event_rules."""
        if event_bridge is None:
            raise HTTPException(status_code=503, detail="Event bridge unavailable")
        webhook_secret = settings.webhook_secret.get_secret_value() if settings else ""
        authed = False
        if authorization and authorization.startswith("Bearer "):
            authed = hub.verify_hub_token(authorization[7:]) is not None
        if not authed and webhook_secret:
            raw_body = await request.body()
            if not x_hub_signature_256 or not verify_webhook_signature(
                webhook_secret, raw_body, x_hub_signature_256
            ):
                raise HTTPException(status_code=401, detail="Invalid webhook signature")
            authed = True
        if not authed:
            raise HTTPException(
                status_code=401,
                detail="Missing worker hub token or configured ALBERTO_WEBHOOK_SECRET signature",
            )

        async def _notify(rule: dict[str, Any], payload: dict[str, Any]) -> None:
            if event_bus is not None:
                event_bus.publish(
                    "agent.alert",
                    publisher_id="hub",
                    payload={
                        "severity": "info",
                        "summary": str(rule.get("name") or body.source),
                        "source": body.source,
                        "event": payload,
                    },
                )

        async def _dispatch_agent(target: str, prompt: str) -> str:
            res = await hub.ask_bot(
                target_agent_id=target,
                instruction=prompt,
                caller_agent_id="master",
                caller_role="master",
                hop_count=0,
            )
            return str(res.get("reply") or "")

        outcomes = await event_bridge.process_event(
            source=body.source,
            payload=body.payload,
            notify_fn=_notify,
            dispatch_agent_fn=_dispatch_agent,
        )
        return {"source": body.source, "outcomes": outcomes}

    async def _internal_scope_token(agent_id: str) -> CallerScopeToken:
        speaker = hub.get_active_speaker()
        if speaker is not None and getattr(speaker, "role", None) == "child":
            return scope_token_for_user(
                str(speaker.id),
                role="child",
                caller_agent_id=agent_id,
            )
        if settings is not None:
            with suppress(Exception):
                from alberto.stores.auth import list_users as repo_list_users

                rows = await repo_list_users(settings.control_db_path("auth"))
                all_uids = [str(r["id"]) for r in rows if r.get("id")]
                speaker_uid = str(getattr(speaker, "id", "usr_primary") or "usr_primary")
                speaker_role = str(getattr(speaker, "role", "owner") or "owner")
                return scope_token_for_user(
                    speaker_uid,
                    role=speaker_role,
                    caller_agent_id=agent_id,
                    all_user_ids=all_uids,
                )
        return default_owner_scope_token(agent_id)

    @router.post("/memory/search")
    async def internal_memory_search(
        body: InternalMemorySearchRequest,
        caller: RegisteredWorker = Depends(_require_memory_caller),  # noqa: B008
    ) -> dict[str, Any]:
        if retrieval is None:
            raise HTTPException(status_code=503, detail="Memory retrieval unavailable")
        return await retrieval.retrieve(
            await _internal_scope_token(caller.agent_id),
            query=body.query,
            include_historical=body.include_historical,
            max_tokens=body.max_tokens,
        )

    @router.post("/memory/facts")
    async def internal_memory_remember_fact(
        body: InternalMemoryFactRequest,
        caller: RegisteredWorker = Depends(_require_memory_caller),  # noqa: B008
    ) -> dict[str, Any]:
        if settings is None or graph is None or memory_api is None or vector is None:
            raise HTTPException(status_code=503, detail="Memory store unavailable")
        raw_subj = " ".join(body.subject.strip().split())
        if not raw_subj:
            return {"status": "error", "error": "subject is required"}
        speaker = hub.get_active_speaker()
        speaker_uid = str(getattr(speaker, "id", "") or "") or None
        speaker_name = str(getattr(speaker, "display_name", "") or "") or None
        is_child = speaker is not None and getattr(speaker, "role", None) == "child"
        eff_scope = "user" if is_child else "global"
        eff_owner = str(speaker.id) if is_child else "system"
        eff_scope_key = f"{eff_scope}:{eff_owner}"
        subj_id = normalize_entity_id(
            raw_subj, speaker_user_id=speaker_uid, speaker_display_name=speaker_name
        )
        subj_label = canonical_entity_label(
            raw_subj, subj_id, speaker_display_name=speaker_name
        )
        if is_child:
            existing_subj_scope = graph.get_entity_scope(subj_id)
            if existing_subj_scope is not None and existing_subj_scope not in (
                ("global", "system"),
                ("user", str(speaker.id)),
            ):
                raise HTTPException(
                    status_code=403,
                    detail="Cannot mutate entity outside child authorized scope",
                )
        try:
            stype = await ensure_entity_type_registered(settings, body.subject_type or "Person")
            await graph.upsert_entity(
                entity_type=stype,
                canonical_name=subj_label,
                scope=eff_scope,
                owner_id=eff_owner,
                entity_id=subj_id,
            )
            obj_id = ""
            if body.object_name.strip():
                raw_obj = " ".join(body.object_name.strip().split())
                obj_id = normalize_entity_id(
                    raw_obj, speaker_user_id=speaker_uid, speaker_display_name=speaker_name
                )
                if is_child:
                    existing_obj_scope = graph.get_entity_scope(obj_id)
                    if existing_obj_scope is not None and existing_obj_scope not in (
                        ("global", "system"),
                        ("user", str(speaker.id)),
                    ):
                        raise HTTPException(
                            status_code=403,
                            detail="Cannot mutate object entity outside child authorized scope",
                        )
                otype = await ensure_entity_type_registered(settings, body.object_type or "Concept")
                await graph.upsert_entity(
                    entity_type=otype,
                    canonical_name=canonical_entity_label(
                        raw_obj, obj_id, speaker_display_name=speaker_name
                    ),
                    scope=eff_scope,
                    owner_id=eff_owner,
                    entity_id=obj_id,
                )
            norm_pred = await ensure_predicate_registered(settings, body.predicate)
            res = await memory_api.update_memory_fact(
                await _internal_scope_token(caller.agent_id),
                subject_id=subj_id,
                object_id=obj_id,
                predicate=norm_pred,
                statement=body.statement,
                scope=eff_scope,
                owner_id=eff_owner,
                source_tier=1,
                confidence=0.95,
            )
            await vector.upsert(
                vec_id=f"vec_{res.fact_id}",
                source_id=res.fact_id,
                source_kind="fact",
                scope_key=eff_scope_key,
                document_text=body.statement,
                metadata={
                    "subject_id": subj_id,
                    "object_id": obj_id,
                    "predicate": norm_pred,
                    "source_tier": 1,
                },
            )
            return {
                "status": "saved",
                "fact_id": res.fact_id,
                "subject_id": subj_id,
                "object_id": obj_id,
                "predicate": norm_pred,
                "statement": body.statement,
            }
        except SecretBlockedError as exc:
            return {"status": "blocked_secret", "error": str(exc)}

    @router.post("/memory/notes")
    async def internal_memory_save_note(
        body: InternalMemoryNoteRequest,
        _caller: RegisteredWorker = Depends(_require_memory_caller),  # noqa: B008
    ) -> dict[str, Any]:
        if markdown is None or vector is None:
            raise HTTPException(status_code=503, detail="Markdown store unavailable")
        from alberto.agents.bots.memory.scrubber import SecretScrubber

        scrub_body = SecretScrubber().scrub(body.body)
        if scrub_body.blocked_entirely:
            return {"status": "blocked_secret", "error": "Secret material blocked from note"}
        scrub_title = SecretScrubber().scrub(body.title)
        speaker = hub.get_active_speaker()
        is_child = speaker is not None and getattr(speaker, "role", None) == "child"
        eff_scope = "user" if is_child else "global"
        eff_owner = str(speaker.id) if is_child else "system"
        if is_child:
            try:
                existing = markdown.read_document(body.rel_path)
            except FileNotFoundError:
                existing = None
            except PathTraversalError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            if existing is not None and f"{existing.scope}:{existing.owner_id}" not in {
                "global:system",
                f"user:{speaker.id}",
            }:
                raise HTTPException(
                    status_code=403,
                    detail="Cannot overwrite document outside child authorized scope",
                )
        try:
            doc = markdown.write_document(
                rel_path=body.rel_path,
                title=scrub_title.scrubbed_text,
                scope=eff_scope,
                owner_id=eff_owner,
                body=scrub_body.scrubbed_text,
            )
        except PathTraversalError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        await vector.upsert(
            vec_id=f"vec_{doc.doc_id}",
            source_id=doc.doc_id,
            source_kind="markdown",
            scope_key=f"{eff_scope}:{eff_owner}",
            document_text=f"{doc.title}\n{doc.body}",
            metadata={"rel_path": doc.rel_path, "source_tier": 2},
        )
        return {"status": "saved", "doc_id": doc.doc_id, "rel_path": doc.rel_path}

    @router.post("/memory/forget")
    async def internal_memory_forget(
        body: InternalMemoryForgetRequest,
        caller: RegisteredWorker = Depends(_require_memory_caller),  # noqa: B008
    ) -> dict[str, Any]:
        if memory_api is None:
            raise HTTPException(status_code=503, detail="Memory API unavailable")
        eff_scope, eff_owner = "global", "system"
        if graph is not None:
            found_scope = graph.get_fact_scope(body.fact_id)
            if found_scope is not None:
                eff_scope, eff_owner = found_scope
        try:
            return await memory_api.delete_memory(
                await _internal_scope_token(caller.agent_id),
                target_id=body.fact_id,
                target_kind="fact",
                scope=eff_scope,
                owner_id=eff_owner,
                reason=body.reason,
            )
        except MemoryAccessDeniedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    @router.post("/memory/synthesize")
    async def internal_memory_synthesize(
        body: InternalMemorySynthesizeRequest,
        caller: RegisteredWorker = Depends(_require_memory_caller),  # noqa: B008
    ) -> dict[str, Any]:
        if synthesizer is None:
            raise HTTPException(status_code=503, detail="Deep knowledge synthesis unavailable")
        speaker = hub.get_active_speaker()
        is_child = speaker is not None and getattr(speaker, "role", None) == "child"
        try:
            res = await synthesizer.synthesize(
                await _internal_scope_token(caller.agent_id),
                topic=body.topic,
                include_historical=body.include_historical,
                save_note=body.save_note,
                save_rel_path=body.save_rel_path,
                save_scope="user" if is_child else "global",
                save_owner_id=str(speaker.id) if is_child else "system",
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
        return res.to_dict()

    @router.get("/admin/inventory")
    async def internal_admin_inventory(
        _caller: RegisteredWorker = Depends(_require_admin),  # noqa: B008
    ) -> dict[str, Any]:
        """Sanitized read-only system inventory for admin-agent (zero secrets)."""
        rows = await repo_list_agents(settings)
        await hub.resolve_all_agent_states(rows, graph_minion=graph_minion, minions=minions)

        def _proj_agent(r: dict[str, Any]) -> dict[str, Any]:
            return {
                "id": str(r["id"]),
                "name": str(r["name"]),
                "role": str(r.get("role") or ""),
                "category": str(r.get("category") or ""),
                "summary": str(r.get("summary") or ""),
                "status": str(r.get("status") or "offline"),
                "lifecycle_status": str(r.get("lifecycle_status") or ""),
                "llm_endpoint_id": r.get("llm_endpoint_id"),
                "model_name": r.get("model_name"),
            }

        master_row = next((_proj_agent(r) for r in rows if r.get("role") == "master"), None)
        minion_rows = [_proj_agent(r) for r in rows if r.get("category") == "minion"]
        scout_rows = [_proj_agent(r) for r in rows if r.get("category") == "scout"]
        bot_rows = [
            _proj_agent(r)
            for r in rows
            if r.get("role") == "specialist" and r.get("category") not in ("minion", "scout")
        ]

        helper_rows = await repo_list_helpers(settings=settings)
        helpers = [
            {
                "id": str(h["id"]),
                "name": str(h["name"]),
                "summary": str(h.get("summary") or ""),
                "builtin": bool(h.get("builtin")),
            }
            for h in helper_rows
        ]

        raw_endpoints = await repo_list_llm_endpoints(settings)
        llm_endpoints = [
            {
                "id": str(ep["id"]),
                "name": str(ep.get("name") or ep["id"]),
                "provider_type": str(ep.get("provider_type") or ""),
                "base_url": str(ep.get("base_url") or ""),
                "default_model": str(ep.get("default_model") or ""),
                "is_default": bool(ep.get("is_default")),
                "enabled": bool(ep.get("enabled", True)),
                "timeout_sec": ep.get("timeout_sec"),
                "max_retries": ep.get("max_retries"),
            }
            for ep in raw_endpoints
        ]

        reranker_cfg = (
            reranker.config_summary()
            if reranker is not None
            else {"enabled": False, "base_url": "", "model_name": "", "top_k": 20}
        )
        memory_cfg: dict[str, Any] = {
            "reranker": reranker_cfg,
            "embedding_model": settings.memory_embedding_model if settings else "",
            "embedding_dimensions": settings.memory_embedding_dimensions if settings else 0,
        }
        runtime_cfg: dict[str, Any] = {
            "lazy_boot_specialists": bool(settings.lazy_boot_specialists) if settings else True,
            "worker_idle_reap_sec": int(settings.worker_idle_reap_sec) if settings else 0,
            "deno_available": bool(js_runner.is_available) if js_runner is not None else False,
        }

        unread_attention = 0
        dlq_count = 0
        if settings is not None:
            with suppress(Exception):
                unread_attention = await count_unread_attention(
                    settings.control_db_path("automation")
                )
            with suppress(Exception):
                dlq_count = len(
                    await list_event_dlq(settings.control_db_path("runtime_state"))
                )

        all_agents = bot_rows + minion_rows + scout_rows
        awake_count = sum(1 for a in all_agents if a["status"] in ("online", "idle", "working"))
        sleeping_count = sum(1 for a in all_agents if a["status"] == "sleeping")
        drift_interval = int(settings.mcp_drift_check_sec) if settings else 0
        maintenance_cfg: dict[str, Any] = {
            **(
                maintenance_tracker.snapshot(interval_sec=drift_interval)
                if maintenance_tracker is not None
                else {"mcp_drift": {"interval_sec": drift_interval, "last_run_at": None}}
            ),
            "workers": {"awake": awake_count, "sleeping": sleeping_count},
            "attention_unread": unread_attention,
            "dlq_count": dlq_count,
        }

        harvest_cfg: dict[str, Any] = {}
        if harvest_status_fn is not None:
            with suppress(Exception):
                harvest_cfg = dict(await harvest_status_fn())

        learning_cfg: dict[str, Any] = {}
        if learning_status_fn is not None:
            with suppress(Exception):
                learning_cfg = dict(await learning_status_fn())

        total_master = 1 if master_row is not None else 0
        return {
            "summary": {
                "master_status": master_row["status"] if master_row else "offline",
                "total_agents": total_master + len(bot_rows) + len(minion_rows) + len(scout_rows),
                "total_master": total_master,
                "total_bots": len(bot_rows),
                "total_minions": len(minion_rows),
                "total_scouts": len(scout_rows),
                "total_helpers": len(helpers),
                "total_llm_endpoints": len(llm_endpoints),
            },
            "master": master_row,
            "bots": bot_rows,
            "minions": minion_rows,
            "scouts": scout_rows,
            "helpers": helpers,
            "llm_endpoints": llm_endpoints,
            "memory": memory_cfg,
            "runtime": runtime_cfg,
            "maintenance": maintenance_cfg,
            "harvest": harvest_cfg,
            "learning": learning_cfg,
        }

    @router.post("/admin/mcp-drift/check")
    async def internal_admin_check_mcp_drift(
        request: Request,
        _caller: RegisteredWorker = Depends(_require_admin),  # noqa: B008
    ) -> dict[str, Any]:
        """Run on-demand MCP tool drift check for one or all integrations (admin-agent)."""
        if settings is None or vault is None or provisioning is None:
            raise HTTPException(
                status_code=503,
                detail="MCP drift service unavailable in this Hub instance",
            )
        body: dict[str, Any] = {}
        with suppress(Exception):
            parsed = await request.json()
            if isinstance(parsed, dict):
                body = parsed
        integration_id = str(body.get("integration_id") or "").strip()

        if integration_id:
            rows = await repo_list_integrations(settings)
            match = next((r for r in rows if str(r["id"]) == integration_id), None)
            if match is None:
                raise HTTPException(
                    status_code=404, detail=f"Integration '{integration_id}' not found"
                )
            try:
                rep = await run_integration_refresh(
                    match,
                    settings=settings,
                    vault=vault,
                    provisioning=provisioning,
                    hub=hub,
                    launcher=launcher,
                    source="admin_agent",
                )
            except Exception as exc:
                raise HTTPException(status_code=502, detail=str(exc)) from exc
            return {
                "checked": 1,
                "drifted": 1 if rep["drifted"] else 0,
                "errors": [],
                "reports": [rep],
            }

        tracker = maintenance_tracker or MaintenanceTracker()
        return await run_all_integrations_drift_check(
            settings=settings,
            vault=vault,
            provisioning=provisioning,
            tracker=tracker,
            hub=hub,
            launcher=launcher,
            briefing_minion=briefing_minion,
            notification_engine=notification_engine,
            source="admin_agent",
            publish_attention=True,
        )

    @router.get("/helpers")
    async def internal_list_helpers(
        _caller: RegisteredWorker = Depends(_require_worker),  # noqa: B008
    ) -> dict[str, Any]:
        """List registered JS helpers via Hub (avoids worker UID reading registry.db)."""
        rows = await repo_list_helpers(settings=settings)
        catalog = [
            {
                "id": h["id"],
                "name": h["name"],
                "summary": h["summary"],
                "builtin": h["builtin"],
                "input_schema": h["input_schema"],
            }
            for h in rows
        ]
        return {
            "helpers": catalog,
            "deno_available": bool(js_runner.is_available) if js_runner is not None else False,
        }

    @router.post("/helpers/{helper_id}/run")
    async def internal_run_helper(
        helper_id: str,
        payload: dict[str, Any],
        _caller: RegisteredWorker = Depends(_require_worker),  # noqa: B008
    ) -> dict[str, Any]:
        """Run a deterministic JS helper via Hub zero-permission Deno sandbox."""
        helper = await repo_get_helper(helper_id, settings=settings)
        if helper is None:
            return {
                "ok": False,
                "helper_id": helper_id,
                "output": None,
                "duration_ms": 0.0,
                "error": f"Helper not found: {helper_id}",
            }
        if js_runner is None:
            return {
                "ok": False,
                "helper_id": helper_id,
                "output": None,
                "duration_ms": 0.0,
                "error": "JS helper runner not configured on Hub",
            }
        res = await js_runner.execute(
            helper_id=helper_id,
            code_source=helper["code_source"],
            payload=payload,
        )
        return dict(res.model_dump(mode="json"))

    # --- Internal Clock API (alarms, timers, reminders — clock.db, clock-agent only) ---
    @router.get("/clock")
    async def internal_list_clock(
        kind: str | None = None,
        include_completed: bool = False,
        _caller: RegisteredWorker = Depends(_require_clock_bot),  # noqa: B008
    ) -> dict[str, Any]:
        if clock_service is None:
            raise HTTPException(status_code=503, detail="Clock service unavailable")
        speaker = hub.get_active_speaker()
        all_items = await clock_service.list_items(kind=kind, limit=200)
        items = []
        for item in all_items:
            if not include_completed and str(item.get("status") or "") in (
                "completed",
                "cancelled",
            ):
                continue
            if speaker is not None and getattr(speaker, "role", None) == "child":
                if str(item.get("owner_user_id") or "") != str(speaker.id):
                    continue
            items.append(item)
        return {"items": items, "count": len(items)}

    @router.post("/clock", status_code=201)
    async def internal_create_clock(
        body: InternalClockCreateRequest,
        _caller: RegisteredWorker = Depends(_require_clock_bot),  # noqa: B008
    ) -> dict[str, Any]:
        if clock_service is None:
            raise HTTPException(status_code=503, detail="Clock service unavailable")
        speaker = hub.get_active_speaker()
        owner_uid = str(getattr(speaker, "id", "usr_primary") or "usr_primary")
        role = str(getattr(speaker, "role", "owner") or "owner")
        vis = "owner_only" if role == "child" else "shared"
        tz = body.timezone or (settings.house_timezone if settings is not None else "Asia/Kolkata")
        try:
            created = await clock_service.create_item(
                kind=body.kind,
                title=body.title,
                spoken_message=body.spoken_message,
                schedule_kind=body.schedule_kind,
                run_at=body.run_at,
                delay_seconds=body.delay_seconds,
                cron_expr=body.cron_expr,
                timezone=tz,
                owner_user_id=owner_uid,
                visibility=vis,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if on_clock_changed is not None:
            on_clock_changed()
        return dict(created)

    @router.patch("/clock/{item_id}")
    async def internal_patch_clock(
        item_id: str,
        body: InternalClockPatchRequest,
        _caller: RegisteredWorker = Depends(_require_clock_bot),  # noqa: B008
    ) -> dict[str, Any]:
        if clock_service is None:
            raise HTTPException(status_code=503, detail="Clock service unavailable")
        speaker = hub.get_active_speaker()
        if speaker is not None and getattr(speaker, "role", None) == "child":
            match = await clock_service.get_item(item_id)
            if match is not None and str(match.get("owner_user_id") or "") != str(speaker.id):
                raise HTTPException(
                    status_code=403, detail="Cannot modify another user's clock item"
                )
        try:
            updated = await clock_service.patch_item(
                item_id,
                title=body.title,
                spoken_message=body.spoken_message,
                status=body.status,
                cron_expr=body.cron_expr,
                run_at=body.run_at,
                delay_seconds=body.delay_seconds,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if updated is None:
            raise HTTPException(status_code=404, detail=f"Clock item '{item_id}' not found")
        if on_clock_changed is not None:
            on_clock_changed()
        return dict(updated)

    @router.delete("/clock/{item_id}")
    async def internal_delete_clock(
        item_id: str,
        _caller: RegisteredWorker = Depends(_require_clock_bot),  # noqa: B008
    ) -> dict[str, Any]:
        if clock_service is None:
            raise HTTPException(status_code=503, detail="Clock service unavailable")
        speaker = hub.get_active_speaker()
        if speaker is not None and getattr(speaker, "role", None) == "child":
            match = await clock_service.get_item(item_id)
            if match is not None and str(match.get("owner_user_id") or "") != str(speaker.id):
                raise HTTPException(
                    status_code=403, detail="Cannot delete another user's clock item"
                )
        deleted = await clock_service.delete_item(item_id)
        if not deleted:
            raise HTTPException(status_code=404, detail=f"Clock item '{item_id}' not found")
        if on_clock_changed is not None:
            on_clock_changed()
        return {"deleted": True, "id": item_id}

    if settings is not None and harvest_pipeline is not None:
        from alberto.harvest.api import create_harvest_internal_admin_router

        router.include_router(
            create_harvest_internal_admin_router(
                settings=settings,
                pipeline=harvest_pipeline,
                require_admin_dep=_require_admin,
            )
        )

    return router
