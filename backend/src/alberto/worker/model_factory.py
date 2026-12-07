"""Canonical ModelFactory for Alberto v2 bot workers (all 5 provider_types)."""

from __future__ import annotations

import importlib
from typing import Any, cast

import httpx
from langchain.chat_models import init_chat_model
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.runnables import Runnable
from langchain_openai import ChatOpenAI

from alberto.models.domain.llm import LLMEndpointConfig, LLMProviderType, ModelRuntimeSpec

# Optional provider package requirements (installed via `backend[cloud]`)
_OPTIONAL_PROVIDER_PACKAGES: dict[LLMProviderType, str] = {
    "anthropic": "langchain_anthropic",
    "google_genai": "langchain_google_genai",
    "ollama": "langchain_ollama",
}

# Static USD per 1M tokens (input, output). Local endpoints default to $0.00.
_CLOUD_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gpt-4o": (2.50, 10.00),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4.1": (2.00, 8.00),
    "gpt-4.1-mini": (0.40, 1.60),
    "claude-3-5-sonnet": (3.00, 15.00),
    "claude-sonnet-4": (3.00, 15.00),
    "claude-haiku-4": (0.80, 4.00),
    "gemini-2.5-pro": (1.25, 10.00),
    "gemini-2.5-flash": (0.15, 0.60),
}


class MissingProviderPackageError(ImportError):
    """Raised when a configured optional cloud provider extra is not installed."""


def estimate_cost_usd(
    provider_type: LLMProviderType,
    model_name: str,
    input_tokens: int,
    output_tokens: int,
) -> float:
    """Return estimated USD cost for a turn ($0.00 for local oMLX / Ollama endpoints)."""
    if provider_type in ("openai_compatible", "ollama"):
        return 0.0
    lower = model_name.lower()
    for prefix, (in_rate, out_rate) in sorted(
        _CLOUD_PRICING_PER_1M.items(), key=lambda kv: len(kv[0]), reverse=True
    ):
        if prefix in lower:
            cost = (input_tokens * in_rate + output_tokens * out_rate) / 1_000_000.0
            return round(cost, 8)
    return 0.0


def _ensure_provider_installed(provider_type: LLMProviderType) -> None:
    pkg = _OPTIONAL_PROVIDER_PACKAGES.get(provider_type)
    if pkg is None:
        return
    try:
        importlib.import_module(pkg)
    except ImportError as exc:
        raise MissingProviderPackageError(
            f"Provider '{provider_type}' requires optional package '{pkg}'. "
            "Install with: pip install -e backend[cloud]"
        ) from exc


class ModelFactory:
    """Constructs canonical LangChain chat models from resolved llm_endpoints configs."""

    @staticmethod
    def build_chat_model(config: LLMEndpointConfig) -> BaseChatModel:
        """Build a single BaseChatModel for any of the 5 supported provider types."""
        _ensure_provider_installed(config.provider_type)

        api_key = config.api_key.get_secret_value() if config.api_key is not None else None
        params: dict[str, Any] = dict(config.model_params)
        timeout = httpx.Timeout(
            connect=config.connect_timeout_sec,
            read=config.read_timeout_sec,
            write=config.read_timeout_sec,
            pool=config.connect_timeout_sec,
        )

        if config.provider_type in ("openai_compatible", "openai"):
            kwargs: dict[str, Any] = {
                "model": config.model_name,
                "stream_usage": True,
                "timeout": timeout,
                "max_retries": 0,  # retries handled explicitly by ModelFactory / LangGraph
                **params,
            }
            if config.base_url:
                kwargs["base_url"] = config.base_url.rstrip("/")
            if api_key is not None:
                kwargs["api_key"] = api_key
            return ChatOpenAI(**kwargs)

        init_kwargs: dict[str, Any] = {
            "model": config.model_name,
            "model_provider": config.provider_type,
            "timeout": config.read_timeout_sec,
            **params,
        }
        if config.base_url:
            init_kwargs["base_url"] = config.base_url.rstrip("/")
        if api_key is not None:
            init_kwargs["api_key"] = api_key
        return cast(BaseChatModel, init_chat_model(**init_kwargs))

    @classmethod
    def build_runnable(cls, spec: ModelRuntimeSpec) -> Runnable[Any, Any]:
        """Build primary chat model with exponential retry and optional fallback model."""
        primary: Runnable[Any, Any] = cls.build_chat_model(spec.primary)
        if spec.max_retries > 1:
            primary = primary.with_retry(
                stop_after_attempt=spec.max_retries,
                wait_exponential_jitter=True,
            )

        if spec.fallback is not None:
            fallback: Runnable[Any, Any] = cls.build_chat_model(spec.fallback)
            if spec.max_retries > 1:
                fallback = fallback.with_retry(
                    stop_after_attempt=spec.max_retries,
                    wait_exponential_jitter=True,
                )
            return primary.with_fallbacks([fallback])

        return primary
