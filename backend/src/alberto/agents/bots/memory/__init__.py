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
from alberto.agents.bots.memory.reranker import (
    OmlxRerankerProvider,
    RerankerProvider,
    RerankScore,
)
from alberto.agents.bots.memory.retrieval import QueryIntent, RetrievalEngine
from alberto.agents.bots.memory.saga import DurableJobProcessor
from alberto.agents.bots.memory.scopes import (
    ADULT_SHARED_SCOPE,
    DEFAULT_OWNER_SCOPES,
    OWNER_ALIASES,
    canonical_entity_label,
    default_owner_scope_token,
    normalize_entity_id,
    scope_token_for_user,
    scopes_for_user,
)
from alberto.agents.bots.memory.scrubber import REDACTED_SECRET, ScrubResult, SecretScrubber
from alberto.agents.bots.memory.synthesis import DeepKnowledgeSynthesizer, SynthesisResult
from alberto.agents.bots.memory.vector import VectorHit, VectorRepository

__all__ = [
    "ADULT_SHARED_SCOPE",
    "DEFAULT_OWNER_SCOPES",
    "OWNER_ALIASES",
    "REDACTED_SECRET",
    "CallerScopeToken",
    "DeepKnowledgeSynthesizer",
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
    "OmlxRerankerProvider",
    "OptimisticConcurrencyError",
    "PathTraversalError",
    "QueryIntent",
    "RerankScore",
    "RerankerProvider",
    "RetrievalEngine",
    "ScrubResult",
    "SecretBlockedError",
    "SecretScrubber",
    "SynthesisResult",
    "VectorHit",
    "VectorRepository",
    "canonical_entity_label",
    "default_owner_scope_token",
    "is_tombstoned",
    "migrate_memory_ops",
    "normalize_entity_id",
    "scope_token_for_user",
    "scopes_for_user",
    "record_operation",
    "sign_memory_context",
    "split_markdown_sections",
    "verify_memory_context",
    "write_tombstone",
]
