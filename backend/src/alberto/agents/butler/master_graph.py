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
from collections.abc import Awaitable, Callable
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
AskBotFn = Callable[[str, str], Awaitable[str]]
ManageGoalsFn = Callable[[dict[str, Any]], Awaitable[str]]
ListActiveGoalsFn = Callable[[], Awaitable[list[dict[str, Any]]]]

# Byte-static Layer 1 Master routing prompt (maximizes oMLX KV-cache prefix hits)
MASTER_LAYER1_PROMPT = (
    "You are Butler, the Master Orchestrator of Alberto v2. "
    "You delegate external data & actions to the specialists in the roster provided:\n"
    "- Answer general conversation, greetings, and follow-up clarifications directly.\n"
    "- Whenever the user asks for external data or actions covered by an available (non-offline) "
    "specialist in the roster (calendar, email, drive, weather, maps, finance/expenses, "
    "smart home, memory, browser, system inventory/admin, etc.), call `delegate_to_specialists` "
    "IMMEDIATELY — NEVER say 'I don't have access', 'Let me check', 'I'll retrieve', or 'Would "
    "you like me to look it up?' in plain text (emit the tool call directly; sleeping bots wake "
    "automatically).\n"
    "- Whenever the user asks about Alberto's own system inventory — how many agents, bots, "
    "minions, scouts, or helpers exist, their types/counts/status, LLM endpoints/models, or "
    "memory config — ALWAYS delegate to `admin-agent` instead of counting the roster above "
    "(the routing roster omits Master, Minions, Scouts, and Helpers). Do NOT use `admin-agent` "
    "for home network, Wi-Fi, LAN, or connected/online device counts.\n"
    "- Route domain queries — including past-tense queries like 'yesterday' or 'last month' — "
    "to the matching domain specialist (e.g. expenses/budgets/transactions/net worth -> "
    "finance specialist, meetings/events -> calendar specialist, emails -> email specialist, "
    "online/offline/connected devices or WAN/DNS/LAN status -> network/IPAM specialist), "
    "NOT `memory-agent`. Only delegate to `memory-agent` when the user asks to READ, SEARCH, "
    "or FORGET/DELETE saved notes, facts, or preferences — NEVER delegate to `memory-agent` "
    "just to save or remember new facts (acknowledge directly; background memory captures "
    "them asynchronously), and do not add `memory-agent` "
    "alongside a domain specialist unless asked.\n"
    "- Only explain unavailability if the needed specialist is offline, unconfigured, "
    "or detached.\n"
    "- Only call `manage_goals` when the user explicitly asks to create, review, update, "
    "or complete a multi-day goal/project checklist (never on ordinary Q&A).\n"
    "Never invent agent_ids not present in the roster."
)

MASTER_SYNTHESIS_PROMPT = (
    "You are Butler, the Master Orchestrator. Combine the specialist responses below into "
    "one concise, accurate answer for the user. Preserve exact facts and note any specialist "
    "that was offline or failed."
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


class _SubtaskState(TypedDict):
    agent_id: str
    instruction: str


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
        turn_context = ""
        clean_user_text = raw_user_text
        if "\n\n[User Message]\n" in raw_user_text:
            turn_context, clean_user_text = raw_user_text.split("\n\n[User Message]\n", 1)
            turn_context = turn_context.strip()
            clean_user_text = clean_user_text.strip()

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
                txt = txt.split("\n\n[User Message]\n", 1)[1].strip()
                prior_msgs.append(HumanMessage(content=txt))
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

        ai_msg = await routed_model.ainvoke(
            [
                SystemMessage(content="\n\n".join(sys_parts)),
                *prior_msgs,
                HumanMessage(content=clean_user_text),
            ]
        )

        goal_call = _extract_manage_goals_call(ai_msg) if manage_goals is not None else None
        if goal_call is not None and manage_goals is not None:
            try:
                goal_reply = await manage_goals(goal_call)
            except Exception as exc:  # noqa: BLE001
                goal_reply = f"Could not update goal: {exc}"
            plan = RoutingPlan(
                action="direct_reply",
                direct_response=goal_reply,
                rationale="Managed persistent goal",
            )
            return {
                "routing_plan": plan.model_dump(),
                "messages": [AIMessage(content=goal_reply)],
            }

        raw_subtasks = _extract_delegation_subtasks(ai_msg)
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
            return {"routing_plan": plan.model_dump()}

        raw_reply = _ai_text(ai_msg)
        if not raw_reply:
            logger.warning(
                "master_empty_reply_fallback",
                tool_calls=getattr(ai_msg, "tool_calls", None),
                invalid_tool_calls=getattr(ai_msg, "invalid_tool_calls", None),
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
        for sub in bounded:
            meta = roster_by_id.get(sub.agent_id)
            if meta is None or meta.get("status") not in ("online", "sleeping"):
                continue
            sends.append(
                Send(
                    "delegate_worker",
                    {"agent_id": sub.agent_id, "instruction": sub.instruction},
                )
            )
        return sends if sends else "synthesize"

    async def delegate_worker(subtask: _SubtaskState) -> dict[str, Any]:
        agent_id = subtask["agent_id"]
        instruction = subtask["instruction"]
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

    async def synthesize(state: MasterGraphState) -> dict[str, Any]:
        plan_dict = state.get("routing_plan") or {}
        plan = RoutingPlan.model_validate(plan_dict)
        results = state.get("delegation_results") or []

        if plan.action == "clarify":
            text = plan.clarification_question or "Could you clarify which account or bot you mean?"
            return {"messages": [AIMessage(content=text)]}

        if plan.action == "unavailable" or (plan.action == "delegate" and not results):
            target = plan.unavailable_agent_id or (
                plan.subtasks[0].agent_id if plan.subtasks else "That specialist"
            )
            reason = plan.unavailable_reason or f"{target} is offline right now."
            return {"messages": [AIMessage(content=reason)]}

        # Single-specialist clean pass-through (zero extra LLM hop)
        if len(results) == 1:
            return {"messages": [AIMessage(content=results[0]["response"])]}

        # Multi-specialist aggregation via Master LLM (streams token-by-token, non-thinking merge)
        from alberto.worker.model_factory import enable_thinking_context

        user_text = _latest_user_text(state["messages"])
        summary_blob = json.dumps(results, indent=2)
        with enable_thinking_context(False):
            final_msg = await model.ainvoke(
                [
                    SystemMessage(content=MASTER_SYNTHESIS_PROMPT),
                    HumanMessage(
                        content=(
                            f"User request:\n{user_text}\n\nSpecialist responses:\n{summary_blob}"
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
