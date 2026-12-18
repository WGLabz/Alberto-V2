"""Built-in OOB admin-agent registration for Alberto v2 system/infra introspection."""

from __future__ import annotations

from alberto.core.config import Settings
from alberto.stores.registry import register_agent

ADMIN_AGENT_ID = "admin-agent"


async def seed_builtin_admin_agent(settings: Settings | None = None) -> str:
    """Register OOB admin-agent in registry.db (read-only Hub control plane introspection)."""
    return await register_agent(
        agent_id=ADMIN_AGENT_ID,
        name="Admin Agent",
        role="specialist",
        builtin=True,
        category="system",
        tags=[
            "admin",
            "system",
            "infra",
            "agents",
            "bots",
            "minions",
            "scouts",
            "helpers",
            "tools",
            "llm",
            "models",
            "memory",
            "reranker",
            "config",
            "status",
        ],
        capabilities=[
            "get_system_inventory",
            "list_llm_endpoints",
            "get_memory_config",
        ],
        summary=(
            "Inspects Alberto system configuration and live inventory: Master, bots, minions, "
            "scouts, helpers/tools, LLM endpoints/models, memory reranker, and runtime status."
        ),
        trust_zone="trusted_local",
        runtime_type="langgraph_agent",
        allow_shell=False,
        allow_host_fs=False,
        settings=settings,
    )
