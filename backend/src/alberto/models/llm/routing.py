"""LLM structured-output schemas (used with .with_structured_output(..., method='json_schema'))."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class DelegationSubtask(BaseModel):
    """Single specialist delegation instruction planned by Master."""

    agent_id: str = Field(..., description="Target specialist agent_id from the candidate roster.")
    instruction: str = Field(..., description="Self-contained task instruction for the specialist.")


class RoutingPlan(BaseModel):
    """Master 4-node graph routing decision emitted via json_schema structured output."""

    action: Literal["direct_reply", "delegate", "clarify", "unavailable"] = Field(
        ...,
        description=(
            "direct_reply: answer directly without delegation; "
            "delegate: invoke 1+ specialist subtasks; "
            "clarify: ask user to disambiguate (e.g. Personal vs Work account); "
            "unavailable: target specialist is offline, unconfigured, or detached."
        ),
    )
    subtasks: list[DelegationSubtask] = Field(
        default_factory=list,
        description="Specialist subtasks to run when action='delegate'.",
    )
    direct_response: str | None = Field(
        default=None,
        description="Final reply text when action='direct_reply'.",
    )
    clarification_question: str | None = Field(
        default=None,
        description="Concise question for the user when action='clarify'.",
    )
    unavailable_agent_id: str | None = Field(
        default=None,
        description="Agent ID when action='unavailable'.",
    )
    unavailable_reason: str | None = Field(
        default=None,
        description="User-facing explanation when action='unavailable'.",
    )
    rationale: str = Field(..., description="Short auditable routing rationale for activity_log.")
