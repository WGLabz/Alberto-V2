"""Path-jailed disk storage for per-person personality.md under data/users/<user_id>/."""

from __future__ import annotations

import re
from pathlib import Path

from alberto.core.config import Settings, get_settings
from alberto.core.fs import atomic_write_bytes

_SAFE_USER_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")


def _validate_user_id(user_id: str) -> str:
    clean = user_id.strip()
    if not _SAFE_USER_ID_RE.match(clean):
        raise ValueError(f"Invalid user_id for personality file: '{user_id}'")
    return clean


def user_personality_path(user_id: str, settings: Settings | None = None) -> Path:
    cfg = settings or get_settings()
    clean_id = _validate_user_id(user_id)
    users_root = (cfg.data_dir / "users").resolve()
    target = (users_root / clean_id / "personality.md").resolve()
    if not target.is_relative_to(users_root):
        raise ValueError("Path traversal rejected for user personality.md")
    return target


def default_personality_template(*, display_name: str, role: str) -> str:
    return (
        f"# {display_name} — Personality & Preferences\n\n"
        f"- **Role:** {role}\n"
        "- **Tone & Communication Style:** Natural, helpful, concise.\n"
        "- **Interests & Routines:** \n"
        "- **Important Context:** \n"
    )


def ensure_user_personality_file(
    user_id: str,
    *,
    display_name: str,
    role: str,
    settings: Settings | None = None,
) -> Path:
    path = user_personality_path(user_id, settings)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_bytes(
            path, default_personality_template(display_name=display_name, role=role).encode("utf-8")
        )
    return path


def read_user_personality(user_id: str, settings: Settings | None = None) -> str:
    path = user_personality_path(user_id, settings)
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8")


def write_user_personality(
    user_id: str, content: str, settings: Settings | None = None
) -> Path:
    path = user_personality_path(user_id, settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(path, content.encode("utf-8"))
    return path
