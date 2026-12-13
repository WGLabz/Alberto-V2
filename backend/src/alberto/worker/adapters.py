"""Runtime adapters compiling WorkerBootBundle -> LangGraph CompiledStateGraph."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from typing import Any, cast

from langchain.agents import create_agent
from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool
from langgraph.graph.state import CompiledStateGraph

from alberto.agents.butler.master_graph import (
    AskBotFn,
    DiscoverAgentsFn,
    build_master_graph,
)
from alberto.models.domain.worker import WorkerBootBundle
from alberto.worker.compaction_ctx import (
    DEFAULT_KEEP_RECENT,
    get_session_compaction_summary,
)

_PRIOR_TOOL_MAX_CHARS = 400


def compact_prior_tool_messages(
    messages: Sequence[BaseMessage],
    *,
    max_prior_tool_chars: int = _PRIOR_TOOL_MAX_CHARS,
) -> list[BaseMessage]:
    """Elide oversized ToolMessage payloads from completed prior turns.

    Tool outputs from the active turn (after the latest HumanMessage) are kept 100% intact,
    while large JSON tool dumps from earlier turns are replaced with a compact placeholder so
    multi-turn sessions never bloat KV cache / context on 16 GB local oMLX.
    """
    last_human_idx = -1
    for idx, msg in enumerate(messages):
        if isinstance(msg, HumanMessage):
            last_human_idx = idx
    if last_human_idx <= 0:
        return list(messages)

    compacted: list[BaseMessage] = []
    for idx, msg in enumerate(messages):
        if idx < last_human_idx and isinstance(msg, ToolMessage):
            raw = msg.content if isinstance(msg.content, str) else str(msg.content)
            if len(raw) > max_prior_tool_chars:
                tname = msg.name or "tool"
                placeholder = (
                    f"[Prior turn `{tname}` output omitted ({len(raw):,} chars) — "
                    f"re-invoke `{tname}` if fresh data is needed]"
                )
                compacted.append(msg.model_copy(update={"content": placeholder}))
                continue
        compacted.append(msg)
    return compacted


def trim_messages_with_summary(
    messages: Sequence[BaseMessage],
    *,
    summary: str,
    keep_recent: int = DEFAULT_KEEP_RECENT,
) -> list[BaseMessage]:
    """When a rolling compaction summary is active, drop older prior turns safely.

    Always preserves the entire active turn (from the latest HumanMessage onward, including
    all in-flight tool calls and ToolMessages) plus up to `keep_recent` prior messages
    starting on a clean HumanMessage boundary so tool call/result pairs are never orphaned.
    """
    if not summary.strip() or len(messages) <= keep_recent:
        return list(messages)

    last_human_idx = -1
    for idx, msg in enumerate(messages):
        if isinstance(msg, HumanMessage):
            last_human_idx = idx
    if last_human_idx <= 0:
        return list(messages)

    prior = list(messages[:last_human_idx])
    active_turn = list(messages[last_human_idx:])
    if len(prior) <= keep_recent:
        return list(messages)

    start = max(0, len(prior) - keep_recent)
    # Advance to the next HumanMessage boundary so we never start mid-tool-sequence
    while start < len(prior) and not isinstance(prior[start], HumanMessage):
        start += 1
    return prior[start:] + active_turn


def _apply_compaction_to_request(request: ModelRequest[Any]) -> ModelRequest[Any]:
    compacted = compact_prior_tool_messages(request.messages)
    summary = get_session_compaction_summary()
    if not summary:
        return request.override(messages=cast(Any, compacted))
    trimmed = trim_messages_with_summary(compacted, summary=summary)
    existing_sys = request.system_message
    summary_block = f"[Conversation Summary]\n{summary}"
    if existing_sys is not None:
        raw_sys = existing_sys.content
        base_text = raw_sys if isinstance(raw_sys, str) else str(raw_sys)
        new_sys = SystemMessage(
            content=f"{base_text}\n\n{summary_block}" if base_text.strip() else summary_block
        )
    else:
        new_sys = SystemMessage(content=summary_block)
    return request.override(messages=cast(Any, trimmed), system_message=new_sys)


class _PriorToolCompactionMiddleware(AgentMiddleware[Any, Any]):
    """Middleware compacting oversized prior-turn ToolMessages & rolling conversation history."""

    def wrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], ModelResponse[Any]],
    ) -> Any:
        return handler(_apply_compaction_to_request(request))

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> Any:
        return await handler(_apply_compaction_to_request(request))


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
        middleware=[_PriorToolCompactionMiddleware()],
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
