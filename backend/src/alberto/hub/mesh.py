"""Internal A2A Mesh Hub: worker registry, 45s heartbeat monitor, 4-state routing & star guard."""

from __future__ import annotations

import hmac
import json
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx

from alberto.core.config import Settings, get_settings
from alberto.core.ids import new_ulid
from alberto.core.logging import get_logger
from alberto.models.domain.worker import CandidateAgentMeta
from alberto.stores.control import (
    append_activity_log,
    mark_workers_offline,
    record_worker_heartbeat,
)
from alberto.stores.registry import get_agent_lifecycle_status, list_specialist_agents

logger = get_logger(__name__)

AgentRoutingState = Literal["online", "sleeping", "offline", "unconfigured", "detached"]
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
    last_activity_monotonic: float = field(default_factory=time.monotonic)
    status: str = "online"


class MeshHub:
    """Strict star-topology A2A Hub (Butler <-> Mesh Hub <-> Bot; max_hops=1)."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        heartbeat_ttl_sec: float = HEARTBEAT_TTL_SEC,
        http_client: httpx.AsyncClient | None = None,
        on_event: Callable[[str, dict[str, Any]], Any] | None = None,
        wake_worker: Callable[[str], Awaitable[RegisteredWorker | None]] | None = None,
        bot_notes_provider: Callable[[str, str], Awaitable[str | None]] | None = None,
        on_delegation_completed: Callable[[str, str, str], Any] | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._heartbeat_ttl_sec = heartbeat_ttl_sec
        self._http_client = http_client
        self._on_event = on_event
        self._wake_worker = wake_worker
        self._bot_notes_provider = bot_notes_provider
        self._on_delegation_completed = on_delegation_completed
        self._workers: dict[str, RegisteredWorker] = {}
        self._active_speakers: dict[str, Any] = {}
        self._active_locations: dict[str, tuple[str | None, dict[str, float]]] = {}

    def set_bot_notes_provider(
        self, provider: Callable[[str, str], Awaitable[str | None]] | None
    ) -> None:
        self._bot_notes_provider = provider

    def set_on_delegation_completed(
        self, callback: Callable[[str, str, str], Any] | None
    ) -> None:
        self._on_delegation_completed = callback

    def resolve_agent_by_hub_token(self, token: str) -> str | None:
        """Resolve registered worker agent_id from its Hub bearer token (constant-time)."""
        if not token:
            return None
        import hmac

        for agent_id, reg in self._workers.items():
            if reg.hub_token and hmac.compare_digest(reg.hub_token, token):
                return agent_id
        return None

    def set_active_speaker(self, session_id: str, user: Any) -> None:
        self._active_speakers[session_id] = user

    def clear_active_speaker(self, session_id: str) -> None:
        self._active_speakers.pop(session_id, None)

    def set_active_location(
        self,
        session_id: str,
        location: dict[str, float] | None,
        *,
        user_id: str | None = None,
    ) -> None:
        if location is None:
            self._active_locations.pop(session_id, None)
        else:
            self._active_locations[session_id] = (user_id, location)

    def clear_active_location(self, session_id: str) -> None:
        self._active_locations.pop(session_id, None)

    def get_active_location(
        self,
        session_id: str | None = None,
        *,
        user_id: str | None = None,
    ) -> dict[str, float] | None:
        if session_id and session_id in self._active_locations:
            loc_uid, loc = self._active_locations[session_id]
            if user_id is None or loc_uid is None or loc_uid == user_id:
                return loc
            return None
        if user_id is not None:
            for loc_uid, loc in self._active_locations.values():
                if loc_uid == user_id:
                    return loc
            return None
        if len(self._active_locations) == 1 and len(self._active_speakers) <= 1:
            return next(iter(self._active_locations.values()))[1]
        return None

    def get_active_speaker(self, session_id: str | None = None) -> Any | None:
        if session_id and session_id in self._active_speakers:
            return self._active_speakers[session_id]
        # Fail closed: if any active turn belongs to a child, apply child ceiling
        for user in self._active_speakers.values():
            if getattr(user, "role", None) == "child":
                return user
        if self._active_speakers:
            return next(iter(self._active_speakers.values()))
        return None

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

    def touch_activity(self, agent_id: str) -> None:
        """Record recent work on agent_id so the idle reaper keeps it awake."""
        reg = self._workers.get(agent_id)
        if reg is not None:
            reg.last_activity_monotonic = time.monotonic()

    async def ensure_awake(self, agent_id: str) -> RegisteredWorker | None:
        """Return online worker or transparently wake a sleeping worker on demand."""
        reg = self._workers.get(agent_id)
        if reg is not None and self._is_worker_fresh_online(agent_id):
            reg.last_activity_monotonic = time.monotonic()
            return reg
        if self._wake_worker is None:
            return reg
        woken = await self._wake_worker(agent_id)
        if woken is not None:
            woken.last_activity_monotonic = time.monotonic()
        return woken

    async def reap_idle_workers(
        self,
        *,
        idle_sec: float,
        stop_worker: Callable[[str], Awaitable[None]],
        now_monotonic: float | None = None,
    ) -> list[str]:
        """Put idle specialist workers (never master) to sleep after idle_sec of inactivity."""
        if idle_sec <= 0:
            return []
        now = now_monotonic if now_monotonic is not None else time.monotonic()
        reaped: list[str] = []
        for agent_id, reg in list(self._workers.items()):
            if reg.role == "master" or agent_id == "master":
                continue
            if reg.status == "working":
                continue
            if (now - reg.last_activity_monotonic) > idle_sec:
                await stop_worker(agent_id)
                self._workers.pop(agent_id, None)
                reaped.append(agent_id)
                if self._on_event is not None:
                    self._on_event(
                        "bot.status_changed",
                        {"agent_id": agent_id, "status": "sleeping"},
                    )
        return reaped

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
        await record_worker_heartbeat(rt_db, agent_id)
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
            await mark_workers_offline(self._settings.control_db_path("runtime_state"), expired)
            if self._on_event is not None:
                for agent_id in expired:
                    self._on_event(
                        "bot.status_changed",
                        {"agent_id": agent_id, "status": "offline"},
                    )
        return expired

    def _is_worker_fresh_online(self, agent_id: str) -> bool:
        reg = self._workers.get(agent_id)
        if reg is None or reg.status != "online":
            return False
        return (time.monotonic() - reg.last_heartbeat_monotonic) <= self._heartbeat_ttl_sec

    async def resolve_agent_state(self, agent_id: str) -> AgentRoutingState:
        """Compute live routing status: online | sleeping | offline | unconfigured | detached."""
        lifecycle = await get_agent_lifecycle_status(
            self._settings.control_db_path("registry"), agent_id
        )
        if lifecycle is None:
            return "unconfigured"
        if lifecycle == "detached":
            return "detached"
        if lifecycle != "active":
            return "offline"
        if self._is_worker_fresh_online(agent_id):
            return "online"
        return "sleeping" if self._wake_worker is not None else "offline"

    async def resolve_all_agent_states(
        self,
        rows: list[dict[str, Any]],
        *,
        graph_minion: Any = None,
        minions: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Populate live 'status' across all agent & minion rows in one shared path."""
        minion_map: dict[str, Any] = dict(minions or {})
        if graph_minion is not None and "graph-minion" not in minion_map:
            minion_map["graph-minion"] = graph_minion
        for row in rows:
            if row.get("category") == "minion":
                if row.get("lifecycle_status") != "active":
                    row["status"] = "offline"
                else:
                    svc = minion_map.get(str(row.get("id") or ""))
                    row["status"] = svc.status if svc is not None else "sleeping"
            else:
                row["status"] = await self.resolve_agent_state(str(row["id"]))
        return rows

    async def discover_agents(
        self,
        *,
        category: str | None = None,
        tags: list[str] | None = None,
        capability: str | None = None,
        include_unavailable: bool = True,
    ) -> list[CandidateAgentMeta]:
        """Return lightweight specialist metadata + live 4-state status (zero tool schemas)."""
        rows = await list_specialist_agents(self._settings.control_db_path("registry"))

        results: list[CandidateAgentMeta] = []
        tag_filter = {t.lower() for t in (tags or [])}
        for row in rows:
            agent_id = str(row["id"])
            lifecycle = str(row["lifecycle_status"])
            if lifecycle == "detached":
                status: AgentRoutingState = "detached"
            elif lifecycle == "active" and self._is_worker_fresh_online(agent_id):
                status = "online"
            elif lifecycle == "active" and self._wake_worker is not None:
                status = "sleeping"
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
        await append_activity_log(
            self._settings.control_db_path("audit_logs"),
            request_id=new_ulid("req"),
            from_agent_id=from_agent_id,
            to_agent_id=to_agent_id,
            event_type=event_type,
            summary=summary,
            metadata=metadata,
            duration_ms=duration_ms,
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
        enable_thinking: bool | None = None,
        voice_mode: bool | None = None,
        timeout_sec: float | None = None,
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
        if target_agent_id == "soul-agent" or caller_agent_id == "soul-agent":
            raise StarTopologyViolationError(
                "soul-agent is strictly isolated to /souls and cannot participate in A2A delegation"
            )

        state = await self.resolve_agent_state(target_agent_id)
        if state == "sleeping":
            wake_corr = new_ulid("cor")
            wake_pkt = new_ulid("pkt")
            if self._on_event is not None:
                self._on_event(
                    "mesh.message_routed",
                    {
                        "packet_id": wake_pkt,
                        "correlation_id": wake_corr,
                        "from": caller_agent_id,
                        "to": target_agent_id,
                        "active": True,
                        "phase": "sent",
                        "direction": "outbound",
                        "label": "Waking…",
                    },
                )
            woken = await self.ensure_awake(target_agent_id)
            state = "online" if woken is not None else "offline"
            if self._on_event is not None:
                self._on_event(
                    "mesh.message_routed",
                    {
                        "packet_id": new_ulid("pkt"),
                        "correlation_id": wake_corr,
                        "from": target_agent_id,
                        "to": caller_agent_id,
                        "active": state == "online",
                        "phase": "replied" if state == "online" else "failed",
                        "direction": "inbound",
                        "label": "Awake" if state == "online" else "Wake failed",
                    },
                )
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
        reg.last_activity_monotonic = time.monotonic()
        t0 = time.perf_counter()
        effective_instruction = instruction
        if self._bot_notes_provider is not None:
            try:
                bot_notes = await self._bot_notes_provider(target_agent_id, instruction)
                if bot_notes:
                    effective_instruction = f"{bot_notes}\n\n{instruction}"
            except Exception as exc:  # noqa: BLE001
                logger.warning("bot_notes_inject_failed", agent_id=target_agent_id, error=str(exc))
        msg_payload: dict[str, Any] = {
            "messageId": new_ulid("msg"),
            "contextId": context_id or new_ulid("ctx"),
            "role": "ROLE_USER",
            "parts": [{"text": effective_instruction}],
        }
        meta: dict[str, Any] = {}
        if enable_thinking is not None:
            meta["enable_thinking"] = bool(enable_thinking)
        if voice_mode is not None:
            meta["voice_mode"] = bool(voice_mode)
        if meta:
            msg_payload["metadata"] = meta
        payload = {
            "jsonrpc": "2.0",
            "id": new_ulid("rpc"),
            "method": "SendMessage",
            "params": {"message": msg_payload},
        }
        headers = {
            "A2A-Version": "1.0",
            "Authorization": f"Bearer {reg.worker_bearer_token}",
        }

        correlation_id = new_ulid("cor")
        req_packet_id = new_ulid("pkt")
        if self._on_event is not None:
            clean_label = (
                "Learning memory…"
                if instruction.startswith("[Conversation Observer]")
                else instruction.replace("\n", " ").strip()
            )
            short_label = clean_label[:26] + ("…" if len(clean_label) > 26 else "")
            self._on_event(
                "mesh.message_routed",
                {
                    "packet_id": req_packet_id,
                    "correlation_id": correlation_id,
                    "from": caller_agent_id,
                    "to": target_agent_id,
                    "active": True,
                    "phase": "sent",
                    "direction": "outbound",
                    "label": short_label,
                },
            )
            self._on_event(
                "bot.status_changed",
                {"agent_id": target_agent_id, "status": "working"},
            )

        try:
            if self._http_client is not None:
                resp = await self._http_client.post(
                    f"{reg.base_url}/", json=payload, headers=headers
                )
            else:
                timeout = (
                    float(timeout_sec)
                    if timeout_sec is not None
                    else float(self._settings.default_task_timeout_sec)
                )
                async with httpx.AsyncClient(timeout=timeout) as cli:
                    resp = await cli.post(f"{reg.base_url}/", json=payload, headers=headers)
        except httpx.TimeoutException:
            if self._on_event is not None:
                self._on_event(
                    "mesh.message_routed",
                    {
                        "packet_id": new_ulid("pkt"),
                        "correlation_id": correlation_id,
                        "from": target_agent_id,
                        "to": caller_agent_id,
                        "active": False,
                        "phase": "failed",
                        "direction": "inbound",
                        "label": "Timeout",
                    },
                )
            return {
                "status": "timeout",
                "a2a_state": "TASK_STATE_FAILED",
                "agent_id": target_agent_id,
                "reply": f"{target_agent_id} timed out before finishing the request.",
            }
        else:
            elapsed_ms = int(round((time.perf_counter() - t0) * 1000.0))
            if self._on_event is not None:
                self._on_event(
                    "mesh.message_routed",
                    {
                        "packet_id": new_ulid("pkt"),
                        "correlation_id": correlation_id,
                        "from": target_agent_id,
                        "to": caller_agent_id,
                        "active": True,
                        "phase": "replied",
                        "direction": "inbound",
                        "label": "Reply",
                        "duration_ms": elapsed_ms,
                    },
                )
        finally:
            if self._on_event is not None:
                self._on_event(
                    "bot.status_changed",
                    {"agent_id": target_agent_id, "status": "online"},
                )
                self._on_event(
                    "mesh.message_routed",
                    {
                        "packet_id": req_packet_id,
                        "correlation_id": correlation_id,
                        "from": caller_agent_id,
                        "to": target_agent_id,
                        "active": False,
                        "phase": "completed",
                    },
                )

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
        if (
            self._on_delegation_completed is not None
            and reply_text.strip()
            and task_status.get("state") in ("TASK_STATE_COMPLETED", "completed", None)
        ):
            try:
                self._on_delegation_completed(target_agent_id, instruction, reply_text)
            except Exception as exc:  # noqa: BLE001
                logger.debug("delegation_observer_hook_failed", error=str(exc))

        return {
            "status": "online",
            "a2a_state": task_status.get("state"),
            "task_id": task_obj.get("id"),
            "agent_id": target_agent_id,
            "reply": reply_text,
        }

    async def ask_bot_stream(
        self,
        *,
        target_agent_id: str,
        instruction: str,
        caller_agent_id: str,
        caller_role: str = "master",
        hop_count: int = 0,
        context_id: str | None = None,
        enable_thinking: bool | None = None,
        voice_mode: bool | None = None,
        timeout_sec: float | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """Stream a Hub-mediated specialist turn via A2A SendStreamingMessage.

        Yields `{"event": "delta", "delta": text}` frames during TASK_STATE_WORKING,
        followed by a final `{"event": "done", "result": {...}}` frame matching `ask_bot()`.
        """
        if caller_role != "master" or caller_agent_id != "master":
            raise StarTopologyViolationError(
                f"Bot-to-bot call denied: '{caller_agent_id}' cannot call ask_bot"
            )
        if hop_count >= MAX_DELEGATION_HOPS:
            raise StarTopologyViolationError(
                f"Delegation hop limit exceeded (hop_count={hop_count}, max={MAX_DELEGATION_HOPS})"
            )

        state = await self.resolve_agent_state(target_agent_id)
        if state == "sleeping":
            woke = await self.ensure_awake(target_agent_id)
            if woke is not None:
                state = "online"
        if state != "online" or target_agent_id not in self._workers:
            msg = f"{target_agent_id} is {state} right now."
            await self._log_activity(
                from_agent_id=caller_agent_id,
                to_agent_id=target_agent_id,
                event_type="delegation",
                summary=msg,
                metadata={"state": state, "hop_count": hop_count + 1},
            )
            yield {
                "event": "done",
                "result": {"status": state, "agent_id": target_agent_id, "reply": msg},
            }
            return

        reg = self._workers[target_agent_id]
        reg.last_activity_monotonic = time.monotonic()
        t0 = time.perf_counter()
        effective_instruction = instruction
        if self._bot_notes_provider is not None:
            try:
                bot_notes = await self._bot_notes_provider(target_agent_id, instruction)
                if bot_notes:
                    effective_instruction = f"{bot_notes}\n\n{instruction}"
            except Exception as exc:  # noqa: BLE001
                logger.warning("bot_notes_inject_failed", agent_id=target_agent_id, error=str(exc))

        msg_payload: dict[str, Any] = {
            "messageId": new_ulid("msg"),
            "contextId": context_id or new_ulid("ctx"),
            "role": "ROLE_USER",
            "parts": [{"text": effective_instruction}],
        }
        meta: dict[str, Any] = {}
        if enable_thinking is not None:
            meta["enable_thinking"] = bool(enable_thinking)
        if voice_mode is not None:
            meta["voice_mode"] = bool(voice_mode)
        if meta:
            msg_payload["metadata"] = meta
        payload = {
            "jsonrpc": "2.0",
            "id": new_ulid("rpc"),
            "method": "SendStreamingMessage",
            "params": {"message": msg_payload},
        }
        headers = {
            "A2A-Version": "1.0",
            "Authorization": f"Bearer {reg.worker_bearer_token}",
        }

        correlation_id = new_ulid("cor")
        req_packet_id = new_ulid("pkt")
        if self._on_event is not None:
            clean_label = (
                "Learning memory…"
                if instruction.startswith("[Conversation Observer]")
                else instruction.replace("\n", " ").strip()
            )
            short_label = clean_label[:26] + ("…" if len(clean_label) > 26 else "")
            self._on_event(
                "mesh.message_routed",
                {
                    "packet_id": req_packet_id,
                    "correlation_id": correlation_id,
                    "from": caller_agent_id,
                    "to": target_agent_id,
                    "active": True,
                    "phase": "sent",
                    "direction": "outbound",
                    "label": short_label,
                },
            )
            self._on_event(
                "bot.status_changed",
                {"agent_id": target_agent_id, "status": "working"},
            )

        def _parts_text(status_obj: dict[str, Any]) -> str:
            parts = status_obj.get("message", {}).get("parts", [])
            return "".join(str(p.get("text", "")) for p in parts if p.get("text"))

        streamed_parts: list[str] = []
        final_reply = ""
        final_state: str | None = None
        task_id: str | None = None
        timed_out = False

        try:
            timeout = (
                float(timeout_sec)
                if timeout_sec is not None
                else float(self._settings.default_task_timeout_sec)
            )
            if self._http_client is not None:
                cli_ctx = None
                cli = self._http_client
            else:
                cli_ctx = httpx.AsyncClient(timeout=timeout)
                cli = await cli_ctx.__aenter__()
            try:
                async with cli.stream(
                    "POST", f"{reg.base_url}/", json=payload, headers=headers
                ) as resp:
                    resp.raise_for_status()
                    ctype = resp.headers.get("content-type", "")
                    if "text/event-stream" not in ctype:
                        raw_body = await resp.aread()
                        body = json.loads(raw_body.decode("utf-8"))
                        task_obj = body.get("result", {}).get("task", {})
                        task_id = task_obj.get("id")
                        task_status = task_obj.get("status", {})
                        final_state = task_status.get("state")
                        final_reply = _parts_text(task_status)
                    else:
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
                            if isinstance(status_update, dict) and status_update.get("taskId"):
                                task_id = str(status_update.get("taskId"))
                            elif isinstance(res_obj.get("task"), dict) and res_obj["task"].get(
                                "id"
                            ):
                                task_id = str(res_obj["task"]["id"])
                            status_obj = (
                                status_update.get("status", {})
                                if isinstance(status_update, dict)
                                else {}
                            )
                            if not isinstance(status_obj, dict):
                                continue
                            st = status_obj.get("state")
                            text = _parts_text(status_obj)
                            if st == "TASK_STATE_WORKING" and text:
                                streamed_parts.append(text)
                                yield {"event": "delta", "delta": text}
                            elif st in (
                                "TASK_STATE_COMPLETED",
                                "TASK_STATE_INPUT_REQUIRED",
                                "TASK_STATE_FAILED",
                                "TASK_STATE_CANCELED",
                            ):
                                final_state = st
                                if text:
                                    final_reply = text
            finally:
                if cli_ctx is not None:
                    await cli_ctx.__aexit__(None, None, None)
        except httpx.TimeoutException:
            timed_out = True
            if self._on_event is not None:
                self._on_event(
                    "mesh.message_routed",
                    {
                        "packet_id": new_ulid("pkt"),
                        "correlation_id": correlation_id,
                        "from": target_agent_id,
                        "to": caller_agent_id,
                        "active": False,
                        "phase": "failed",
                        "direction": "inbound",
                        "label": "Timeout",
                    },
                )
        else:
            elapsed_ms = int(round((time.perf_counter() - t0) * 1000.0))
            if self._on_event is not None:
                self._on_event(
                    "mesh.message_routed",
                    {
                        "packet_id": new_ulid("pkt"),
                        "correlation_id": correlation_id,
                        "from": target_agent_id,
                        "to": caller_agent_id,
                        "active": True,
                        "phase": "replied",
                        "direction": "inbound",
                        "label": "Reply",
                        "duration_ms": elapsed_ms,
                    },
                )
        finally:
            if self._on_event is not None:
                self._on_event(
                    "bot.status_changed",
                    {"agent_id": target_agent_id, "status": "online"},
                )
                self._on_event(
                    "mesh.message_routed",
                    {
                        "packet_id": req_packet_id,
                        "correlation_id": correlation_id,
                        "from": caller_agent_id,
                        "to": target_agent_id,
                        "active": False,
                        "phase": "completed",
                    },
                )

        if timed_out:
            yield {
                "event": "done",
                "result": {
                    "status": "timeout",
                    "a2a_state": "TASK_STATE_FAILED",
                    "agent_id": target_agent_id,
                    "reply": f"{target_agent_id} timed out before finishing the request.",
                },
            }
            return

        reply_text = final_reply or "".join(streamed_parts)
        duration_ms = int(round((time.perf_counter() - t0) * 1000.0))
        await self._log_activity(
            from_agent_id=caller_agent_id,
            to_agent_id=target_agent_id,
            event_type="delegation",
            summary=f"Master delegated to {target_agent_id}",
            metadata={
                "a2a_state": final_state,
                "hop_count": hop_count + 1,
                "streamed_chunks": len(streamed_parts),
            },
            duration_ms=duration_ms,
        )
        if (
            self._on_delegation_completed is not None
            and reply_text.strip()
            and final_state in ("TASK_STATE_COMPLETED", "completed", None)
        ):
            try:
                self._on_delegation_completed(target_agent_id, instruction, reply_text)
            except Exception as exc:  # noqa: BLE001
                logger.debug("delegation_observer_hook_failed", error=str(exc))

        yield {
            "event": "done",
            "result": {
                "status": "online",
                "a2a_state": final_state,
                "task_id": task_id,
                "agent_id": target_agent_id,
                "reply": reply_text,
            },
        }
