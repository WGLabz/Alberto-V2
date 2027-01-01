"""Pure Pydantic v2 request/response models for the self-learning loop."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

LearningSource = Literal["reflect", "ruminate", "meditate"]
LearningTargetKind = Literal[
    "bot_prompt",
    "bot_skills",
    "bot_soul",
    "person_personality",
    "structural_gap",
    "memory_prune",
]
LearningStatus = Literal["pending", "approved", "dismissed", "applied"]


class RuminateRequest(BaseModel):
    agent_id: str | None = Field(default=None, max_length=64)
    days: int = Field(default=30, ge=1, le=180)
    min_frequency: int = Field(default=2, ge=1, le=20)


class MeditateRequest(BaseModel):
    agent_id: str | None = Field(default=None, max_length=64)
    include_oob: bool = Field(default=False)
    min_evidence: int = Field(default=2, ge=1, le=20)


class ResolveProposalRequest(BaseModel):
    action: Literal["approve", "dismiss"]
    edited_content: str | None = Field(default=None, max_length=64000)


class PatchLearningSettingsRequest(BaseModel):
    enabled: bool | None = None
