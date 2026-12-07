"""Memory Phase M0-3 (P1-M0-03): Remote oMLX /v1/embeddings & ExtractionBatch Benchmark."""

from __future__ import annotations

import asyncio
import json
import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, Field

ROOT_DIR = Path(__file__).resolve().parents[2]


class ExtractedFactItem(BaseModel):
    subject: str
    predicate: str
    object_or_value: str
    statement: str
    confidence: float = Field(ge=0.0, le=1.0)


class ExtractionBatch(BaseModel):
    facts: list[ExtractedFactItem] = Field(default_factory=list)


@dataclass(frozen=True)
class OmlxMemoryPocResult:
    passed: bool
    base_url: str
    chat_model: str
    embedding_model: str
    embeddings_available: bool
    batch32_embed_sec: float | None
    embedding_dim: int | None
    extraction_sec: float
    extracted_fact_count: int


async def run_m0_3() -> OmlxMemoryPocResult:
    import httpx
    from langchain_core.messages import HumanMessage, SystemMessage
    from langchain_openai import ChatOpenAI

    load_dotenv(ROOT_DIR / ".env", override=False)
    base_url = os.environ.get("ALBERTO_DEFAULT_LLM_BASE_URL", "http://192.168.0.8:8000/v1").rstrip("/")
    api_key = os.environ.get("ALBERTO_DEFAULT_LLM_API_KEY", "apikey")
    chat_model = os.environ.get("ALBERTO_DEFAULT_LLM_MODEL", "gemma-4-12B-it-qat-4bit")
    embed_model = os.environ.get("ALBERTO_MEMORY_EMBEDDING_MODEL", "BAAI/bge-m3")

    # 1. Batch-32 /v1/embeddings benchmark (gracefully handles if embedding model isn't loaded yet)
    embeddings_ok = False
    batch_sec: float | None = None
    embed_dim: int | None = None
    sample_texts = [f"Memory fact #{i}: Alberto v2 uses LadybugDB and Chroma." for i in range(32)]
    t0 = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                f"{base_url}/embeddings",
                headers={"Authorization": f"Bearer {api_key}"},
                json={"model": embed_model, "input": sample_texts},
            )
            if resp.status_code == 200:
                data = resp.json().get("data", [])
                if len(data) == 32 and data[0].get("embedding"):
                    embeddings_ok = True
                    batch_sec = round(time.perf_counter() - t0, 3)
                    embed_dim = len(data[0]["embedding"])
    except httpx.HTTPError:
        embeddings_ok = False

    # 2. ExtractionBatch json_schema benchmark on live chat model
    llm = ChatOpenAI(
        model=chat_model,
        base_url=base_url,
        api_key=api_key,  # type: ignore[arg-type]
        temperature=0.0,
        timeout=60.0,
    )
    extractor = llm.with_structured_output(ExtractionBatch, method="json_schema")
    t1 = time.perf_counter()
    batch = await extractor.ainvoke(
        [
            SystemMessage(
                content=(
                    "Extract durable factual claims into ExtractionBatch. "
                    "Use uppercase predicates like USES_TECHNOLOGY, PREFERS, WORKS_ON."
                )
            ),
            HumanMessage(
                content=(
                    "We decided that Alberto v2 uses LadybugDB for its bi-temporal graph "
                    "and Bikash prefers dark mode in the Web Console."
                )
            ),
        ]
    )
    ext_sec = round(time.perf_counter() - t1, 3)
    if not isinstance(batch, ExtractionBatch):
        raise TypeError(f"Expected ExtractionBatch, got {type(batch).__name__}")

    passed = len(batch.facts) >= 2
    return OmlxMemoryPocResult(
        passed=passed,
        base_url=base_url,
        chat_model=chat_model,
        embedding_model=embed_model,
        embeddings_available=embeddings_ok,
        batch32_embed_sec=batch_sec,
        embedding_dim=embed_dim,
        extraction_sec=ext_sec,
        extracted_fact_count=len(batch.facts),
    )


def main() -> int:
    res = asyncio.run(run_m0_3())
    print(json.dumps(asdict(res), indent=2))
    return 0 if res.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
