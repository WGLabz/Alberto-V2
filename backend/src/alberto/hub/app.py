"""Unified Alberto v2 Mesh Hub FastAPI application (/api/v1 + /internal)."""

from __future__ import annotations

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
from alberto.api.internal.router import create_internal_router
from alberto.api.v1.auth import create_auth_router
from alberto.api.v1.core import create_core_v1_router
from alberto.api.v1.idempotency import IdempotencyMiddleware
from alberto.api.v1.memory import create_memory_v1_router
from alberto.api.v1.village_ws import VillageEventBus, create_village_ws_router
from alberto.core.config import Settings, get_settings
from alberto.core.db import migrate_control_databases, open_sqlite
from alberto.core.vault import CredentialVault
from alberto.hub.auth import AuthService
from alberto.hub.mesh import MeshHub
from alberto.launcher.supervisor import WorkerLauncher
from alberto.provisioning.service import ProvisioningService


async def seed_default_control_records(settings: Settings) -> None:
    """Ensure default oMLX llm_endpoints row and built-in master agent exist in registry.db."""
    reg_db = settings.control_db_path("registry")
    async with open_sqlite(reg_db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                """
                INSERT OR IGNORE INTO llm_endpoints(
                    id, display_name, provider_type, base_url, default_model,
                    is_default_master, is_default_specialist
                ) VALUES (?, 'Mac mini 16GB (oMLX)', ?, ?, ?, 1, 1)
                """,
                (
                    settings.default_llm_endpoint_id,
                    settings.default_llm_provider,
                    settings.default_llm_base_url,
                    settings.default_llm_model,
                ),
            )
            await conn.execute(
                """
                INSERT OR IGNORE INTO agents(
                    id, name, role, kind, builtin, lifecycle_status,
                    category, summary, trust_zone, allow_shell, allow_host_fs,
                    active_runtime_version
                ) VALUES (
                    'master', 'Butler Master', 'master', 'llm_agent', 1, 'active',
                    'orchestrator', 'Master orchestrator routing user requests to specialists.',
                    'orchestrator', 0, 0, 1
                )
                """
            )
            await conn.execute(
                """
                INSERT OR IGNORE INTO agent_runtime_configs(
                    agent_id, version, runtime_type, llm_endpoint_id, model_name
                ) VALUES ('master', 1, 'master_graph', ?, ?)
                """,
                (settings.default_llm_endpoint_id, settings.default_llm_model),
            )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


def create_hub_app(
    settings: Settings | None = None,
    *,
    launcher: WorkerLauncher | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> FastAPI:
    """Assemble the unified Alberto v2 Control Plane & Mesh Hub FastAPI app."""
    cfg = settings or get_settings()
    vault = CredentialVault.from_settings(cfg)
    auth = AuthService(cfg)
    hub = MeshHub(cfg, http_client=http_client)
    provisioning = ProvisioningService.from_settings(cfg)
    village_bus = VillageEventBus()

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

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        await migrate_control_databases(cfg)
        await migrate_memory_ops(cfg)
        await seed_default_control_records(cfg)
        await seed_builtin_browser_agent(cfg)
        try:
            yield
        finally:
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
    app.include_router(create_internal_router(hub))

    # Expose services on app.state for tests & runtime inspection
    app.state.settings = cfg
    app.state.auth = auth
    app.state.hub = hub
    app.state.vault = vault
    app.state.provisioning = provisioning
    app.state.village_bus = village_bus
    app.state.launcher = launcher
    return app
