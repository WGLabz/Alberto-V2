"""First-class bi-temporal Memory Agent package (M1 + M2)."""

from alberto.agents.bots.memory.api import (
    CallerScopeToken,
    MemoryAccessDeniedError,
    MemoryAPI,
    SecretBlockedError,
    sign_memory_context,
    verify_memory_context,
)
from alberto.agents.bots.memory.embeddings import (
    EmbeddingProvider,
    LocalHashEmbeddingProvider,
    OmlxEmbeddingProvider,
)
from alberto.agents.bots.memory.graph import FactWriteResult, GraphRepository
from alberto.agents.bots.memory.markdown import (
    MarkdownDocument,
    MarkdownManager,
    OptimisticConcurrencyError,
    PathTraversalError,
    split_markdown_sections,
)
from alberto.agents.bots.memory.ops_db import (
    is_tombstoned,
    migrate_memory_ops,
    record_operation,
    write_tombstone,
)
from alberto.agents.bots.memory.retrieval import QueryIntent, RetrievalEngine
from alberto.agents.bots.memory.saga import DurableJobProcessor
from alberto.agents.bots.memory.scrubber import REDACTED_SECRET, ScrubResult, SecretScrubber
from alberto.agents.bots.memory.vector import VectorHit, VectorRepository

__all__ = [
    "REDACTED_SECRET",
    "CallerScopeToken",
    "DurableJobProcessor",
    "EmbeddingProvider",
    "FactWriteResult",
    "GraphRepository",
    "LocalHashEmbeddingProvider",
    "MarkdownDocument",
    "MarkdownManager",
    "MemoryAPI",
    "MemoryAccessDeniedError",
    "OmlxEmbeddingProvider",
    "OptimisticConcurrencyError",
    "PathTraversalError",
    "QueryIntent",
    "RetrievalEngine",
    "ScrubResult",
    "SecretBlockedError",
    "SecretScrubber",
    "VectorHit",
    "VectorRepository",
    "is_tombstoned",
    "migrate_memory_ops",
    "record_operation",
    "sign_memory_context",
    "split_markdown_sections",
    "verify_memory_context",
    "write_tombstone",
]
