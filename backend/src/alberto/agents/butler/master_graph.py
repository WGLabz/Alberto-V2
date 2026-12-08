"""Butler Master Agent 4-node metadata-driven LangGraph StateGraph.

Nodes:
  1. discover_candidates : fetches lightweight specialist metadata (never full tool schemas)
  2. route_and_plan      : emits RoutingPlan via .with_structured_output(..., method='json_schema')
  3. delegate_worker     : bounded Send() fan-out (max_parallel_delegations=2) calling ask_bot
  4. synthesize          : aggregates delegation results or passes through single/direct reply
"""

from __future__ import annotations

import json
import operator
from collections.abc import Awaitable, Callable
from typing import Annotated, Any, TypedDict

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Send

from alberto.models.domain.worker import CandidateAgentMeta
from alberto.models.llm.routing import DelegationSubtask, RoutingPlan

DiscoverAgentsFn = Callable[[], Awaitable[list[CandidateAgentMeta]]]
AskBotFn = Callable[[str, str], Awaitable[str]]

# Byte-static Layer 1 Master routing prompt (maximizes oMLX KV-cache prefix hits)
MASTER_LAYER1_PROMPT = (
    "You are Butler, the Master Orchestrator of Alberto v2. "
    "You have ZERO direct external tools or credentials. "
    "Inspect ONLY the lightweight specialist roster provided to decide:\n"
    "- action='direct_reply': answer general questions yourself with direct_response.\n"
    "- action='delegate': delegate 1+ concrete subtasks to ONLINE or SLEEPING specialists "
    "(sleeping specialists wake automatically on demand).\n"
    "- action='clarify': ask a concise clarification_question when multiple accounts match.\n"
    "- action='unavailable': explain politely when the needed specialist is offline, "
    "unconfigured, or detached.\n"
    "Never invent agent_ids not present in the roster."
)

MASTER_SYNTHESIS_PROMPT = (
    "You are Butler, the Master Orchestrator. Combine the specialist responses below into "
    "one concise, accurate answer for the user. Preserve exact facts and note any specialist "
    "that was offline or failed."
)


class DelegationResult(TypedDict):
    agent_id: str
    status: str
    response: str


class MasterGraphState(TypedDict):
    messages: Annotated[list[BaseMessage], operator.add]
    candidates: list[dict[str, Any]]
    routing_plan: dict[str, Any] | None
    delegation_results: Annotated[list[DelegationResult], operator.add]


class _SubtaskState(TypedDict):
    agent_id: str
    instruction: str


def _latest_user_text(messages: list[BaseMessage]) -> str:
    for msg in reversed(messages):
        if isinstance(msg, HumanMessage):
            return str(msg.content)
    return str(messages[-1].content) if messages else ""


def build_master_graph(
    *,
    model: BaseChatModel,
    discover_agents: DiscoverAgentsFn,
    ask_bot: AskBotFn,
    max_parallel_delegations: int = 2,
    system_prompt: str = "",
    checkpointer: Any = None,
) -> CompiledStateGraph[Any, Any, Any, Any]:
    """Compile the 4-node metadata-driven Butler master_graph."""
    routing_system = (
        f"{MASTER_LAYER1_PROMPT}\n\n{system_prompt}".strip()
        if system_prompt
        else MASTER_LAYER1_PROMPT
    )
    structured_router = model.with_structured_output(RoutingPlan, method="json_schema")

    async def discover_candidates(_state: MasterGraphState) -> dict[str, Any]:
        roster = await discover_agents()
        return {"candidates": [c.model_dump() for c in roster]}

    async def route_and_plan(state: MasterGraphState) -> dict[str, Any]:
        user_text = _latest_user_text(state["messages"])
        roster_json = json.dumps(state.get("candidates") or [], sort_keys=True)
        plan_raw = await structured_router.ainvoke(
            [
                SystemMessage(content=routing_system),
                HumanMessage(
                    content=(
                        f"Available specialists (metadata only):\n{roster_json}\n\n"
                        f"User request:\n{user_text}"
                    )
                ),
            ]
        )
        if isinstance(plan_raw, RoutingPlan):
            plan = plan_raw
        elif isinstance(plan_raw, dict):
            plan = RoutingPlan.model_validate(plan_raw)
        else:
            plan = RoutingPlan(
                action="direct_reply",
                direct_response=str(plan_raw),
                rationale="Fallback direct reply",
            )
        return {"routing_plan": plan.model_dump()}

    def fan_out_or_synthesize(state: MasterGraphState) -> list[Send] | str:
        plan_dict = state.get("routing_plan") or {}
        plan = RoutingPlan.model_validate(plan_dict)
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

        if plan.action == "direct_reply":
            text = plan.direct_response or "I can help with that."
            return {"messages": [AIMessage(content=text)]}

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

        # Multi-specialist aggregation via Master LLM
        user_text = _latest_user_text(state["messages"])
        summary_blob = json.dumps(results, indent=2)
        final_msg = await model.ainvoke(
            [
                SystemMessage(content=MASTER_SYNTHESIS_PROMPT),
                HumanMessage(
                    content=(
                        f"User request:\n{user_text}\n\n"
                        f"Specialist responses:\n{summary_blob}"
                    )
                ),
            ]
        )
        return {"messages": [AIMessage(content=str(final_msg.content))]}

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
        ["delegate_worker", "synthesize"],
    )
    builder.add_edge("delegate_worker", "synthesize")
    builder.add_edge("synthesize", END)

    compiled: CompiledStateGraph[Any, Any, Any, Any] = builder.compile(checkpointer=checkpointer)
    return compiled
