"""Runtime adapters compiling WorkerBootBundle -> LangGraph CompiledStateGraph."""

from __future__ import annotations

import json
import re
import secrets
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
    ListActiveGoalsFn,
    ManageGoalsFn,
    build_master_graph,
)
from alberto.core.compaction_ctx import (
    DEFAULT_KEEP_RECENT,
    get_session_compaction_summary,
)
from alberto.models.domain.worker import WorkerBootBundle

_PRIOR_TOOL_MAX_CHARS = 400
_ACTIVE_TOOL_TOTAL_MAX_CHARS = 6_000


def compact_active_tool_messages(
    messages: Sequence[BaseMessage],
    *,
    max_active_tool_chars: int = _ACTIVE_TOOL_TOTAL_MAX_CHARS,
) -> list[BaseMessage]:
    """Keep active-turn ToolMessage total bounded by eliding older active-turn outputs first.

    Always leaves the newest ToolMessage intact so the model can act on its latest result,
    while preventing repeated `invoke_tool` / `read_tool_output` calls inside a single turn
    from accumulating past an 8K context window.
    """
    last_human_idx = -1
    for idx, msg in enumerate(messages):
        if isinstance(msg, HumanMessage):
            last_human_idx = idx

    tool_indices: list[tuple[int, int]] = []
    total_chars = 0
    for idx in range(last_human_idx + 1, len(messages)):
        msg = messages[idx]
        if isinstance(msg, ToolMessage):
            raw = msg.content if isinstance(msg.content, str) else str(msg.content)
            tool_indices.append((idx, len(raw)))
            total_chars += len(raw)

    if total_chars <= max_active_tool_chars or len(tool_indices) <= 1:
        return list(messages)

    out = list(messages)
    # Compact oldest active-turn ToolMessages first, always preserving the latest one.
    for idx, length in tool_indices[:-1]:
        if total_chars <= max_active_tool_chars:
            break
        msg = out[idx]
        if not isinstance(msg, ToolMessage) or length <= _PRIOR_TOOL_MAX_CHARS:
            continue
        tname = msg.name or "tool"
        placeholder = (
            f"[Earlier `{tname}` output omitted ({length:,} chars) "
            f"to stay within the context window budget]"
        )
        out[idx] = ToolMessage(
            content=placeholder,
            tool_call_id=msg.tool_call_id,
            name=msg.name,
            id=msg.id,
        )
        total_chars -= max(0, length - len(placeholder))
    return out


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


def _apply_compaction_to_request(
    request: ModelRequest[Any],
    *,
    max_prior_tool_chars: int = _PRIOR_TOOL_MAX_CHARS,
    max_active_tool_chars: int = _ACTIVE_TOOL_TOTAL_MAX_CHARS,
) -> ModelRequest[Any]:
    compacted = compact_prior_tool_messages(
        request.messages,
        max_prior_tool_chars=max_prior_tool_chars,
    )
    compacted = compact_active_tool_messages(
        compacted,
        max_active_tool_chars=max_active_tool_chars,
    )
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


_GEMMA_TOOL_CALL_RE = re.compile(
    r"<\|tool_call>call:([A-Za-z0-9_.-]+)\{(.*?)\}<tool_call\|>",
    re.DOTALL,
)
_GEMMA_ARG_RE = re.compile(
    r'([A-Za-z0-9_.-]+)\s*:\s*(?:<\|"\|>(.*?)<\|"\|>|"([^"]*)"|(true|false|null|-?\d+(?:\.\d+)?))',
    re.DOTALL,
)


def _parse_gemma_raw_tool_calls(text: str) -> tuple[list[dict[str, Any]], str]:
    """Recover Gemma 4 `<|tool_call>call:name{...}<tool_call|>` leaked into plain text."""
    calls: list[dict[str, Any]] = []
    for idx, m in enumerate(_GEMMA_TOOL_CALL_RE.finditer(text)):
        fn_name = m.group(1).strip()
        raw_body = m.group(2)
        args: dict[str, Any] = {}
        for am in _GEMMA_ARG_RE.finditer(raw_body):
            key = am.group(1)
            if am.group(2) is not None:
                args[key] = am.group(2)
            elif am.group(3) is not None:
                args[key] = am.group(3)
            else:
                lit = am.group(4)
                if lit == "true":
                    args[key] = True
                elif lit == "false":
                    args[key] = False
                elif lit == "null":
                    args[key] = None
                else:
                    args[key] = float(lit) if "." in lit else int(lit)
        calls.append(
            {
                "name": fn_name,
                "args": args,
                "id": f"gemma_tc_{secrets.token_hex(4)}_{idx}",
                "type": "tool_call",
            }
        )
    if not calls:
        return [], text
    cleaned = _GEMMA_TOOL_CALL_RE.sub("", text).strip()
    return calls, cleaned


def _normalize_invoke_tool_args(args: dict[str, Any]) -> dict[str, Any]:
    """Fold flattened top-level keys into `arguments` when model omits nesting on `invoke_tool`."""
    extra = {k: v for k, v in args.items() if k not in ("tool_name", "arguments")}
    if not extra:
        return args
    nested = dict(args.get("arguments") or {}) if isinstance(args.get("arguments"), dict) else {}
    nested.update(extra)
    return {
        "tool_name": args.get("tool_name", ""),
        "arguments": nested,
    }


def _extract_bound_tool_names(tools: Any) -> set[str]:
    names: set[str] = set()
    for t in tools or ():
        if isinstance(t, dict):
            fn = t.get("function") if isinstance(t.get("function"), dict) else {}
            n = str(t.get("name") or fn.get("name") or "")
        else:
            n = str(getattr(t, "name", "") or "")
        if n:
            names.add(n)
    return names


def _rewrite_deferred_tool_calls(
    request: ModelRequest[Any],
    response: ModelResponse[Any],
) -> ModelResponse[Any]:
    """Recover leaked Gemma `<|tool_call>` tags and route deferred MCP tools through `invoke_tool`."""
    bound_names = _extract_bound_tool_names(request.tools)
    new_result: list[BaseMessage] = []
    changed = False
    for msg in response.result:
        if not isinstance(msg, AIMessage):
            new_result.append(msg)
            continue

        tool_calls = list(msg.tool_calls or [])
        content = msg.content
        msg_changed = False

        if not tool_calls and isinstance(content, str) and "<|tool_call>" in content:
            recovered, cleaned = _parse_gemma_raw_tool_calls(content)
            if recovered:
                tool_calls = recovered
                content = cleaned
                msg_changed = True

        if tool_calls:
            rewritten = []
            for tc in tool_calls:
                name = str(tc.get("name") or "")
                raw_args = dict(tc.get("args") or {})
                if name == "invoke_tool":
                    norm = _normalize_invoke_tool_args(raw_args)
                    if norm != raw_args:
                        rewritten.append({**tc, "args": norm})
                        msg_changed = True
                    else:
                        rewritten.append(tc)
                elif "invoke_tool" in bound_names and name and name not in bound_names:
                    rewritten.append(
                        {
                            "name": "invoke_tool",
                            "args": {
                                "tool_name": name,
                                "arguments": raw_args,
                            },
                            "id": tc.get("id"),
                            "type": tc.get("type", "tool_call"),
                        }
                    )
                    msg_changed = True
                else:
                    rewritten.append(tc)
            tool_calls = rewritten

        if msg_changed:
            new_result.append(
                msg.model_copy(update={"content": content, "tool_calls": tool_calls})
            )
            changed = True
        else:
            new_result.append(msg)
    if not changed:
        return response
    return ModelResponse(result=new_result, structured_response=response.structured_response)


class _PriorToolCompactionMiddleware(AgentMiddleware[Any, Any]):
    """Middleware compacting oversized prior-turn ToolMessages & rolling conversation history."""

    def __init__(
        self,
        *,
        max_prior_tool_chars: int = _PRIOR_TOOL_MAX_CHARS,
        max_active_tool_chars: int = _ACTIVE_TOOL_TOTAL_MAX_CHARS,
    ) -> None:
        self._max_prior_tool_chars = max_prior_tool_chars
        self._max_active_tool_chars = max_active_tool_chars

    def wrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], ModelResponse[Any]],
    ) -> Any:
        req = _apply_compaction_to_request(
            request,
            max_prior_tool_chars=self._max_prior_tool_chars,
            max_active_tool_chars=self._max_active_tool_chars,
        )
        return _rewrite_deferred_tool_calls(req, handler(req))

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> Any:
        req = _apply_compaction_to_request(
            request,
            max_prior_tool_chars=self._max_prior_tool_chars,
            max_active_tool_chars=self._max_active_tool_chars,
        )
        return _rewrite_deferred_tool_calls(req, await handler(req))


def build_specialist_graph(
    *,
    model: BaseChatModel,
    tools: Sequence[BaseTool],
    system_prompt: str,
    checkpointer: Any = None,
    name: str | None = None,
    prior_tool_max_chars: int = _PRIOR_TOOL_MAX_CHARS,
    active_tool_max_chars: int = _ACTIVE_TOOL_TOTAL_MAX_CHARS,
) -> CompiledStateGraph[Any, Any, Any, Any]:
    """Compile a specialist bot graph via canonical langchain.agents.create_agent."""
    return create_agent(
        model=model,
        tools=list(tools),
        system_prompt=system_prompt or None,
        middleware=[
            _PriorToolCompactionMiddleware(
                max_prior_tool_chars=prior_tool_max_chars,
                max_active_tool_chars=active_tool_max_chars,
            )
        ],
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
    manage_goals: ManageGoalsFn | None = None,
    list_active_goals: ListActiveGoalsFn | None = None,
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
            manage_goals=manage_goals,
            list_active_goals=list_active_goals,
        )

    from alberto.models.domain.llm import resolve_token_budget

    budget = resolve_token_budget(bundle.model_spec.primary.model_params)
    return build_specialist_graph(
        model=model,
        tools=tools,
        system_prompt=bundle.system_prompt,
        checkpointer=checkpointer,
        name=bundle.agent_id,
        prior_tool_max_chars=budget.prior_tool_max_chars,
        active_tool_max_chars=budget.max_tool_result_chars,
    )
