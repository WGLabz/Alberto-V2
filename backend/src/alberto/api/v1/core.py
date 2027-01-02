"""Shared /api/v1 core endpoints (Web Console & Flutter Mobile) — zero inline SQL."""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import httpx
from fastapi import APIRouter, Depends, File, Form, Request, Response, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from alberto.agents.bots.memory import (
    MemoryAPI,
    RetrievalEngine,
    scope_token_for_user,
)
from alberto.agents.minions import GraphMinionService
from alberto.api.v1.auth import make_require_adult, make_require_owner, make_require_user
from alberto.api.v1.errors import api_error as _api_error
from alberto.api.v1.village_ws import VillageEventBus
from alberto.core.bot_files import read_bot_journal, read_bot_prompt_files, write_bot_prompt_files
from alberto.core.config import Settings
from alberto.core.fs import atomic_write_bytes
from alberto.core.ids import new_ulid
from alberto.core.logging import get_logger
from alberto.core.user_files import read_user_personality
from alberto.core.vault import CredentialVault
from alberto.events.scheduler import DeterministicScheduler
from alberto.hub.approvals import ApprovalError, ApprovalService, ApprovalTamperError
from alberto.hub.auth import AuthService
from alberto.hub.event_bus import AgentEventBus
from alberto.hub.mesh import MeshHub
from alberto.hub.visibility import (
    can_access_record,
    default_personal_visibility,
    session_user,
)
from alberto.launcher.supervisor import WorkerLauncher
from alberto.models.api.auth import ClientSessionInfo
from alberto.models.api.v1 import (
    ChatRequest,
    IntegrationCreateRequest,
    IntegrationPatchRequest,
    LLMEndpointCreate,
    ScheduleCreateRequest,
    SchedulePatchRequest,
)
from alberto.provisioning.catalog import (
    build_preset_server_config,
    catalog_etag,
    get_provider_preset,
    list_provider_presets,
)
from alberto.provisioning.drift import MaintenanceTracker, run_integration_refresh
from alberto.provisioning.service import ProvisioningService
from alberto.stores.automation import count_unread_attention
from alberto.stores.control import (
    get_event_dlq,
    get_telegram_post_counts,
    get_uploaded_file,
    list_activity_delta,
    list_event_dlq,
    mark_event_dlq_replayed,
    record_uploaded_file,
)
from alberto.stores.registry import (
    get_llm_endpoint,
    is_oob_agent,
)
from alberto.stores.registry import (
    list_agents as repo_list_agents,
)
from alberto.stores.registry import (
    list_all_mcp_tools as repo_list_all_mcp_tools,
)
from alberto.stores.registry import (
    list_integrations as repo_list_integrations,
)
from alberto.stores.registry import (
    list_llm_endpoints as repo_list_llm_endpoints,
)
from alberto.stores.registry import (
    patch_agent_runtime as repo_patch_agent_runtime,
)
from alberto.stores.registry import (
    rename_agent as repo_rename_agent,
)
from alberto.stores.registry import (
    update_integration_config as repo_update_integration_config,
)
from alberto.stores.registry import (
    update_mcp_tool_permission as repo_update_mcp_tool_permission,
)
from alberto.stores.registry import (
    upsert_llm_endpoint as repo_upsert_llm_endpoint,
)

logger = get_logger(__name__)

MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 MB


class ApprovalDecisionRequest(BaseModel):
    decision: str
    tool_args_hash: str


class AgentRuntimePatchRequest(BaseModel):
    llm_endpoint_id: str | None = None
    model_name: str | None = None


class AgentMetadataPatchRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    summary: str | None = Field(default=None, max_length=240)


class BotPromptFilesRequest(BaseModel):
    prompt_md: str | None = None
    skills_md: str | None = None
    soul_md: str | None = None


class SoulDirectorPatchRequest(BaseModel):
    mode: Literal["off", "events_only", "live"] | None = None
    tick_interval_sec: int | None = Field(default=None, ge=20, le=300)
    idle_cooldown_sec: int | None = Field(default=None, ge=3, le=120)
    llm_endpoint_id: str | None = None
    model_name: str | None = None


def create_core_v1_router(
    *,
    settings: Settings,
    auth: AuthService,
    hub: MeshHub,
    vault: CredentialVault,
    provisioning: ProvisioningService,
    launcher: WorkerLauncher | None = None,
    http_client: httpx.AsyncClient | None = None,
    village_bus: VillageEventBus | None = None,
    retrieval: RetrievalEngine | None = None,
    memory_api: MemoryAPI | None = None,
    graph_minion: GraphMinionService | None = None,
    minions: dict[str, Any] | None = None,
    event_bus: AgentEventBus | None = None,
    on_chat_turn_start: Callable[[], None] | None = None,
    on_chat_turn_end: Callable[[], None] | None = None,
    soul_director: Any = None,
    on_schedule_changed: Callable[[], None] | None = None,
    maintenance_tracker: MaintenanceTracker | None = None,
    bot_notes_svc: Any = None,
) -> APIRouter:
    """Create shared /api/v1 core router."""
    router = APIRouter(prefix="/api/v1", tags=["v1"])
    require_owner = make_require_owner(auth)
    require_adult = make_require_adult(auth)
    require_user = make_require_user(auth)

    async def _require_agent_access(agent_id: str, session: ClientSessionInfo) -> None:
        viewer = session_user(session)
        if viewer.role == "owner":
            return
        rows = await repo_list_agents(settings, include_helpers=True)
        match = next((r for r in rows if r["id"] == agent_id), None)
        if match is not None and not can_access_record(
            viewer,
            owner_user_id=match.get("owner_user_id"),
            visibility=str(match.get("visibility") or "shared"),
        ):
            raise _api_error(403, "AGENT_FORBIDDEN", f"Agent '{agent_id}' is not accessible")

    bg_tasks: dict[str, tuple[asyncio.Task[Any], str]] = {}
    approvals_svc = ApprovalService.from_settings(
        settings,
        on_event=(
            (lambda ev_type, data: village_bus.publish(ev_type, data))  # type: ignore[arg-type]
            if village_bus is not None
            else None
        ),
    )
    scheduler_svc = DeterministicScheduler.from_settings(settings)

    @router.get("/health")
    async def health() -> dict[str, Any]:
        return {"status": "ok", "service": "alberto-mesh-hub", "version": "0.1.0"}

    @router.get("/bootstrap")
    async def bootstrap(
        since_event_id: int = 0,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        viewer = session_user(session)
        agent_rows = await repo_list_agents(settings)
        allowed_ids = {
            str(r["id"])
            for r in agent_rows
            if can_access_record(
                viewer,
                owner_user_id=r.get("owner_user_id"),
                visibility=str(r.get("visibility") or "shared"),
            )
        }
        agents = [
            a
            for a in await hub.discover_agents(include_unavailable=True)
            if a.agent_id in allowed_ids or not allowed_ids
        ]
        approvals = [
            a
            for a in await approvals_svc.list_approvals(status="pending")
            if can_access_record(
                viewer,
                owner_user_id=a.get("owner_user_id"),
                visibility=str(a.get("visibility") or "adults"),
            )
        ]
        schedules = [
            s
            for s in await scheduler_svc.list_jobs(status="active", limit=50)
            if can_access_record(
                viewer,
                owner_user_id=s.get("owner_user_id"),
                visibility=str(s.get("visibility") or "shared"),
            )
        ]
        events, latest_event_id = await list_activity_delta(since_event_id, settings=settings)
        if viewer.role == "child":
            events = [
                ev
                for ev in events
                if (
                    str(ev.get("agent_id") or "") in allowed_ids
                    and str(ev.get("event_type") or "")
                    not in ("approval.created", "approval.resolved")
                    and (
                        not isinstance(ev.get("payload"), dict)
                        or not ev["payload"].get("user_id")
                        or str(ev["payload"].get("user_id")) == viewer.id
                    )
                )
            ]

        residents = [u.model_dump() for u in await auth.list_users(viewer=viewer) if u.is_active]

        drift_interval = int(settings.mcp_drift_check_sec)
        maintenance_snap = (
            maintenance_tracker.snapshot(interval_sec=drift_interval)
            if maintenance_tracker is not None
            else {"mcp_drift": {"interval_sec": drift_interval, "last_run_at": None}}
        )
        unread_attention = 0
        post_office_stats = {"inbound": 0, "outbound": 0}
        try:
            unread_attention = await count_unread_attention(
                settings.control_db_path("automation")
            )
        except Exception:
            unread_attention = 0
        try:
            post_office_stats = await get_telegram_post_counts(
                settings.control_db_path("audit_logs")
            )
        except Exception:
            post_office_stats = {"inbound": 0, "outbound": 0}

        return {
            "user": viewer.model_dump(),
            "residents": residents,
            "agents": [{"id": a.agent_id, **a.model_dump()} for a in agents],
            "pending_approvals": approvals,
            "active_schedules": schedules,
            "delta_events": events,
            "latest_event_id": latest_event_id,
            "maintenance": maintenance_snap,
            "unread_attention_count": unread_attention,
            "post_office_stats": post_office_stats,
        }

    @router.get("/agents")
    async def list_agents(
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        viewer = session_user(session)
        rows = [
            r
            for r in await repo_list_agents(settings)
            if can_access_record(
                viewer,
                owner_user_id=r.get("owner_user_id"),
                visibility=str(r.get("visibility") or "shared"),
            )
        ]
        await hub.resolve_all_agent_states(rows, graph_minion=graph_minion, minions=minions)
        return {"items": rows}

    # --- Disconnect-Safe SSE Chat & Session Catch-up ---
    @router.post("/chat/{agent_id}")
    async def chat_sse(
        agent_id: str,
        body: ChatRequest,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> StreamingResponse:
        await _require_agent_access(agent_id, session)
        viewer = session_user(session)
        session_id = body.session_id or new_ulid("sess")
        task_id = new_ulid("tsk")
        reg = hub.get_registered(agent_id)
        if reg is None:
            reg = await hub.ensure_awake(agent_id)
        if reg is None:
            state = await hub.resolve_agent_state(agent_id)
            raise _api_error(
                503,
                "AGENT_UNAVAILABLE",
                f"Agent '{agent_id}' is {state} right now.",
                retryable=(state in ("offline", "sleeping")),
            )
        if viewer.role == "child" and body.session_id:
            # Verify existing session belongs to this child before appending a turn
            await _proxy_worker_get(
                agent_id,
                f"/internal/sessions/{body.session_id}/messages",
                params={"limit": 1, "viewer_user_id": viewer.id},
            )
        hub.touch_activity(agent_id)

        stream_q: asyncio.Queue[tuple[str, dict[str, Any]] | None] = asyncio.Queue()

        def _extract_a2a_parts_text(status_obj: dict[str, Any]) -> str:
            parts = status_obj.get("message", {}).get("parts", [])
            return "".join(str(p.get("text", "")) for p in parts if p.get("text"))

        async def _execute_worker_turn() -> None:
            if on_chat_turn_start is not None:
                on_chat_turn_start()
            t_start = time.perf_counter()
            t_mem_ms = 0
            t_first_token_ms: int | None = None
            if village_bus is not None:
                village_bus.publish(
                    "bot.status_changed", {"agent_id": agent_id, "status": "working"}
                )
            outbound_text = body.message
            # Pre-turn memory recall for Butler Master (skip trivial greetings/short pings)
            _trivial = body.message.strip().lower().rstrip("!.?")
            _skip_recall = len(_trivial) < 8 or _trivial in {
                "hi",
                "hello",
                "hey",
                "yo",
                "ping",
                "test",
                "thanks",
                "thank you",
                "ok",
                "okay",
            }

            def _build_speaker_block() -> str:
                parts = [
                    f"[Speaker: {viewer.display_name} (user_id={viewer.id}, role={viewer.role})]"
                ]
                profile_bits: list[str] = []
                if viewer.relationship_label:
                    profile_bits.append(f"Role in family: {viewer.relationship_label}")
                if viewer.school_or_work:
                    profile_bits.append(f"School/Work: {viewer.school_or_work}")
                if viewer.dob:
                    profile_bits.append(f"DOB: {viewer.dob}")
                if viewer.email:
                    profile_bits.append(f"Email: {viewer.email}")
                if viewer.relationships:
                    rel_str = ", ".join(
                        f"{r.relation_type} {r.related_display_name}"
                        for r in viewer.relationships[:6]
                    )
                    profile_bits.append(f"Relationships: {rel_str}")
                personality_md = read_user_personality(viewer.id, settings).strip()
                if personality_md:
                    profile_bits.append(f"Personality:\n{personality_md[:1200]}")
                if profile_bits:
                    parts.append("[Speaker Profile]\n" + "\n".join(profile_bits))
                return "\n\n".join(parts)

            if agent_id == "master" and retrieval is not None and not _skip_recall:
                t_mem0 = time.perf_counter()
                try:
                    all_uids = (
                        [u.id for u in await auth.list_users()]
                        if viewer.role in ("owner", "adult")
                        else [viewer.id]
                    )
                    mem_tok = scope_token_for_user(
                        viewer.id,
                        role=viewer.role,
                        caller_agent_id="master",
                        all_user_ids=all_uids,
                    )
                    mem = await retrieval.retrieve(
                        mem_tok,
                        query=body.message,
                        max_tokens=400,
                        min_vector_score=0.52,
                    )
                    hits = mem.get("items") or mem.get("results") or []
                    from alberto.harvest.recall_format import (
                        format_memory_context,
                        recall_hit_tracker,
                    )
                    from alberto.stores.harvest import list_stale_agent_ids

                    stale_sources: set[str] = set()
                    try:
                        stale_sources = await list_stale_agent_ids(
                            settings.control_db_path("automation")
                        )
                    except Exception:  # noqa: BLE001
                        stale_sources = set()

                    lines, had_harvest = format_memory_context(
                        hits,
                        graph=getattr(retrieval, "_graph", None),
                        stale_sources=stale_sources,
                        max_tokens=400,
                    )
                    recall_hit_tracker.record(had_harvest=had_harvest)
                    speaker_hdr = _build_speaker_block()
                    if lines:
                        outbound_text = (
                            "[Relevant Memory Context]\n"
                            + "\n".join(lines)
                            + f"\n\n{speaker_hdr}"
                            + f"\n\n[User Message]\n{body.message}"
                        )
                    else:
                        outbound_text = f"{speaker_hdr}\n\n[User Message]\n{body.message}"
                except Exception as exc:  # noqa: BLE001
                    logger.warning("pre_turn_memory_recall_failed", error=type(exc).__name__)
                finally:
                    t_mem_ms = int(round((time.perf_counter() - t_mem0) * 1000.0))
            elif agent_id == "master":
                speaker_hdr = _build_speaker_block()
                outbound_text = f"{speaker_hdr}\n\n[User Message]\n{body.message}"
            elif memory_api is not None and agent_id.lower().startswith(
                ("maps", "openrouteservice", "open_meteo", "open-meteo")
            ):
                try:
                    all_uids = (
                        [u.id for u in await auth.list_users()]
                        if viewer.role in ("owner", "adult")
                        else [viewer.id]
                    )
                    place_tok = scope_token_for_user(
                        viewer.id,
                        role=viewer.role,
                        caller_agent_id="master",
                        all_user_ids=all_uids,
                    )
                    loc_dict = (
                        {"lat": body.client_location.lat, "lon": body.client_location.lon}
                        if body.client_location is not None
                        else None
                    )
                    places_block = memory_api.format_places_context(
                        place_tok, client_location=loc_dict
                    )
                    if places_block:
                        outbound_text = f"{places_block}\n\n{body.message}"
                except Exception as exc:  # noqa: BLE001
                    logger.warning("maps_saved_places_inject_failed", error=type(exc).__name__)

            payload = {
                "jsonrpc": "2.0",
                "id": task_id,
                "method": "SendStreamingMessage",
                "params": {
                    "message": {
                        "messageId": new_ulid("msg"),
                        "contextId": session_id,
                        "role": "ROLE_USER",
                        "parts": [{"text": outbound_text}],
                        "metadata": {
                            "user_id": viewer.id,
                            "display_name": viewer.display_name,
                            "role": viewer.role,
                            "enable_thinking": bool(body.enable_thinking),
                            "enable_subagent_thinking": bool(body.enable_subagent_thinking),
                            "voice_mode": bool(body.voice_mode),
                        },
                    }
                },
            }
            headers = {
                "A2A-Version": "1.0",
                "Authorization": f"Bearer {reg.worker_bearer_token}",
            }

            streamed_parts: list[str] = []
            final_reply = ""
            final_state: str | None = None

            async def _consume_worker_stream(cli: httpx.AsyncClient) -> None:
                nonlocal final_reply, final_state, t_first_token_ms
                async with cli.stream(
                    "POST", f"{reg.base_url}/", json=payload, headers=headers
                ) as resp:
                    resp.raise_for_status()
                    ctype = resp.headers.get("content-type", "")
                    if "text/event-stream" not in ctype:
                        raw_body = await resp.aread()
                        res_json = json.loads(raw_body.decode("utf-8"))
                        task_obj = res_json.get("result", {}).get("task", {})
                        status_obj = task_obj.get("status", {})
                        final_state = status_obj.get("state")
                        final_reply = _extract_a2a_parts_text(status_obj)
                        return

                    async for raw_line in resp.aiter_lines():
                        line = raw_line.strip()
                        if not line.startswith("data:"):
                            continue
                        data_str = line[5:].strip()
                        if not data_str:
                            continue
                        try:
                            ev = json.loads(data_str)
                        except json.JSONDecodeError:
                            continue
                        res_obj = ev.get("result")
                        if not isinstance(res_obj, dict):
                            continue
                        status_update = (
                            res_obj.get("statusUpdate")
                            or res_obj.get("status_update")
                            or (res_obj.get("task") or {})
                        )
                        status_obj = (
                            status_update.get("status", {})
                            if isinstance(status_update, dict)
                            else {}
                        )
                        if not isinstance(status_obj, dict):
                            continue
                        state = status_obj.get("state")
                        text = _extract_a2a_parts_text(status_obj)
                        if state == "TASK_STATE_WORKING" and text:
                            if t_first_token_ms is None:
                                t_first_token_ms = int(
                                    round((time.perf_counter() - t_start) * 1000.0)
                                )
                            streamed_parts.append(text)
                            stream_q.put_nowait(
                                (
                                    "delta",
                                    {
                                        "task_id": task_id,
                                        "session_id": session_id,
                                        "delta": text,
                                    },
                                )
                            )
                        elif state in (
                            "TASK_STATE_COMPLETED",
                            "TASK_STATE_INPUT_REQUIRED",
                            "TASK_STATE_FAILED",
                            "TASK_STATE_CANCELED",
                        ):
                            final_state = state
                            if text:
                                final_reply = text

            try:
                if http_client is not None:
                    await _consume_worker_stream(http_client)
                else:
                    async with httpx.AsyncClient(timeout=settings.default_task_timeout_sec) as cli:
                        await _consume_worker_stream(cli)

                reply_text = final_reply or "".join(streamed_parts)
                total_ms = int(round((time.perf_counter() - t_start) * 1000.0))

                # Exact oMLX/LLM usage reported by the worker's usage callback (None if unavailable)
                exact_usage: dict[str, Any] | None = None
                try:
                    usage_resp = await _proxy_worker_get(
                        agent_id, f"/internal/sessions/{session_id}/usage/latest"
                    )
                    raw_usage = usage_resp.get("usage")
                    if isinstance(raw_usage, dict):
                        exact_usage = {
                            "prompt_tokens": int(raw_usage.get("prompt_tokens") or 0),
                            "completion_tokens": int(raw_usage.get("completion_tokens") or 0),
                            "total_tokens": int(raw_usage.get("total_tokens") or 0),
                            "ttft_ms": raw_usage.get("ttft_ms"),
                            "tokens_per_sec": raw_usage.get("tokens_per_sec"),
                            "llm_calls": int(raw_usage.get("llm_calls") or 0),
                        }
                except Exception:  # noqa: BLE001
                    exact_usage = None
                logger.info(
                    "chat_turn_timing",
                    agent_id=agent_id,
                    memory_recall_ms=t_mem_ms,
                    ttft_ms=t_first_token_ms if t_first_token_ms is not None else total_ms,
                    total_ms=total_ms,
                    streamed_chunks=len(streamed_parts),
                )

                # Publish turn completion on shared Hub EventBus for reactive subscribers
                # Only completed turns qualify — never pending approvals, failures, or cancels.
                if reply_text and final_state == "TASK_STATE_COMPLETED" and event_bus is not None:
                    event_bus.publish(
                        "chat.turn_completed",
                        publisher_id="hub",
                        payload={
                            "session_id": session_id,
                            "agent_id": agent_id,
                            "user_id": viewer.id,
                            "display_name": viewer.display_name,
                            "role": viewer.role,
                            "user_msg": body.message,
                            "bot_reply": reply_text,
                        },
                    )

                stream_q.put_nowait(
                    (
                        "message",
                        {
                            "task_id": task_id,
                            "session_id": session_id,
                            "content": reply_text,
                            "state": final_state,
                            **({"usage": exact_usage} if exact_usage else {}),
                        },
                    )
                )
                stream_q.put_nowait(
                    (
                        "done",
                        {
                            "task_id": task_id,
                            "session_id": session_id,
                            **({"usage": exact_usage} if exact_usage else {}),
                        },
                    )
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                logger.warning("chat_turn_failed", agent_id=agent_id, error=type(exc).__name__)
                stream_q.put_nowait(("error", {"task_id": task_id, "error": type(exc).__name__}))
            finally:
                if on_chat_turn_end is not None:
                    on_chat_turn_end()
                stream_q.put_nowait(None)
                if village_bus is not None:
                    village_bus.publish(
                        "bot.status_changed", {"agent_id": agent_id, "status": "online"}
                    )

        hub.set_active_speaker(session_id, viewer)
        if body.client_location is not None:
            hub.set_active_location(
                session_id,
                {"lat": body.client_location.lat, "lon": body.client_location.lon},
                user_id=viewer.id,
            )
        bg_task = asyncio.create_task(_execute_worker_turn())
        bg_tasks[task_id] = (bg_task, viewer.id)

        def _cleanup_done(_t: asyncio.Task[Any]) -> None:
            bg_tasks.pop(task_id, None)
            hub.clear_active_speaker(session_id)
            hub.clear_active_location(session_id)

        bg_task.add_done_callback(_cleanup_done)

        async def _sse_stream() -> AsyncIterator[str]:
            started = json.dumps(
                {"task_id": task_id, "session_id": session_id, "agent_id": agent_id}
            )
            yield f"event: task_started\ndata: {started}\n\n"
            try:
                while True:
                    item = await stream_q.get()
                    if item is None:
                        break
                    ev_name, ev_data = item
                    yield f"event: {ev_name}\ndata: {json.dumps(ev_data)}\n\n"
            except asyncio.CancelledError:
                return

        return StreamingResponse(
            _sse_stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @router.post("/tasks/{task_id}/cancel")
    async def cancel_task(
        task_id: str,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        viewer = session_user(session)
        entry = bg_tasks.get(task_id)
        if entry is None:
            return {"canceled": False, "task_id": task_id}
        task, owner_uid = entry
        if viewer.role != "owner" and owner_uid != viewer.id:
            raise _api_error(403, "TASK_FORBIDDEN", "Cannot cancel another user's task")
        if task.done():
            return {"canceled": False, "task_id": task_id}
        task.cancel()
        return {"canceled": True, "task_id": task_id}

    async def _proxy_worker_get(
        agent_id: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        reg = hub.get_registered(agent_id)
        if reg is None:
            raise _api_error(503, "AGENT_OFFLINE", f"Agent '{agent_id}' is offline", retryable=True)
        headers = {"Authorization": f"Bearer {reg.worker_bearer_token}"}
        url = f"{reg.base_url}{path}"
        try:
            if http_client is not None:
                resp = await http_client.get(url, headers=headers, params=params)
            else:
                async with httpx.AsyncClient(timeout=10.0) as cli:
                    resp = await cli.get(url, headers=headers, params=params)
            resp.raise_for_status()
            return dict(resp.json())
        except httpx.TimeoutException as exc:
            raise _api_error(
                504,
                "AGENT_TIMEOUT",
                f"Agent '{agent_id}' timed out responding to {path}",
                retryable=True,
            ) from exc
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 403:
                raise _api_error(
                    403,
                    "SESSION_FORBIDDEN",
                    "Session belongs to another user",
                ) from exc
            raise _api_error(
                503,
                "AGENT_OFFLINE",
                f"Agent '{agent_id}' returned error {exc.response.status_code}",
                retryable=True,
            ) from exc
        except httpx.HTTPError as exc:
            raise _api_error(
                503,
                "AGENT_OFFLINE",
                f"Agent '{agent_id}' is unreachable right now",
                retryable=True,
            ) from exc

    @router.get("/agents/{agent_id}/sessions")
    async def list_agent_sessions(
        agent_id: str,
        limit: int = 25,
        user_id: str | None = None,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        await _require_agent_access(agent_id, session)
        viewer = session_user(session)
        eff_user_id = viewer.id if viewer.role == "child" else user_id
        params: dict[str, Any] = {"limit": limit}
        if eff_user_id:
            params["user_id"] = eff_user_id
        if hub.get_registered(agent_id) is None:
            # Bot is sleeping/offline: read sessions.db directly (0 MB RAM, no 503)
            sessions_db = settings.bot_sessions_db_path(agent_id)
            if not sessions_db.is_file():
                return {"items": []}
            try:
                from alberto.stores.worker import SessionStore
                from alberto.worker.server import _strip_injected_memory_context

                store = SessionStore(sessions_db)
                rows = await store.list_sessions(limit=limit, user_id=eff_user_id)
                for row in rows:
                    title = str(row.get("title") or "")
                    if title.startswith("[Relevant Memory Context]") or title.startswith(
                        "[Speaker: "
                    ):
                        cleaned = _strip_injected_memory_context(title)
                        row["title"] = cleaned if cleaned != title else "Chat"
                return {"items": rows}
            except (PermissionError, OSError):
                return {"items": []}
        return await _proxy_worker_get(agent_id, "/internal/sessions", params=params)

    @router.get("/sessions/{session_id}/messages")
    async def list_session_messages(
        session_id: str,
        agent_id: str = "master",
        after_id: str | None = None,
        limit: int = 50,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        await _require_agent_access(agent_id, session)
        viewer = session_user(session)
        params: dict[str, Any] = {"limit": limit}
        if after_id:
            params["after_id"] = after_id
        if viewer.role == "child":
            params["viewer_user_id"] = viewer.id
        if hub.get_registered(agent_id) is None:
            # Bot is sleeping/offline: read sessions.db directly with identical child ACL
            sessions_db = settings.bot_sessions_db_path(agent_id)
            if not sessions_db.is_file():
                return {"items": []}
            try:
                from alberto.stores.worker import SessionStore
                from alberto.worker.server import _strip_injected_memory_context

                store = SessionStore(sessions_db)
                if viewer.role == "child":
                    sess = await store.get_session(session_id)
                    if sess is not None and str(sess.get("user_id") or "usr_primary") != viewer.id:
                        raise _api_error(
                            403, "SESSION_FORBIDDEN", "Session belongs to another user"
                        )
                items = await store.list_messages(session_id, after_id=after_id, limit=limit)
                for item in items:
                    if item.get("role") == "user" and isinstance(item.get("content"), str):
                        item["content"] = _strip_injected_memory_context(item["content"])
                return {"items": items}
            except (PermissionError, OSError):
                return {"items": []}
        return await _proxy_worker_get(
            agent_id, f"/internal/sessions/{session_id}/messages", params=params
        )

    @router.post("/sessions/{session_id}/compact")
    async def compact_session(
        session_id: str,
        agent_id: str = "master",
        keep_recent: int | None = None,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        """Manually compact older turns of a session via Compaction Minion."""
        await _require_agent_access(agent_id, session)
        viewer = session_user(session)
        reg = hub.get_registered(agent_id)
        if reg is None:
            reg = await hub.ensure_awake(agent_id)
        if reg is None:
            state = await hub.resolve_agent_state(agent_id)
            raise _api_error(
                503,
                "AGENT_UNAVAILABLE",
                f"Agent '{agent_id}' is {state} right now.",
                retryable=(state in ("offline", "sleeping")),
            )
        headers = {"Authorization": f"Bearer {reg.worker_bearer_token}"}
        payload: dict[str, Any] = {"force": True}
        if keep_recent is not None:
            payload["keep_recent"] = keep_recent
        if viewer.role == "child":
            payload["viewer_user_id"] = viewer.id
        url = f"{reg.base_url}/internal/sessions/{session_id}/compact"
        try:
            if http_client is not None:
                resp = await http_client.post(url, headers=headers, json=payload)
            else:
                async with httpx.AsyncClient(timeout=60.0) as cli:
                    resp = await cli.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            return dict(resp.json())
        except httpx.TimeoutException as exc:
            raise _api_error(
                504,
                "COMPACTION_TIMEOUT",
                f"Compaction for '{agent_id}' timed out.",
                retryable=True,
            ) from exc
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 403:
                raise _api_error(
                    403,
                    "SESSION_FORBIDDEN",
                    "Session belongs to another user",
                ) from exc
            raise _api_error(
                503,
                "COMPACTION_FAILED",
                f"Agent '{agent_id}' returned error {exc.response.status_code} during compaction",
                retryable=True,
            ) from exc
        except httpx.HTTPError as exc:
            raise _api_error(
                503,
                "AGENT_OFFLINE",
                f"Agent '{agent_id}' is unreachable right now",
                retryable=True,
            ) from exc

    # --- LLM Endpoints & Live oMLX /v1/models Discovery ---
    @router.get("/llm-endpoints")
    async def list_llm_endpoints(
        _session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        return {"items": await repo_list_llm_endpoints(settings)}

    @router.post("/llm-endpoints")
    async def upsert_llm_endpoint(
        body: LLMEndpointCreate,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        # Preserve existing token_budget when caller does not send one.
        merged_extra = dict(body.extra_config or {})
        if "token_budget" not in merged_extra:
            existing_ep = await get_llm_endpoint(body.id, settings)
            if existing_ep is not None:
                try:
                    old_extra = json.loads(str(existing_ep.get("extra_config_json") or "{}"))
                    if isinstance(old_extra, dict) and "token_budget" in old_extra:
                        merged_extra["token_budget"] = old_extra["token_budget"]
                except Exception:  # noqa: BLE001
                    pass
        res = await repo_upsert_llm_endpoint(
            endpoint_id=body.id,
            display_name=body.display_name,
            provider_type=body.provider_type,
            base_url=body.base_url,
            default_model=body.default_model,
            is_default_master=body.is_default_master,
            is_default_specialist=body.is_default_specialist,
            extra_config=merged_extra,
            settings=settings,
        )
        if body.api_key:
            await vault.put_secret("llm_provider", body.id, "LLM_API_KEY", body.api_key)
        return res

    @router.put("/llm-endpoints/{endpoint_id}/budget")
    async def update_llm_endpoint_budget(
        endpoint_id: str,
        body: dict[str, Any],
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        from alberto.models.domain.llm import TokenBudgetConfig

        ep = await get_llm_endpoint(endpoint_id, settings)
        if ep is None:
            raise _api_error(404, "ENDPOINT_NOT_FOUND", f"LLM endpoint '{endpoint_id}' not found")
        budget = TokenBudgetConfig.model_validate(body)
        try:
            extra = json.loads(str(ep.get("extra_config_json") or "{}"))
            if not isinstance(extra, dict):
                extra = {}
        except Exception:  # noqa: BLE001
            extra = {}
        extra["token_budget"] = budget.model_dump()
        updated = await repo_upsert_llm_endpoint(
            endpoint_id=str(ep["id"]),
            display_name=str(ep["display_name"]),
            provider_type=str(ep["provider_type"]),
            base_url=ep.get("base_url"),
            default_model=ep.get("default_model"),
            is_default_master=bool(ep.get("is_default_master")),
            is_default_specialist=bool(ep.get("is_default_specialist")),
            extra_config=extra,
            settings=settings,
        )
        return {"endpoint": updated, "token_budget": budget.model_dump()}

    @router.get("/llm-endpoints/{endpoint_id}/models")
    async def discover_endpoint_models(
        endpoint_id: str,
        _session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        ep = await get_llm_endpoint(endpoint_id, settings)
        if ep is None:
            raise _api_error(404, "ENDPOINT_NOT_FOUND", f"LLM endpoint '{endpoint_id}' not found")
        base_url = str(ep["base_url"] or "").rstrip("/")
        if not base_url:
            fallback_models = [ep["default_model"]] if ep["default_model"] else []
            return {"endpoint_id": endpoint_id, "models": fallback_models}

        api_key = await vault.get_secret("llm_provider", endpoint_id, "LLM_API_KEY")
        if api_key is None and endpoint_id == settings.default_llm_endpoint_id:
            api_key = settings.default_llm_api_key.get_secret_value()
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        try:
            if http_client is not None:
                resp = await http_client.get(f"{base_url}/models", headers=headers, timeout=5.0)
            else:
                async with httpx.AsyncClient(timeout=5.0) as cli:
                    resp = await cli.get(f"{base_url}/models", headers=headers)
            resp.raise_for_status()
            data = resp.json().get("data", [])
            models = [str(m["id"]) for m in data if isinstance(m, dict) and "id" in m]
            return {"endpoint_id": endpoint_id, "models": models}
        except httpx.HTTPStatusError as exc:
            raise _api_error(
                502,
                "INFERENCE_UNREACHABLE",
                f"Endpoint '{endpoint_id}' returned HTTP {exc.response.status_code} "
                f"from {base_url}/models",
                retryable=True,
            ) from exc
        except httpx.HTTPError as exc:
            raise _api_error(
                502,
                "INFERENCE_UNREACHABLE",
                f"Failed to query {base_url}/models: {exc}",
                retryable=True,
            ) from exc

    # --- Integrations & Provisioning ---
    @router.get("/integrations/catalog")
    async def get_integrations_catalog(
        request: Request,
        response: Response,
        _session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> Any:
        etag = catalog_etag()
        if request.headers.get("if-none-match") == etag:
            return Response(status_code=304, headers={"ETag": etag})
        response.headers["ETag"] = etag
        return {
            "items": [preset.model_dump(mode="json") for preset in list_provider_presets()],
            "etag": etag,
        }

    @router.get("/integrations")
    async def list_integrations(
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        viewer = session_user(session)
        rows = [
            r
            for r in await repo_list_integrations(settings)
            if can_access_record(
                viewer,
                owner_user_id=r.get("owner_user_id"),
                visibility=str(r.get("visibility") or "shared"),
            )
        ]
        return {"items": rows}

    @router.post("/integrations")
    async def connect_integration(
        body: IntegrationCreateRequest,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        viewer = session_user(session)
        server_cfg = body.server_cfg
        if server_cfg is None:
            preset = get_provider_preset(body.provider_id)
            if preset is None:
                raise _api_error(
                    422,
                    "INVALID_INTEGRATION_CONFIG",
                    f"Unknown provider_id '{body.provider_id}' requires an explicit server_cfg",
                )
            try:
                server_cfg = build_preset_server_config(
                    preset,
                    url_override=body.url_override,
                    config_values=body.config_values,
                )
            except ValueError as exc:
                raise _api_error(422, "INVALID_INTEGRATION_CONFIG", str(exc)) from exc

        merged_secrets = dict(body.secrets or {})
        oauth_staging_id = (body.config_values or {}).get("OAUTH_STAGING_ID", "").strip()
        if oauth_staging_id and vault is not None:
            for secret_key in (
                "OAUTH_ACCESS_TOKEN",
                "OAUTH_REFRESH_TOKEN",
                "OAUTH_CLIENT_SECRET",
                "OAUTH_CLIENT_ID",
                "OAUTH_TOKEN_URL",
            ):
                if not merged_secrets.get(secret_key):
                    val = await vault.get_secret(
                        "integration_instance", oauth_staging_id, secret_key
                    )
                    if val:
                        merged_secrets[secret_key] = val

        resolved_auth_method: str | None = None
        if merged_secrets.get("OAUTH_ACCESS_TOKEN"):
            resolved_auth_method = "oauth2_pkce"
            has_auth_hdr = any(k.lower() == "authorization" for k in server_cfg.headers)
            if server_cfg.transport == "http" and not has_auth_hdr:
                server_cfg = server_cfg.model_copy(
                    update={
                        "headers": {
                            **server_cfg.headers,
                            "Authorization": "Bearer ${OAUTH_ACCESS_TOKEN}",
                        }
                    }
                )

        if (
            server_cfg.transport == "http"
            and server_cfg.url
            and "${" in server_cfg.url
            and not any(f"${{{k}}}" in server_cfg.url for k in merged_secrets)
        ):
            raise _api_error(
                422,
                "INVALID_INTEGRATION_CONFIG",
                "Missing required secret URL or MCP Endpoint URL for this integration.",
            )

        target_owner_id = (body.config_values or {}).get("OWNER_USER_ID", "").strip() or viewer.id

        resolved_endpoint_id = body.llm_endpoint_id
        resolved_model_name = body.model_name
        if not resolved_endpoint_id or not resolved_model_name:
            ep = (
                await get_llm_endpoint(resolved_endpoint_id, settings)
                if resolved_endpoint_id
                else next(
                    (
                        e
                        for e in await repo_list_llm_endpoints(settings)
                        if e.get("enabled") and e.get("is_default_specialist")
                    ),
                    None,
                )
            )
            if ep is not None:
                resolved_endpoint_id = resolved_endpoint_id or str(ep["id"])
                resolved_model_name = resolved_model_name or str(ep.get("default_model") or "")

        result = await provisioning.provision_mcp_integration(
            provider_id=body.provider_id,
            display_label=body.display_label,
            server_cfg=server_cfg,
            llm_endpoint_id=resolved_endpoint_id or settings.default_llm_endpoint_id,
            model_name=resolved_model_name or settings.default_llm_model,
            auth_method=resolved_auth_method,
            secrets=merged_secrets,
            vault=vault,
            owner_user_id=target_owner_id,
            visibility=default_personal_visibility(viewer),
        )
        return result.model_dump()

    @router.post("/provisioning/{agent_id}/activate")
    async def activate_provisioned_agent(
        agent_id: str,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        await _require_agent_access(agent_id, session)
        try:
            await provisioning.activate_agent(agent_id)
        except KeyError as exc:
            raise _api_error(404, "AGENT_NOT_FOUND", f"Agent '{agent_id}' not found") from exc
        spawned_port: int | None = None
        if launcher is not None:
            managed = await launcher.start_worker(agent_id)
            hub.register_worker(
                agent_id=managed.agent_id,
                role="specialist",
                base_url=managed.base_url,
                worker_bearer_token=managed.bearer_token,
                hub_token=managed.hub_token,
            )
            spawned_port = managed.port
        return {"agent_id": agent_id, "status": "active", "port": spawned_port}

    @router.get("/integrations/{integration_id}")
    async def get_integration_detail(
        integration_id: str,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        viewer = session_user(session)
        rows = await repo_list_integrations(settings)
        match = next((r for r in rows if r["id"] == integration_id), None)
        if match is None:
            raise _api_error(
                404, "INTEGRATION_NOT_FOUND", f"Integration '{integration_id}' not found"
            )
        if viewer.role == "child" and match.get("owner_user_id") != viewer.id:
            raise _api_error(
                403, "INTEGRATION_FORBIDDEN", "You can only view your own integrations"
            )
        secret_map = await vault.get_owner_secrets("integration_instance", integration_id)
        try:
            endpoint_cfg = json.loads(str(match.get("endpoint_config_json") or "{}"))
        except Exception:
            endpoint_cfg = {}
        return {
            **match,
            "endpoint_config": endpoint_cfg,
            "configured_secret_keys": sorted(secret_map.keys()),
        }

    @router.patch("/integrations/{integration_id}")
    async def update_integration(
        integration_id: str,
        body: IntegrationPatchRequest,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        viewer = session_user(session)
        rows = await repo_list_integrations(settings)
        match = next((r for r in rows if r["id"] == integration_id), None)
        if match is None:
            raise _api_error(
                404, "INTEGRATION_NOT_FOUND", f"Integration '{integration_id}' not found"
            )
        if viewer.role == "child" and match.get("owner_user_id") != viewer.id:
            raise _api_error(
                403, "INTEGRATION_FORBIDDEN", "You can only edit your own integrations"
            )

        updated_secret_keys: list[str] = []
        for skey, sval in (body.secrets or {}).items():
            clean_key = skey.strip()
            clean_val = sval.strip()
            if clean_key and clean_val:
                await vault.put_secret("integration_instance", integration_id, clean_key, clean_val)
                updated_secret_keys.append(clean_key)

        new_endpoint_cfg_json: str | None = None
        if body.url_override is not None or body.config_values is not None:
            try:
                cfg_obj = json.loads(str(match.get("endpoint_config_json") or "{}"))
                if not isinstance(cfg_obj, dict):
                    cfg_obj = {}
            except Exception:
                cfg_obj = {}
            if body.url_override is not None and body.url_override.strip():
                cfg_obj["url"] = body.url_override.strip()
            if body.config_values:
                env_obj = cfg_obj.get("env")
                if not isinstance(env_obj, dict):
                    env_obj = {}
                for k, v in body.config_values.items():
                    if k.strip():
                        env_obj[k.strip()] = v.strip()
                cfg_obj["env"] = env_obj
            new_endpoint_cfg_json = json.dumps(cfg_obj, sort_keys=True)

        updated = await repo_update_integration_config(
            integration_id,
            display_label=body.display_label,
            endpoint_config_json=new_endpoint_cfg_json,
            settings=settings,
        )
        if updated is None:
            raise _api_error(
                404, "INTEGRATION_NOT_FOUND", f"Integration '{integration_id}' not found"
            )

        # Restart linked worker if currently awake so updated secrets/env take effect immediately
        agent_id = updated.get("agent_id")
        restarted = False
        if agent_id and launcher is not None and hub.get_registered(str(agent_id)) is not None:
            hub.deregister_worker(str(agent_id))
            await launcher.stop_worker(str(agent_id))
            managed = await launcher.spawn_worker(str(agent_id))
            hub.register_worker(
                agent_id=str(agent_id),
                role="specialist",
                base_url=managed.base_url,
                worker_bearer_token=managed.bearer_token,
                hub_token=managed.hub_token,
            )
            restarted = True

        secret_map = await vault.get_owner_secrets("integration_instance", integration_id)
        return {
            **updated,
            "configured_secret_keys": sorted(secret_map.keys()),
            "updated_secret_keys": updated_secret_keys,
            "restarted": restarted,
        }

    @router.post("/integrations/{integration_id}/refresh")
    async def refresh_integration_tools(
        integration_id: str,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        viewer = session_user(session)
        rows = await repo_list_integrations(settings)
        match = next((r for r in rows if r["id"] == integration_id), None)
        if match is None:
            raise _api_error(
                404, "INTEGRATION_NOT_FOUND", f"Integration '{integration_id}' not found"
            )
        if viewer.role == "child" and match.get("owner_user_id") != viewer.id:
            raise _api_error(
                403,
                "INTEGRATION_FORBIDDEN",
                "You can only refresh your own integrations",
            )

        try:
            return await run_integration_refresh(
                match,
                settings=settings,
                vault=vault,
                provisioning=provisioning,
                hub=hub,
                launcher=launcher,
                source="manual",
            )
        except ValueError as exc:
            raise _api_error(400, "INVALID_ENDPOINT_CONFIG", str(exc)) from exc
        except Exception as exc:
            raise _api_error(
                502,
                "MCP_DISCOVERY_FAILED",
                f"Failed to query MCP server '{match.get('display_label')}': {exc}",
            ) from exc

    @router.delete("/integrations/{integration_id}")
    async def disconnect_integration(
        integration_id: str,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        viewer = session_user(session)
        if viewer.role == "child":
            rows = await repo_list_integrations(settings)
            match = next((r for r in rows if r["id"] == integration_id), None)
            if match is not None and match.get("owner_user_id") != viewer.id:
                raise _api_error(
                    403,
                    "INTEGRATION_FORBIDDEN",
                    "You can only disconnect your own integrations",
                )
        detached_agent_id = await provisioning.disconnect_integration(integration_id, vault=vault)
        if detached_agent_id is not None:
            hub.deregister_worker(detached_agent_id)
            if launcher is not None:
                await launcher.stop_worker(detached_agent_id)
            if bot_notes_svc is not None:
                await bot_notes_svc.delete_note(detached_agent_id)
        return {
            "disconnected": True,
            "integration_id": integration_id,
            "detached_agent_id": detached_agent_id,
        }

    # --- File Uploads (/api/v1/files) ---
    @router.post("/files")
    async def upload_file(
        file: UploadFile = File(...),  # noqa: B008
        purpose: str = Form(default="chat_attachment"),  # noqa: B008
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        viewer = session_user(session)
        if purpose not in ("chat_attachment", "memory_import"):
            raise _api_error(
                422, "INVALID_PURPOSE", "purpose must be chat_attachment or memory_import"
            )
        raw = await file.read()
        if len(raw) > MAX_UPLOAD_BYTES:
            raise _api_error(413, "FILE_TOO_LARGE", "Maximum file size is 25 MB")

        file_id = new_ulid("fil")
        sha256 = hashlib.sha256(raw).hexdigest()
        safe_name = Path(file.filename or "upload.bin").name
        rel_path = f"{file_id}_{safe_name}"
        dest = settings.files_dir / rel_path
        atomic_write_bytes(dest, raw, mode=0o600)

        await record_uploaded_file(
            file_id=file_id,
            filename=safe_name,
            mime_type=file.content_type or "application/octet-stream",
            byte_size=len(raw),
            sha256=sha256,
            storage_rel_path=rel_path,
            purpose=purpose,
            owner_user_id=viewer.id,
            visibility=default_personal_visibility(viewer),
            settings=settings,
        )
        return {
            "file_id": file_id,
            "filename": safe_name,
            "mime_type": file.content_type or "application/octet-stream",
            "byte_size": len(raw),
            "sha256": sha256,
            "purpose": purpose,
        }

    @router.get("/files/{file_id}")
    async def download_file(
        file_id: str,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> FileResponse:
        viewer = session_user(session)
        row = await get_uploaded_file(file_id, settings)
        if row is None:
            raise _api_error(404, "FILE_NOT_FOUND", f"File '{file_id}' not found")
        if not can_access_record(
            viewer,
            owner_user_id=row.get("owner_user_id"),
            visibility=str(row.get("visibility") or "shared"),
        ):
            raise _api_error(403, "FILE_FORBIDDEN", f"File '{file_id}' is not accessible")
        full_path = settings.files_dir / str(row["storage_rel_path"])
        if not full_path.exists():
            raise _api_error(404, "FILE_MISSING", "Uploaded file missing on disk")
        return FileResponse(
            path=full_path,
            filename=str(row["filename"]),
            media_type=str(row["mime_type"]),
        )

    # --- Schedules CRUD (/api/v1/schedules) ---
    @router.get("/schedules")
    async def list_schedules(
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        viewer = session_user(session)
        items = [
            s
            for s in await scheduler_svc.list_jobs()
            if can_access_record(
                viewer,
                owner_user_id=s.get("owner_user_id"),
                visibility=str(s.get("visibility") or "shared"),
            )
        ]
        return {"items": items}

    @router.post("/schedules")
    async def create_schedule(
        body: ScheduleCreateRequest,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        viewer = session_user(session)
        eff_run_at = body.run_at
        if body.delay_seconds is not None:
            eff_run_at = (
                datetime.now(UTC) + timedelta(seconds=int(body.delay_seconds))
            ).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        try:
            created = await scheduler_svc.create_job(
                title=body.title,
                schedule_kind=body.schedule_kind,
                run_at=eff_run_at,
                cron_expr=body.cron_expr,
                timezone=body.timezone,
                action_mode=body.action_mode,
                target_agent_id=body.target_agent_id,
                prompt_or_message=body.prompt_or_message,
                created_by=body.created_by,
                owner_user_id=viewer.id,
                visibility=default_personal_visibility(viewer),
                thinking_mode=body.thinking_mode,
            )
        except ValueError as exc:
            raise _api_error(422, "INVALID_SCHEDULE", str(exc)) from exc
        if on_schedule_changed is not None:
            on_schedule_changed()
        return created

    @router.patch("/schedules/{schedule_id}")
    async def patch_schedule(
        schedule_id: str,
        body: SchedulePatchRequest,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        viewer = session_user(session)
        if viewer.role == "child":
            jobs = await scheduler_svc.list_jobs(limit=500)
            match = next((j for j in jobs if j["id"] == schedule_id), None)
            if match is not None and match.get("owner_user_id") != viewer.id:
                raise _api_error(
                    403, "SCHEDULE_FORBIDDEN", "Cannot modify another person's schedule"
                )
        eff_run_at = body.run_at
        eff_status = body.status
        if body.delay_seconds is not None:
            eff_run_at = (
                datetime.now(UTC) + timedelta(seconds=int(body.delay_seconds))
            ).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
            if eff_status is None:
                eff_status = "active"
        updated = await scheduler_svc.patch_job(
            schedule_id,
            title=body.title,
            status=eff_status,
            cron_expr=body.cron_expr,
            run_at=eff_run_at,
            prompt_or_message=body.prompt_or_message,
            thinking_mode=body.thinking_mode,
        )
        if updated is None:
            raise _api_error(404, "SCHEDULE_NOT_FOUND", f"Schedule '{schedule_id}' not found")
        if on_schedule_changed is not None:
            on_schedule_changed()
        return updated

    @router.delete("/schedules/{schedule_id}")
    async def delete_schedule(
        schedule_id: str,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        viewer = session_user(session)
        if viewer.role == "child":
            jobs = await scheduler_svc.list_jobs(limit=500)
            match = next((j for j in jobs if j["id"] == schedule_id), None)
            if match is not None and match.get("owner_user_id") != viewer.id:
                raise _api_error(
                    403, "SCHEDULE_FORBIDDEN", "Cannot delete another person's schedule"
                )
        deleted = await scheduler_svc.delete_job(schedule_id)
        if not deleted:
            raise _api_error(404, "SCHEDULE_NOT_FOUND", f"Schedule '{schedule_id}' not found")
        if on_schedule_changed is not None:
            on_schedule_changed()
        return {"deleted": True, "id": schedule_id}

    # --- Approvals & Per-Bot Runtime Controls ---
    @router.get("/approvals")
    async def list_approvals(
        status: str | None = None,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        viewer = session_user(session)
        agents = await repo_list_agents(settings=settings)
        agent_names = {str(a["id"]): str(a.get("name") or a["id"]) for a in agents}
        items = [
            {
                **a,
                "agent_name": agent_names.get(
                    str(a.get("agent_id") or ""), str(a.get("agent_id") or "")
                ),
            }
            for a in await approvals_svc.list_approvals(status=status)
            if can_access_record(
                viewer,
                owner_user_id=a.get("owner_user_id"),
                visibility=str(a.get("visibility") or "adults"),
            )
        ]
        return {"items": items}

    @router.post("/approvals/{approval_id}/resolve")
    async def resolve_approval(
        approval_id: str,
        body: ApprovalDecisionRequest,
        session: ClientSessionInfo = Depends(require_adult),  # noqa: B008
    ) -> dict[str, Any]:
        viewer = session_user(session)
        if body.decision not in ("approved", "denied"):
            raise _api_error(422, "INVALID_DECISION", "decision must be 'approved' or 'denied'")
        try:
            res = await approvals_svc.decide_approval(
                approval_id=approval_id,
                decision="approved" if body.decision == "approved" else "denied",
                supplied_tool_args_hash=body.tool_args_hash,
                decided_by=f"{viewer.username}:{viewer.id}",
            )
        except ApprovalTamperError as exc:
            raise _api_error(409, "APPROVAL_HASH_MISMATCH", str(exc)) from exc
        except ApprovalError as exc:
            msg = str(exc)
            status_code = 404 if "not found" in msg.lower() else 409
            code = "APPROVAL_NOT_FOUND" if status_code == 404 else "APPROVAL_EXPIRED"
            raise _api_error(status_code, code, msg) from exc
        if village_bus is not None:
            village_bus.publish(
                "approval.resolved",
                {"approval_id": approval_id, "decision": body.decision},
            )
        target_agent_id = str(res.get("agent_id") or "")
        target_thread_id = str(res.get("thread_id") or "")
        if target_agent_id and target_thread_id:
            worker = hub.get_registered(target_agent_id)
            if worker is None and hub._wake_worker is not None:
                try:
                    worker = await hub._wake_worker(target_agent_id)
                except Exception:
                    worker = None
            if worker is not None:
                try:
                    headers = {"Authorization": f"Bearer {worker.worker_bearer_token}"}
                    async with httpx.AsyncClient(timeout=60.0) as cli:
                        resume_resp = await cli.post(
                            f"{worker.base_url}/internal/resume/{target_thread_id}",
                            headers=headers,
                            json={
                                "approved": body.decision == "approved",
                                "tool_args_hash": body.tool_args_hash,
                            },
                        )
                        if resume_resp.status_code == 200:
                            res["reply"] = resume_resp.json().get("reply", "")
                        else:
                            res["resume_error"] = (
                                f"Worker resume returned {resume_resp.status_code}: "
                                f"{resume_resp.text[:200]}"
                            )
                except Exception as exc:
                    res["resume_error"] = str(exc)
        return res

    @router.patch("/agents/{agent_id}")
    async def patch_agent_metadata(
        agent_id: str,
        body: AgentMetadataPatchRequest,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        clean_name: str | None = None
        if body.name is not None:
            if is_oob_agent(agent_id):
                raise _api_error(
                    403,
                    "OOB_AGENT_IMMUTABLE",
                    f"Built-in OOB agent '{agent_id}' cannot be renamed",
                )
            clean_name = body.name.strip()
            if not clean_name:
                raise _api_error(422, "INVALID_AGENT_NAME", "Agent name must not be empty")
        clean_summary = body.summary.strip() if body.summary is not None else None
        if clean_name is None and clean_summary is None:
            raise _api_error(422, "EMPTY_PATCH", "Provide at least 'name' or 'summary'")

        updated = await repo_rename_agent(
            agent_id,
            name=clean_name,
            summary=clean_summary,
            settings=settings,
        )
        if updated is None:
            raise _api_error(404, "AGENT_NOT_FOUND", f"Agent '{agent_id}' not found")
        if village_bus is not None and clean_name is not None:
            village_bus.publish(
                "agent.renamed",
                {"agent_id": agent_id, "name": updated["name"]},
            )
        return updated

    @router.patch("/agents/{agent_id}/runtime")
    async def patch_agent_runtime(
        agent_id: str,
        body: AgentRuntimePatchRequest,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        updated = await repo_patch_agent_runtime(
            agent_id,
            llm_endpoint_id=body.llm_endpoint_id,
            model_name=body.model_name,
            settings=settings,
        )
        if updated is None:
            raise _api_error(404, "AGENT_NOT_FOUND", f"Agent '{agent_id}' not found")
        return updated

    @router.post("/agents/{agent_id}/restart")
    async def restart_agent(
        agent_id: str,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        if launcher is not None:
            await launcher.stop_worker(agent_id)
            managed = await launcher.start_worker(agent_id)
            hub.register_worker(
                agent_id=managed.agent_id,
                role="master" if agent_id == "master" else "specialist",
                base_url=managed.base_url,
                worker_bearer_token=managed.bearer_token,
                hub_token=managed.hub_token,
            )
        if village_bus is not None:
            village_bus.publish("bot.status_changed", {"agent_id": agent_id, "status": "online"})
        return {"restarted": True, "agent_id": agent_id}

    @router.get("/agents/{agent_id}/journal")
    async def get_agent_journal(
        agent_id: str,
        limit: int = 30,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        try:
            entries = read_bot_journal(agent_id, settings=settings, limit=max(1, min(100, limit)))
            return {"agent_id": agent_id, "entries": entries}
        except ValueError as exc:
            raise _api_error(422, "INVALID_AGENT_ID", str(exc)) from exc

    @router.get("/agents/{agent_id}/files")
    async def get_agent_prompt_files(
        agent_id: str,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        try:
            return read_bot_prompt_files(agent_id, settings=settings)
        except ValueError as exc:
            raise _api_error(422, "INVALID_AGENT_ID", str(exc)) from exc

    @router.put("/agents/{agent_id}/files")
    async def update_agent_prompt_files(
        agent_id: str,
        body: BotPromptFilesRequest,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        try:
            result = write_bot_prompt_files(
                agent_id,
                prompt_md=body.prompt_md,
                skills_md=body.skills_md,
                soul_md=body.soul_md,
                settings=settings,
            )
            if body.soul_md is not None and village_bus is not None:
                village_bus.publish(
                    "agent.soul_updated",
                    {"agent_id": agent_id, "soul": result.get("soul", {})},
                )
            return result
        except ValueError as exc:
            raise _api_error(422, "INVALID_AGENT_ID", str(exc)) from exc

    @router.get("/village/soul-director")
    async def get_soul_director_status(
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        if soul_director is None:
            return {"mode": "off", "running": False, "active_viewers": 0}
        return dict(soul_director.status_snapshot())

    @router.put("/village/soul-director")
    async def update_soul_director_config(
        body: SoulDirectorPatchRequest,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        if soul_director is None:
            raise _api_error(503, "SOUL_DIRECTOR_UNAVAILABLE", "SoulDirector is unavailable")
        soul_director.update_config(body.model_dump(exclude_unset=True))
        return dict(soul_director.status_snapshot())

    @router.get("/system/events/metrics")
    async def get_event_bus_metrics(
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        if event_bus is None:
            raise _api_error(503, "EVENT_BUS_UNAVAILABLE", "Event bus is unavailable")
        return {
            "event_bus": event_bus.metrics(),
            "village_latest_event_id": village_bus.latest_event_id if village_bus else 0,
        }

    @router.get("/system/events/dlq")
    async def list_event_bus_dlq(
        include_replayed: bool = False,
        limit: int = 50,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        items = await list_event_dlq(
            settings.control_db_path("runtime_state"),
            include_replayed=include_replayed,
            limit=limit,
        )
        return {"items": items}

    @router.post("/system/events/dlq/{dlq_id}/replay")
    async def replay_event_bus_dlq(
        dlq_id: str,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        if event_bus is None:
            raise _api_error(503, "EVENT_BUS_UNAVAILABLE", "Event bus is unavailable")
        rt_db = settings.control_db_path("runtime_state")
        entry = await get_event_dlq(rt_db, dlq_id)
        if entry is None:
            raise _api_error(404, "DLQ_NOT_FOUND", f"DLQ entry '{dlq_id}' not found")
        ev = event_bus.publish(
            str(entry["topic"]),
            publisher_id="hub",
            payload=dict(entry.get("payload") or {}),
            correlation_id=str(entry.get("correlation_id") or ""),
            causation_id=str(entry.get("event_id") or ""),
        )
        await mark_event_dlq_replayed(rt_db, dlq_id)
        return {"replayed": True, "dlq_id": dlq_id, "event_id": ev.event_id}

    @router.get("/tools/mcp")
    async def list_mcp_tools(
        _session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        items = await repo_list_all_mcp_tools(settings=settings)
        return {"items": items}

    @router.patch("/tools/mcp/{agent_id}/{tool_name}")
    async def patch_mcp_tool(
        agent_id: str,
        tool_name: str,
        body: dict[str, Any],
        _session: ClientSessionInfo = Depends(require_adult),  # noqa: B008
    ) -> dict[str, Any]:
        enabled = body.get("enabled") if isinstance(body.get("enabled"), bool) else None
        req_apr = (
            body.get("requires_approval")
            if isinstance(body.get("requires_approval"), bool)
            else None
        )
        updated = await repo_update_mcp_tool_permission(
            agent_id,
            tool_name,
            enabled=enabled,
            requires_approval=req_apr,
            settings=settings,
        )
        if updated is None:
            raise _api_error(
                404, "TOOL_NOT_FOUND", f"Tool '{tool_name}' not found for '{agent_id}'"
            )
        return updated

    return router
