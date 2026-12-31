"""API request DTOs for Memory Harvest & lock release endpoints."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class PatchRecipeRequest(BaseModel):
    enabled: bool | None = None
    interval_sec: int | None = Field(default=None, ge=300, le=86400)
    volatility: Literal["static", "slow", "fast"] | None = None
    wake_policy: Literal["wake", "skip_if_sleeping"] | None = None


class BulkToggleRecipesRequest(BaseModel):
    enabled: bool
    include_fast: bool = False


class TriggerHarvestRequest(BaseModel):
    dry_run: bool = False
    agent_id: str | None = None
    recipe_ids: list[str] | None = None


class PurgeHarvestDataRequest(BaseModel):
    agent_id: str = Field(..., min_length=1, max_length=128)


class RebuildHarvestRequest(BaseModel):
    agent_id: str | None = Field(default=None, max_length=128)


class ReleaseLockRequest(BaseModel):
    target_type: Literal["entity", "fact"]
    target_id: str = Field(..., min_length=1, max_length=128)
    field: str | None = Field(default=None, max_length=128)


class PatchHarvestSettingsRequest(BaseModel):
    enabled: bool | None = None
    paused_hours: str | None = None
    max_pages: int | None = Field(default=None, ge=1, le=20)
    run_timeout_sec: int | None = Field(default=None, ge=15, le=600)
    fail_disable_after: int | None = Field(default=None, ge=1, le=20)
