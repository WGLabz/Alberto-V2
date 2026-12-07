"""Runtime adapters compiling WorkerBootBundle -> LangGraph CompiledStateGraph."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from langchain.agents import create_agent
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.tools import BaseTool
from langgraph.graph.state import CompiledStateGraph

from alberto.agents.butler.master_graph import (
    AskBotFn,
    DiscoverAgentsFn,
    build_master_graph,
)
from alberto.models.domain.worker import WorkerBootBundle


def build_specialist_graph(
    *,
    model: BaseChatModel,
    tools: Sequence[BaseTool],
    system_prompt: str,
    checkpointer: Any = None,
    name: str | None = None,
) -> CompiledStateGraph[Any, Any, Any, Any]:
    """Compile a specialist bot graph via canonical langchain.agents.create_agent."""
    return create_agent(
        model=model,
        tools=list(tools),
        system_prompt=system_prompt or None,
        checkpointer=checkpointer,
        name=name,
    )


def build_runtime_graph(
    *,
    bundle: WorkerBootBundle,
    model: BaseChatModel,
    tools: Sequence[BaseTool],
    checkpointer: Any = None,
    discover_agents: DiscoverAgentsFn | None = None,
    ask_bot: AskBotFn | None = None,
) -> CompiledStateGraph[Any, Any, Any, Any]:
    """Dispatch runtime_type ('master_graph' | 'langgraph_agent') to its compiled graph."""
    if bundle.runtime_type == "master_graph":
        if discover_agents is None or ask_bot is None:
            raise ValueError("master_graph requires discover_agents and ask_bot callables")
        return build_master_graph(
            model=model,
            discover_agents=discover_agents,
            ask_bot=ask_bot,
            max_parallel_delegations=bundle.max_parallel_delegations,
            system_prompt=bundle.system_prompt,
            checkpointer=checkpointer,
        )

    return build_specialist_graph(
        model=model,
        tools=tools,
        system_prompt=bundle.system_prompt,
        checkpointer=checkpointer,
        name=bundle.agent_id,
    )
