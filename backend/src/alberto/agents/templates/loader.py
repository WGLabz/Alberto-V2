"""Versioned OOB provider templates (prompt.md, skills.md, soul.md) with update detection."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

_TEMPLATES_ROOT = Path(__file__).resolve().parent
_META_FILE = ".template_meta.json"
_TEMPLATE_FILES = ("prompt.md", "skills.md", "soul.md")


def template_dir_for(provider_id: str) -> Path | None:
    """Return the shipped template directory for a provider_id if it exists."""
    clean = provider_id.strip().lower()
    if not clean or "/" in clean or "\\" in clean or ".." in clean:
        return None
    cand = _TEMPLATES_ROOT / clean
    return cand if cand.is_dir() else None


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.replace("\r\n", "\n").encode("utf-8")).hexdigest()[:16]


def render_provider_templates(
    provider_id: str,
    *,
    display_label: str,
    tool_bullets: str = "",
) -> tuple[dict[str, str], dict[str, str]] | None:
    """Render shipped templates for provider_id.

    Returns `(rendered_files, template_hashes)` or `None` if no template directory exists.
    """
    tdir = template_dir_for(provider_id)
    if tdir is None:
        return None
    rendered: dict[str, str] = {}
    hashes: dict[str, str] = {}
    bullets = tool_bullets.strip() or "- Use your connected MCP tools to fulfill user requests."
    for fname in _TEMPLATE_FILES:
        fpath = tdir / fname
        if not fpath.is_file():
            continue
        raw = fpath.read_text(encoding="utf-8")
        hashes[fname] = _sha256_text(raw)
        rendered[fname] = (
            raw.replace("{{display_label}}", display_label)
            .replace("{{provider_id}}", provider_id)
            .replace("{{tool_bullets}}", bullets)
        )
    return (rendered, hashes) if rendered else None


def write_template_meta(
    bot_dir: Path,
    *,
    provider_id: str,
    display_label: str,
    hashes: dict[str, str],
) -> None:
    meta = {
        "provider_id": provider_id,
        "display_label": display_label,
        "hashes": hashes,
    }
    (bot_dir / _META_FILE).write_text(json.dumps(meta, indent=2), encoding="utf-8")


def read_template_meta(bot_dir: Path) -> dict[str, Any] | None:
    mpath = bot_dir / _META_FILE
    if not mpath.is_file():
        return None
    try:
        return dict(json.loads(mpath.read_text(encoding="utf-8")))
    except Exception:
        return None


def check_template_update(
    bot_dir: Path,
    *,
    provider_id: str | None = None,
) -> dict[str, Any]:
    """Compare shipped template hashes against a bot's recorded `.template_meta.json`."""
    meta = read_template_meta(bot_dir)
    resolved_provider = (provider_id or (meta or {}).get("provider_id") or "").strip()
    tdir = template_dir_for(resolved_provider) if resolved_provider else None
    if tdir is None:
        return {
            "provider_id": resolved_provider or None,
            "update_available": False,
            "updated_files": [],
        }
    recorded_hashes: dict[str, str] = dict((meta or {}).get("hashes") or {})
    updated_files: list[str] = []
    for fname in _TEMPLATE_FILES:
        fpath = tdir / fname
        if not fpath.is_file():
            continue
        current_hash = _sha256_text(fpath.read_text(encoding="utf-8"))
        if recorded_hashes.get(fname) != current_hash:
            updated_files.append(fname)
    return {
        "provider_id": resolved_provider,
        "update_available": len(updated_files) > 0,
        "updated_files": updated_files,
    }


def apply_template_update(
    bot_dir: Path,
    *,
    provider_id: str,
    display_label: str,
    files: list[str] | None = None,
    contents: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Apply latest shipped template files (or user-reviewed overrides) into `bot_dir` and update `.template_meta.json`."""
    res = render_provider_templates(provider_id, display_label=display_label)
    if res is None:
        raise FileNotFoundError(f"No shipped template found for provider '{provider_id}'")
    rendered, latest_hashes = res
    meta = read_template_meta(bot_dir) or {}
    merged_hashes = dict(meta.get("hashes") or {})
    target_files = [f for f in (files or list(rendered.keys())) if f in rendered]
    applied: list[str] = []
    for fname in target_files:
        text_to_write = (
            str(contents[fname])
            if isinstance(contents, dict) and fname in contents
            else rendered[fname]
        )
        (bot_dir / fname).write_text(text_to_write, encoding="utf-8")
        merged_hashes[fname] = latest_hashes[fname]
        applied.append(fname)
    write_template_meta(
        bot_dir,
        provider_id=provider_id,
        display_label=display_label,
        hashes=merged_hashes,
    )
    return {"provider_id": provider_id, "applied_files": applied}
