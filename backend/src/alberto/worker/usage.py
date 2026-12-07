"""Per-bot usage ledger and async streaming callback recording TTFT, tok/s, tokens & cost."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any
from uuid import UUID

from langchain_core.callbacks import AsyncCallbackHandler
from langchain_core.outputs import ChatGeneration, LLMResult

from alberto.core.db import open_sqlite
from alberto.models.domain.llm import LLMProviderType, UsageRecord
from alberto.worker.model_factory import estimate_cost_usd


class UsageLedger:
    """Async repository writing and querying per-turn usage rows in a bot's sessions.db."""

    def __init__(self, sessions_db_path: Path) -> None:
        self._db_path = sessions_db_path

    async def record(self, entry: UsageRecord) -> int:
        """Insert a UsageRecord into usage_ledger and return its row id."""
        async with open_sqlite(self._db_path, secure_file=True) as conn:
            await conn.execute("BEGIN IMMEDIATE;")
            try:
                cur = await conn.execute(
                    """
                    INSERT INTO usage_ledger(
                        session_id,
                        message_id,
                        llm_endpoint_id,
                        model_name,
                        input_tokens,
                        output_tokens,
                        total_tokens,
                        ttft_ms,
                        tokens_per_sec,
                        duration_ms,
                        estimated_cost_usd
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        entry.session_id,
                        entry.message_id,
                        entry.llm_endpoint_id,
                        entry.model_name,
                        entry.input_tokens,
                        entry.output_tokens,
                        entry.total_tokens,
                        entry.ttft_ms,
                        entry.tokens_per_sec,
                        entry.duration_ms,
                        entry.estimated_cost_usd,
                    ),
                )
                row_id = int(cur.lastrowid or 0)
                await conn.execute("COMMIT;")
                return row_id
            except Exception:
                if conn.in_transaction:
                    await conn.execute("ROLLBACK;")
                raise

    async def list_for_session(self, session_id: str) -> list[UsageRecord]:
        """Return all usage_ledger entries for a session ordered newest-first."""
        async with open_sqlite(self._db_path, secure_file=True) as conn:
            async with conn.execute(
                """
                SELECT session_id, message_id, llm_endpoint_id, model_name,
                       input_tokens, output_tokens, total_tokens,
                       ttft_ms, tokens_per_sec, duration_ms, estimated_cost_usd
                FROM usage_ledger
                WHERE session_id = ?
                ORDER BY id DESC
                """,
                (session_id,),
            ) as cur:
                rows = await cur.fetchall()
        return [UsageRecord(**dict(row)) for row in rows]


class AsyncUsageCallback(AsyncCallbackHandler):
    """Captures TTFT, tok/s, token usage, and estimated cost per LLM call into UsageLedger."""

    def __init__(
        self,
        *,
        ledger: UsageLedger,
        session_id: str,
        llm_endpoint_id: str,
        provider_type: LLMProviderType,
        model_name: str,
        message_id: str | None = None,
    ) -> None:
        self._ledger = ledger
        self._session_id = session_id
        self._llm_endpoint_id = llm_endpoint_id
        self._provider_type = provider_type
        self._model_name = model_name
        self._message_id = message_id
        self._start_times: dict[UUID, float] = {}
        self._first_token_times: dict[UUID, float] = {}
        self.last_record: UsageRecord | None = None

    async def on_chat_model_start(
        self,
        serialized: dict[str, Any],
        messages: list[list[Any]],
        *,
        run_id: UUID,
        **kwargs: Any,
    ) -> None:
        self._start_times[run_id] = time.perf_counter()

    async def on_llm_new_token(
        self,
        token: str | list[str | dict[str, Any]],
        *,
        chunk: Any = None,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        tags: list[str] | None = None,
        **kwargs: Any,
    ) -> None:
        if token and run_id not in self._first_token_times:
            self._first_token_times[run_id] = time.perf_counter()

    async def on_llm_end(
        self,
        response: LLMResult,
        *,
        run_id: UUID,
        **kwargs: Any,
    ) -> None:
        end_ts = time.perf_counter()
        start_ts = self._start_times.pop(run_id, end_ts)
        first_ts = self._first_token_times.pop(run_id, None)

        duration_sec = max(end_ts - start_ts, 0.0)
        duration_ms = int(round(duration_sec * 1000.0))
        ttft_ms = (
            int(round(max(first_ts - start_ts, 0.0) * 1000.0))
            if first_ts is not None
            else duration_ms
        )

        input_tokens, output_tokens, total_tokens = _extract_usage_tokens(response)
        tokens_per_sec = (
            round(output_tokens / duration_sec, 2)
            if output_tokens > 0 and duration_sec > 0.0
            else None
        )
        cost = estimate_cost_usd(
            self._provider_type,
            self._model_name,
            input_tokens,
            output_tokens,
        )

        entry = UsageRecord(
            session_id=self._session_id,
            message_id=self._message_id,
            llm_endpoint_id=self._llm_endpoint_id,
            model_name=self._model_name,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            ttft_ms=ttft_ms,
            tokens_per_sec=tokens_per_sec,
            duration_ms=duration_ms,
            estimated_cost_usd=cost,
        )
        self.last_record = entry
        await self._ledger.record(entry)


def _extract_usage_tokens(response: LLMResult) -> tuple[int, int, int]:
    """Extract (input_tokens, output_tokens, total_tokens) from LangChain LLMResult."""
    input_tokens = 0
    output_tokens = 0
    total_tokens = 0

    for gen_list in response.generations:
        for gen in gen_list:
            if isinstance(gen, ChatGeneration):
                usage = getattr(gen.message, "usage_metadata", None)
                if isinstance(usage, dict):
                    input_tokens += int(usage.get("input_tokens") or 0)
                    output_tokens += int(usage.get("output_tokens") or 0)
                    total_tokens += int(usage.get("total_tokens") or 0)

    if total_tokens == 0 and isinstance(response.llm_output, dict):
        token_usage = response.llm_output.get("token_usage") or {}
        if isinstance(token_usage, dict):
            input_tokens = int(token_usage.get("prompt_tokens") or input_tokens)
            output_tokens = int(token_usage.get("completion_tokens") or output_tokens)
            total_tokens = int(token_usage.get("total_tokens") or 0)

    if total_tokens == 0:
        total_tokens = input_tokens + output_tokens
    return input_tokens, output_tokens, total_tokens
