"""Opt-in Deep Agents runtime adapter locked strictly to in-memory StateBackend (P1-04)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.tools import BaseTool
from langgraph.graph.state import CompiledStateGraph


def build_deep_agent_graph(
    *,
    model: BaseChatModel,
    tools: Sequence[BaseTool],
    system_prompt: str,
    requires_approval_tools: Sequence[str] = (),
    checkpointer: Any = None,
    name: str | None = None,
) -> CompiledStateGraph[Any, Any, Any, Any]:
    """Compile an opt-in deep_agent strictly locked to StateBackend (zero host disk)."""
    from deepagents import create_deep_agent
    from deepagents.backends import StateBackend

    interrupt_on: dict[str, Any] | None = (
        {t: True for t in requires_approval_tools} if requires_approval_tools else None
    )
    compiled: CompiledStateGraph[Any, Any, Any, Any] = create_deep_agent(
        model=model,
        tools=list(tools),
        system_prompt=system_prompt or None,
        subagents=[],  # subagents disabled by default
        backend=StateBackend(),  # strictly virtual in-memory state — zero host disk
        interrupt_on=interrupt_on,
        checkpointer=checkpointer,
        name=name,
    )
    return compiled
