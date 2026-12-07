"""Domain models for LLM endpoints, per-agent model resolution, and usage accounting."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, SecretStr

LLMProviderType = Literal[
    "openai_compatible",
    "openai",
    "anthropic",
    "google_genai",
    "ollama",
]


class LLMEndpointConfig(BaseModel):
    """Resolved LLM endpoint connection parameters for a single bot worker."""

    endpoint_id: str
    provider_type: LLMProviderType
    model_name: str
    base_url: str | None = None
    api_key: SecretStr | None = None
    model_params: dict[str, Any] = Field(default_factory=dict)
    connect_timeout_sec: float = Field(default=3.0, gt=0.0, le=60.0)
    read_timeout_sec: float = Field(default=120.0, ge=5.0, le=1800.0)


class ModelRuntimeSpec(BaseModel):
    """Primary + optional fallback model configuration for a single bot worker."""

    primary: LLMEndpointConfig
    fallback: LLMEndpointConfig | None = None
    max_retries: int = Field(default=3, ge=1, le=6)


class UsageRecord(BaseModel):
    """Single LLM turn usage, latency, and estimated cost entry for sessions.db."""

    session_id: str
    message_id: str | None = None
    llm_endpoint_id: str
    model_name: str
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)
    ttft_ms: int | None = Field(default=None, ge=0)
    tokens_per_sec: float | None = Field(default=None, ge=0.0)
    duration_ms: int | None = Field(default=None, ge=0)
    estimated_cost_usd: float = Field(default=0.0, ge=0.0)
