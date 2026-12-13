"""Hub-hosted Compaction Minion: non-chat, configurable-LLM conversation compactor."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import SecretStr

from alberto.core.bot_files import read_bot_prompt_files
from alberto.core.config import Settings
from alberto.core.logging import get_logger
from alberto.core.vault import CredentialVault
from alberto.models.domain.llm import LLMEndpointConfig, LLMProviderType
from alberto.stores.registry import fetch_agent_boot_records
from alberto.worker.compaction_ctx import (
    deterministic_fallback_summary as _deterministic_fallback_summary,
)
from alberto.worker.compaction_ctx import (
    estimate_text_tokens,
    estimate_transcript_tokens,
)
from alberto.worker.model_factory import ModelFactory, enable_thinking_context

logger = get_logger(__name__)

COMPACTION_MINION_ID = "compaction-minion"

_FALLBACK_SYSTEM_PROMPT = (
    "You are Compaction Minion, a non-chat conversation summarizer. "
    "Compress the prior summary and older chat turns into concise Markdown bullets "
    "preserving all dates, amounts, IDs, decisions, and open follow-ups."
)


class CompactionMinionService:
    """Hub-hosted Minion compressing older chat turns using its own configurable LLM & prompt.md."""

    def __init__(
        self,
        *,
        settings: Settings,
        vault: CredentialVault,
        on_event: Callable[[str, dict[str, Any]], Any] | None = None,
        summarizer_fn: Callable[[str, str], Awaitable[str]] | None = None,
    ) -> None:
        self._settings = settings
        self._vault = vault
        self._on_event = on_event
        self._summarizer_fn = summarizer_fn
        self._is_sleeping: bool = bool(settings.lazy_boot_specialists)
        self._last_used_at: float | None = None

    @property
    def is_sleeping(self) -> bool:
        return self._is_sleeping

    @property
    def status(self) -> str:
        return "sleeping" if self._is_sleeping else "online"

    def check_idle_sleep(self) -> bool:
        """Transition compaction-minion back to sleeping after configured idle timeout."""
        reap_sec = int(getattr(self._settings, "worker_idle_reap_sec", 0))
        if reap_sec <= 0 or self._is_sleeping or self._last_used_at is None:
            return False
        if (time.monotonic() - self._last_used_at) >= reap_sec:
            self._is_sleeping = True
            self._emit(
                "bot.status_changed",
                {"agent_id": COMPACTION_MINION_ID, "status": "sleeping"},
            )
            return True
        return False

    def _emit(self, event_type: str, data: dict[str, Any]) -> None:
        if self._on_event is not None:
            try:
                self._on_event(event_type, data)
            except Exception as exc:  # noqa: BLE001
                logger.debug("compaction_minion_emit_failed", error=type(exc).__name__)

    def _build_system_prompt(self) -> str:
        try:
            files = read_bot_prompt_files(COMPACTION_MINION_ID, settings=self._settings)
            parts = [
                str(files.get("prompt_md") or "").strip(),
                str(files.get("skills_md") or "").strip(),
            ]
            combined = "\n\n".join(p for p in parts if p)
            if combined:
                return combined
        except Exception as exc:  # noqa: BLE001
            logger.debug("compaction_minion_prompt_fallback", error=type(exc).__name__)
        return _FALLBACK_SYSTEM_PROMPT

    async def _resolve_llm_config(self) -> LLMEndpointConfig:
        reg_db = self._settings.control_db_path("registry")
        records = await fetch_agent_boot_records(
            reg_db, COMPACTION_MINION_ID, self._settings.default_llm_endpoint_id
        )
        if records is None:
            return LLMEndpointConfig(
                endpoint_id=self._settings.default_llm_endpoint_id,
                provider_type=self._settings.default_llm_provider,  # type: ignore[arg-type]
                model_name=self._settings.default_llm_model,
                base_url=self._settings.default_llm_base_url,
                api_key=self._settings.default_llm_api_key,
                read_timeout_sec=60.0,
            )

        rt = records["runtime"]
        ep_row = records["endpoint"]
        endpoint_id = str(records["endpoint_id"])
        if ep_row is not None:
            provider_type: LLMProviderType = ep_row["provider_type"]
            base_url: str | None = ep_row["base_url"]
            model_name = str(
                rt["model_name"] or ep_row["default_model"] or self._settings.default_llm_model
            )
        else:
            provider_type = "openai_compatible"
            base_url = self._settings.default_llm_base_url
            model_name = str(rt["model_name"] or self._settings.default_llm_model)

        api_key: SecretStr | None = self._settings.default_llm_api_key
        secret = await self._vault.get_secret("llm_provider", endpoint_id, "api_key")
        if secret:
            api_key = SecretStr(secret)

        return LLMEndpointConfig(
            endpoint_id=endpoint_id,
            provider_type=provider_type,
            model_name=model_name,
            base_url=base_url,
            api_key=api_key,
            read_timeout_sec=60.0,
        )

    async def _summarize(self, system_prompt: str, user_prompt: str) -> str:
        if self._summarizer_fn is not None:
            return await self._summarizer_fn(system_prompt, user_prompt)
        llm_cfg = await self._resolve_llm_config()
        model = ModelFactory.build_chat_model(llm_cfg)
        # Always run compaction with thinking OFF so it finishes in ~2-3s on local oMLX
        with enable_thinking_context(False):
            msg = await model.ainvoke(
                [
                    SystemMessage(content=system_prompt),
                    HumanMessage(content=user_prompt),
                ]
            )
        content = getattr(msg, "content", "")
        if isinstance(content, list):
            content = "\n".join(
                str(p.get("text", "")) if isinstance(p, dict) else str(p) for p in content
            )
        return str(content).strip()

    async def compact_turns(
        self,
        *,
        caller_agent_id: str,
        turns: Sequence[dict[str, str]],
        existing_summary: str = "",
        max_summary_chars: int = 1800,
    ) -> dict[str, Any]:
        """Compact older conversation turns + optional existing summary into a concise summary."""
        tokens_before = estimate_transcript_tokens(turns, existing_summary)
        if not turns:
            return {
                "summary": existing_summary.strip(),
                "tokens_before": tokens_before,
                "tokens_after": estimate_text_tokens(existing_summary),
                "saved_tokens": 0,
                "compacted_turns": 0,
                "used_fallback": False,
            }

        self._is_sleeping = False
        self._last_used_at = time.monotonic()
        self._emit("bot.status_changed", {"agent_id": COMPACTION_MINION_ID, "status": "working"})
        self._emit(
            "mesh.message_routed",
            {
                "from": caller_agent_id,
                "to": COMPACTION_MINION_ID,
                "phase": "sent",
                "summary": f"Compacting {len(turns)} chat turns",
            },
        )

        transcript_lines = [
            f"{str(t.get('role') or 'user').upper()}: {str(t.get('content') or '').strip()[:1200]}"
            for t in turns
            if str(t.get("content") or "").strip()
        ]
        user_sections: list[str] = []
        if existing_summary.strip():
            user_sections.append(f"[Previous Summary]\n{existing_summary.strip()}")
        user_sections.append("[Conversation Turns to Compact]\n" + "\n".join(transcript_lines))
        user_prompt = "\n\n".join(user_sections)

        used_fallback = False
        try:
            summary = await self._summarize(self._build_system_prompt(), user_prompt)
            if not summary:
                used_fallback = True
                summary = _deterministic_fallback_summary(
                    turns, existing_summary, max_chars=max_summary_chars
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "compaction_minion_fallback",
                caller=caller_agent_id,
                error=type(exc).__name__,
            )
            used_fallback = True
            summary = _deterministic_fallback_summary(
                turns, existing_summary, max_chars=max_summary_chars
            )
        finally:
            self._last_used_at = time.monotonic()
            self._emit("bot.status_changed", {"agent_id": COMPACTION_MINION_ID, "status": "online"})
            self._emit(
                "mesh.message_routed",
                {
                    "from": caller_agent_id,
                    "to": COMPACTION_MINION_ID,
                    "phase": "replied",
                    "active": False,
                },
            )

        summary = summary.strip()[:max_summary_chars]
        tokens_after = estimate_text_tokens(summary)
        return {
            "summary": summary,
            "tokens_before": tokens_before,
            "tokens_after": tokens_after,
            "saved_tokens": max(0, tokens_before - tokens_after),
            "compacted_turns": len(turns),
            "used_fallback": used_fallback,
        }
