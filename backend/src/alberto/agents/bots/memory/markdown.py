"""Scope-jailed MarkdownManager with YAML frontmatter, atomic writes & if_match_hash (P1-M1-04)."""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

from alberto.core.config import Settings, get_settings
from alberto.core.fs import atomic_write_bytes, ensure_secure_dir
from alberto.core.ids import new_ulid

_FRONTMATTER_RE = re.compile(r"^---\r?\n([\s\S]*?)\r?\n---\r?\n?", re.MULTILINE)
_HEADING_RE = re.compile(r"^(#{1,3})\s+(.+)$", re.MULTILINE)


class PathTraversalError(PermissionError):
    """Raised when a relative Markdown path escapes /data/memory/markdown/."""


class OptimisticConcurrencyError(RuntimeError):
    """Raised when if_match_hash does not match the current file on disk (HTTP 409)."""


@dataclass(frozen=True)
class MarkdownDocument:
    doc_id: str
    rel_path: str
    title: str
    scope: str
    owner_id: str
    frontmatter: dict[str, Any]
    body: str
    raw_text: str
    content_hash: str


@dataclass(frozen=True)
class MarkdownSection:
    heading: str
    anchor: str
    text: str


def parse_markdown_frontmatter(raw_text: str) -> tuple[dict[str, Any], str]:
    """Tolerant YAML frontmatter parser returning (frontmatter_dict, markdown_body)."""
    match = _FRONTMATTER_RE.match(raw_text)
    if not match:
        return {}, raw_text
    try:
        loaded = yaml.safe_load(match.group(1))
        fm = dict(loaded) if isinstance(loaded, dict) else {}
    except yaml.YAMLError:
        fm = {}
    return fm, raw_text[match.end() :]


def render_markdown_document(frontmatter: dict[str, Any], body: str) -> str:
    """Serialize YAML frontmatter + Markdown body deterministically."""
    yaml_block = yaml.safe_dump(frontmatter, sort_keys=True, allow_unicode=True).strip()
    clean_body = body.lstrip("\r\n")
    return f"---\n{yaml_block}\n---\n\n{clean_body.rstrip()}\n"


def split_markdown_sections(
    body: str, *, default_heading: str = "Overview"
) -> list[MarkdownSection]:
    """Split Markdown body into heading-scoped sections for semantic chunking."""
    matches = list(_HEADING_RE.finditer(body))
    if not matches:
        text = body.strip()
        if not text:
            return []
        return [MarkdownSection(heading=default_heading, anchor="overview", text=text)]

    sections: list[MarkdownSection] = []
    if matches[0].start() > 0:
        preamble = body[: matches[0].start()].strip()
        if preamble:
            sections.append(
                MarkdownSection(heading=default_heading, anchor="overview", text=preamble)
            )

    for idx, match in enumerate(matches):
        heading = match.group(2).strip()
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(body)
        chunk = body[start:end].strip()
        anchor = re.sub(r"[^a-z0-9]+", "-", heading.lower()).strip("-") or f"sec-{idx}"
        if chunk:
            sections.append(MarkdownSection(heading=heading, anchor=anchor, text=chunk))
    return sections


class MarkdownManager:
    """Owns /data/memory/markdown/ with strict path jailing, atomic writes, and hash locking."""

    def __init__(self, markdown_root: Path) -> None:
        self._root = markdown_root.resolve()
        ensure_secure_dir(self._root, mode=0o700)

    @classmethod
    def from_settings(cls, settings: Settings | None = None) -> MarkdownManager:
        cfg = settings or get_settings()
        return cls(cfg.data_dir / "memory" / "markdown")

    def resolve_jailed_path(self, rel_path: str) -> Path:
        """Resolve rel_path strictly inside markdown_root (blocks '..' and absolute escapes)."""
        if Path(rel_path).is_absolute():
            raise PathTraversalError(f"Absolute path forbidden: {rel_path}")
        candidate = (self._root / rel_path).resolve()
        if os.path.commonpath([str(self._root), str(candidate)]) != str(self._root):
            raise PathTraversalError(f"Path escapes markdown jail: {rel_path}")
        return candidate

    def write_document(
        self,
        *,
        rel_path: str,
        title: str,
        scope: str,
        owner_id: str,
        body: str,
        doc_id: str | None = None,
        tags: list[str] | None = None,
        fact_refs: list[str] | None = None,
        if_match_hash: str | None = None,
    ) -> MarkdownDocument:
        """Atomically write a Markdown file with YAML frontmatter and optional if_match_hash."""
        target = self.resolve_jailed_path(rel_path)
        if if_match_hash is not None:
            if not target.exists():
                raise OptimisticConcurrencyError(f"Document '{rel_path}' does not exist on disk")
            current_hash = hashlib.sha256(target.read_bytes()).hexdigest()
            if current_hash != if_match_hash:
                raise OptimisticConcurrencyError(
                    f"Hash mismatch for '{rel_path}': expected {if_match_hash}, got {current_hash}"
                )

        resolved_doc_id = doc_id or new_ulid("doc")
        fm: dict[str, Any] = {
            "doc_id": resolved_doc_id,
            "title": title,
            "scope": scope,
            "owner_id": owner_id,
            "tags": sorted(set(tags or [])),
            "fact_refs": sorted(set(fact_refs or [])),
        }
        raw_text = render_markdown_document(fm, body)
        raw_bytes = raw_text.encode("utf-8")
        content_hash = hashlib.sha256(raw_bytes).hexdigest()
        atomic_write_bytes(target, raw_bytes, mode=0o600)

        return MarkdownDocument(
            doc_id=resolved_doc_id,
            rel_path=rel_path.replace("\\", "/"),
            title=title,
            scope=scope,
            owner_id=owner_id,
            frontmatter=fm,
            body=body.strip(),
            raw_text=raw_text,
            content_hash=content_hash,
        )

    def read_document(self, rel_path: str) -> MarkdownDocument:
        """Read and parse a Markdown document inside the jail."""
        target = self.resolve_jailed_path(rel_path)
        if not target.is_file():
            raise FileNotFoundError(f"Markdown document not found: {rel_path}")
        raw_bytes = target.read_bytes()
        raw_text = raw_bytes.decode("utf-8")
        content_hash = hashlib.sha256(raw_bytes).hexdigest()
        fm, body = parse_markdown_frontmatter(raw_text)
        return MarkdownDocument(
            doc_id=str(fm.get("doc_id") or new_ulid("doc")),
            rel_path=rel_path.replace("\\", "/"),
            title=str(fm.get("title") or target.stem),
            scope=str(fm.get("scope") or "global"),
            owner_id=str(fm.get("owner_id") or "system"),
            frontmatter=fm,
            body=body.strip(),
            raw_text=raw_text,
            content_hash=content_hash,
        )

    def delete_document(self, rel_path: str) -> bool:
        """Delete a Markdown file inside the jail."""
        target = self.resolve_jailed_path(rel_path)
        if target.is_file():
            target.unlink()
            return True
        return False

    def list_documents(self) -> list[MarkdownDocument]:
        """List all Markdown documents under markdown_root."""
        docs: list[MarkdownDocument] = []
        for md_file in sorted(self._root.rglob("*.md")):
            rel = md_file.relative_to(self._root).as_posix()
            docs.append(self.read_document(rel))
        return docs
