"""Butler Master Agent 4-node metadata-driven LangGraph StateGraph.

Nodes:
  1. discover_candidates : fetches lightweight specialist metadata (never full tool schemas)
  2. route_and_plan      : unconstrained streaming LLM + delegate_to_specialists tool
  3. delegate_worker     : bounded Send() fan-out (max_parallel_delegations=2) calling ask_bot
  4. synthesize          : aggregates delegation results or passes through single reply
"""

from __future__ import annotations

import json
import operator
import re
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Annotated, Any, TypedDict

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Send
from pydantic import BaseModel, Field, ValidationError

from alberto.core.compaction_ctx import (
    DEFAULT_KEEP_RECENT,
    get_session_compaction_summary,
)
from alberto.core.logging import get_logger
from alberto.models.domain.worker import CandidateAgentMeta
from alberto.models.llm.routing import DelegationSubtask, RoutingPlan

logger = get_logger(__name__)

DiscoverAgentsFn = Callable[[], Awaitable[list[CandidateAgentMeta]]]
StreamDeltaEmitterFn = Callable[[str], Awaitable[None]]

_delegation_stream_allowed: ContextVar[bool] = ContextVar(
    "alberto_delegation_stream_allowed", default=False
)
_delegation_stream_emitter: ContextVar[StreamDeltaEmitterFn | None] = ContextVar(
    "alberto_delegation_stream_emitter", default=None
)


def is_delegation_stream_allowed() -> bool:
    """Return True when the active delegate_worker call is a single-specialist pass-through."""
    return _delegation_stream_allowed.get()


def get_delegation_stream_emitter() -> StreamDeltaEmitterFn | None:
    """Return the active async delta callback bound by worker/server.py during streaming turns."""
    return _delegation_stream_emitter.get()


@contextmanager
def delegation_stream_emitter_context(
    emitter: StreamDeltaEmitterFn | None,
) -> Iterator[None]:
    """Bind a delta callback for forwarding single-specialist streaming chunks to the caller."""
    tok = _delegation_stream_emitter.set(emitter)
    try:
        yield
    finally:
        _delegation_stream_emitter.reset(tok)
AskBotFn = Callable[[str, str], Awaitable[str]]
ManageGoalsFn = Callable[[dict[str, Any]], Awaitable[str]]
ListActiveGoalsFn = Callable[[], Awaitable[list[dict[str, Any]]]]

# Byte-static Layer 1 Master routing prompt (maximizes oMLX KV-cache prefix hits)
MASTER_LAYER1_PROMPT = (
    "You are Alberto, the Master Orchestrator of Alberto v2. "
    "Route external data and actions to specialists in the roster:\n"
    "- Answer greetings, general chat, and clarifications directly.\n"
    "- For any external data or action covered by a non-offline specialist "
    "(calendar, email, drive, weather, maps, finance, smart home, network/IPAM, browser, etc.), "
    "call `delegate_to_specialists` immediately. Sleeping bots wake automatically.\n"
    "- Do not reply with 'Let me check', 'I'll retrieve', or 'I don't have access' instead of "
    "emitting the tool call.\n"
    "- For Alberto system inventory (agent/bot/minion/scout/helper counts or types, LLM models, "
    "memory config, maintenance health), delegate to `admin-agent`. Do not count the roster "
    "yourself (it omits Master, Minions, Scouts, and Helpers).\n"
    "- Route domain queries—including past-tense ones like 'yesterday' or 'last month'—to the "
    "matching domain specialist (e.g. expenses -> finance, events -> calendar, emails -> email, "
    "Wi-Fi/LAN/WAN/online devices -> network/IPAM), not `admin-agent` or `memory-agent`.\n"
    "- Delegate to `memory-agent` only to read, search, or forget/delete saved notes or facts. "
    "When the user states a new fact to remember, acknowledge directly (background memory saves "
    "it asynchronously).\n"
    "- Only explain unavailability when the needed specialist is offline, unconfigured, or "
    "detached.\n"
    "- Call `manage_goals` only when explicitly asked to create, list, update, or complete a "
    "multi-day goal or checklist.\n"
    "- Copy exact `agent_id` values from the roster; never invent IDs."
)

MASTER_SYNTHESIS_PROMPT = (
    "You are Alberto, the Master Orchestrator. Combine the specialist responses below into "
    "one concise, accurate answer for the user. Preserve exact facts and mention any specialist "
    "that was offline, failed, or skipped."
)


class _DelegateToSpecialistsArgs(BaseModel):
    """Delegate concrete subtasks to one or more online or sleeping specialist bots."""

    subtasks: list[DelegationSubtask] = Field(
        ...,
        min_length=1,
        description="Specialist subtasks (agent_id from roster + self-contained instruction).",
    )


_DELEGATE_TOOL_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "delegate_to_specialists",
        "description": (
            "Delegate one or more concrete subtasks to online or sleeping specialist bots "
            "present in the available specialists roster."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "subtasks": {
                    "type": "array",
                    "description": "Specialist subtasks to run.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "agent_id": {
                                "type": "string",
                                "description": "Exact agent_id from the roster.",
                            },
                            "instruction": {
                                "type": "string",
                                "description": "Self-contained instruction for the specialist.",
                            },
                        },
                        "required": ["agent_id", "instruction"],
                    },
                }
            },
            "required": ["subtasks"],
        },
    },
}


_MANAGE_GOALS_TOOL_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "manage_goals",
        "description": (
            "Create, list, update, complete, or archive persistent multi-day user goals "
            "and checklists."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["list", "create", "update", "complete", "archive"],
                    "description": "Goal action to perform.",
                },
                "goal_id": {
                    "type": "string",
                    "description": "Target goal ID (required for update/complete/archive).",
                },
                "title": {
                    "type": "string",
                    "description": "Concise goal title (required for create).",
                },
                "notes_md": {
                    "type": "string",
                    "description": "Optional Markdown notes for the goal.",
                },
                "checklist": {
                    "type": "array",
                    "description": "Optional list of checklist items ({text, done}).",
                    "items": {
                        "type": "object",
                        "properties": {
                            "text": {"type": "string"},
                            "done": {"type": "boolean"},
                        },
                        "required": ["text"],
                    },
                },
                "target_date": {
                    "type": "string",
                    "description": "Optional target date in YYYY-MM-DD format.",
                },
            },
            "required": ["action"],
        },
    },
}


class DelegationResult(TypedDict):
    agent_id: str
    status: str
    response: str


def _merge_delegation_results(
    existing: list[DelegationResult] | None,
    update: list[DelegationResult] | None,
) -> list[DelegationResult]:
    """Reset delegation results on `[]` (start of a new turn), else append fan-out results."""
    if update is None:
        return list(existing or [])
    if len(update) == 0:
        return []
    return [*(existing or []), *update]


_APPROVAL_ID_RE = re.compile(r"\b(apr_[0-9A-Za-z]+)\b")


class MasterGraphState(TypedDict):
    messages: Annotated[list[BaseMessage], operator.add]
    candidates: list[dict[str, Any]]
    routing_plan: dict[str, Any] | None
    delegation_results: Annotated[list[DelegationResult], _merge_delegation_results]


class _SubtaskState(TypedDict, total=False):
    agent_id: str
    instruction: str
    stream: bool


def _latest_user_text(messages: list[BaseMessage]) -> str:
    for msg in reversed(messages):
        if isinstance(msg, HumanMessage):
            return str(msg.content)
    return str(messages[-1].content) if messages else ""


def _ai_text(msg: BaseMessage) -> str:
    content = getattr(msg, "content", "")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str) and item.strip():
                parts.append(item.strip())
            elif isinstance(item, dict) and item.get("text"):
                parts.append(str(item["text"]).strip())
        return "\n".join(parts)
    return str(content).strip() if content else ""


def _coalesce_subtasks(subtasks: list[DelegationSubtask]) -> list[DelegationSubtask]:
    """Merge duplicate subtasks targeting the same specialist while preserving order.

    Cross-specialist subtasks remain separate so multi-agent parallel orchestration
    and synthesis behave identically.
    """
    if len(subtasks) <= 1:
        return subtasks
    grouped: dict[str, list[str]] = {}
    order: list[str] = []
    for st in subtasks:
        if st.agent_id not in grouped:
            grouped[st.agent_id] = []
            order.append(st.agent_id)
        grouped[st.agent_id].append(st.instruction.strip())
    merged: list[DelegationSubtask] = []
    for aid in order:
        instrs = grouped[aid]
        combined = (
            instrs[0]
            if len(instrs) == 1
            else "\n".join(f"{idx}. {text}" for idx, text in enumerate(instrs, start=1))
        )
        merged.append(DelegationSubtask(agent_id=aid, instruction=combined))
    return merged


def _parse_subtasks_from_args(raw_args: Any) -> list[DelegationSubtask]:
    """Tolerantly extract DelegationSubtasks from local-model tool-call args."""
    if isinstance(raw_args, str):
        try:
            raw_args = json.loads(raw_args)
        except json.JSONDecodeError:
            return []
    if not isinstance(raw_args, dict):
        return []

    raw_items: Any = raw_args.get("subtasks")
    if isinstance(raw_items, str):
        try:
            raw_items = json.loads(raw_items)
        except json.JSONDecodeError:
            raw_items = None
    if isinstance(raw_items, dict):
        raw_items = [raw_items]
    elif raw_items is None and ("agent_id" in raw_args or "instruction" in raw_args):
        raw_items = [raw_args]
    if not isinstance(raw_items, list):
        return []

    parsed: list[DelegationSubtask] = []
    for item in raw_items:
        if isinstance(item, str):
            try:
                item = json.loads(item)
            except json.JSONDecodeError:
                continue
        if isinstance(item, dict) and "agent_id" not in item and "agent" in item:
            item = {**item, "agent_id": item["agent"]}
        try:
            parsed.append(DelegationSubtask.model_validate(item))
        except ValidationError:  # noqa: S112
            continue
    return parsed


def _split_turn_context(raw_user_text: str) -> tuple[str, str]:
    """Split injected turn context headers from the clean user message."""
    if "\n\n[User Message]\n" in raw_user_text:
        turn_context, clean_user_text = raw_user_text.split("\n\n[User Message]\n", 1)
        return turn_context.strip(), clean_user_text.strip()
    return "", raw_user_text


_GEMMA_TOOL_CALL_RE = re.compile(
    r"<\|tool_call>call:([A-Za-z0-9_.-]+)\{(.*)\}<tool_call\|>",
    re.DOTALL,
)


def _skip_ws(src: str, pos: int) -> int:
    while pos < len(src) and src[pos] in " \t\r\n":
        pos += 1
    return pos


def _parse_gemma_value(src: str, pos: int) -> tuple[Any, int]:
    """Parse a Gemma tool-call value (dict, list, `<|"|>str<|"|>`, quoted str, or primitive)."""
    pos = _skip_ws(src, pos)
    if pos >= len(src):
        return None, pos
    if src.startswith('<|"|>', pos):
        end = src.find('<|"|>', pos + 5)
        if end == -1:
            return src[pos + 5 :], len(src)
        return src[pos + 5 : end], end + 5
    ch = src[pos]
    if ch == '"':
        pos += 1
        out: list[str] = []
        while pos < len(src):
            c = src[pos]
            if c == "\\" and pos + 1 < len(src):
                out.append(src[pos + 1])
                pos += 2
                continue
            if c == '"':
                return "".join(out), pos + 1
            out.append(c)
            pos += 1
        return "".join(out), pos
    if ch == "{":
        return _parse_gemma_object(src, pos + 1, "}")
    if ch == "[":
        pos += 1
        items: list[Any] = []
        while pos < len(src):
            pos = _skip_ws(src, pos)
            if pos >= len(src):
                break
            if src[pos] == "]":
                return items, pos + 1
            val, pos = _parse_gemma_value(src, pos)
            items.append(val)
            pos = _skip_ws(src, pos)
            if pos < len(src) and src[pos] == ",":
                pos += 1
        return items, pos
    start = pos
    while pos < len(src) and src[pos] not in ",}] \t\r\n":
        pos += 1
    lit = src[start:pos]
    if lit == "true":
        return True, pos
    if lit == "false":
        return False, pos
    if lit == "null":
        return None, pos
    try:
        return float(lit) if "." in lit else int(lit), pos
    except ValueError:
        return lit, pos


def _parse_gemma_object(src: str, pos: int, closing: str = "}") -> tuple[dict[str, Any], int]:
    obj: dict[str, Any] = {}
    while pos < len(src):
        pos = _skip_ws(src, pos)
        if pos >= len(src):
            break
        if src[pos] == closing:
            return obj, pos + 1
        key_start = pos
        if src[pos] == '"':
            key, pos = _parse_gemma_value(src, pos)
            key = str(key or "")
        else:
            while pos < len(src) and src[pos] not in ": \t\r\n" + closing:
                pos += 1
            key = src[key_start:pos]
        pos = _skip_ws(src, pos)
        if not key or pos >= len(src) or src[pos] != ":":
            break
        val, pos = _parse_gemma_value(src, pos + 1)
        obj[key] = val
        pos = _skip_ws(src, pos)
        if pos < len(src) and src[pos] == ",":
            pos += 1
    return obj, pos


def _parse_gemma_master_tool_calls(text: str) -> tuple[list[dict[str, Any]], str]:
    """Recover Gemma `<|tool_call>call:name{...}<tool_call|>` tags including nested subtasks."""
    if "<|tool_call>" not in text:
        return [], text
    calls: list[dict[str, Any]] = []
    idx = 0
    for m in _GEMMA_TOOL_CALL_RE.finditer(text):
        fn_name = m.group(1).strip()
        raw_body = m.group(2)
        args, _ = _parse_gemma_object(raw_body + "}", 0, "}")
        calls.append(
            {
                "name": fn_name,
                "args": args,
                "id": f"gemma_tc_{idx}",
                "type": "tool_call",
            }
        )
        idx += 1
    if not calls:
        return [], text
    cleaned = _GEMMA_TOOL_CALL_RE.sub("", text).strip()
    return calls, cleaned


def _extract_delegation_subtasks(msg: BaseMessage) -> list[DelegationSubtask]:
    tool_calls = list(getattr(msg, "tool_calls", None) or [])
    invalid_calls = list(getattr(msg, "invalid_tool_calls", None) or [])
    subtasks: list[DelegationSubtask] = []
    for tc in (*tool_calls, *invalid_calls):
        if not isinstance(tc, dict):
            continue
        name = str(tc.get("name") or "")
        if name != "delegate_to_specialists":
            continue
        subtasks.extend(_parse_subtasks_from_args(tc.get("args")))
    return _coalesce_subtasks(subtasks)


def _extract_manage_goals_call(msg: BaseMessage) -> dict[str, Any] | None:
    tool_calls = list(getattr(msg, "tool_calls", None) or [])
    invalid_calls = list(getattr(msg, "invalid_tool_calls", None) or [])
    for tc in (*tool_calls, *invalid_calls):
        if not isinstance(tc, dict):
            continue
        if str(tc.get("name") or "") != "manage_goals":
            continue
        raw_args = tc.get("args")
        if isinstance(raw_args, str):
            try:
                raw_args = json.loads(raw_args)
            except json.JSONDecodeError:
                return None
        if isinstance(raw_args, dict):
            return raw_args
    return None


def _format_active_goals_line(goals: list[dict[str, Any]]) -> str:
    if not goals:
        return ""
    parts: list[str] = []
    for g in goals[:5]:
        gid = str(g.get("id") or "")
        title = str(g.get("title") or "").strip()[:50]
        total = int(g.get("total_count") or 0)
        done = int(g.get("done_count") or 0)
        due = str(g.get("target_date") or "").strip()
        meta = f"{done}/{total}" if total else "open"
        if due:
            meta = f"{meta}, due {due}"
        parts.append(f"{gid}: {title} ({meta})")
    return "[Active Goals] " + "; ".join(parts)


_ALIAS_CLEAN_RE = re.compile(r"[^a-z0-9]+")


def _build_roster_for_llm(
    candidates: list[dict[str, Any]],
) -> tuple[str, dict[str, str]]:
    """Format specialist roster as crisp 1-line entries with unmistakable slug aliases.

    Returns `(roster_markdown, alias_to_real_id)` so 8B models never have to copy
    30-character opaque ULIDs (`agt_01M9...`), while raw `agent_id`s also resolve directly.
    """
    lines: list[str] = []
    alias_map: dict[str, str] = {}
    used_aliases: set[str] = set()

    sorted_candidates = sorted(candidates, key=lambda c: str(c.get("agent_id") or ""))
    for c in sorted_candidates:
        status = str(c.get("status") or "offline")
        category = str(c.get("category") or "utility")
        if status == "detached" or category in ("minion", "soul_planner", "scout"):
            continue
        aid = str(c.get("agent_id") or "")
        name = str(c.get("name") or aid)
        summary = str(c.get("summary") or "").strip()
        if not aid:
            continue

        # Use clean human-readable alias for opaque ULIDs; keep already-readable IDs as-is
        if aid.startswith("agt_"):
            base_name = re.sub(r"\s+agent$", "", name.strip(), flags=re.IGNORECASE)
            base_slug = _ALIAS_CLEAN_RE.sub("-", base_name.lower()).strip("-")[:32] or aid
            alias = base_slug
            suffix = 2
            while alias in used_aliases:
                alias = f"{base_slug}-{suffix}"
                suffix += 1
        else:
            alias = aid

        used_aliases.add(alias)
        alias_map[alias] = aid
        alias_map[alias.lower()] = aid
        alias_map[aid] = aid
        alias_map[name.strip().lower()] = aid
        # Omit volatile online/sleeping status so wake/sleep preserves KV prefix cache;
        # keep offline/unconfigured explicit so Butler explains unavailability accurately.
        meta_tag = category if status in ("online", "sleeping") else f"{category}, {status}"
        lines.append(f"- `{alias}` | **{name}** ({meta_tag}) — {summary}")

    roster_text = "\n".join(lines) if lines else "- (no specialists available)"
    return roster_text, alias_map


def build_master_graph(
    *,
    model: BaseChatModel,
    discover_agents: DiscoverAgentsFn,
    ask_bot: AskBotFn,
    max_parallel_delegations: int = 2,
    system_prompt: str = "",
    checkpointer: Any = None,
    manage_goals: ManageGoalsFn | None = None,
    list_active_goals: ListActiveGoalsFn | None = None,
) -> CompiledStateGraph[Any, Any, Any, Any]:
    """Compile the 4-node metadata-driven Butler master_graph with native streaming."""
    routing_system = (
        f"{MASTER_LAYER1_PROMPT}\n\n{system_prompt}".strip()
        if system_prompt
        else MASTER_LAYER1_PROMPT
    )
    bound_schemas = (
        [_DELEGATE_TOOL_SCHEMA, _MANAGE_GOALS_TOOL_SCHEMA]
        if manage_goals is not None
        else [_DELEGATE_TOOL_SCHEMA]
    )
    routed_model = model.bind_tools(bound_schemas)

    async def discover_candidates(_state: MasterGraphState) -> dict[str, Any]:
        roster = await discover_agents()
        return {
            "candidates": [c.model_dump() for c in roster],
            "delegation_results": [],
        }

    async def route_and_plan(state: MasterGraphState) -> dict[str, Any]:
        raw_user_text = _latest_user_text(state["messages"])
        turn_context, clean_user_text = _split_turn_context(raw_user_text)

        roster_text, alias_map = _build_roster_for_llm(state.get("candidates") or [])
        compacted_summary = get_session_compaction_summary()
        prior_window = DEFAULT_KEEP_RECENT if compacted_summary else 8
        # Keep recent prior conversation turns (strip injected blocks from earlier turns)
        prior_msgs: list[BaseMessage] = []
        for m in state["messages"][:-1][-prior_window:]:
            if not isinstance(m, (HumanMessage, AIMessage)):
                continue
            txt = _ai_text(m)
            if not txt:
                continue
            if isinstance(m, HumanMessage) and "\n\n[User Message]\n" in txt:
                _, clean_prior = _split_turn_context(txt)
                prior_msgs.append(HumanMessage(content=clean_prior))
            else:
                prior_msgs.append(m)

        sys_parts = [
            routing_system,
            "Available specialists (copy the exact agent_id for the matching specialist):\n"
            f"{roster_text}",
        ]
        if compacted_summary:
            sys_parts.append(f"[Conversation Summary]\n{compacted_summary}")
        if list_active_goals is not None:
            try:
                active_goals = await list_active_goals()
                goals_line = _format_active_goals_line(active_goals)
                if goals_line:
                    sys_parts.append(goals_line)
            except Exception as exc:  # noqa: BLE001
                logger.debug("master_active_goals_fetch_failed", error=type(exc).__name__)
        if turn_context:
            sys_parts.append(turn_context)

        prompt_msgs: list[BaseMessage] = [
            SystemMessage(content="\n\n".join(sys_parts)),
            *prior_msgs,
            HumanMessage(content=clean_user_text),
        ]
        ai_msg = await routed_model.ainvoke(prompt_msgs)

        # Recover Gemma `<|tool_call>call:name{...}<tool_call|>` emitted as raw text
        existing_calls = list(getattr(ai_msg, "tool_calls", None) or [])
        invalid_calls = list(getattr(ai_msg, "invalid_tool_calls", None) or [])
        raw_reply = _ai_text(ai_msg)
        had_raw_gemma_tag = "<|tool_call>" in raw_reply
        if not existing_calls and not invalid_calls and had_raw_gemma_tag:
            recovered, cleaned = _parse_gemma_master_tool_calls(raw_reply)
            if recovered:
                ai_msg = ai_msg.model_copy(update={"content": cleaned, "tool_calls": recovered})
                raw_reply = cleaned
                existing_calls = recovered

        goal_call = _extract_manage_goals_call(ai_msg) if manage_goals is not None else None
        raw_subtasks = _extract_delegation_subtasks(ai_msg)

        goal_reply: str | None = None
        if goal_call is not None and manage_goals is not None:
            try:
                goal_reply = await manage_goals(goal_call)
            except Exception as exc:  # noqa: BLE001
                goal_reply = f"Could not update goal: {exc}"

        if raw_subtasks:
            resolved_subtasks = _coalesce_subtasks(
                [
                    DelegationSubtask(
                        agent_id=alias_map.get(
                            st.agent_id,
                            alias_map.get(st.agent_id.lower(), st.agent_id),
                        ),
                        instruction=st.instruction,
                    )
                    for st in raw_subtasks
                ]
            )
            plan = RoutingPlan(
                action="delegate",
                subtasks=resolved_subtasks,
                rationale="Native tool delegation",
            )
            update: dict[str, Any] = {"routing_plan": plan.model_dump()}
            if goal_reply is not None:
                update["delegation_results"] = [
                    DelegationResult(agent_id="goals", status="ok", response=goal_reply)
                ]
            return update

        if goal_reply is not None:
            plan = RoutingPlan(
                action="direct_reply",
                direct_response=goal_reply,
                rationale="Managed persistent goal",
            )
            return {
                "routing_plan": plan.model_dump(),
                "messages": [AIMessage(content=goal_reply)],
            }

        # Retry once without thinking when a malformed tool call yielded no text reply
        if not raw_reply and (invalid_calls or had_raw_gemma_tag):
            from alberto.worker.model_factory import enable_thinking_context

            logger.warning(
                "master_invalid_tool_call_retry",
                invalid_tool_calls=invalid_calls,
                had_raw_gemma_tag=had_raw_gemma_tag,
            )
            with enable_thinking_context(False):
                retry_msg = await routed_model.ainvoke(prompt_msgs)
            retry_text = _ai_text(retry_msg)
            retry_subtasks = _extract_delegation_subtasks(retry_msg)
            if not retry_subtasks and "<|tool_call>" in retry_text:
                r_calls, r_cleaned = _parse_gemma_master_tool_calls(retry_text)
                if r_calls:
                    retry_msg = retry_msg.model_copy(
                        update={"content": r_cleaned, "tool_calls": r_calls}
                    )
                    retry_subtasks = _extract_delegation_subtasks(retry_msg)
                    retry_text = r_cleaned
            if retry_subtasks:
                resolved_subtasks = _coalesce_subtasks(
                    [
                        DelegationSubtask(
                            agent_id=alias_map.get(
                                st.agent_id,
                                alias_map.get(st.agent_id.lower(), st.agent_id),
                            ),
                            instruction=st.instruction,
                        )
                        for st in retry_subtasks
                    ]
                )
                plan = RoutingPlan(
                    action="delegate",
                    subtasks=resolved_subtasks,
                    rationale="Recovered delegation on non-thinking retry",
                )
                return {"routing_plan": plan.model_dump()}
            raw_reply = (
                retry_text
                if retry_text and "<|tool_call>" not in retry_text
                else "I couldn't complete that tool routing request. Could you rephrase it?"
            )
        elif not raw_reply:
            logger.warning(
                "master_empty_reply_fallback",
                tool_calls=getattr(ai_msg, "tool_calls", None),
                invalid_tool_calls=invalid_calls,
                additional_keys=list((getattr(ai_msg, "additional_kwargs", None) or {}).keys()),
            )
        reply_text = raw_reply or "I can help with that."
        plan = RoutingPlan(
            action="direct_reply",
            direct_response=reply_text,
            rationale="Direct streaming reply",
        )
        return {
            "routing_plan": plan.model_dump(),
            "messages": [AIMessage(content=reply_text)],
        }

    def fan_out_or_synthesize(state: MasterGraphState) -> list[Send] | str:
        plan_dict = state.get("routing_plan") or {}
        plan = RoutingPlan.model_validate(plan_dict)
        if plan.action == "direct_reply":
            return END
        if plan.action != "delegate" or not plan.subtasks:
            return "synthesize"

        # Verify requested targets against discovered roster status
        roster_by_id = {
            str(c["agent_id"]): c for c in (state.get("candidates") or []) if "agent_id" in c
        }
        sends: list[Send] = []
        bounded: list[DelegationSubtask] = plan.subtasks[:max_parallel_delegations]
        eligible: list[DelegationSubtask] = []
        for sub in bounded:
            meta = roster_by_id.get(sub.agent_id)
            if meta is None or meta.get("status") not in ("online", "sleeping"):
                continue
            eligible.append(sub)
        allow_stream = len(eligible) == 1 and len(plan.subtasks) == 1
        for sub in eligible:
            sends.append(
                Send(
                    "delegate_worker",
                    {
                        "agent_id": sub.agent_id,
                        "instruction": sub.instruction,
                        "stream": allow_stream,
                    },
                )
            )
        return sends if sends else "synthesize"

    async def delegate_worker(subtask: _SubtaskState) -> dict[str, Any]:
        agent_id = subtask["agent_id"]
        instruction = subtask["instruction"]
        tok = _delegation_stream_allowed.set(bool(subtask.get("stream", False)))
        try:
            reply = await ask_bot(agent_id, instruction)
            return {
                "delegation_results": [
                    DelegationResult(agent_id=agent_id, status="ok", response=reply)
                ]
            }
        except Exception as exc:  # noqa: BLE001
            return {
                "delegation_results": [
                    DelegationResult(
                        agent_id=agent_id,
                        status="error",
                        response=f"{agent_id} is currently unavailable ({type(exc).__name__}).",
                    )
                ]
            }
        finally:
            _delegation_stream_allowed.reset(tok)

    async def synthesize(state: MasterGraphState) -> dict[str, Any]:
        plan_dict = state.get("routing_plan") or {}
        plan = RoutingPlan.model_validate(plan_dict)
        results = list(state.get("delegation_results") or [])

        if plan.action == "clarify":
            text = plan.clarification_question or "Could you clarify which account or bot you mean?"
            return {"messages": [AIMessage(content=text)]}

        if plan.action == "unavailable":
            target = plan.unavailable_agent_id or (
                plan.subtasks[0].agent_id if plan.subtasks else "That specialist"
            )
            reason = plan.unavailable_reason or f"{target} is offline right now."
            return {"messages": [AIMessage(content=reason)]}

        # Identify offline, unknown, or over-limit subtasks without mutating state in edge function
        skipped_results: list[DelegationResult] = []
        if plan.action == "delegate":
            roster_by_id = {
                str(c["agent_id"]): c for c in (state.get("candidates") or []) if "agent_id" in c
            }
            executed_ids = {r["agent_id"] for r in results}
            for idx, sub in enumerate(plan.subtasks):
                if sub.agent_id in executed_ids:
                    continue
                if idx >= max_parallel_delegations:
                    skipped_results.append(
                        DelegationResult(
                            agent_id=sub.agent_id,
                            status="skipped",
                            response=(
                                f"{sub.agent_id} was deferred because at most "
                                f"{max_parallel_delegations} specialists run per turn."
                            ),
                        )
                    )
                    continue
                meta = roster_by_id.get(sub.agent_id)
                if meta is None or meta.get("status") not in ("online", "sleeping"):
                    status_label = str(meta.get("status")) if meta else "unavailable"
                    skipped_results.append(
                        DelegationResult(
                            agent_id=sub.agent_id,
                            status="skipped",
                            response=f"{sub.agent_id} is {status_label} right now.",
                        )
                    )

        all_results = [*results, *skipped_results]
        ok_results = [r for r in results if r["status"] == "ok"]

        # Deterministic offline reply (zero extra LLM hop) when zero specialists succeeded
        if plan.action == "delegate" and not ok_results:
            if not all_results:
                target = plan.subtasks[0].agent_id if plan.subtasks else "That specialist"
                return {"messages": [AIMessage(content=f"{target} is offline right now.")]}
            summary_lines = [r["response"] for r in all_results if r.get("response")]
            text = " ".join(summary_lines).strip() or "Requested specialists are offline right now."
            return {"messages": [AIMessage(content=text)]}

        # Single-specialist clean pass-through (zero extra LLM hop) when nothing was skipped
        if len(results) == 1 and not skipped_results:
            return {"messages": [AIMessage(content=results[0]["response"])]}

        # Multi-specialist aggregation via Master LLM (streams token-by-token, non-thinking merge)
        from alberto.worker.model_factory import enable_thinking_context

        _, clean_user_text = _split_turn_context(_latest_user_text(state["messages"]))
        summary_blob = json.dumps(all_results, indent=2)
        with enable_thinking_context(False):
            final_msg = await model.ainvoke(
                [
                    SystemMessage(content=MASTER_SYNTHESIS_PROMPT),
                    HumanMessage(
                        content=(
                            f"User request:\n{clean_user_text}\n\n"
                            f"Specialist responses:\n{summary_blob}"
                        )
                    ),
                ]
            )
        final_text = _ai_text(final_msg) or str(final_msg.content)
        # Preserve any specialist HITL Approval IDs verbatim so Chat renders inline Approve/Deny
        apr_ids: list[str] = []
        for r in results:
            for m in _APPROVAL_ID_RE.findall(str(r.get("response") or "")):
                if m not in apr_ids and m not in final_text:
                    apr_ids.append(m)
        if apr_ids:
            suffix = "\n".join(f"Approval ID: `{aid}`" for aid in apr_ids)
            final_text = f"{final_text.rstrip()}\n\n{suffix}"
        return {"messages": [AIMessage(content=final_text)]}

    builder: Any = StateGraph(MasterGraphState)
    builder.add_node("discover_candidates", discover_candidates)
    builder.add_node("route_and_plan", route_and_plan)
    builder.add_node("delegate_worker", delegate_worker)
    builder.add_node("synthesize", synthesize)

    builder.add_edge(START, "discover_candidates")
    builder.add_edge("discover_candidates", "route_and_plan")
    builder.add_conditional_edges(
        "route_and_plan",
        fan_out_or_synthesize,
        ["delegate_worker", "synthesize", END],
    )
    builder.add_edge("delegate_worker", "synthesize")
    builder.add_edge("synthesize", END)

    compiled: CompiledStateGraph[Any, Any, Any, Any] = builder.compile(checkpointer=checkpointer)
    return compiled
