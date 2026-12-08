"""Shared /api/v1 core endpoints (Web Console & Flutter Mobile) — zero inline SQL."""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from alberto.agents.bots.memory import (
    CallerScopeToken,
    RetrievalEngine,
)
from alberto.agents.minions import GraphMinionService
from alberto.api.v1.auth import make_require_owner
from alberto.api.v1.village_ws import VillageEventBus
from alberto.core.bot_files import read_bot_prompt_files, write_bot_prompt_files
from alberto.core.config import Settings
from alberto.core.fs import atomic_write_bytes
from alberto.core.ids import new_ulid
from alberto.core.logging import get_logger
from alberto.core.vault import CredentialVault
from alberto.events.scheduler import DeterministicScheduler
from alberto.hub.approvals import ApprovalError, ApprovalService, ApprovalTamperError
from alberto.hub.auth import AuthService
from alberto.hub.mesh import MeshHub
from alberto.launcher.supervisor import WorkerLauncher
from alberto.models.api.auth import ClientSessionInfo
from alberto.models.api.v1 import (
    ChatRequest,
    IntegrationCreateRequest,
    LLMEndpointCreate,
    ScheduleCreateRequest,
    SchedulePatchRequest,
)
from alberto.provisioning.service import ProvisioningService
from alberto.stores.control import (
    get_uploaded_file,
    list_activity_delta,
    record_uploaded_file,
)
from alberto.stores.registry import (
    get_llm_endpoint,
)
from alberto.stores.registry import (
    list_agents as repo_list_agents,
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


class BotPromptFilesRequest(BaseModel):
    prompt_md: str | None = None
    skills_md: str | None = None


def _api_error(
    status_code: int, code: str, message: str, *, retryable: bool = False
) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={
            "error": {
                "code": code,
                "message": message,
                "retryable": retryable,
                "request_id": new_ulid("req"),
            }
        },
    )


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
    graph_minion: GraphMinionService | None = None,
) -> APIRouter:
    """Create shared /api/v1 core router."""
    router = APIRouter(prefix="/api/v1", tags=["v1"])
    require_owner = make_require_owner(auth)
    bg_tasks: dict[str, asyncio.Task[Any]] = {}
    approvals_svc = ApprovalService.from_settings(settings)
    scheduler_svc = DeterministicScheduler.from_settings(settings)

    # Single-concurrency non-blocking observer queue forwarding turns to memory-agent
    observer_queue: asyncio.Queue[tuple[str, str, str, str]] = asyncio.Queue(maxsize=32)
    observer_worker_ref: list[asyncio.Task[None]] = []

    async def _memory_observer_loop() -> None:
        while True:
            sess_id, src_agent, user_msg, bot_reply = await observer_queue.get()
            try:
                if hub.get_registered("memory-agent") is not None:
                    obs_prompt = (
                        "[Conversation Observer]\n"
                        f"Source Agent: {src_agent}\n"
                        f"User: {user_msg}\n"
                        f"Assistant: {bot_reply[:800]}\n\n"
                        "Evaluate if any durable fact, entity, or preference is worth storing. "
                        "If worth storing in the Knowledge Graph, call extract_to_graph(text) "
                        "so Graph Minion extracts typed nodes & edges. Use save_note for "
                        "narrative notes, or reply NO_MEMORY if trivial."
                    )
                    await hub.ask_bot(
                        target_agent_id="memory-agent",
                        instruction=obs_prompt,
                        caller_agent_id="master",
                        caller_role="master",
                        hop_count=0,
                        context_id=f"obs_{sess_id}",
                    )
                elif graph_minion is not None:
                    await graph_minion.extract_from_turn(
                        caller_agent_id=src_agent,
                        user_msg=user_msg,
                        bot_reply=bot_reply,
                    )
            except Exception as exc:  # noqa: BLE001
                logger.warning("memory_observer_failed", error=type(exc).__name__)
            finally:
                observer_queue.task_done()

    def _enqueue_memory_observation(
        sess_id: str, src_agent: str, user_msg: str, bot_reply: str
    ) -> None:
        if src_agent == "memory-agent" or len(user_msg.strip()) < 15:
            return
        if graph_minion is None and hub.get_registered("memory-agent") is None:
            return
        if not observer_worker_ref or observer_worker_ref[0].done():
            observer_worker_ref[:] = [asyncio.create_task(_memory_observer_loop())]
        try:
            observer_queue.put_nowait((sess_id, src_agent, user_msg, bot_reply))
        except asyncio.QueueFull:
            pass

    @router.get("/health")
    async def health() -> dict[str, Any]:
        return {"status": "ok", "service": "alberto-mesh-hub", "version": "0.1.0"}

    @router.get("/bootstrap")
    async def bootstrap(
        since_event_id: int = 0,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        agents = await hub.discover_agents(include_unavailable=True)
        approvals = await approvals_svc.list_approvals(status="pending")
        schedules = await scheduler_svc.list_jobs(status="active", limit=50)
        events, latest_event_id = await list_activity_delta(since_event_id, settings=settings)

        return {
            "agents": [{"id": a.agent_id, **a.model_dump()} for a in agents],
            "pending_approvals": approvals,
            "active_schedules": schedules,
            "delta_events": events,
            "latest_event_id": latest_event_id,
        }

    @router.get("/agents")
    async def list_agents(
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        rows = await repo_list_agents(settings)
        for row in rows:
            if row.get("category") == "minion":
                row["status"] = "online" if row.get("lifecycle_status") == "active" else "offline"
            else:
                row["status"] = await hub.resolve_agent_state(str(row["id"]))
        return {"items": rows}

    # --- Disconnect-Safe SSE Chat & Session Catch-up ---
    @router.post("/chat/{agent_id}")
    async def chat_sse(
        agent_id: str,
        body: ChatRequest,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> StreamingResponse:
        session_id = body.session_id or new_ulid("sess")
        task_id = new_ulid("tsk")
        reg = hub.get_registered(agent_id)
        if reg is None:
            state = await hub.resolve_agent_state(agent_id)
            raise _api_error(
                503,
                "AGENT_UNAVAILABLE",
                f"Agent '{agent_id}' is {state} right now.",
                retryable=(state == "offline"),
            )

        async def _execute_worker_turn() -> dict[str, Any]:
            if village_bus is not None:
                village_bus.publish(
                    "bot.status_changed", {"agent_id": agent_id, "status": "working"}
                )
            outbound_text = body.message
            # Pre-turn memory recall for Butler Master
            if agent_id == "master" and retrieval is not None:
                try:
                    owner_tok = CallerScopeToken(
                        caller_role="master",
                        caller_agent_id="master",
                        authorized_scope_keys=frozenset({"global:system", "user:usr_primary"}),
                        include_restricted=False,
                    )
                    mem = await retrieval.retrieve(owner_tok, query=body.message, max_tokens=400)
                    hits = mem.get("items") or mem.get("results") or []
                    lines = [
                        f"- {h.get('statement') or h.get('text')}"
                        for h in hits[:4]
                        if h.get("statement") or h.get("text")
                    ]
                    if lines:
                        outbound_text = (
                            "[Relevant Memory Context]\n"
                            + "\n".join(lines)
                            + f"\n\n[User Message]\n{body.message}"
                        )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("pre_turn_memory_recall_failed", error=type(exc).__name__)

            payload = {
                "jsonrpc": "2.0",
                "id": task_id,
                "method": "SendMessage",
                "params": {
                    "message": {
                        "messageId": new_ulid("msg"),
                        "contextId": session_id,
                        "role": "ROLE_USER",
                        "parts": [{"text": outbound_text}],
                    }
                },
            }
            headers = {
                "A2A-Version": "1.0",
                "Authorization": f"Bearer {reg.worker_bearer_token}",
            }
            try:
                if http_client is not None:
                    resp = await http_client.post(
                        f"{reg.base_url}/", json=payload, headers=headers
                    )
                else:
                    async with httpx.AsyncClient(
                        timeout=settings.default_task_timeout_sec
                    ) as cli:
                        resp = await cli.post(f"{reg.base_url}/", json=payload, headers=headers)
                resp.raise_for_status()
                res_json = dict(resp.json())

                # Non-blocking background handoff to memory-agent (uses its own LLM + prompt.md)
                task_obj = res_json.get("result", {}).get("task", {})
                parts = task_obj.get("status", {}).get("message", {}).get("parts", [])
                reply_text = "\n".join(str(p.get("text", "")) for p in parts if p.get("text"))
                if reply_text:
                    _enqueue_memory_observation(session_id, agent_id, body.message, reply_text)

                return res_json
            finally:
                if village_bus is not None:
                    village_bus.publish(
                        "bot.status_changed", {"agent_id": agent_id, "status": "online"}
                    )

        bg_task = asyncio.create_task(_execute_worker_turn())
        bg_tasks[task_id] = bg_task

        def _cleanup_done(_t: asyncio.Task[Any]) -> None:
            bg_tasks.pop(task_id, None)

        bg_task.add_done_callback(_cleanup_done)

        async def _sse_stream() -> AsyncIterator[str]:
            started = json.dumps(
                {"task_id": task_id, "session_id": session_id, "agent_id": agent_id}
            )
            yield f"event: task_started\ndata: {started}\n\n"
            try:
                rpc_res = await asyncio.shield(bg_task)
                task_obj = rpc_res.get("result", {}).get("task", {})
                status_obj = task_obj.get("status", {})
                parts = status_obj.get("message", {}).get("parts", [])
                reply = "\n".join(str(p.get("text", "")) for p in parts if p.get("text"))
                msg_payload = json.dumps(
                    {
                        "task_id": task_id,
                        "session_id": session_id,
                        "content": reply,
                        "state": status_obj.get("state"),
                    }
                )
                done_payload = json.dumps({"task_id": task_id, "session_id": session_id})
                yield f"event: message\ndata: {msg_payload}\n\n"
                yield f"event: done\ndata: {done_payload}\n\n"
            except asyncio.CancelledError:
                return
            except Exception as exc:  # noqa: BLE001
                yield (
                    f"event: error\n"
                    f"data: {json.dumps({'task_id': task_id, 'error': type(exc).__name__})}\n\n"
                )

        return StreamingResponse(_sse_stream(), media_type="text/event-stream")

    @router.post("/tasks/{task_id}/cancel")
    async def cancel_task(
        task_id: str,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        task = bg_tasks.get(task_id)
        if task is None or task.done():
            return {"canceled": False, "task_id": task_id}
        task.cancel()
        return {"canceled": True, "task_id": task_id}

    @router.get("/agents/{agent_id}/sessions")
    async def list_agent_sessions(
        agent_id: str,
        limit: int = 25,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        reg = hub.get_registered(agent_id)
        if reg is None:
            raise _api_error(503, "AGENT_OFFLINE", f"Agent '{agent_id}' is offline", retryable=True)
        headers = {"Authorization": f"Bearer {reg.worker_bearer_token}"}
        url = f"{reg.base_url}/internal/sessions?limit={limit}"
        if http_client is not None:
            resp = await http_client.get(url, headers=headers)
        else:
            async with httpx.AsyncClient(timeout=10.0) as cli:
                resp = await cli.get(url, headers=headers)
        resp.raise_for_status()
        return dict(resp.json())

    @router.get("/sessions/{session_id}/messages")
    async def list_session_messages(
        session_id: str,
        agent_id: str = "master",
        after_id: str | None = None,
        limit: int = 50,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        reg = hub.get_registered(agent_id)
        if reg is None:
            raise _api_error(503, "AGENT_OFFLINE", f"Agent '{agent_id}' is offline", retryable=True)
        headers = {"Authorization": f"Bearer {reg.worker_bearer_token}"}
        params: dict[str, Any] = {"limit": limit}
        if after_id:
            params["after_id"] = after_id
        url = f"{reg.base_url}/internal/sessions/{session_id}/messages"
        if http_client is not None:
            resp = await http_client.get(url, headers=headers, params=params)
        else:
            async with httpx.AsyncClient(timeout=10.0) as cli:
                resp = await cli.get(url, headers=headers, params=params)
        resp.raise_for_status()
        return dict(resp.json())

    # --- LLM Endpoints & Live oMLX /v1/models Discovery ---
    @router.get("/llm-endpoints")
    async def list_llm_endpoints(
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        return {"items": await repo_list_llm_endpoints(settings)}

    @router.post("/llm-endpoints")
    async def upsert_llm_endpoint(
        body: LLMEndpointCreate,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        res = await repo_upsert_llm_endpoint(
            endpoint_id=body.id,
            display_name=body.display_name,
            provider_type=body.provider_type,
            base_url=body.base_url,
            default_model=body.default_model,
            is_default_master=body.is_default_master,
            is_default_specialist=body.is_default_specialist,
            extra_config=body.extra_config,
            settings=settings,
        )
        if body.api_key:
            await vault.put_secret("llm_provider", body.id, "LLM_API_KEY", body.api_key)
        return res

    @router.get("/llm-endpoints/{endpoint_id}/models")
    async def discover_endpoint_models(
        endpoint_id: str,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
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
        except httpx.HTTPError as exc:
            raise _api_error(
                502,
                "INFERENCE_UNREACHABLE",
                f"Failed to query {base_url}/models: {exc}",
                retryable=True,
            ) from exc

    # --- Integrations & Provisioning ---
    @router.get("/integrations")
    async def list_integrations(
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        return {"items": await repo_list_integrations(settings)}

    @router.post("/integrations")
    async def connect_integration(
        body: IntegrationCreateRequest,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        result = await provisioning.provision_mcp_integration(
            provider_id=body.provider_id,
            display_label=body.display_label,
            server_cfg=body.server_cfg,
            llm_endpoint_id=body.llm_endpoint_id or settings.default_llm_endpoint_id,
            model_name=body.model_name or settings.default_llm_model,
        )
        return result.model_dump()

    @router.post("/provisioning/{agent_id}/activate")
    async def activate_provisioned_agent(
        agent_id: str,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        await provisioning.activate_agent(agent_id)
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

    @router.delete("/integrations/{integration_id}")
    async def disconnect_integration(
        integration_id: str,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        detached_agent_id = await provisioning.disconnect_integration(integration_id, vault=vault)
        if detached_agent_id is not None:
            hub.deregister_worker(detached_agent_id)
            if launcher is not None:
                await launcher.stop_worker(detached_agent_id)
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
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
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
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> FileResponse:
        row = await get_uploaded_file(file_id, settings)
        if row is None:
            raise _api_error(404, "FILE_NOT_FOUND", f"File '{file_id}' not found")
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
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        return {"items": await scheduler_svc.list_jobs()}

    @router.post("/schedules")
    async def create_schedule(
        body: ScheduleCreateRequest,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        try:
            return await scheduler_svc.create_job(
                title=body.title,
                schedule_kind=body.schedule_kind,
                run_at=body.run_at,
                cron_expr=body.cron_expr,
                timezone=body.timezone,
                action_mode=body.action_mode,
                target_agent_id=body.target_agent_id,
                prompt_or_message=body.prompt_or_message,
                created_by=body.created_by,
            )
        except ValueError as exc:
            raise _api_error(422, "INVALID_SCHEDULE", str(exc)) from exc

    @router.patch("/schedules/{schedule_id}")
    async def patch_schedule(
        schedule_id: str,
        body: SchedulePatchRequest,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        updated = await scheduler_svc.patch_job(
            schedule_id,
            title=body.title,
            status=body.status,
            cron_expr=body.cron_expr,
            run_at=body.run_at,
            prompt_or_message=body.prompt_or_message,
        )
        if updated is None:
            raise _api_error(404, "SCHEDULE_NOT_FOUND", f"Schedule '{schedule_id}' not found")
        return updated

    @router.delete("/schedules/{schedule_id}")
    async def delete_schedule(
        schedule_id: str,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        deleted = await scheduler_svc.delete_job(schedule_id)
        if not deleted:
            raise _api_error(404, "SCHEDULE_NOT_FOUND", f"Schedule '{schedule_id}' not found")
        return {"deleted": True, "id": schedule_id}

    # --- Approvals & Per-Bot Runtime Controls ---
    @router.get("/approvals")
    async def list_approvals(
        status: str | None = None,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        return {"items": await approvals_svc.list_approvals(status=status)}

    @router.post("/approvals/{approval_id}/resolve")
    async def resolve_approval(
        approval_id: str,
        body: ApprovalDecisionRequest,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        if body.decision not in ("approved", "denied"):
            raise _api_error(422, "INVALID_DECISION", "decision must be 'approved' or 'denied'")
        try:
            res = await approvals_svc.decide_approval(
                approval_id=approval_id,
                decision="approved" if body.decision == "approved" else "denied",
                supplied_tool_args_hash=body.tool_args_hash,
                decided_by="web_owner",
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
        return res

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

    @router.get("/agents/{agent_id}/files")
    async def get_agent_prompt_files(
        agent_id: str,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, str]:
        try:
            return read_bot_prompt_files(agent_id, settings=settings)
        except ValueError as exc:
            raise _api_error(422, "INVALID_AGENT_ID", str(exc)) from exc

    @router.put("/agents/{agent_id}/files")
    async def update_agent_prompt_files(
        agent_id: str,
        body: BotPromptFilesRequest,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, str]:
        try:
            return write_bot_prompt_files(
                agent_id,
                prompt_md=body.prompt_md,
                skills_md=body.skills_md,
                settings=settings,
            )
        except ValueError as exc:
            raise _api_error(422, "INVALID_AGENT_ID", str(exc)) from exc

    return router
