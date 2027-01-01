"""Modular self-learning loop package (`reflect`, `ruminate`, `meditate`).

Mirrors the composition layout of `alberto.harvest`:
- `llm.py`       — Shared LLM invoker (uses `synthesis-minion` runtime config)
- `ruminate.py`  — Incremental/windowed batch conversation miner
- `meditate.py`  — Prompt/skills/soul auditor, diff generator & snapshot-backed apply
- `scheduler.py` — Daily 00:30–01:00 local idle-gated maintenance runner
- `api.py`       — `/api/v1/learning/*` FastAPI router + admin summary helper
- `register.py`  — Hub registration entrypoint returning `LearningRuntime`
"""

from alberto.learning.register import LearningRuntime, register_learning

__all__ = ["LearningRuntime", "register_learning"]
