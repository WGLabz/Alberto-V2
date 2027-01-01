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


class TokenBudgetConfig(BaseModel):
    """Per-endpoint context, compaction, MCP tool, and timeout budgets.

    Defaults match the tiny 8K local oMLX profile so small models stay fast & safe.
    """

    context_window: int | None = Field(default=None, ge=1024, le=2_000_000)
    compact_ratio: float = Field(default=0.75, ge=0.3, le=0.95)
    max_summary_chars: int = Field(default=1800, ge=300, le=20_000)
    prior_tool_max_chars: int = Field(default=400, ge=100, le=16_000)
    max_tool_result_chars: int = Field(default=6_000, ge=1000, le=120_000)
    tool_preview_chars: int = Field(default=2_800, ge=500, le=40_000)
    deferred_tool_threshold: int = Field(default=16, ge=2, le=200)
    deferred_schema_bytes: int = Field(default=16_000, ge=2000, le=250_000)
    tool_desc_max_len: int = Field(default=220, ge=40, le=1200)
    tool_timeout_sec: float = Field(default=30.0, ge=3.0, le=300.0)
    max_iterations_override: int | None = Field(default=None, ge=2, le=50)


def resolve_token_budget(model_params: dict[str, Any] | None) -> TokenBudgetConfig:
    """Safely parse `token_budget` from endpoint model_params / extra_config."""
    raw = (model_params or {}).get("token_budget")
    if isinstance(raw, dict):
        try:
            return TokenBudgetConfig.model_validate(raw)
        except Exception:  # noqa: BLE001
            return TokenBudgetConfig()
    return TokenBudgetConfig()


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
