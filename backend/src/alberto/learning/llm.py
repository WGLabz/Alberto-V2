"""Shared LLM invoker for the self-learning loop (reuses `synthesis-minion` endpoint)."""

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import SecretStr

from alberto.core.config import Settings
from alberto.core.vault import CredentialVault
from alberto.models.domain.llm import LLMEndpointConfig
from alberto.stores.registry import (
    get_agent_runtime_config,
    get_llm_endpoint,
    list_llm_endpoints,
)
from alberto.worker.model_factory import ModelFactory

LLMInvoker = Callable[[str, str], Awaitable[str]]

_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)\s*```", re.IGNORECASE)


def parse_json_payload(raw: str) -> Any:
    """Best-effort JSON extraction from plain text or fenced Markdown blocks."""
    text = (raw or "").strip()
    if not text:
        return {}
    match = _FENCE_RE.search(text)
    if match:
        text = match.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # Try slicing from first { or [ to last matching bracket
        start_obj = text.find("{")
        start_arr = text.find("[")
        starts = [i for i in (start_obj, start_arr) if i >= 0]
        if not starts:
            return {}
        start = min(starts)
        end = max(text.rfind("}"), text.rfind("]"))
        if end > start:
            try:
                return json.loads(text[start : end + 1])
            except json.JSONDecodeError:
                return {}
        return {}


async def invoke_learning_llm(
    settings: Settings,
    system_prompt: str,
    user_prompt: str,
    *,
    agent_id: str = "synthesis-minion",
    llm_invoker: LLMInvoker | None = None,
) -> str:
    """Invoke the configured LLM (or injected test double) with low temperature."""
    if llm_invoker is not None:
        return await llm_invoker(system_prompt, user_prompt)

    reg_db = settings.control_db_path("registry")
    rt = await get_agent_runtime_config(reg_db, agent_id)
    ep_row: dict[str, Any] | None = None
    model_name: str | None = None
    if rt and rt.get("llm_endpoint_id"):
        ep_row = await get_llm_endpoint(str(rt["llm_endpoint_id"]), settings=settings)
        model_name = rt.get("model_name")
    if ep_row is None:
        eps = await list_llm_endpoints(settings)
        ep_row = next(
            (e for e in eps if e.get("enabled") and e.get("is_default_master")),
            next((e for e in eps if e.get("enabled")), None),
        )
    if ep_row is None:
        raise RuntimeError("No enabled LLM endpoint configured for learning loop")

    api_key: SecretStr | None = None
    try:
        vault = CredentialVault.from_settings(settings)
        secret_raw = await vault.get_secret("llm_provider", str(ep_row["id"]), "api_key")
        if secret_raw:
            api_key = SecretStr(secret_raw)
    except Exception:  # noqa: BLE001
        api_key = None
    if api_key is None and str(ep_row["id"]) == settings.default_llm_endpoint_id:
        api_key = settings.default_llm_api_key

    ep = LLMEndpointConfig(
        endpoint_id=str(ep_row["id"]),
        provider_type=str(ep_row["provider_type"]),  # type: ignore[arg-type]
        model_name=model_name or str(ep_row.get("default_model") or settings.default_llm_model),
        base_url=str(ep_row["base_url"]) if ep_row.get("base_url") else None,
        api_key=api_key,
        model_params={"temperature": 0.2},
    )
    model = ModelFactory.build_chat_model(ep)
    resp = await model.ainvoke(
        [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)]
    )
    return str(getattr(resp, "content", resp) or "")
