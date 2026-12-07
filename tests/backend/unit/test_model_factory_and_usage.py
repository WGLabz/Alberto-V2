"""Unit tests for P0-09: canonical ModelFactory, pricing, retry/fallback, and UsageLedger."""

from __future__ import annotations

import asyncio
import importlib
from pathlib import Path
from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult
from langchain_core.runnables import RunnableLambda, RunnableWithFallbacks
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

from alberto.core import Settings, migrate_bot_sessions_db, open_sqlite
from alberto.models.domain.llm import LLMEndpointConfig, ModelRuntimeSpec
from alberto.worker import (
    AsyncUsageCallback,
    MissingProviderPackageError,
    ModelFactory,
    UsageLedger,
    estimate_cost_usd,
)


def test_model_factory_builds_openai_compatible_with_stream_usage() -> None:
    cfg = LLMEndpointConfig(
        endpoint_id="omlx-mini",
        provider_type="openai_compatible",
        model_name="gemma-4-12B-it-qat-4bit",
        base_url="http://192.168.0.8:8000/v1/",
        api_key=SecretStr("apikey"),
        model_params={"temperature": 0.1, "extra_body": {"enable_thinking": False}},
    )
    model = ModelFactory.build_chat_model(cfg)
    assert isinstance(model, ChatOpenAI)
    assert model.stream_usage is True
    assert model.model_name == "gemma-4-12B-it-qat-4bit"
    assert model.openai_api_base == "http://192.168.0.8:8000/v1"
    assert model.temperature == 0.1


def test_model_factory_missing_optional_provider_raises_clear_hint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real_import = importlib.import_module

    def _fake_import(name: str, package: str | None = None) -> object:
        if name == "langchain_anthropic":
            raise ImportError("not installed")
        return real_import(name, package)

    monkeypatch.setattr(importlib, "import_module", _fake_import)

    cfg = LLMEndpointConfig(
        endpoint_id="anthropic-cloud",
        provider_type="anthropic",
        model_name="claude-sonnet-4",
        api_key=SecretStr("sk-ant-test"),
    )
    with pytest.raises(MissingProviderPackageError, match="backend\\[cloud\\]"):
        ModelFactory.build_chat_model(cfg)


def test_model_factory_builds_retry_and_fallback_runnable() -> None:
    spec = ModelRuntimeSpec(
        primary=LLMEndpointConfig(
            endpoint_id="omlx-mini",
            provider_type="openai_compatible",
            model_name="gemma-4-12B-it-qat-4bit",
            base_url="http://192.168.0.8:8000/v1",
            api_key=SecretStr("apikey"),
        ),
        fallback=LLMEndpointConfig(
            endpoint_id="openai-cloud",
            provider_type="openai",
            model_name="gpt-4o-mini",
            api_key=SecretStr("sk-test"),
        ),
        max_retries=2,
    )
    runnable = ModelFactory.build_runnable(spec)
    assert isinstance(runnable, RunnableWithFallbacks)


async def test_fallback_runnable_recovers_from_primary_failure() -> None:
    attempts = {"primary": 0}

    def _failing_primary(_: str) -> str:
        attempts["primary"] += 1
        raise RuntimeError("oMLX unreachable")

    primary = RunnableLambda(_failing_primary).with_retry(stop_after_attempt=2)
    fallback = RunnableLambda(lambda x: f"fallback:{x}")
    chain = primary.with_fallbacks([fallback])

    result = await chain.ainvoke("ping")
    assert result == "fallback:ping"
    assert attempts["primary"] == 2


def test_estimate_cost_usd_local_vs_cloud() -> None:
    assert estimate_cost_usd("openai_compatible", "gemma-4-12B-it-qat-4bit", 10_000, 5_000) == 0.0
    assert estimate_cost_usd("ollama", "qwen3:8b", 10_000, 5_000) == 0.0
    cloud_cost = estimate_cost_usd("openai", "gpt-4o-mini", 1_000_000, 1_000_000)
    assert cloud_cost == pytest.approx(0.75)


async def test_usage_callback_records_ttft_tok_s_and_tokens_in_sessions_db(
    tmp_path: Path,
) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        backup_dir=tmp_path / "backups",
    )
    await migrate_bot_sessions_db("tasks-bot", settings)
    sessions_db = settings.bot_sessions_db_path("tasks-bot")

    async with open_sqlite(sessions_db, secure_file=True) as conn:
        await conn.execute("INSERT INTO sessions(id, title) VALUES ('sess_01', 'Tasks Chat')")

    ledger = UsageLedger(sessions_db)
    cb = AsyncUsageCallback(
        ledger=ledger,
        session_id="sess_01",
        llm_endpoint_id="omlx-mini",
        provider_type="openai_compatible",
        model_name="gemma-4-12B-it-qat-4bit",
    )

    run_id = uuid4()
    await cb.on_chat_model_start({}, [[]], run_id=run_id)
    await asyncio.sleep(0.02)
    await cb.on_llm_new_token("Hello", run_id=run_id)
    await asyncio.sleep(0.02)

    msg = AIMessage(
        content="Hello world",
        usage_metadata={"input_tokens": 42, "output_tokens": 18, "total_tokens": 60},
    )
    llm_result = LLMResult(generations=[[ChatGeneration(message=msg)]])
    await cb.on_llm_end(llm_result, run_id=run_id)

    rows = await ledger.list_for_session("sess_01")
    assert len(rows) == 1
    rec = rows[0]
    assert rec.llm_endpoint_id == "omlx-mini"
    assert rec.model_name == "gemma-4-12B-it-qat-4bit"
    assert rec.input_tokens == 42
    assert rec.output_tokens == 18
    assert rec.total_tokens == 60
    assert rec.ttft_ms is not None and rec.ttft_ms >= 10
    assert rec.duration_ms is not None and rec.duration_ms >= rec.ttft_ms
    assert rec.tokens_per_sec is not None and rec.tokens_per_sec > 0.0
    assert rec.estimated_cost_usd == 0.0
