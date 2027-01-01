"""Pydantic v2 structured-output schemas for Graph Minion E-R extraction."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

PropertyValue = str | int | float | bool


class ExtractedEntity(BaseModel):
    """A single node in the Knowledge Graph along with its unary attributes."""

    id: str = Field(
        ...,
        min_length=1,
        max_length=64,
        description="Lowercase slug id; reuse existing entity id when referring to same entity",
    )
    canonical_name: str = Field(..., min_length=1, max_length=120, description="Display name")
    entity_type: str = Field(
        default="Concept",
        min_length=1,
        max_length=48,
        description="PascalCase entity type (Person, Place, Project, Device, Tool, Pet, etc.)",
    )
    summary: str = Field(default="", max_length=240)
    attributes: list[str] = Field(
        default_factory=list,
        description="Unary properties/specs belonging strictly to THIS entity (not relationships)",
    )
    properties: dict[str, PropertyValue] = Field(
        default_factory=dict,
        description="Typed scalar properties belonging strictly to THIS entity (snake_case keys)",
    )
    external_ids: dict[str, str] = Field(
        default_factory=dict,
        description="Stable external identifiers/aliases (e.g. email, phone, gcal_event, gh_user)",
    )


class ExtractedRelationship(BaseModel):
    """A directed binary edge connecting two distinct entities."""

    source_id: str = Field(..., min_length=1, max_length=64)
    predicate: str = Field(
        ...,
        min_length=1,
        max_length=64,
        description="UPPER_SNAKE_CASE relationship verb connecting source_id -> target_id",
    )
    target_id: str = Field(..., min_length=1, max_length=64)
    statement: str = Field(..., min_length=1, max_length=500)
    confidence: float = Field(default=0.9, ge=0.0, le=1.0)


class BehaviorFeedback(BaseModel):
    """Durable feedback about how an agent should behave (routed out of the Knowledge Graph)."""

    target_agent_id: str | None = Field(
        default=None,
        max_length=64,
        description="Target agent slug if specific (e.g. 'master', 'google-calendar-abc123')",
    )
    kind: Literal["correction", "preference", "workflow", "structural_gap"] = Field(
        default="correction",
        description="Category of behavior feedback",
    )
    title: str = Field(..., min_length=1, max_length=120, description="Short rule headline")
    summary: str = Field(
        ...,
        min_length=1,
        max_length=240,
        description="Concise durable instruction or structural gap description",
    )
    evidence_quote: str = Field(
        default="",
        max_length=240,
        description="Short verbatim snippet from the user message (no secrets)",
    )
    durability_note: str = Field(
        default="",
        max_length=200,
        description="Why this still matters on future unrelated tasks",
    )


class GraphExtractionBatch(BaseModel):
    """Structured E-R batch returned by graph-minion via json_schema output."""

    entities: list[ExtractedEntity] = Field(default_factory=list)
    relationships: list[ExtractedRelationship] = Field(default_factory=list)
    behavior_feedback: list[BehaviorFeedback] = Field(default_factory=list)
