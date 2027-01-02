"""Canonical ModelFactory for Alberto v2 bot workers (all 5 provider_types)."""

from __future__ import annotations

import importlib
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, cast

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


_ENABLE_THINKING_VAR: ContextVar[bool] = ContextVar("alberto_enable_thinking", default=True)
_ENABLE_SUBAGENT_THINKING_VAR: ContextVar[bool] = ContextVar(
    "alberto_enable_subagent_thinking", default=False
)
_VOICE_MODE_VAR: ContextVar[bool] = ContextVar("alberto_voice_mode", default=False)

VOICE_MODE_INSTRUCTION = (
    "[Voice conversation mode: Reply naturally as if speaking aloud to the user. "
    "Use 1 to 3 concise, conversational sentences with contractions. "
    "Never use Markdown, bullet lists, tables, URLs, backticks, code blocks, or raw IDs.]"
)


def is_thinking_enabled() -> bool:
    """Return whether extended thinking is enabled for the current async turn."""
    return bool(_ENABLE_THINKING_VAR.get())


def is_subagent_thinking_enabled() -> bool:
    """Return whether extended thinking is enabled for delegated specialist turns."""
    return bool(_ENABLE_SUBAGENT_THINKING_VAR.get())


def is_voice_mode_enabled() -> bool:
    """Return whether the active turn should reply in concise, spoken conversational style."""
    return bool(_VOICE_MODE_VAR.get())


@contextmanager
def voice_mode_context(enabled: bool) -> Iterator[None]:
    """Scope `voice_mode` for the duration of a worker turn."""
    token = _VOICE_MODE_VAR.set(bool(enabled))
    try:
        yield
    finally:
        _VOICE_MODE_VAR.reset(token)


@contextmanager
def enable_thinking_context(enabled: bool) -> Iterator[None]:
    """Scope `enable_thinking` for the duration of a worker turn."""
    token = _ENABLE_THINKING_VAR.set(bool(enabled))
    try:
        yield
    finally:
        _ENABLE_THINKING_VAR.reset(token)


@contextmanager
def subagent_thinking_context(enabled: bool) -> Iterator[None]:
    """Scope `enable_subagent_thinking` for specialist delegations during a master turn."""
    token = _ENABLE_SUBAGENT_THINKING_VAR.set(bool(enabled))
    try:
        yield
    finally:
        _ENABLE_SUBAGENT_THINKING_VAR.reset(token)


class _ThinkingAwareChatOpenAI(ChatOpenAI):
    """ChatOpenAI subclass injecting chat_template_kwargs.enable_thinking per turn."""

    def _get_request_payload(
        self,
        input_: Any,
        *,
        stop: list[str] | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        payload = super()._get_request_payload(input_, stop=stop, **kwargs)
        extra_body = dict(payload.get("extra_body") or {})
        ctk = dict(extra_body.get("chat_template_kwargs") or {})
        ctk["enable_thinking"] = bool(_ENABLE_THINKING_VAR.get())
        extra_body["chat_template_kwargs"] = ctk
        payload["extra_body"] = extra_body
        if _VOICE_MODE_VAR.get():
            msgs = list(payload.get("messages") or [])
            if msgs and isinstance(msgs[0], dict) and msgs[0].get("role") == "system":
                first = dict(msgs[0])
                first["content"] = f"{first.get('content', '')}\n\n{VOICE_MODE_INSTRUCTION}".strip()
                msgs[0] = first
            else:
                msgs.insert(0, {"role": "system", "content": VOICE_MODE_INSTRUCTION})
            payload["messages"] = msgs
        return payload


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
        # Plain float timeout is hashable and accepted by both httpx and httpx2 (openai SDK).
        timeout_sec = float(config.read_timeout_sec)

        if config.provider_type in ("openai_compatible", "openai"):
            kwargs: dict[str, Any] = {
                "model": config.model_name,
                "stream_usage": True,
                "timeout": timeout_sec,
                "max_retries": 2,
                **params,
            }
            if config.base_url:
                kwargs["base_url"] = config.base_url.rstrip("/")
            if api_key is not None:
                kwargs["api_key"] = api_key
            if config.provider_type == "openai_compatible":
                return _ThinkingAwareChatOpenAI(**kwargs)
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
