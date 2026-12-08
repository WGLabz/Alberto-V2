"""Decoupled EmbeddingProvider: oMLX /v1/embeddings + local hash fallback (P1-M2-01)."""

from __future__ import annotations

import hashlib
import math
from abc import ABC, abstractmethod
from collections.abc import Sequence

import httpx


class EmbeddingProvider(ABC):
    """Canonical embedding provider interface for Memory Agent."""

    @property
    @abstractmethod
    def model_name(self) -> str: ...

    @property
    @abstractmethod
    def dimensions(self) -> int: ...

    @abstractmethod
    async def embed_texts(self, texts: Sequence[str]) -> list[list[float]]: ...


class LocalHashEmbeddingProvider(EmbeddingProvider):
    """Zero-dependency deterministic n-gram projection embeddings (offline / test fallback).

    ponytail: lightweight hashed trigram bag-of-words projection for offline/CI runs
    when remote oMLX /v1/embeddings or FastEmbed ONNX model is not loaded.
    """

    def __init__(self, *, dims: int = 128, name: str = "local-hash-128") -> None:
        self._dims = dims
        self._name = name

    @property
    def model_name(self) -> str:
        return self._name

    @property
    def dimensions(self) -> int:
        return self._dims

    def _embed_one(self, text: str) -> list[float]:
        vec = [0.0] * self._dims
        lower = f" {text.lower().strip()} "
        tokens = lower.split()
        grams = list(tokens) + [lower[i : i + 3] for i in range(max(len(lower) - 2, 0))]
        for gram in grams:
            digest = hashlib.blake2b(gram.encode("utf-8"), digest_size=8).digest()
            idx = int.from_bytes(digest[:4], "big") % self._dims
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[idx] += sign
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    async def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._embed_one(t) for t in texts]


class OmlxEmbeddingProvider(EmbeddingProvider):
    """Remote Mac mini oMLX /v1/embeddings client with automatic fallback if unreachable."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str = "BAAI/bge-m3",
        dimensions: int = 1024,
        fallback: EmbeddingProvider | None = None,
        timeout_sec: float = 15.0,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._model = model
        self._dims = dimensions
        self._fallback = fallback
        self._timeout_sec = timeout_sec

    @property
    def model_name(self) -> str:
        return self._model

    @property
    def dimensions(self) -> int:
        return self._dims

    @property
    def base_url(self) -> str:
        return self._base_url

    def configure(
        self,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        dimensions: int | None = None,
    ) -> None:
        """Update embedding endpoint/model/dimensions at runtime."""
        if base_url:
            self._base_url = base_url.rstrip("/")
        if api_key is not None:
            self._api_key = api_key
        if model:
            self._model = model
        if dimensions is not None:
            self._dims = int(dimensions)

    async def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        try:
            async with httpx.AsyncClient(timeout=self._timeout_sec) as cli:
                resp = await cli.post(
                    f"{self._base_url}/embeddings",
                    headers={"Authorization": f"Bearer {self._api_key}"},
                    json={"model": self._model, "input": list(texts)},
                )
                resp.raise_for_status()
                items = resp.json().get("data", [])
                return [list(map(float, it["embedding"])) for it in items]
        except httpx.HTTPError:
            if self._fallback is not None:
                return await self._fallback.embed_texts(texts)
            raise
