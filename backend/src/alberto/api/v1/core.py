"""Shared /api/v1 core endpoints (Web Console & Flutter Mobile)."""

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

from alberto.api.v1.auth import make_require_owner
from alberto.api.v1.village_ws import VillageEventBus
from alberto.core.config import Settings
from alberto.core.db import open_sqlite
from alberto.core.fs import atomic_write_bytes
from alberto.core.ids import new_ulid
from alberto.core.vault import CredentialVault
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

MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 MB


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


class ApprovalDecisionRequest(BaseModel):
    decision: str
    tool_args_hash: str


class AgentRuntimePatchRequest(BaseModel):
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
) -> APIRouter:
    """Create shared /api/v1 core router."""
    router = APIRouter(prefix="/api/v1", tags=["v1"])
    require_owner = make_require_owner(auth)
    bg_tasks: dict[str, asyncio.Task[Any]] = {}

    @router.get("/health")
    async def health() -> dict[str, Any]:
        return {"status": "ok", "service": "alberto-mesh-hub", "version": "0.1.0"}

    @router.get("/bootstrap")
    async def bootstrap(
        since_event_id: int = 0,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        agents = await hub.discover_agents(include_unavailable=True)
        auto_db = settings.control_db_path("automation")
        audit_db = settings.control_db_path("audit_logs")

        async with open_sqlite(auto_db) as conn:
            async with conn.execute(
                "SELECT * FROM approvals WHERE status = 'pending' ORDER BY created_at DESC LIMIT 50"
            ) as cur:
                approvals = [dict(r) for r in await cur.fetchall()]
            async with conn.execute(
                "SELECT * FROM scheduled_jobs WHERE status = 'active' "
                "ORDER BY created_at DESC LIMIT 50"
            ) as cur:
                schedules = [dict(r) for r in await cur.fetchall()]

        async with open_sqlite(audit_db) as conn:
            async with conn.execute(
                "SELECT * FROM activity_log WHERE id > ? ORDER BY id ASC LIMIT 100",
                (since_event_id,),
            ) as cur:
                events = [dict(r) for r in await cur.fetchall()]
            async with conn.execute("SELECT COALESCE(MAX(id), 0) AS latest FROM activity_log") as c:
                row = await c.fetchone()
                latest_event_id = int(row["latest"]) if row is not None else 0

        return {
            "agents": [a.model_dump() for a in agents],
            "pending_approvals": approvals,
            "active_schedules": schedules,
            "delta_events": events,
            "latest_event_id": latest_event_id,
        }

    @router.get("/agents")
    async def list_agents(
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        reg_db = settings.control_db_path("registry")
        async with open_sqlite(reg_db) as conn:
            async with conn.execute(
                "SELECT id, name, role, category, summary, lifecycle_status, avatar_style "
                "FROM agents WHERE lifecycle_status != 'archived' ORDER BY id ASC"
            ) as cur:
                rows = [dict(r) for r in await cur.fetchall()]
        for row in rows:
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
            payload = {
                "jsonrpc": "2.0",
                "id": task_id,
                "method": "SendMessage",
                "params": {
                    "message": {
                        "messageId": new_ulid("msg"),
                        "contextId": session_id,
                        "role": "ROLE_USER",
                        "parts": [{"text": body.message}],
                    }
                },
            }
            headers = {
                "A2A-Version": "1.0",
                "Authorization": f"Bearer {reg.worker_bearer_token}",
            }
            if http_client is not None:
                resp = await http_client.post(f"{reg.base_url}/", json=payload, headers=headers)
            else:
                async with httpx.AsyncClient(timeout=settings.default_task_timeout_sec) as cli:
                    resp = await cli.post(f"{reg.base_url}/", json=payload, headers=headers)
            resp.raise_for_status()
            return dict(resp.json())

        # Detached task so mobile lock-screen SSE drop never aborts worker execution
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
                # Shield so client disconnect detaches viewer without cancelling bg_task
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
                # Client dropped SSE connection — worker bg_task keeps running cleanly!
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
        async with open_sqlite(settings.control_db_path("registry")) as conn:
            async with conn.execute("SELECT * FROM llm_endpoints ORDER BY id ASC") as cur:
                return {"items": [dict(r) for r in await cur.fetchall()]}

    @router.post("/llm-endpoints")
    async def upsert_llm_endpoint(
        body: LLMEndpointCreate,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        async with open_sqlite(settings.control_db_path("registry")) as conn:
            await conn.execute("BEGIN IMMEDIATE;")
            try:
                await conn.execute(
                    """
                    INSERT INTO llm_endpoints(
                        id, display_name, provider_type, base_url, default_model,
                        is_default_master, is_default_specialist, extra_config_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        display_name = excluded.display_name,
                        provider_type = excluded.provider_type,
                        base_url = excluded.base_url,
                        default_model = excluded.default_model,
                        is_default_master = excluded.is_default_master,
                        is_default_specialist = excluded.is_default_specialist,
                        extra_config_json = excluded.extra_config_json,
                        updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                    """,
                    (
                        body.id,
                        body.display_name,
                        body.provider_type,
                        body.base_url,
                        body.default_model,
                        1 if body.is_default_master else 0,
                        1 if body.is_default_specialist else 0,
                        json.dumps(body.extra_config),
                    ),
                )
                await conn.execute("COMMIT;")
            except Exception:
                if conn.in_transaction:
                    await conn.execute("ROLLBACK;")
                raise
        if body.api_key:
            await vault.put_secret("llm_provider", body.id, "LLM_API_KEY", body.api_key)
        return {"id": body.id, "provider_type": body.provider_type}

    @router.get("/llm-endpoints/{endpoint_id}/models")
    async def discover_endpoint_models(
        endpoint_id: str,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        async with open_sqlite(settings.control_db_path("registry")) as conn:
            async with conn.execute(
                "SELECT * FROM llm_endpoints WHERE id = ?", (endpoint_id,)
            ) as cur:
                ep = await cur.fetchone()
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

        async with open_sqlite(settings.control_db_path("automation")) as conn:
            await conn.execute("BEGIN IMMEDIATE;")
            try:
                await conn.execute(
                    """
                    INSERT INTO uploaded_files(
                        id, filename, mime_type, byte_size, sha256, storage_rel_path, purpose
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        file_id,
                        safe_name,
                        file.content_type or "application/octet-stream",
                        len(raw),
                        sha256,
                        rel_path,
                        purpose,
                    ),
                )
                await conn.execute("COMMIT;")
            except Exception:
                if conn.in_transaction:
                    await conn.execute("ROLLBACK;")
                raise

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
        async with open_sqlite(settings.control_db_path("automation")) as conn:
            async with conn.execute(
                "SELECT filename, mime_type, storage_rel_path FROM uploaded_files WHERE id = ?",
                (file_id,),
            ) as cur:
                row = await cur.fetchone()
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
        async with open_sqlite(settings.control_db_path("automation")) as conn:
            async with conn.execute(
                "SELECT * FROM scheduled_jobs ORDER BY created_at DESC"
            ) as cur:
                return {"items": [dict(r) for r in await cur.fetchall()]}

    @router.post("/schedules")
    async def create_schedule(
        body: ScheduleCreateRequest,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        sch_id = new_ulid("sch")
        async with open_sqlite(settings.control_db_path("automation")) as conn:
            await conn.execute("BEGIN IMMEDIATE;")
            try:
                await conn.execute(
                    """
                    INSERT INTO scheduled_jobs(
                        id, title, schedule_kind, run_at, cron_expr, timezone,
                        action_mode, target_agent_id, prompt_or_message, created_by
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        sch_id,
                        body.title,
                        body.schedule_kind,
                        body.run_at,
                        body.cron_expr,
                        body.timezone,
                        body.action_mode,
                        body.target_agent_id,
                        body.prompt_or_message,
                        body.created_by,
                    ),
                )
                await conn.execute("COMMIT;")
                async with conn.execute(
                    "SELECT * FROM scheduled_jobs WHERE id = ?", (sch_id,)
                ) as cur:
                    row = await cur.fetchone()
                return dict(row) if row is not None else {"id": sch_id}
            except Exception:
                if conn.in_transaction:
                    await conn.execute("ROLLBACK;")
                raise

    @router.patch("/schedules/{schedule_id}")
    async def patch_schedule(
        schedule_id: str,
        body: SchedulePatchRequest,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        async with open_sqlite(settings.control_db_path("automation")) as conn:
            await conn.execute("BEGIN IMMEDIATE;")
            try:
                async with conn.execute(
                    "SELECT * FROM scheduled_jobs WHERE id = ?", (schedule_id,)
                ) as cur:
                    existing = await cur.fetchone()
                if existing is None:
                    await conn.execute("ROLLBACK;")
                    raise _api_error(
                        404, "SCHEDULE_NOT_FOUND", f"Schedule '{schedule_id}' not found"
                    )
                await conn.execute(
                    """
                    UPDATE scheduled_jobs
                    SET title = ?, status = ?, cron_expr = ?, run_at = ?, prompt_or_message = ?,
                        updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                    WHERE id = ?
                    """,
                    (
                        body.title if body.title is not None else existing["title"],
                        body.status if body.status is not None else existing["status"],
                        body.cron_expr if body.cron_expr is not None else existing["cron_expr"],
                        body.run_at if body.run_at is not None else existing["run_at"],
                        (
                            body.prompt_or_message
                            if body.prompt_or_message is not None
                            else existing["prompt_or_message"]
                        ),
                        schedule_id,
                    ),
                )
                await conn.execute("COMMIT;")
                async with conn.execute(
                    "SELECT * FROM scheduled_jobs WHERE id = ?", (schedule_id,)
                ) as cur:
                    row = await cur.fetchone()
                return dict(row) if row is not None else {"id": schedule_id}
            except HTTPException:
                raise
            except Exception:
                if conn.in_transaction:
                    await conn.execute("ROLLBACK;")
                raise

    @router.delete("/schedules/{schedule_id}")
    async def delete_schedule(
        schedule_id: str,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        async with open_sqlite(settings.control_db_path("automation")) as conn:
            await conn.execute("BEGIN IMMEDIATE;")
            try:
                cur = await conn.execute("DELETE FROM scheduled_jobs WHERE id = ?", (schedule_id,))
                await conn.execute("COMMIT;")
                if cur.rowcount == 0:
                    raise _api_error(
                        404, "SCHEDULE_NOT_FOUND", f"Schedule '{schedule_id}' not found"
                    )
                return {"deleted": True, "id": schedule_id}
            except HTTPException:
                raise
            except Exception:
                if conn.in_transaction:
                    await conn.execute("ROLLBACK;")
                raise

    # --- Approvals, Integrations List & Per-Bot Runtime Controls ---
    approvals_svc = ApprovalService.from_settings(settings)

    @router.get("/approvals")
    async def list_approvals(
        status: str | None = None,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        async with open_sqlite(settings.control_db_path("automation")) as conn:
            if status:
                async with conn.execute(
                    "SELECT * FROM approvals WHERE status = ? ORDER BY created_at DESC LIMIT 50",
                    (status,),
                ) as cur:
                    rows = [dict(r) for r in await cur.fetchall()]
            else:
                async with conn.execute(
                    "SELECT * FROM approvals ORDER BY created_at DESC LIMIT 50"
                ) as cur:
                    rows = [dict(r) for r in await cur.fetchall()]
        return {"items": rows}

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

    @router.get("/integrations")
    async def list_integrations(
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        async with open_sqlite(settings.control_db_path("registry")) as conn:
            async with conn.execute(
                "SELECT * FROM integrations ORDER BY created_at DESC"
            ) as cur:
                return {"items": [dict(r) for r in await cur.fetchall()]}

    @router.patch("/agents/{agent_id}/runtime")
    async def patch_agent_runtime(
        agent_id: str,
        body: AgentRuntimePatchRequest,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        async with open_sqlite(settings.control_db_path("registry")) as conn:
            await conn.execute("BEGIN IMMEDIATE;")
            try:
                async with conn.execute(
                    "SELECT * FROM agent_runtime_configs WHERE agent_id = ? "
                    "ORDER BY version DESC LIMIT 1",
                    (agent_id,),
                ) as cur:
                    row = await cur.fetchone()
                if row is None:
                    await conn.execute("ROLLBACK;")
                    raise _api_error(404, "AGENT_NOT_FOUND", f"Agent '{agent_id}' not found")
                new_ep = body.llm_endpoint_id or row["llm_endpoint_id"]
                new_model = body.model_name or row["model_name"]
                await conn.execute(
                    """
                    UPDATE agent_runtime_configs
                    SET llm_endpoint_id = ?, model_name = ?
                    WHERE agent_id = ? AND version = ?
                    """,
                    (new_ep, new_model, agent_id, row["version"]),
                )
                await conn.execute("COMMIT;")
            except HTTPException:
                raise
            except Exception:
                if conn.in_transaction:
                    await conn.execute("ROLLBACK;")
                raise
        return {
            "agent_id": agent_id,
            "llm_endpoint_id": new_ep,
            "model_name": new_model,
        }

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

    return router
