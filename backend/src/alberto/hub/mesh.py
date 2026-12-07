"""Internal A2A Mesh Hub: worker registry, 45s heartbeat monitor, 4-state routing & star guard."""

from __future__ import annotations

import hmac
import json
import time
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx

from alberto.core.config import Settings, get_settings
from alberto.core.db import open_sqlite
from alberto.core.ids import new_ulid
from alberto.core.logging import get_logger
from alberto.models.domain.worker import CandidateAgentMeta

logger = get_logger(__name__)

AgentRoutingState = Literal["online", "offline", "unconfigured", "detached"]
HEARTBEAT_TTL_SEC = 45.0
MAX_DELEGATION_HOPS = 1


class StarTopologyViolationError(PermissionError):
    """Raised when a specialist attempts bot-to-bot calls or exceeds max_hops=1."""


@dataclass
class RegisteredWorker:
    agent_id: str
    role: str
    base_url: str
    worker_bearer_token: str
    hub_token: str
    last_heartbeat_monotonic: float = field(default_factory=time.monotonic)
    status: str = "online"


class MeshHub:
    """Strict star-topology A2A Hub (Butler <-> Mesh Hub <-> Bot; max_hops=1)."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        heartbeat_ttl_sec: float = HEARTBEAT_TTL_SEC,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._heartbeat_ttl_sec = heartbeat_ttl_sec
        self._http_client = http_client
        self._workers: dict[str, RegisteredWorker] = {}

    def register_worker(
        self,
        *,
        agent_id: str,
        role: str,
        base_url: str,
        worker_bearer_token: str,
        hub_token: str,
    ) -> RegisteredWorker:
        reg = RegisteredWorker(
            agent_id=agent_id,
            role=role,
            base_url=base_url.rstrip("/"),
            worker_bearer_token=worker_bearer_token,
            hub_token=hub_token,
            last_heartbeat_monotonic=time.monotonic(),
            status="online",
        )
        self._workers[agent_id] = reg
        return reg

    def deregister_worker(self, agent_id: str) -> None:
        self._workers.pop(agent_id, None)

    def get_registered(self, agent_id: str) -> RegisteredWorker | None:
        return self._workers.get(agent_id)

    def verify_hub_token(self, token: str) -> RegisteredWorker | None:
        """Constant-time lookup of a registered worker's hub_token."""
        if not token:
            return None
        for reg in self._workers.values():
            if hmac.compare_digest(reg.hub_token, token):
                return reg
        return None

    async def record_heartbeat(self, agent_id: str) -> bool:
        reg = self._workers.get(agent_id)
        if reg is None:
            return False
        reg.last_heartbeat_monotonic = time.monotonic()
        reg.status = "online"
        rt_db = self._settings.control_db_path("runtime_state")
        async with open_sqlite(rt_db) as conn:
            await conn.execute(
                """
                UPDATE worker_instances
                SET status = 'online',
                    last_heartbeat_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                WHERE agent_id = ?
                """,
                (agent_id,),
            )
        return True

    async def sweep_stale_heartbeats(self, *, now_monotonic: float | None = None) -> list[str]:
        """Mark any worker silent for > heartbeat_ttl_sec (default 45s) as offline."""
        now = now_monotonic if now_monotonic is not None else time.monotonic()
        expired: list[str] = []
        for agent_id, reg in self._workers.items():
            if reg.status != "offline" and (now - reg.last_heartbeat_monotonic) > (
                self._heartbeat_ttl_sec
            ):
                reg.status = "offline"
                expired.append(agent_id)

        if expired:
            rt_db = self._settings.control_db_path("runtime_state")
            async with open_sqlite(rt_db) as conn:
                await conn.execute("BEGIN IMMEDIATE;")
                try:
                    for agent_id in expired:
                        await conn.execute(
                            "UPDATE worker_instances SET status = 'offline' WHERE agent_id = ?",
                            (agent_id,),
                        )
                    await conn.execute("COMMIT;")
                except Exception:
                    if conn.in_transaction:
                        await conn.execute("ROLLBACK;")
                    raise
        return expired

    def _is_worker_fresh_online(self, agent_id: str) -> bool:
        reg = self._workers.get(agent_id)
        if reg is None or reg.status != "online":
            return False
        return (time.monotonic() - reg.last_heartbeat_monotonic) <= self._heartbeat_ttl_sec

    async def resolve_agent_state(self, agent_id: str) -> AgentRoutingState:
        """Compute live 4-state routing status: online | offline | unconfigured | detached."""
        registry_db = self._settings.control_db_path("registry")
        async with open_sqlite(registry_db) as conn:
            async with conn.execute(
                "SELECT lifecycle_status FROM agents WHERE id = ?", (agent_id,)
            ) as cur:
                row = await cur.fetchone()
        if row is None:
            return "unconfigured"
        lifecycle = str(row["lifecycle_status"])
        if lifecycle == "detached":
            return "detached"
        if lifecycle != "active":
            return "offline"
        return "online" if self._is_worker_fresh_online(agent_id) else "offline"

    async def discover_agents(
        self,
        *,
        category: str | None = None,
        tags: list[str] | None = None,
        capability: str | None = None,
        include_unavailable: bool = True,
    ) -> list[CandidateAgentMeta]:
        """Return lightweight specialist metadata + live 4-state status (zero tool schemas)."""
        registry_db = self._settings.control_db_path("registry")
        async with open_sqlite(registry_db) as conn:
            async with conn.execute(
                """
                SELECT id, name, category, tags_json, capabilities_json, summary, lifecycle_status
                FROM agents
                WHERE role != 'master' AND lifecycle_status != 'archived'
                ORDER BY id ASC
                """
            ) as cur:
                rows = await cur.fetchall()

        results: list[CandidateAgentMeta] = []
        tag_filter = {t.lower() for t in (tags or [])}
        for row in rows:
            agent_id = str(row["id"])
            lifecycle = str(row["lifecycle_status"])
            if lifecycle == "detached":
                status: AgentRoutingState = "detached"
            elif lifecycle == "active" and self._is_worker_fresh_online(agent_id):
                status = "online"
            else:
                status = "offline"

            if not include_unavailable and status != "online":
                continue

            row_cat = str(row["category"])
            if category and row_cat.lower() != category.lower():
                continue

            row_tags = [str(t) for t in json.loads(str(row["tags_json"] or "[]"))]
            if tag_filter and not (tag_filter & {t.lower() for t in row_tags}):
                continue

            row_caps = [str(c) for c in json.loads(str(row["capabilities_json"] or "[]"))]
            if capability and capability not in row_caps:
                continue

            results.append(
                CandidateAgentMeta(
                    agent_id=agent_id,
                    name=str(row["name"]),
                    category=row_cat,
                    tags=row_tags,
                    capabilities=row_caps,
                    summary=str(row["summary"]),
                    status=status,
                )
            )
        return results

    async def _log_activity(
        self,
        *,
        from_agent_id: str,
        to_agent_id: str,
        event_type: str,
        summary: str,
        metadata: dict[str, Any] | None = None,
        duration_ms: int | None = None,
    ) -> None:
        audit_db = self._settings.control_db_path("audit_logs")
        async with open_sqlite(audit_db) as conn:
            await conn.execute(
                """
                INSERT INTO activity_log(
                    request_id, source, from_agent_id, to_agent_id,
                    event_type, summary, metadata_json, duration_ms
                ) VALUES (?, 'mesh_hub', ?, ?, ?, ?, ?, ?)
                """,
                (
                    new_ulid("req"),
                    from_agent_id,
                    to_agent_id,
                    event_type,
                    summary,
                    json.dumps(metadata or {}),
                    duration_ms,
                ),
            )

    async def ask_bot(
        self,
        *,
        target_agent_id: str,
        instruction: str,
        caller_agent_id: str,
        caller_role: str = "master",
        hop_count: int = 0,
        context_id: str | None = None,
    ) -> dict[str, Any]:
        """Delegate a task over A2A 1.4.0 enforcing strict star topology (max_hops=1)."""
        if caller_role != "master" or caller_agent_id != "master":
            raise StarTopologyViolationError(
                f"Bot-to-bot call denied: '{caller_agent_id}' cannot call ask_bot"
            )
        if hop_count >= MAX_DELEGATION_HOPS:
            raise StarTopologyViolationError(
                f"Delegation denied: hop_count={hop_count} exceeds max_hops={MAX_DELEGATION_HOPS}"
            )
        if target_agent_id == "master":
            raise StarTopologyViolationError("Self-delegation to master is forbidden")

        state = await self.resolve_agent_state(target_agent_id)
        if state != "online":
            msg = f"{target_agent_id} is {state} right now."
            await self._log_activity(
                from_agent_id=caller_agent_id,
                to_agent_id=target_agent_id,
                event_type="delegation",
                summary=msg,
                metadata={"state": state, "hop_count": hop_count + 1},
            )
            return {"status": state, "agent_id": target_agent_id, "reply": msg}

        reg = self._workers[target_agent_id]
        t0 = time.perf_counter()
        payload = {
            "jsonrpc": "2.0",
            "id": new_ulid("rpc"),
            "method": "SendMessage",
            "params": {
                "message": {
                    "messageId": new_ulid("msg"),
                    "contextId": context_id or new_ulid("ctx"),
                    "role": "ROLE_USER",
                    "parts": [{"text": instruction}],
                }
            },
        }
        headers = {
            "A2A-Version": "1.0",
            "Authorization": f"Bearer {reg.worker_bearer_token}",
        }

        if self._http_client is not None:
            resp = await self._http_client.post(f"{reg.base_url}/", json=payload, headers=headers)
        else:
            async with httpx.AsyncClient(timeout=self._settings.default_task_timeout_sec) as cli:
                resp = await cli.post(f"{reg.base_url}/", json=payload, headers=headers)

        resp.raise_for_status()
        body = resp.json()
        task_obj = body.get("result", {}).get("task", {})
        task_status = task_obj.get("status", {})
        parts = task_status.get("message", {}).get("parts", [])
        reply_text = "\n".join(str(p.get("text", "")) for p in parts if p.get("text"))
        duration_ms = int(round((time.perf_counter() - t0) * 1000.0))

        await self._log_activity(
            from_agent_id=caller_agent_id,
            to_agent_id=target_agent_id,
            event_type="delegation",
            summary=f"Master delegated to {target_agent_id}",
            metadata={
                "a2a_state": task_status.get("state"),
                "hop_count": hop_count + 1,
            },
            duration_ms=duration_ms,
        )
        return {
            "status": "online",
            "a2a_state": task_status.get("state"),
            "task_id": task_obj.get("id"),
            "agent_id": target_agent_id,
            "reply": reply_text,
        }
