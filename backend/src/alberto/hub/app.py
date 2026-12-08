"""Unified Alberto v2 Mesh Hub FastAPI application (/api/v1 + /internal)."""

from __future__ import annotations

import asyncio
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from alberto.agents.bots.browser.registration import seed_builtin_browser_agent
from alberto.agents.bots.memory import (
    GraphRepository,
    LocalHashEmbeddingProvider,
    MarkdownManager,
    MemoryAPI,
    OmlxEmbeddingProvider,
    RetrievalEngine,
    VectorRepository,
    migrate_memory_ops,
)
from alberto.agents.helpers import JSHelperRunner, seed_builtin_helpers
from alberto.agents.minions import GraphMinionService, seed_builtin_minions
from alberto.api.internal.router import create_internal_router
from alberto.api.v1.auth import create_auth_router
from alberto.api.v1.core import create_core_v1_router
from alberto.api.v1.helpers import create_helpers_v1_router
from alberto.api.v1.idempotency import IdempotencyMiddleware
from alberto.api.v1.memory import create_memory_v1_router
from alberto.api.v1.village_ws import VillageEventBus, create_village_ws_router
from alberto.core.config import Settings, get_settings
from alberto.core.db import migrate_control_databases
from alberto.core.logging import get_logger
from alberto.core.vault import CredentialVault
from alberto.hub.auth import AuthService
from alberto.hub.event_bus import AgentEvent, AgentEventBus
from alberto.hub.mesh import MeshHub, RegisteredWorker
from alberto.launcher.supervisor import WorkerLauncher
from alberto.provisioning.service import ProvisioningService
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
    event_bus = AgentEventBus()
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
                managed = await launcher.start_worker(agent_id, ready_timeout_sec=45.0)
                reg = hub.register_worker(
                    agent_id=managed.agent_id,
                    role=role,
                    base_url=managed.base_url,
                    worker_bearer_token=managed.bearer_token,
                    hub_token=managed.hub_token,
                )
                village_bus.publish(
                    "bot.status_changed", {"agent_id": agent_id, "status": "online"}
                )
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
    memory_api = MemoryAPI(
        settings=cfg,
        graph=graph,
        markdown=markdown,
        hmac_secret=secrets.token_urlsafe(32),
        vector_delete_fn=vector.delete_by_source_id,
    )
    retrieval = RetrievalEngine(graph=graph, vector=vector, markdown=markdown)
    graph_minion = GraphMinionService(
        settings=cfg,
        vault=vault,
        graph=graph,
        memory_api=memory_api,
        vector=vector,
        on_event=lambda ev_type, data: village_bus.publish(ev_type, data),  # type: ignore[arg-type]
    )

    async def _on_chat_turn_completed(ev: AgentEvent) -> None:
        src_agent = str(ev.payload.get("agent_id") or "master")
        user_msg = str(ev.payload.get("user_msg") or "")
        bot_reply = str(ev.payload.get("bot_reply") or "")
        sess_id = str(ev.payload.get("session_id") or "default")
        if src_agent == "memory-agent" or len(user_msg.strip()) < 15:
            return
        mem_state = await hub.resolve_agent_state("memory-agent")
        if mem_state in ("online", "sleeping"):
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
        else:
            event_bus.publish(
                "memory.graph_requested",
                publisher_id="hub",
                payload={
                    "text": f"User: {user_msg}\nAssistant ({src_agent}): {bot_reply[:800]}",
                    "source_agent": src_agent,
                },
            )

    async def _on_graph_requested(ev: AgentEvent) -> None:
        text = str(ev.payload.get("text") or "").strip()
        if not text:
            return
        caller = str(ev.payload.get("source_agent") or ev.publisher_id)
        res = await graph_minion.extract_and_persist(caller_agent_id=caller, text=text)
        if res.get("ok") and (res.get("entities_saved", 0) or res.get("facts_saved", 0)):
            event_bus.publish(
                "memory.graph_updated",
                publisher_id="graph-minion",
                payload={
                    "caller_agent_id": caller,
                    "entities_saved": res["entities_saved"],
                    "facts_saved": res["facts_saved"],
                },
            )
            village_bus.publish(
                "activity.appended",
                {
                    "agent_id": "graph-minion",
                    "summary": (
                        f"Graph updated: {res['entities_saved']} entities, "
                        f"{res['facts_saved']} facts"
                    ),
                },
            )

    event_bus.subscribe(
        "chat.turn_completed", subscriber_id="memory-agent", handler=_on_chat_turn_completed
    )
    event_bus.subscribe(
        "memory.graph_requested", subscriber_id="graph-minion", handler=_on_graph_requested
    )

    async def _boot_active_workers() -> None:
        if launcher is None:
            return
        rows = await list_agents(cfg)

        async def _boot_one(row: dict[str, object]) -> None:
            if row.get("lifecycle_status") != "active" or row.get("category") == "minion":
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

    async def _idle_reap_loop() -> None:
        while True:
            await asyncio.sleep(30.0)
            try:
                if launcher is not None and cfg.worker_idle_reap_sec > 0:
                    await hub.reap_idle_workers(
                        idle_sec=float(cfg.worker_idle_reap_sec),
                        stop_worker=launcher.stop_worker,
                    )
                graph_minion.check_idle_sleep()
            except Exception as exc:  # noqa: BLE001
                logger.warning("idle_reap_failed", error=str(exc))

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        await migrate_control_databases(cfg)
        await migrate_memory_ops(cfg)
        await seed_default_control_records(cfg)
        await seed_builtin_browser_agent(cfg)
        await seed_builtin_helpers(cfg)
        await seed_builtin_minions(cfg)
        event_bus.start()
        boot_task: asyncio.Task[None] | None = None
        reap_task: asyncio.Task[None] | None = None
        if launcher is not None:
            boot_task = asyncio.create_task(_boot_active_workers())
        if cfg.worker_idle_reap_sec > 0:
            reap_task = asyncio.create_task(_idle_reap_loop())
        try:
            yield
        finally:
            await event_bus.stop()
            if boot_task is not None and not boot_task.done():
                boot_task.cancel()
            if reap_task is not None and not reap_task.done():
                reap_task.cancel()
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
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(IdempotencyMiddleware)

    app.include_router(create_auth_router(auth))
    app.include_router(
        create_core_v1_router(
            settings=cfg,
            auth=auth,
            hub=hub,
            vault=vault,
            provisioning=provisioning,
            launcher=launcher,
            http_client=http_client,
            village_bus=village_bus,
            retrieval=retrieval,
            graph_minion=graph_minion,
            event_bus=event_bus,
        )
    )
    app.include_router(
        create_village_ws_router(
            settings=cfg,
            auth=auth,
            hub=hub,
            bus=village_bus,
            graph_minion=graph_minion,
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
        create_internal_router(
            hub,
            settings=cfg,
            graph_minion=graph_minion,
            graph=graph,
            markdown=markdown,
            vector=vector,
            memory_api=memory_api,
            retrieval=retrieval,
            event_bus=event_bus,
        )
    )

    # Expose services on app.state for tests & runtime inspection
    app.state.settings = cfg
    app.state.auth = auth
    app.state.hub = hub
    app.state.vault = vault
    app.state.provisioning = provisioning
    app.state.village_bus = village_bus
    app.state.event_bus = event_bus
    app.state.launcher = launcher
    app.state.helper_runner = js_runner
    app.state.graph_minion = graph_minion
    return app
