"""Unified Alberto v2 Mesh Hub FastAPI application (/api/v1 + /internal)."""

from __future__ import annotations

import asyncio
import html as _html
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from alberto.agents.bots.admin.registration import seed_builtin_admin_agent
from alberto.agents.bots.browser.registration import seed_builtin_browser_agent
from alberto.agents.bots.clock.registration import seed_builtin_clock_agent
from alberto.agents.bots.memory import (
    DeepKnowledgeSynthesizer,
    GraphRepository,
    LocalHashEmbeddingProvider,
    MarkdownManager,
    MemoryAPI,
    OmlxEmbeddingProvider,
    OmlxRerankerProvider,
    RetrievalEngine,
    VectorRepository,
    migrate_memory_ops,
)
from alberto.agents.bots.soul import SoulPlannerService, seed_builtin_soul_agent
from alberto.agents.helpers import JSHelperRunner, seed_builtin_helpers
from alberto.agents.minions import (
    BriefingMinionService,
    CompactionMinionService,
    GraphMinionService,
    seed_builtin_minions,
)
from alberto.agents.scouts import ScoutService
from alberto.api.internal.router import create_internal_router
from alberto.api.v1.attention import create_attention_v1_router
from alberto.api.v1.audio import create_audio_and_push_router
from alberto.api.v1.auth import (
    create_auth_router,
    create_users_router,
    sync_all_users_to_graph,
)
from alberto.api.v1.clock import create_clock_v1_router
from alberto.api.v1.core import create_core_v1_router
from alberto.api.v1.goals import create_goals_v1_router, serialize_goal
from alberto.api.v1.helpers import create_helpers_v1_router
from alberto.api.v1.idempotency import IdempotencyMiddleware
from alberto.api.v1.memory import create_memory_v1_router
from alberto.api.v1.oauth import create_oauth_router
from alberto.api.v1.places import create_places_v1_router
from alberto.api.v1.scouts import create_scouts_v1_router
from alberto.api.v1.souls import create_souls_v1_router
from alberto.api.v1.village_ws import VillageEventBus, create_village_ws_router
from alberto.channels.telegram import TelegramAdapter, TelegramPollingRunner
from alberto.core.config import Settings, get_settings
from alberto.core.db import migrate_control_databases
from alberto.core.ids import new_ulid
from alberto.core.logging import get_logger
from alberto.core.vault import CredentialVault
from alberto.events.bridge import EventBridge
from alberto.events.clock_scheduler import ClockService
from alberto.events.push import PushNotificationService
from alberto.events.scheduler import DeterministicScheduler
from alberto.hub.approvals import ApprovalService
from alberto.hub.auth import AuthService
from alberto.hub.bot_notes import BotNotesService
from alberto.hub.event_bus import AgentEvent, AgentEventBus
from alberto.hub.mesh import MeshHub, RegisteredWorker
from alberto.hub.soul_director import SoulDirector
from alberto.launcher.supervisor import WorkerLauncher
from alberto.notifications import NotificationEngine, create_notifications_v1_router
from alberto.provisioning.drift import (
    MaintenanceTracker,
    run_all_integrations_drift_check,
)
from alberto.provisioning.service import ProvisioningService
from alberto.stores.control import append_activity_log, record_event_dlq
from alberto.stores.registry import list_agents, register_agent, upsert_llm_endpoint

logger = get_logger(__name__)


async def seed_default_control_records(settings: Settings) -> None:
    """Ensure default oMLX llm_endpoints row and built-in agents exist in registry.db."""
    await upsert_llm_endpoint(
        endpoint_id=settings.default_llm_endpoint_id,
        display_name="Mac mini 16GB (oMLX)",
        provider_type=settings.default_llm_provider,
        base_url=settings.default_llm_base_url,
        default_model=settings.default_llm_model,
        is_default_master=True,
        is_default_specialist=True,
        ignore_existing=True,
        settings=settings,
    )

    await register_agent(
        agent_id="master",
        name="Butler Master",
        role="master",
        builtin=True,
        category="orchestrator",
        summary="Master orchestrator routing user requests to specialists.",
        trust_zone="orchestrator",
        runtime_type="master_graph",
        settings=settings,
    )
    await register_agent(
        agent_id="memory-agent",
        name="Memory Agent",
        role="specialist",
        builtin=True,
        category="memory",
        tags=["memory", "knowledge", "notes"],
        summary="First-class bi-temporal Memory Agent (Graph + Markdown + Vector).",
        trust_zone="trusted_local",
        runtime_type="langgraph_agent",
        settings=settings,
    )


def create_hub_app(
    settings: Settings | None = None,
    *,
    launcher: WorkerLauncher | None = None,
    http_client: httpx.AsyncClient | None = None,
    helper_runner: JSHelperRunner | None = None,
) -> FastAPI:
    """Assemble the unified Alberto v2 Control Plane & Mesh Hub FastAPI app."""
    cfg = settings or get_settings()
    vault = CredentialVault.from_settings(cfg)
    auth = AuthService(cfg)
    village_bus = VillageEventBus()

    async def _dlq_sink(
        ev: AgentEvent,
        subscriber_id: str,
        attempts: int,
        error_type: str,
        error_message: str,
    ) -> None:
        await record_event_dlq(
            cfg.control_db_path("runtime_state"),
            dlq_id=new_ulid("dlq"),
            event_id=ev.event_id,
            topic=ev.topic,
            publisher_id=ev.publisher_id,
            subscriber_id=subscriber_id,
            correlation_id=ev.correlation_id,
            causation_id=ev.causation_id,
            payload=ev.payload,
            attempts=attempts,
            error_type=error_type,
            error_message=error_message,
        )

    event_bus = AgentEventBus(dlq_sink=_dlq_sink)
    notification_engine = NotificationEngine()
    wake_locks: dict[str, asyncio.Lock] = {}

    async def _wake_worker(agent_id: str) -> RegisteredWorker | None:
        if launcher is None:
            return None
        lock = wake_locks.setdefault(agent_id, asyncio.Lock())
        async with lock:
            existing = hub.get_registered(agent_id)
            if existing is not None and existing.status == "online":
                return existing
            role = "master" if agent_id == "master" else "specialist"
            village_bus.publish("bot.status_changed", {"agent_id": agent_id, "status": "working"})
            try:
                managed = await launcher.start_worker(agent_id, ready_timeout_sec=90.0)
                reg = hub.register_worker(
                    agent_id=managed.agent_id,
                    role=role,
                    base_url=managed.base_url,
                    worker_bearer_token=managed.bearer_token,
                    hub_token=managed.hub_token,
                )
                # Leave status as "working"; callers (core.py chat turn / mesh.py delegation)
                # emit "online" in finally once the task actually finishes.
                return reg
            except Exception as exc:  # noqa: BLE001
                logger.warning("wake_worker_failed", agent_id=agent_id, error=str(exc))
                village_bus.publish(
                    "bot.status_changed", {"agent_id": agent_id, "status": "offline"}
                )
                return None

    hub = MeshHub(
        cfg,
        http_client=http_client,
        on_event=lambda ev_type, data: village_bus.publish(ev_type, data),  # type: ignore[arg-type]
        wake_worker=_wake_worker if launcher is not None else None,
    )
    provisioning = ProvisioningService.from_settings(cfg)
    maintenance_tracker = MaintenanceTracker.load(
        cfg.data_dir / "control" / "maintenance_state.json",
        startup_delay_sec=60.0,
    )
    js_runner = helper_runner or JSHelperRunner()

    graph = GraphRepository.from_settings(cfg)
    markdown = MarkdownManager.from_settings(cfg)
    embedder = OmlxEmbeddingProvider(
        base_url=cfg.default_llm_base_url,
        api_key=cfg.default_llm_api_key.get_secret_value(),
        model=cfg.memory_embedding_model,
        dimensions=cfg.memory_embedding_dimensions,
        fallback=LocalHashEmbeddingProvider(),
    )
    vector = VectorRepository.from_settings(embedder, cfg)
    # Derive persistent HMAC secret from Vault keyring (stable across restarts)
    memory_hmac_secret = vault.derive_subkey("alberto-memory-context-v1")
    memory_api = MemoryAPI(
        settings=cfg,
        graph=graph,
        markdown=markdown,
        hmac_secret=memory_hmac_secret,
        vector_delete_fn=vector.delete_by_source_id,
    )
    scheduler = DeterministicScheduler.from_settings(cfg)
    clock_service = ClockService.from_settings(cfg)
    event_bridge = EventBridge.from_settings(cfg)
    reranker = OmlxRerankerProvider(
        base_url=cfg.default_llm_base_url,
        api_key=cfg.default_llm_api_key.get_secret_value(),
        model=cfg.memory_rerank_model,
        enabled=cfg.memory_rerank_enabled,
        top_k=cfg.memory_rerank_top_k,
        http_client=http_client,
    )
    retrieval = RetrievalEngine(graph=graph, vector=vector, markdown=markdown, reranker=reranker)
    synthesizer = DeepKnowledgeSynthesizer(
        settings=cfg,
        graph=graph,
        markdown=markdown,
        retrieval=retrieval,
        vector=vector,
        vault=vault,
        on_event=lambda ev_type, data: village_bus.publish(ev_type, data),  # type: ignore[arg-type]
    )
    graph_minion = GraphMinionService(
        settings=cfg,
        vault=vault,
        graph=graph,
        memory_api=memory_api,
        vector=vector,
        on_event=lambda ev_type, data: village_bus.publish(ev_type, data),  # type: ignore[arg-type]
    )
    push_service = PushNotificationService(cfg, http_client=http_client)
    compaction_minion = CompactionMinionService(
        settings=cfg,
        vault=vault,
        on_event=lambda ev_type, data: village_bus.publish(ev_type, data),  # type: ignore[arg-type]
    )
    briefing_minion = BriefingMinionService(
        settings=cfg,
        vault=vault,
        push_service=push_service,
        on_event=lambda ev_type, data: village_bus.publish(ev_type, data),  # type: ignore[arg-type]
    )
    minions_map = {
        "graph-minion": graph_minion,
        "synthesis-minion": synthesizer,
        "compaction-minion": compaction_minion,
        "briefing-minion": briefing_minion,
    }

    from alberto.harvest.register import register_harvest
    from alberto.learning.register import register_learning

    soul_director = SoulDirector(
        settings=cfg,
        village_bus=village_bus,
        vault=vault,
    )

    chat_idle_event = asyncio.Event()
    chat_idle_event.set()
    active_chat_count = {"n": 0}
    observer_lock = asyncio.Lock()

    def _on_chat_turn_start() -> None:
        active_chat_count["n"] += 1
        chat_idle_event.clear()
        soul_director.notify_chat_start()

    def _on_chat_turn_end() -> None:
        active_chat_count["n"] = max(0, active_chat_count["n"] - 1)
        if active_chat_count["n"] == 0:
            chat_idle_event.set()
        soul_director.notify_chat_end()

    async def _on_chat_turn_completed(ev: AgentEvent) -> None:
        src_agent = str(ev.payload.get("agent_id") or "master")
        user_msg = str(ev.payload.get("user_msg") or "")
        bot_reply = str(ev.payload.get("bot_reply") or "")
        sess_id = str(ev.payload.get("session_id") or "default")
        user_id = str(ev.payload.get("user_id") or "usr_primary")
        display_name = str(ev.payload.get("display_name") or "Owner")
        cleaned_user = user_msg.strip()
        if src_agent == "memory-agent" or len(cleaned_user) < 8:
            return
        # Never extract memory from pending HITL approval cards (transient tool_args + apr_* IDs)
        reply_low = bot_reply.lower()
        if "approval required" in reply_low or "approval id:" in reply_low:
            return
        # Defer background memory extraction briefly so back-to-back user turns don't fight oMLX
        if cfg.env != "test":
            await asyncio.sleep(4.0)
        await chat_idle_event.wait()
        async with observer_lock:
            await chat_idle_event.wait()
            mem_state = await hub.resolve_agent_state("memory-agent")
            if mem_state in ("online", "sleeping"):
                obs_prompt = (
                    "[Conversation Observer]\n"
                    f"Source Agent: {src_agent}\n"
                    f"Speaker: {display_name} (user_id={user_id})\n"
                    f"User: {user_msg}\n"
                    f"Assistant: {bot_reply[:1600]}\n\n"
                    "Evaluate if this turn contains ANY new durable personal fact, entity, "
                    "or preference — either stated by the User OR discovered by a specialist "
                    "bot (e.g., user's repositories, projects, accounts, contacts, devices, "
                    "or recurring commitments). "
                    "Reply NO_MEMORY (and call no tool) for ephemeral/generic lookups, "
                    "one-off calendar/reminder actions, pending approval prompts, or internal "
                    "system/approval IDs (e.g., apr_*, connectivity checks, general trivia, or "
                    "recalling existing memory). "
                    "If new durable personal info is present, call extract_to_graph(text) with "
                    "only the concise, grounded facts from this turn. Use save_note only for "
                    "substantial new notes."
                )
                try:
                    await hub.ask_bot(
                        target_agent_id="memory-agent",
                        instruction=obs_prompt,
                        caller_agent_id="master",
                        caller_role="master",
                        hop_count=0,
                        context_id=f"obs_{sess_id}",
                        enable_thinking=False,
                    )
                except httpx.ConnectError:
                    # Stale/crashed worker socket: mark offline so event_bus retry re-wakes cleanly
                    stale = hub.get_registered("memory-agent")
                    if stale is not None:
                        stale.status = "offline"
                    raise
            else:
                event_bus.publish(
                    "memory.graph_requested",
                    publisher_id="hub",
                    correlation_id=ev.correlation_id,
                    causation_id=ev.event_id,
                    payload={
                        "text": (
                            f"Speaker ({display_name}): {user_msg}\n"
                            f"Assistant ({src_agent}): {bot_reply[:800]}"
                        ),
                        "source_agent": src_agent,
                        "user_id": user_id,
                        "display_name": display_name,
                    },
                )

    async def _on_graph_requested(ev: AgentEvent) -> None:
        text = str(ev.payload.get("text") or "").strip()
        if not text:
            return
        caller = str(ev.payload.get("source_agent") or ev.publisher_id)
        user_id = ev.payload.get("user_id")
        display_name = ev.payload.get("display_name")
        user_role = str(ev.payload.get("user_role") or "")
        if not user_role and user_id:
            with suppress(Exception):
                u_obj = await auth.get_user(str(user_id))
                if u_obj is not None:
                    user_role = str(u_obj.role)
        # Fail-closed: unknown non-primary user_id defaults to 'child', never 'owner'
        resolved_role = user_role or (
            "owner" if (not user_id or str(user_id) == "usr_primary") else "child"
        )
        res = await graph_minion.extract_and_persist(
            caller_agent_id=caller,
            text=text,
            user_id=str(user_id) if user_id else None,
            display_name=str(display_name) if display_name else None,
            user_role=resolved_role,
        )
        if res.get("ok") and (res.get("entities_saved", 0) or res.get("facts_saved", 0)):
            event_bus.publish(
                "memory.graph_updated",
                publisher_id="graph-minion",
                correlation_id=ev.correlation_id,
                causation_id=ev.event_id,
                payload={
                    "caller_agent_id": caller,
                    "entities_saved": res["entities_saved"],
                    "facts_saved": res["facts_saved"],
                },
            )

    async def _project_graph_updated(ev: AgentEvent) -> None:
        entities_saved = int(ev.payload.get("entities_saved") or 0)
        facts_saved = int(ev.payload.get("facts_saved") or 0)
        village_bus.publish(
            "activity.appended",
            {
                "agent_id": "graph-minion",
                "correlation_id": ev.correlation_id,
                "summary": f"Graph updated: {entities_saved} entities, {facts_saved} facts",
            },
        )

    async def _project_agent_alert(ev: AgentEvent) -> None:
        severity = str(ev.payload.get("severity") or "info")
        summary = str(ev.payload.get("summary") or "")
        title = str(ev.payload.get("title") or f"Alberto Alert ({ev.publisher_id})")
        details_md = str(ev.payload.get("details_md") or summary)
        details_html = str(ev.payload.get("details_html") or "")
        source_type = str(
            ev.payload.get("source_type")
            or ("scout" if ev.publisher_id.startswith("scout_") else "agent")
        )
        source_name = str(ev.payload.get("source_name") or ev.publisher_id)
        owner_user_id = ev.payload.get("owner_user_id")
        visibility = str(ev.payload.get("visibility") or "shared")
        suppress_push = bool(ev.payload.get("suppress_push", False))
        metadata = (
            ev.payload.get("metadata") if isinstance(ev.payload.get("metadata"), dict) else {}
        )
        ntf_kind = str(
            ev.payload.get("notification_kind")
            or ("reminder" if source_type == "reminder" else "alert")
        )
        if ntf_kind not in (
            "alarm",
            "reminder",
            "timer",
            "briefing",
            "approval",
            "alert",
            "system",
        ):
            ntf_kind = "alert"
        eff_sev = severity if severity in ("info", "warning", "urgent") else "info"

        village_bus.publish(
            "agent.alert",
            {
                "agent_id": ev.publisher_id,
                "correlation_id": ev.correlation_id,
                "severity": severity,
                "title": title,
                "summary": summary,
            },
        )
        attention_id: str | None = None
        if summary or details_md:
            try:
                pub_res = await briefing_minion.format_and_publish(
                    source_type=source_type,
                    source_id=ev.publisher_id,
                    source_name=source_name,
                    title=title,
                    summary=summary or title,
                    details_md=details_md,
                    details_html=details_html,
                    severity=severity,
                    owner_user_id=str(owner_user_id) if owner_user_id else None,
                    visibility=visibility,
                    metadata=metadata,
                    suppress_push=suppress_push,
                    caller_agent_id=ev.publisher_id,
                )
                item = pub_res.get("item") if isinstance(pub_res, dict) else None
                if isinstance(item, dict) and item.get("id"):
                    attention_id = str(item["id"])
            except Exception as exc:  # noqa: BLE001
                logger.warning("briefing_minion_publish_failed", error=str(exc))
        notification_engine.publish(
            kind=ntf_kind,  # type: ignore[arg-type]
            severity=eff_sev,  # type: ignore[arg-type]
            title=title,
            body=summary or title,
            details_html=details_html,
            source_id=ev.publisher_id,
            source_name=source_name,
            owner_user_id=str(owner_user_id) if owner_user_id else None,
            visibility=visibility,
            action_route=(
                "/schedules" if ntf_kind in ("alarm", "timer", "reminder") else "/attention"
            ),
            attention_id=attention_id,
        )

    async def _on_chat_turn_completed_soul(ev: AgentEvent) -> None:
        src_agent = str(ev.payload.get("agent_id") or "master")
        user_msg = str(ev.payload.get("user_msg") or "").strip()
        if user_msg:
            soul_director.notify_chat_completed(src_agent, user_msg[:100])

    async def _on_memory_graph_updated_village(ev: AgentEvent) -> None:
        village_bus.publish(
            "memory.graph_updated",
            {
                "entities": int(ev.payload.get("entities", 0) or 0),
                "relations": int(ev.payload.get("relations", 0) or 0),
            },
        )

    event_bus.subscribe(
        "memory.graph_updated",
        subscriber_id="village-memory-vault",
        handler=_on_memory_graph_updated_village,
        timeout_sec=5.0,
        max_retries=0,
    )
    event_bus.subscribe(
        "chat.turn_completed",
        subscriber_id="soul-director",
        handler=_on_chat_turn_completed_soul,
        timeout_sec=15.0,
        max_retries=0,
    )
    event_bus.subscribe(
        "chat.turn_completed",
        subscriber_id="memory-agent",
        handler=_on_chat_turn_completed,
        timeout_sec=120.0,
        max_retries=1,
        backoff_base_sec=2.0,
    )
    event_bus.subscribe(
        "memory.graph_requested",
        subscriber_id="graph-minion",
        handler=_on_graph_requested,
        timeout_sec=45.0,
        max_retries=2,
    )
    event_bus.subscribe(
        "memory.graph_updated",
        subscriber_id="village-projector",
        handler=_project_graph_updated,
        timeout_sec=5.0,
        max_retries=0,
    )
    soul_planner = SoulPlannerService(cfg, village_bus=village_bus)
    scout_service = ScoutService(
        cfg,
        hub=hub,
        event_bus=event_bus,
        village_bus=village_bus,
        chat_idle_event=chat_idle_event,
        briefing_minion=briefing_minion,
        retrieval=retrieval,
        auth=auth,
    )

    async def _on_scout_memory_candidate(ev: AgentEvent) -> None:
        scout_id = str(ev.payload.get("scout_id") or "scout")
        scout_name = str(ev.payload.get("scout_name") or scout_id)
        target_bot = str(ev.payload.get("target_integration_bot_id") or "")
        text = str(ev.payload.get("text") or "").strip()
        user_id = str(ev.payload.get("user_id") or "usr_primary")
        if not text:
            return
        await chat_idle_event.wait()
        async with observer_lock:
            await chat_idle_event.wait()
            mem_state = await hub.resolve_agent_state("memory-agent")
            if mem_state in ("online", "sleeping"):
                obs_prompt = (
                    "[Scout Memory Sync]\n"
                    f"Scout: {scout_name} ({scout_id})\n"
                    f"Integration Bot: {target_bot}\n"
                    f"Owner: user_id={user_id}\n"
                    f"Candidate Facts:\n{text}\n\n"
                    "Evaluate these durable facts discovered by a periodic Scout. "
                    "Call extract_to_graph(text) for structured entities, relations, and "
                    "preferences, save_note for substantial narrative notes, or reply "
                    "NO_MEMORY if nothing is new."
                )
                await hub.ask_bot(
                    target_agent_id="memory-agent",
                    instruction=obs_prompt,
                    caller_agent_id="master",
                    caller_role="master",
                    hop_count=0,
                    context_id=f"scout_mem_{scout_id}",
                    enable_thinking=False,
                )
            else:
                event_bus.publish(
                    "memory.graph_requested",
                    publisher_id="hub",
                    correlation_id=ev.correlation_id,
                    causation_id=ev.event_id,
                    payload={
                        "text": f"Scout ({scout_name} via {target_bot}): {text}",
                        "source_agent": scout_id,
                        "user_id": user_id,
                    },
                )

    event_bus.subscribe(
        "scout.memory_candidate",
        subscriber_id="memory-agent",
        handler=_on_scout_memory_candidate,
        timeout_sec=120.0,
        max_retries=1,
        backoff_base_sec=2.0,
    )

    async def _on_bot_memory_candidate(ev: AgentEvent) -> None:
        src_bot = str(ev.payload.get("agent_id") or "bot")
        text = str(ev.payload.get("text") or "").strip()
        if not text:
            return
        await chat_idle_event.wait()
        async with observer_lock:
            await chat_idle_event.wait()
            mem_state = await hub.resolve_agent_state("memory-agent")
            if mem_state in ("online", "sleeping"):
                obs_prompt = (
                    "[Bot Notes Compaction Sync]\n"
                    f"Source Bot: {src_bot}\n"
                    f"Candidate Household Fact:\n{text}\n\n"
                    "Evaluate this durable personal/household fact offloaded during bot-note "
                    "compaction. Call extract_to_graph(text) or save_note if valuable, or reply "
                    "NO_MEMORY if purely operational or already known."
                )
                await hub.ask_bot(
                    target_agent_id="memory-agent",
                    instruction=obs_prompt,
                    caller_agent_id="master",
                    caller_role="master",
                    hop_count=0,
                    context_id=f"bot_mem_{src_bot}",
                    enable_thinking=False,
                )
            else:
                event_bus.publish(
                    "memory.graph_requested",
                    publisher_id="hub",
                    correlation_id=ev.correlation_id,
                    causation_id=ev.event_id,
                    payload={
                        "text": f"Bot ({src_bot}): {text}",
                        "source_agent": src_bot,
                        "user_id": "usr_primary",
                    },
                )

    event_bus.subscribe(
        "bot.memory_candidate",
        subscriber_id="memory-agent",
        handler=_on_bot_memory_candidate,
        timeout_sec=120.0,
        max_retries=1,
        backoff_base_sec=2.0,
    )

    bot_notes_svc = BotNotesService(
        markdown=markdown,
        vector=vector,
        retrieval=retrieval,
        on_event=lambda ev_type, data: village_bus.publish(ev_type, data),  # type: ignore[arg-type]
        compact_invoker=compaction_minion._summarize,
        on_memory_candidate=lambda aid, txt: event_bus.publish(
            "bot.memory_candidate",
            publisher_id="hub",
            payload={"agent_id": aid, "text": txt},
        ),
        chat_idle_event=chat_idle_event,
    )
    hub.set_bot_notes_provider(bot_notes_svc.build_prompt_context)
    hub.set_on_delegation_completed(bot_notes_svc.schedule_observe_delegation)
    event_bus.subscribe(
        "agent.alert",
        subscriber_id="village-projector",
        handler=_project_agent_alert,
        timeout_sec=60.0,
        max_retries=0,
    )
    harvest_rt = register_harvest(
        settings=cfg,
        hub=hub,
        graph=graph,
        village_bus=village_bus,
        chat_idle_event=chat_idle_event,
        observer_lock=observer_lock,
        wake_worker=_wake_worker,
        auth=auth,
        vector=vector,
    )
    learning_rt = register_learning(
        settings=cfg,
        chat_idle_event=chat_idle_event,
        auth=auth,
    )

    async def _boot_active_workers() -> None:
        if launcher is None:
            return
        rows = await list_agents(cfg)

        async def _boot_one(row: dict[str, object]) -> None:
            if row.get("lifecycle_status") != "active" or row.get("category") in (
                "minion",
                "scout",
                "soul_planner",
            ):
                return
            aid = str(row["id"])
            if cfg.lazy_boot_specialists and aid != "master":
                village_bus.publish("bot.status_changed", {"agent_id": aid, "status": "sleeping"})
                return
            role = "master" if row.get("role") == "master" else "specialist"
            try:
                managed = await launcher.start_worker(aid, ready_timeout_sec=45.0)
                hub.register_worker(
                    agent_id=managed.agent_id,
                    role=role,
                    base_url=managed.base_url,
                    worker_bearer_token=managed.bearer_token,
                    hub_token=managed.hub_token,
                )
                village_bus.publish("bot.status_changed", {"agent_id": aid, "status": "online"})
            except Exception as exc:  # noqa: BLE001
                logger.warning("boot_worker_failed", agent_id=aid, error=str(exc))

        await asyncio.gather(*(_boot_one(r) for r in rows))

    async def _dispatch_scheduled_job(job: dict[str, object]) -> None:
        title = str(job.get("title") or "Scheduled Job")
        msg = str(job.get("prompt_or_message") or title)
        owner_uid = str(job.get("owner_user_id") or "") or None
        vis = str(job.get("visibility") or "shared")
        if job.get("action_mode") == "deterministic_notify":
            low_title = title.lower()
            is_alarm = low_title.startswith("alarm:")
            is_timer = low_title.startswith("timer:")
            safe_title = _html.escape(title)
            safe_msg = _html.escape(msg)
            details_html = (
                f"<section class='briefing'><h3>{safe_title}</h3><p>{safe_msg}</p></section>"
            )
            ntf_kind_val = "alarm" if is_alarm else ("timer" if is_timer else "reminder")
            event_bus.publish(
                "agent.alert",
                publisher_id="clock-agent",
                payload={
                    "source_type": "reminder",
                    "source_name": "Clock Bot",
                    "notification_kind": ntf_kind_val,
                    "severity": "urgent" if is_alarm else ("warning" if is_timer else "info"),
                    "title": title,
                    "summary": msg,
                    "details_md": msg,
                    "details_html": details_html,
                    "owner_user_id": owner_uid,
                    "visibility": vis,
                },
            )
            return
        target = str(job.get("target_agent_id") or "")
        if target.startswith("scout_"):
            await scout_service.run_scout(target, dry_run=False)
            return
        if target and target != "master":
            sched_mode = str(job.get("thinking_mode") or "fast").lower()
            await hub.ask_bot(
                target_agent_id=target,
                instruction=msg,
                caller_agent_id="master",
                caller_role="master",
                hop_count=0,
                enable_thinking=(sched_mode == "deep"),
            )
        else:
            event_bus.publish(
                "agent.alert",
                publisher_id="hub",
                payload={
                    "severity": "info",
                    "title": title,
                    "summary": f"[Schedule] {title}: {msg}",
                    "owner_user_id": owner_uid,
                    "visibility": vis,
                },
            )

    timer_wakeup_handle: list[asyncio.TimerHandle | None] = [None]

    async def _dispatch_clock_item(item: dict[str, object]) -> None:
        kind = str(item.get("kind") or "reminder")
        title = str(item.get("title") or kind.title())
        spoken = str(item.get("spoken_message") or "").strip() or title
        owner_uid = str(item.get("owner_user_id") or "") or None
        vis = str(item.get("visibility") or "shared")
        safe_title = _html.escape(title)
        safe_msg = _html.escape(spoken)
        details_html = (
            f"<section class='briefing'><h3>{safe_title}</h3><p>{safe_msg}</p></section>"
        )
        sev = "urgent" if kind == "alarm" else ("warning" if kind == "timer" else "info")
        event_bus.publish(
            "agent.alert",
            publisher_id="clock-agent",
            payload={
                "source_type": "reminder",
                "source_name": "Clock Bot",
                "notification_kind": kind,
                "severity": sev,
                "title": title,
                "summary": spoken,
                "details_md": spoken,
                "details_html": details_html,
                "owner_user_id": owner_uid,
                "visibility": vis,
            },
        )

    async def _arm_next_timer_wakeup() -> None:
        if timer_wakeup_handle[0] is not None:
            timer_wakeup_handle[0].cancel()
            timer_wakeup_handle[0] = None
        try:
            clock_items = await clock_service.list_items(status="active", limit=100)
        except Exception:  # noqa: BLE001
            return
        now_dt = datetime.now(UTC)
        soonest_delay: float | None = None
        for item in clock_items:
            raw_at = str(item.get("next_run_at") or item.get("run_at") or "").strip()
            if not raw_at:
                continue
            try:
                due_dt = datetime.fromisoformat(raw_at.replace("Z", "+00:00"))
                if due_dt.tzinfo is None:
                    due_dt = due_dt.replace(tzinfo=UTC)
                delay = (due_dt - now_dt).total_seconds()
            except ValueError:
                continue
            if delay <= 60.0 and (soonest_delay is None or delay < soonest_delay):
                soonest_delay = max(0.05, delay)
        if soonest_delay is not None:
            loop = asyncio.get_running_loop()

            def _fire_now() -> None:
                timer_wakeup_handle[0] = None
                loop.create_task(_tick_and_rearm())

            timer_wakeup_handle[0] = loop.call_later(soonest_delay, _fire_now)

    async def _tick_and_rearm() -> None:
        try:
            await clock_service.tick_due_items(_dispatch_clock_item)
        except Exception as exc:  # noqa: BLE001
            logger.warning("clock_wakeup_tick_failed", error=str(exc))
        await _arm_next_timer_wakeup()

    def _trigger_timer_rearm() -> None:
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(_arm_next_timer_wakeup())
        except RuntimeError:
            pass

    from alberto.agents.bots.memory.reconciler import MarkdownReconciler

    md_reconciler = MarkdownReconciler(settings=cfg, markdown=markdown, vector=vector)
    _md_ticks = {"n": 0}

    async def _check_due_goal_reminders() -> int:
        from datetime import timedelta

        from alberto.stores.automation import (
            list_due_goals_for_reminder,
            mark_goal_reminded,
        )

        auto_db = cfg.control_db_path("automation")
        now_dt = datetime.now(UTC)
        now_iso = now_dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        horizon_date = (now_dt + timedelta(hours=24)).strftime("%Y-%m-%d")
        due_rows = await list_due_goals_for_reminder(
            auto_db, now_iso=now_iso, horizon_iso=horizon_date
        )
        for row in due_rows:
            g = serialize_goal(row)
            prog = f"{g['done_count']}/{g['total_count']} checklist items done" if g["total_count"] else "no checklist items"
            summary = f"Goal '{g['title']}' is due {g['target_date']} ({prog})."
            details_lines = [f"**Target date:** {g['target_date']}", f"**Progress:** {prog}"]
            if g["notes_md"]:
                details_lines.append(f"\n{g['notes_md']}")
            if g["checklist"]:
                details_lines.append(
                    "\n" + "\n".join(f"- [{'x' if c.get('done') else ' '}] {c.get('text')}" for c in g["checklist"])
                )
            event_bus.publish(
                "agent.alert",
                publisher_id="master",
                payload={
                    "source_type": "goal",
                    "source_name": "Butler Goals",
                    "severity": "warning",
                    "title": f"Goal due soon: {g['title']}"[:80],
                    "summary": summary[:220],
                    "details_md": "\n".join(details_lines),
                    "owner_user_id": g["user_id"],
                    "visibility": g["visibility"],
                },
            )
            await mark_goal_reminded(auto_db, g["id"], reminded_at=now_iso)
        return len(due_rows)

    async def _maintenance_loop() -> None:
        while True:
            await asyncio.sleep(15.0)
            try:
                await hub.sweep_stale_heartbeats()
                await scheduler.tick_due_jobs(_dispatch_scheduled_job)
                await clock_service.tick_due_items(_dispatch_clock_item)
                await _arm_next_timer_wakeup()
                if launcher is not None and cfg.worker_idle_reap_sec > 0:
                    await hub.reap_idle_workers(
                        idle_sec=float(cfg.worker_idle_reap_sec),
                        stop_worker=launcher.stop_worker,
                    )
                graph_minion.check_idle_sleep()
                synthesizer.check_idle_sleep()
                compaction_minion.check_idle_sleep()
                briefing_minion.check_idle_sleep()
                await harvest_rt.tick()
                await learning_rt.tick()
                _md_ticks["n"] += 1
                if _md_ticks["n"] % 4 == 0:
                    await md_reconciler.reconcile_all()
                    await _check_due_goal_reminders()
                if cfg.env != "test" and maintenance_tracker.should_run_drift_sweep(
                    cfg.mcp_drift_check_sec
                ):
                    await run_all_integrations_drift_check(
                        settings=cfg,
                        vault=vault,
                        provisioning=provisioning,
                        tracker=maintenance_tracker,
                        hub=hub,
                        launcher=launcher,
                        briefing_minion=briefing_minion,
                        notification_engine=notification_engine,
                        source="maintenance",
                        publish_attention=True,
                        on_event=village_bus.publish,
                    )
            except Exception as exc:  # noqa: BLE001
                logger.warning("maintenance_loop_failed", error=str(exc))

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        await migrate_control_databases(cfg)
        await migrate_memory_ops(cfg)
        await seed_default_control_records(cfg)
        await seed_builtin_admin_agent(cfg)
        await seed_builtin_browser_agent(cfg)
        await seed_builtin_clock_agent(cfg)
        await seed_builtin_helpers(cfg)
        await seed_builtin_minions(cfg)
        await seed_builtin_soul_agent(cfg)
        if cfg.env != "test":
            await sync_all_users_to_graph(auth, memory_api, graph)
        await harvest_rt.on_startup()
        await md_reconciler.reconcile_all()
        event_bus.start()
        if cfg.env != "test":
            soul_director.start()
        telegram_runner: TelegramPollingRunner | None = None
        tg_token = cfg.telegram_bot_token.get_secret_value().strip()
        if tg_token and cfg.env != "test":
            from alberto.hub.approvals import ApprovalService
            from alberto.hub.visibility import can_access_record

            tg_approvals = ApprovalService.from_settings(cfg)
            tg_hmac = (
                cfg.telegram_hmac_secret.get_secret_value().strip()
                or cfg.auth_password.get_secret_value()
            )
            tg_adapter = TelegramAdapter(
                allowed_chat_ids=cfg.telegram_allowed_chat_id_set,
                alias_map={},
                hmac_secret=tg_hmac,
                user_resolver=auth.resolve_telegram_user,
            )

            async def _tg_route(agent_id: str, text: str, session_key: str) -> str:
                speaker = None
                parts = session_key.split("_")
                if len(parts) >= 3 and parts[0] == "tg":
                    speaker = await auth.get_user("_".join(parts[1:-1]))
                if speaker is not None and speaker.role == "child" and agent_id != "master":
                    all_agents = await list_agents(cfg)
                    match = next((a for a in all_agents if a["id"] == agent_id), None)
                    if match is not None and not can_access_record(
                        speaker,
                        owner_user_id=match.get("owner_user_id"),
                        visibility=str(match.get("visibility") or "shared"),
                    ):
                        return f"Sorry, agent '{agent_id}' is not available for your account."
                if speaker is not None:
                    hub.set_active_speaker(session_key, speaker)
                tg_corr_id = f"tg_{session_key}_{int(time.time() * 1000)}"
                village_bus.publish(
                    "mesh.message_routed",
                    {
                        "from": "telegram-post",
                        "to": agent_id,
                        "correlation_id": tg_corr_id,
                        "phase": "sent",
                        "summary": f"Telegram from {speaker.display_name if speaker else 'Owner'}",
                    },
                )
                with suppress(Exception):
                    await append_activity_log(
                        cfg.control_db_path("audit_logs"),
                        request_id=tg_corr_id,
                        from_agent_id="telegram-post",
                        to_agent_id=agent_id,
                        event_type="telegram.inbound",
                        summary=f"Telegram from {speaker.display_name if speaker else 'Owner'}",
                        source="telegram",
                    )
                try:
                    res = await hub.ask_bot(
                        target_agent_id=agent_id,
                        instruction=text,
                        caller_agent_id="master",
                        caller_role="master",
                        context_id=session_key,
                        hop_count=0,
                    )
                    reply_text = str(res.get("reply") or "")
                    village_bus.publish(
                        "mesh.message_routed",
                        {
                            "from": agent_id,
                            "to": "telegram-post",
                            "correlation_id": tg_corr_id,
                            "phase": "replied",
                            "summary": (
                                f"Telegram reply to {speaker.display_name if speaker else 'Owner'}"
                            ),
                        },
                    )
                    with suppress(Exception):
                        await append_activity_log(
                            cfg.control_db_path("audit_logs"),
                            request_id=tg_corr_id,
                            from_agent_id=agent_id,
                            to_agent_id="telegram-post",
                            event_type="telegram.outbound",
                            summary=(
                                f"Telegram reply to {speaker.display_name if speaker else 'Owner'}"
                            ),
                            source="telegram",
                        )
                    return reply_text
                except Exception:
                    village_bus.publish(
                        "mesh.message_routed",
                        {
                            "from": agent_id,
                            "to": "telegram-post",
                            "correlation_id": tg_corr_id,
                            "phase": "failed",
                            "summary": "Telegram delivery failed",
                        },
                    )
                    raise
                finally:
                    hub.clear_active_speaker(session_key)

            async def _tg_approve(
                approval_id: str, decision: str, short_hash: str
            ) -> dict[str, Any]:
                pending = await tg_approvals.list_approvals(status="pending")
                match = next((a for a in pending if a["id"] == approval_id), None)
                full_hash = str(match["tool_args_hash"]) if match else short_hash
                return await tg_approvals.decide_approval(
                    approval_id=approval_id,
                    decision="approved" if decision == "approved" else "denied",
                    supplied_tool_args_hash=full_hash,
                    decided_by="telegram",
                )

            telegram_runner = TelegramPollingRunner(
                bot_token=tg_token,
                adapter=tg_adapter,
                route_fn=_tg_route,
                approval_fn=_tg_approve,
                poll_timeout_sec=cfg.telegram_poll_timeout_sec,
            )
            telegram_runner.start()

        boot_task: asyncio.Task[None] | None = None
        await _arm_next_timer_wakeup()
        maint_task = asyncio.create_task(_maintenance_loop())
        if launcher is not None:
            boot_task = asyncio.create_task(_boot_active_workers())
        try:
            yield
        finally:
            if timer_wakeup_handle[0] is not None:
                timer_wakeup_handle[0].cancel()
                timer_wakeup_handle[0] = None
            if telegram_runner is not None:
                await telegram_runner.stop()
            await soul_director.stop()
            await event_bus.stop()
            if boot_task is not None and not boot_task.done():
                boot_task.cancel()
            if not maint_task.done():
                maint_task.cancel()
            graph.close()
            vector.close()
            if launcher is not None:
                await launcher.stop_all()

    app = FastAPI(
        title="Alberto v2 — Personal AI Butler API",
        version="0.1.0",
        openapi_url="/api/v1/openapi.json",
        docs_url="/docs",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(IdempotencyMiddleware)

    app.include_router(create_auth_router(auth, memory_api=memory_api, graph=graph))
    app.include_router(create_users_router(auth, memory_api=memory_api, graph=graph))
    app.include_router(
        create_core_v1_router(
            settings=cfg,
            auth=auth,
            hub=hub,
            maintenance_tracker=maintenance_tracker,
            vault=vault,
            provisioning=provisioning,
            launcher=launcher,
            http_client=http_client,
            village_bus=village_bus,
            retrieval=retrieval,
            memory_api=memory_api,
            graph_minion=graph_minion,
            minions=minions_map,
            event_bus=event_bus,
            on_chat_turn_start=_on_chat_turn_start,
            on_chat_turn_end=_on_chat_turn_end,
            soul_director=soul_director,
            on_schedule_changed=_trigger_timer_rearm,
            bot_notes_svc=bot_notes_svc,
        )
    )
    app.include_router(
        create_notifications_v1_router(
            auth=auth,
            engine=notification_engine,
        )
    )
    app.include_router(
        create_village_ws_router(
            settings=cfg,
            auth=auth,
            hub=hub,
            bus=village_bus,
            graph_minion=graph_minion,
            minions=minions_map,
            soul_director=soul_director,
        )
    )
    app.include_router(
        create_memory_v1_router(
            auth=auth,
            memory_api=memory_api,
            graph=graph,
            markdown=markdown,
            vector=vector,
            retrieval=retrieval,
            synthesizer=synthesizer,
            reranker=reranker,
        )
    )
    app.include_router(
        create_places_v1_router(
            settings=cfg,
            auth=auth,
            memory_api=memory_api,
            vault=vault,
        )
    )
    app.include_router(
        create_souls_v1_router(
            settings=cfg,
            auth=auth,
            soul_planner=soul_planner,
            village_bus=village_bus,
        )
    )
    app.include_router(
        create_scouts_v1_router(
            settings=cfg,
            auth=auth,
            scheduler=scheduler,
            scout_service=scout_service,
            village_bus=village_bus,
            briefing_minion=briefing_minion,
        )
    )
    app.include_router(
        create_clock_v1_router(
            settings=cfg,
            auth=auth,
            clock_service=clock_service,
            on_clock_changed=_trigger_timer_rearm,
        )
    )
    app.include_router(
        create_attention_v1_router(
            settings=cfg,
            auth=auth,
        )
    )
    app.include_router(
        create_helpers_v1_router(
            settings=cfg,
            auth=auth,
            runner=js_runner,
            village_bus=village_bus,
        )
    )
    app.include_router(
        create_audio_and_push_router(
            settings=cfg,
            auth=auth,
            push=push_service,
            vault=vault,
            http_client=http_client,
        )
    )
    app.include_router(
        create_oauth_router(
            settings=cfg,
            auth=auth,
            vault=vault,
        )
    )
    app.include_router(
        create_goals_v1_router(
            settings=cfg,
            auth=auth,
        )
    )
    if harvest_rt.v1_router is not None:
        app.include_router(harvest_rt.v1_router)
    if learning_rt.v1_router is not None:
        app.include_router(learning_rt.v1_router)
    app.include_router(
        create_internal_router(
            hub,
            settings=cfg,
            graph_minion=graph_minion,
            compaction_minion=compaction_minion,
            briefing_minion=briefing_minion,
            graph=graph,
            markdown=markdown,
            vector=vector,
            memory_api=memory_api,
            retrieval=retrieval,
            synthesizer=synthesizer,
            event_bus=event_bus,
            event_bridge=event_bridge,
            minions=minions_map,
            reranker=reranker,
            js_runner=js_runner,
            clock_service=clock_service,
            on_clock_changed=_trigger_timer_rearm,
            maintenance_tracker=maintenance_tracker,
            notification_engine=notification_engine,
            harvest_status_fn=harvest_rt.status_summary,
            harvest_pipeline=harvest_rt.pipeline,
            learning_status_fn=learning_rt.status_summary,
            bot_notes_svc=bot_notes_svc,
            vault=vault,
            provisioning=provisioning,
            launcher=launcher,
            approvals_svc=ApprovalService.from_settings(
                cfg,
                on_event=lambda ev_type, data: village_bus.publish(ev_type, data),  # type: ignore[arg-type]
            ),
        )
    )

    # Serve production Vue SPA bundle (ui/dist) when present (e.g. Docker /app/ui/dist)
    ui_dist_candidates = [
        Path("/app/ui/dist"),
        Path(__file__).resolve().parents[4] / "ui" / "dist",
    ]
    ui_dist = next((p for p in ui_dist_candidates if (p / "index.html").is_file()), None)
    if ui_dist is not None:
        assets_dir = ui_dist / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="ui-assets")

        ui_dist_resolved = ui_dist.resolve()

        @app.get("/{full_path:path}", include_in_schema=False)
        async def serve_spa(full_path: str) -> FileResponse:
            if full_path.startswith(("api/", "internal/")) or full_path in ("api", "internal"):
                raise HTTPException(status_code=404, detail="Not Found")
            candidate = (ui_dist_resolved / full_path).resolve()
            if full_path and candidate.is_file() and ui_dist_resolved in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(ui_dist_resolved / "index.html")

    # Expose services on app.state for tests & runtime inspection
    app.state.settings = cfg
    app.state.auth = auth
    app.state.hub = hub
    app.state.vault = vault
    app.state.provisioning = provisioning
    app.state.maintenance_tracker = maintenance_tracker
    app.state.village_bus = village_bus
    app.state.notification_engine = notification_engine
    app.state.scheduler = scheduler
    app.state.dispatch_scheduled_job = _dispatch_scheduled_job
    app.state.clock_service = clock_service
    app.state.dispatch_clock_item = _dispatch_clock_item
    app.state.event_bus = event_bus
    app.state.launcher = launcher
    app.state.helper_runner = js_runner
    app.state.graph_minion = graph_minion
    app.state.compaction_minion = compaction_minion
    app.state.scout_service = scout_service
    app.state.memory_synthesizer = synthesizer
    app.state.synthesis_minion = synthesizer
    app.state.memory_reranker = reranker
    app.state.push_service = push_service
    app.state.bot_notes_svc = bot_notes_svc
    return app
