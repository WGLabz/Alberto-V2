"""Runtime adapters compiling WorkerBootBundle -> LangGraph CompiledStateGraph."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Sequence
from typing import Any, cast

from langchain.agents import create_agent
from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool
from langgraph.graph.state import CompiledStateGraph

from alberto.agents.butler.master_graph import (
    AskBotFn,
    DiscoverAgentsFn,
    build_master_graph,
)
from alberto.core.compaction_ctx import (
    DEFAULT_KEEP_RECENT,
    get_session_compaction_summary,
)
from alberto.models.domain.worker import WorkerBootBundle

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


def detect_duplicate_active_tool_call(messages: Sequence[BaseMessage]) -> str | None:
    """Return the tool name if the active turn already repeated an identical (tool, args) call."""
    last_human_idx = -1
    for idx, msg in enumerate(messages):
        if isinstance(msg, HumanMessage):
            last_human_idx = idx
    active = messages[last_human_idx + 1 :] if last_human_idx >= 0 else messages
    seen: set[tuple[str, str]] = set()
    for msg in active:
        if not isinstance(msg, AIMessage):
            continue
        for tc in getattr(msg, "tool_calls", None) or []:
            if not isinstance(tc, dict):
                continue
            name = str(tc.get("name") or "").strip()
            if not name:
                continue
            args = tc.get("args") or {}
            canon_args = json.dumps(args, sort_keys=True, separators=(",", ":"), default=str)
            key = (name, canon_args)
            if key in seen:
                return name
            seen.add(key)
    return None


def _append_system_block(existing: SystemMessage | None, block: str) -> SystemMessage:
    if existing is not None:
        raw_sys = existing.content
        base_text = raw_sys if isinstance(raw_sys, str) else str(raw_sys)
        return SystemMessage(
            content=f"{base_text}\n\n{block}" if base_text.strip() else block
        )
    return SystemMessage(content=block)


def _apply_compaction_to_request(request: ModelRequest[Any]) -> ModelRequest[Any]:
    compacted = compact_prior_tool_messages(request.messages)
    summary = get_session_compaction_summary()
    sys_msg = request.system_message
    final_msgs = compacted

    if summary:
        final_msgs = trim_messages_with_summary(compacted, summary=summary)
        sys_msg = _append_system_block(sys_msg, f"[Conversation Summary]\n{summary}")

    repeated_tool = detect_duplicate_active_tool_call(final_msgs)
    if repeated_tool is not None:
        loop_note = (
            "[Loop Guard]\n"
            f"You already called `{repeated_tool}` with identical arguments and received its full "
            "result above. Do not retry the tool; answer the user directly from the result "
            "(if no items/events/records are listed, report that none were found)."
        )
        sys_msg = _append_system_block(sys_msg, loop_note)
        return request.override(
            messages=cast(Any, final_msgs),
            system_message=sys_msg,
            tools=[],
        )

    if sys_msg is not request.system_message:
        return request.override(messages=cast(Any, final_msgs), system_message=sys_msg)
    return request.override(messages=cast(Any, final_msgs))


def _rewrite_deferred_tool_calls(
    request: ModelRequest[Any],
    response: ModelResponse[Any],
) -> ModelResponse[Any]:
    """Route direct calls to deferred MCP tools through `invoke_tool` transparently."""
    bound_names = {getattr(t, "name", "") for t in (request.tools or ())}
    if "invoke_tool" not in bound_names:
        return response
    new_result: list[BaseMessage] = []
    changed = False
    for msg in response.result:
        if isinstance(msg, AIMessage) and msg.tool_calls:
            rewritten = []
            msg_changed = False
            for tc in msg.tool_calls:
                name = str(tc.get("name") or "")
                if name and name not in bound_names:
                    rewritten.append(
                        {
                            "name": "invoke_tool",
                            "args": {
                                "tool_name": name,
                                "arguments": dict(tc.get("args") or {}),
                            },
                            "id": tc.get("id"),
                            "type": tc.get("type", "tool_call"),
                        }
                    )
                    msg_changed = True
                else:
                    rewritten.append(tc)
            if msg_changed:
                new_result.append(msg.model_copy(update={"tool_calls": rewritten}))
                changed = True
                continue
        new_result.append(msg)
    if not changed:
        return response
    return ModelResponse(result=new_result, structured_response=response.structured_response)


class _PriorToolCompactionMiddleware(AgentMiddleware[Any, Any]):
    """Middleware compacting oversized prior-turn ToolMessages & rolling conversation history."""

    def wrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], ModelResponse[Any]],
    ) -> Any:
        req = _apply_compaction_to_request(request)
        return _rewrite_deferred_tool_calls(req, handler(req))

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> Any:
        req = _apply_compaction_to_request(request)
        return _rewrite_deferred_tool_calls(req, await handler(req))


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
