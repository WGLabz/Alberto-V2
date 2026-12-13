"""Zero-dependency conversation compaction primitives & active-turn ContextVar."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar

DEFAULT_COMPACT_RATIO = 0.65
DEFAULT_KEEP_RECENT = 6

_SESSION_COMPACTION_SUMMARY: ContextVar[str] = ContextVar(
    "alberto_session_compaction_summary", default=""
)


def get_session_compaction_summary() -> str:
    """Return the active turn's rolling conversation compaction summary (empty if none)."""
    return _SESSION_COMPACTION_SUMMARY.get()


@contextmanager
def session_compaction_summary_context(summary: str) -> Iterator[None]:
    """Bind a rolling conversation compaction summary for the active worker turn."""
    token = _SESSION_COMPACTION_SUMMARY.set(summary.strip())
    try:
        yield
    finally:
        _SESSION_COMPACTION_SUMMARY.reset(token)


def resolve_context_window(model_name: str | None) -> int:
    """Estimate the model's context window size in tokens (matches Web & Flutter UI)."""
    m = (model_name or "").lower()
    if "gemini" in m:
        return 1_000_000
    if "claude" in m:
        return 200_000
    if any(k in m for k in ("gpt-4", "gpt-5", "o3", "o4")):
        return 128_000
    return 32_768


def estimate_text_tokens(text: str) -> int:
    """Fast ~4 chars/token heuristic for compaction thresholds and savings telemetry."""
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def estimate_transcript_tokens(turns: Sequence[dict[str, str]], existing_summary: str = "") -> int:
    total = estimate_text_tokens(existing_summary)
    for t in turns:
        total += estimate_text_tokens(str(t.get("content") or "")) + 4
    return total


def deterministic_fallback_summary(
    turns: Sequence[dict[str, str]],
    existing_summary: str,
    *,
    max_chars: int = 1800,
) -> str:
    """Safe zero-LLM fallback if the configured compaction model is unreachable."""
    lines: list[str] = []
    if existing_summary.strip():
        lines.append(existing_summary.strip()[: max_chars // 2])
    for t in turns[-12:]:
        role = str(t.get("role") or "user").capitalize()
        content = " ".join(str(t.get("content") or "").split())
        if not content:
            continue
        lines.append(f"- {role}: {content[:180]}")
    joined = "\n".join(lines).strip()
    return joined[:max_chars]
