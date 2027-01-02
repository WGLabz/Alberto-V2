"""Pydantic v2 DTOs for shared /api/v1 core endpoints (Web Console & Flutter Mobile)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from alberto.models.domain.llm import LLMProviderType
from alberto.models.domain.mcp import MCPServerConfig


class ClientLocation(BaseModel):
    lat: float = Field(..., ge=-90.0, le=90.0)
    lon: float = Field(..., ge=-180.0, le=180.0)
    accuracy_m: float | None = Field(default=None, ge=0.0)


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1)
    session_id: str | None = None
    attachment_ids: list[str] = Field(default_factory=list)
    enable_thinking: bool = True
    enable_subagent_thinking: bool = False
    voice_mode: bool = False
    client_location: ClientLocation | None = None


class LLMEndpointCreate(BaseModel):
    id: str = Field(..., min_length=1, max_length=64)
    display_name: str = Field(..., min_length=1, max_length=120)
    provider_type: LLMProviderType = "openai_compatible"
    base_url: str | None = None
    default_model: str | None = None
    api_key: str | None = None
    is_default_master: bool = False
    is_default_specialist: bool = False
    extra_config: dict[str, Any] = Field(default_factory=dict)


class IntegrationCreateRequest(BaseModel):
    provider_id: str = Field(default="custom_mcp", min_length=1)
    display_label: str = Field(..., min_length=1, max_length=80)
    server_cfg: MCPServerConfig | None = None
    url_override: str | None = None
    config_values: dict[str, str] = Field(default_factory=dict)
    secrets: dict[str, str] = Field(default_factory=dict)
    llm_endpoint_id: str | None = None
    model_name: str | None = None


class IntegrationPatchRequest(BaseModel):
    display_label: str | None = Field(default=None, min_length=1, max_length=80)
    url_override: str | None = None
    config_values: dict[str, str] | None = None
    secrets: dict[str, str] | None = None


class ScheduleCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)
    schedule_kind: Literal["once", "cron"]
    run_at: str | None = None
    delay_seconds: int | None = Field(default=None, ge=1, le=2_592_000)
    cron_expr: str | None = None
    timezone: str = "Asia/Kolkata"
    action_mode: Literal["deterministic_notify", "dispatch_agent"] = "deterministic_notify"
    target_agent_id: str | None = None
    prompt_or_message: str = Field(..., min_length=1)
    created_by: Literal["owner", "master"] = "owner"
    thinking_mode: Literal["fast", "butler", "deep"] = "fast"


class SchedulePatchRequest(BaseModel):
    title: str | None = None
    status: Literal["active", "paused", "completed", "cancelled"] | None = None
    cron_expr: str | None = None
    run_at: str | None = None
    delay_seconds: int | None = Field(default=None, ge=1, le=2_592_000)
    prompt_or_message: str | None = None
    thinking_mode: Literal["fast", "butler", "deep"] | None = None


class HelperCreateRequest(BaseModel):
    id: str = Field(..., pattern=r"^[a-z][a-z0-9_-]{1,62}$")
    name: str = Field(..., min_length=1, max_length=80)
    summary: str = Field(default="", max_length=240)
    code_source: str = Field(..., min_length=1, max_length=65536)
    input_schema: dict[str, Any] = Field(
        default_factory=lambda: {"type": "object", "properties": {}}
    )


class HelperUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    summary: str | None = Field(default=None, max_length=240)
    code_source: str | None = Field(default=None, min_length=1, max_length=65536)
    input_schema: dict[str, Any] | None = None


class HelperRunRequest(BaseModel):
    input: dict[str, Any] = Field(default_factory=dict)


class HelperRunResult(BaseModel):
    ok: bool
    helper_id: str
    output: Any = None
    duration_ms: float
    error: str | None = None
    timed_out: bool = False


class PushTestRequest(BaseModel):
    title: str = Field(default="Alberto v2", min_length=1, max_length=120)
    body: str = Field(..., min_length=1, max_length=1000)
    priority: Literal["low", "default", "high", "urgent"] = "default"
    tags: list[str] = Field(default_factory=list)


class SpeechSynthesisRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=4096)
    model: str | None = None
    voice: str | None = None
    response_format: Literal["mp3", "wav", "opus", "aac"] | None = None


class AudioConfigUpdateRequest(BaseModel):
    llm_endpoint_id: str | None = None
    base_url: str | None = None
    tts_model: str | None = None
    tts_voice: str | None = None
    tts_format: Literal["mp3", "wav", "opus", "aac"] | None = None
    stt_model: str | None = None
