"""Opt-in Neural Reranker provider calling remote Mac mini oMLX POST /v1/rerank (BKL-02)."""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import httpx

from alberto.core.logging import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True)
class RerankScore:
    index: int
    relevance_score: float


def _normalize_score(raw: float) -> float:
    """Normalize reranker score into [0.0, 1.0] (sigmoid for unbounded logits)."""
    if 0.0 <= raw <= 1.0:
        return raw
    clamped = max(-20.0, min(20.0, raw))
    return 1.0 / (1.0 + math.exp(-clamped))


class RerankerProvider(ABC):
    """Canonical neural reranker interface for Memory Agent retrieval."""

    @property
    @abstractmethod
    def enabled(self) -> bool: ...

    @property
    @abstractmethod
    def model_name(self) -> str: ...

    @property
    @abstractmethod
    def top_k(self) -> int: ...

    @abstractmethod
    async def rerank(
        self,
        query: str,
        documents: Sequence[str],
        *,
        top_n: int | None = None,
    ) -> list[RerankScore] | None: ...


class OmlxRerankerProvider(RerankerProvider):
    """Remote Mac mini oMLX POST /v1/rerank client with graceful fallback to RRF."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str = "BAAI/bge-reranker-v2-m3",
        enabled: bool = False,
        top_k: int = 20,
        timeout_sec: float = 5.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._model = model
        self._enabled = enabled
        self._top_k = max(1, min(int(top_k), 50))
        self._timeout_sec = timeout_sec
        self._http_client = http_client

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def model_name(self) -> str:
        return self._model

    @property
    def base_url(self) -> str:
        return self._base_url

    @property
    def top_k(self) -> int:
        return self._top_k

    def config_summary(self) -> dict[str, Any]:
        return {
            "enabled": self._enabled,
            "base_url": self._base_url,
            "model_name": self._model,
            "top_k": self._top_k,
        }

    def configure(
        self,
        *,
        enabled: bool | None = None,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        top_k: int | None = None,
    ) -> None:
        """Update reranker toggle/endpoint/model/top_k at runtime."""
        if enabled is not None:
            self._enabled = bool(enabled)
        if base_url:
            self._base_url = base_url.rstrip("/")
        if api_key is not None:
            self._api_key = api_key
        if model:
            self._model = model
        if top_k is not None:
            self._top_k = max(1, min(int(top_k), 50))

    async def rerank(
        self,
        query: str,
        documents: Sequence[str],
        *,
        top_n: int | None = None,
    ) -> list[RerankScore] | None:
        if not documents:
            return []
        payload = {
            "model": self._model,
            "query": query,
            "documents": list(documents),
            "top_n": min(top_n or len(documents), len(documents)),
        }
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        try:
            if self._http_client is not None:
                resp = await self._http_client.post(
                    f"{self._base_url}/rerank",
                    headers=headers,
                    json=payload,
                    timeout=self._timeout_sec,
                )
            else:
                async with httpx.AsyncClient(timeout=self._timeout_sec) as cli:
                    resp = await cli.post(
                        f"{self._base_url}/rerank",
                        headers=headers,
                        json=payload,
                    )
            resp.raise_for_status()
            data = resp.json()
            raw_results = data.get("results")
            if not isinstance(raw_results, list):
                return None
            out: list[RerankScore] = []
            doc_count = len(documents)
            for item in raw_results:
                if not isinstance(item, dict):
                    continue
                idx = int(item.get("index", -1))
                if idx < 0 or idx >= doc_count:
                    continue
                raw_score = item.get("relevance_score", item.get("score"))
                if raw_score is None:
                    continue
                out.append(
                    RerankScore(
                        index=idx,
                        relevance_score=round(_normalize_score(float(raw_score)), 6),
                    )
                )
            return out if out else None
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            logger.warning("memory_rerank_fallback_rrf", model=self._model, error=str(exc))
            return None
