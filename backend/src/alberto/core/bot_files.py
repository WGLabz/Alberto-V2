"""Per-bot plain-text prompt.md and skills.md files.

OOB agents keep their prompt.md & skills.md right in their own agent folder:
  - master        -> src/alberto/agents/butler/
  - browser-agent -> src/alberto/agents/bots/browser/
  - memory-agent  -> src/alberto/agents/bots/memory/
  - graph-minion     -> src/alberto/agents/minions/graph/
  - synthesis-minion -> src/alberto/agents/minions/synthesis/
User/integration bots keep theirs in data/bots/<agent_id>/.
"""

from __future__ import annotations

import re
from pathlib import Path

from alberto.core.config import Settings, get_settings
from alberto.core.fs import atomic_write_bytes, ensure_secure_dir
from alberto.models.soul import SoulDocument, default_soul_md, parse_soul_md

_SAFE_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$")
_AGENTS_ROOT = Path(__file__).resolve().parents[1] / "agents"

OOB_AGENT_DIRS: dict[str, Path] = {
    "master": _AGENTS_ROOT / "butler",
    "admin-agent": _AGENTS_ROOT / "bots" / "admin",
    "browser-agent": _AGENTS_ROOT / "bots" / "browser",
    "memory-agent": _AGENTS_ROOT / "bots" / "memory",
    "reminder-agent": _AGENTS_ROOT / "bots" / "reminder",
    "soul-agent": _AGENTS_ROOT / "bots" / "soul",
    "graph-minion": _AGENTS_ROOT / "minions" / "graph",
    "synthesis-minion": _AGENTS_ROOT / "minions" / "synthesis",
    "compaction-minion": _AGENTS_ROOT / "minions" / "compaction",
    "briefing-minion": _AGENTS_ROOT / "minions" / "briefing",
}


def resolve_bot_files_dir(settings: Settings, agent_id: str) -> Path:
    """Resolve the directory holding prompt.md & skills.md for agent_id."""
    if not _SAFE_ID_RE.match(agent_id):
        raise ValueError(f"Invalid agent_id for bot files: {agent_id!r}")
    if agent_id in OOB_AGENT_DIRS:
        return OOB_AGENT_DIRS[agent_id].resolve()
    root = (settings.data_dir / "bots").resolve()
    target = (root / agent_id).resolve()
    if root not in target.parents:
        raise ValueError(f"Path traversal blocked for agent_id: {agent_id!r}")
    return target


def ensure_bot_prompt_files(
    agent_id: str,
    *,
    name: str = "",
    summary: str = "",
    settings: Settings | None = None,
) -> Path:
    """Ensure prompt.md and skills.md exist (never overwrites existing files)."""
    cfg = settings or get_settings()
    bdir = resolve_bot_files_dir(cfg, agent_id)
    if agent_id not in OOB_AGENT_DIRS:
        ensure_secure_dir(bdir, mode=0o700)
    else:
        bdir.mkdir(parents=True, exist_ok=True)

    fallback_summary = summary or "Describe this bot role and tone here."
    prompt_file = bdir / "prompt.md"
    skills_file = bdir / "skills.md"
    soul_file = bdir / "soul.md"
    mode = 0o660 if agent_id not in OOB_AGENT_DIRS else 0o644
    if not prompt_file.exists():
        atomic_write_bytes(
            prompt_file,
            f"# {name or agent_id} Prompt\n\n{fallback_summary}\n".encode(),
            mode=mode,
        )
    if not skills_file.exists():
        atomic_write_bytes(
            skills_file,
            f"# {name or agent_id} Skills\n\n- Add domain playbooks and tips here.\n".encode(),
            mode=mode,
        )
    if not soul_file.exists():
        atomic_write_bytes(
            soul_file,
            default_soul_md(agent_id, name=name, summary=summary).encode("utf-8"),
            mode=mode,
        )
    return bdir


def _resolve_runtime_bot_dir(settings: Settings, agent_id: str) -> Path:
    """Resolve runtime-only data/bots/<agent_id>/ dir (for journal.md, never inside src)."""
    if not _SAFE_ID_RE.match(agent_id):
        raise ValueError(f"Invalid agent_id for bot files: {agent_id!r}")
    root = (settings.data_dir / "bots").resolve()
    target = (root / agent_id).resolve()
    if root not in target.parents:
        raise ValueError(f"Path traversal blocked for agent_id: {agent_id!r}")
    ensure_secure_dir(target, mode=0o700)
    return target


def read_bot_journal(
    agent_id: str, *, settings: Settings | None = None, limit: int = 30
) -> list[str]:
    """Read recent daily journal reflection lines from data/bots/<agent_id>/journal.md."""
    cfg = settings or get_settings()
    rdir = _resolve_runtime_bot_dir(cfg, agent_id)
    jpath = rdir / "journal.md"
    if not jpath.exists():
        return []
    lines = [
        ln.strip()
        for ln in jpath.read_text(encoding="utf-8").splitlines()
        if ln.strip().startswith("- ")
    ]
    return lines[-limit:]


def append_bot_journal_entry(
    agent_id: str, entry_line: str, *, settings: Settings | None = None, max_entries: int = 40
) -> list[str]:
    """Atomically append a 1-line reflection to data/bots/<agent_id>/journal.md (capped)."""
    cfg = settings or get_settings()
    rdir = _resolve_runtime_bot_dir(cfg, agent_id)
    jpath = rdir / "journal.md"
    existing = read_bot_journal(agent_id, settings=cfg, limit=max_entries)
    clean = entry_line.strip().lstrip("- ").strip()[:180]
    if clean:
        existing.append(f"- {clean}")
    trimmed = existing[-max_entries:]
    content = f"# {agent_id} Daily Journal\n\n" + "\n".join(trimmed) + "\n"
    atomic_write_bytes(jpath, content.encode("utf-8"), mode=0o660)
    return trimmed


def read_bot_soul(agent_id: str, *, settings: Settings | None = None) -> SoulDocument:
    """Read and parse soul.md for agent_id."""
    cfg = settings or get_settings()
    bdir = ensure_bot_prompt_files(agent_id, settings=cfg)
    raw = (bdir / "soul.md").read_text(encoding="utf-8")
    return parse_soul_md(raw)


def read_bot_prompt_files(agent_id: str, *, settings: Settings | None = None) -> dict[str, object]:
    """Read prompt.md, skills.md, and soul.md (plus parsed soul traits) for agent_id."""
    cfg = settings or get_settings()
    bdir = ensure_bot_prompt_files(agent_id, settings=cfg)
    soul_raw = (bdir / "soul.md").read_text(encoding="utf-8")
    soul_doc = parse_soul_md(soul_raw)
    return {
        "agent_id": agent_id,
        "prompt_md": (bdir / "prompt.md").read_text(encoding="utf-8"),
        "skills_md": (bdir / "skills.md").read_text(encoding="utf-8"),
        "soul_md": soul_raw,
        "soul": soul_doc.traits.model_dump(mode="json"),
        "dir": str(bdir),
    }


def write_bot_prompt_files(
    agent_id: str,
    *,
    prompt_md: str | None = None,
    skills_md: str | None = None,
    soul_md: str | None = None,
    settings: Settings | None = None,
) -> dict[str, object]:
    """Atomically update prompt.md, skills.md, and/or soul.md for agent_id."""
    cfg = settings or get_settings()
    bdir = ensure_bot_prompt_files(agent_id, settings=cfg)
    mode = 0o644 if agent_id in OOB_AGENT_DIRS else 0o660
    if prompt_md is not None:
        atomic_write_bytes(bdir / "prompt.md", prompt_md.encode("utf-8"), mode=mode)
    if skills_md is not None:
        atomic_write_bytes(bdir / "skills.md", skills_md.encode("utf-8"), mode=mode)
    if soul_md is not None:
        atomic_write_bytes(bdir / "soul.md", soul_md.encode("utf-8"), mode=mode)
    return read_bot_prompt_files(agent_id, settings=cfg)
