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
from alberto.hub.mesh import MeshHub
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
    hub = MeshHub(
        cfg,
        http_client=http_client,
        on_event=lambda ev_type, data: village_bus.publish(ev_type, data),  # type: ignore[arg-type]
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

    async def _boot_active_workers() -> None:
        if launcher is None:
            return
        rows = await list_agents(cfg)

        async def _boot_one(row: dict[str, object]) -> None:
            if row.get("lifecycle_status") != "active" or row.get("category") == "minion":
                return
            aid = str(row["id"])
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

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        await migrate_control_databases(cfg)
        await migrate_memory_ops(cfg)
        await seed_default_control_records(cfg)
        await seed_builtin_browser_agent(cfg)
        await seed_builtin_helpers(cfg)
        await seed_builtin_minions(cfg)
        boot_task: asyncio.Task[None] | None = None
        if launcher is not None:
            boot_task = asyncio.create_task(_boot_active_workers())
        try:
            yield
        finally:
            if boot_task is not None and not boot_task.done():
                boot_task.cancel()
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
        )
    )
    app.include_router(
        create_village_ws_router(settings=cfg, auth=auth, hub=hub, bus=village_bus)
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
        )
    )

    # Expose services on app.state for tests & runtime inspection
    app.state.settings = cfg
    app.state.auth = auth
    app.state.hub = hub
    app.state.vault = vault
    app.state.provisioning = provisioning
    app.state.village_bus = village_bus
    app.state.launcher = launcher
    app.state.helper_runner = js_runner
    app.state.graph_minion = graph_minion
    return app
