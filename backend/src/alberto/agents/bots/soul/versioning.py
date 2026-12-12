"""Decoupled file-based versioning for soul.md and personality.md files.

Stores immutable snapshots under `data/souls_history/{agent|person}/{target_id}/`
(capped at 30 versions per resident) with zero DB coupling.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from alberto.core.config import Settings, get_settings
from alberto.core.fs import atomic_write_bytes, ensure_secure_dir

SubjectKind = Literal["agent", "person"]
_SAFE_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$")
_SAFE_VER_RE = re.compile(r"^v\d{4}_\d{8}T\d{6}Z$")


def _history_dir(kind: SubjectKind, target_id: str, settings: Settings | None = None) -> Path:
    if not _SAFE_ID_RE.match(target_id):
        raise ValueError(f"Invalid target_id for soul history: {target_id!r}")
    cfg = settings or get_settings()
    root = (cfg.data_dir / "souls_history" / kind).resolve()
    target = (root / target_id).resolve()
    if root not in target.parents:
        raise ValueError(f"Path traversal blocked: {target_id!r}")
    ensure_secure_dir(target, mode=0o700)
    return target


def snapshot_soul_version(
    kind: SubjectKind,
    target_id: str,
    content: str,
    *,
    settings: Settings | None = None,
    keep_last: int = 30,
) -> dict[str, Any]:
    """Save a new numbered version snapshot and prune old versions beyond `keep_last`."""
    hdir = _history_dir(kind, target_id, settings)
    existing = sorted(hdir.glob("v*.md"))
    next_num = 1
    if existing:
        m = re.match(r"^v(\d{4})_", existing[-1].name)
        if m:
            next_num = int(m.group(1)) + 1
    ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    version_id = f"v{next_num:04d}_{ts}"
    fpath = hdir / f"{version_id}.md"
    atomic_write_bytes(fpath, content.encode("utf-8"), mode=0o600)

    # Prune oldest beyond keep_last
    all_files = sorted(hdir.glob("v*.md"))
    if len(all_files) > keep_last:
        for old in all_files[:-keep_last]:
            try:
                old.unlink()
            except OSError:
                pass

    return {
        "version_id": version_id,
        "version_num": next_num,
        "created_at": ts,
        "size_bytes": len(content.encode("utf-8")),
    }


def list_soul_versions(
    kind: SubjectKind,
    target_id: str,
    *,
    settings: Settings | None = None,
) -> list[dict[str, Any]]:
    """Return saved versions newest-first with content previews."""
    hdir = _history_dir(kind, target_id, settings)
    files = sorted(hdir.glob("v*.md"), reverse=True)
    items: list[dict[str, Any]] = []
    for f in files:
        vid = f.stem
        m = re.match(r"^v(\d{4})_(\d{8}T\d{6}Z)$", vid)
        vnum = int(m.group(1)) if m else 0
        ts = m.group(2) if m else ""
        text = f.read_text(encoding="utf-8")
        items.append(
            {
                "version_id": vid,
                "version_num": vnum,
                "created_at": ts,
                "preview": text[:280],
                "content": text,
            }
        )
    return items


def read_soul_version(
    kind: SubjectKind,
    target_id: str,
    version_id: str,
    *,
    settings: Settings | None = None,
) -> str | None:
    """Read the full Markdown content of a specific version, or None if not found."""
    if not _SAFE_VER_RE.match(version_id):
        return None
    hdir = _history_dir(kind, target_id, settings)
    fpath = (hdir / f"{version_id}.md").resolve()
    if hdir not in fpath.parents or not fpath.exists():
        return None
    return fpath.read_text(encoding="utf-8")
