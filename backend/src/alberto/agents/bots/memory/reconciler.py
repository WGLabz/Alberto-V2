"""Live watchfiles Markdown Reconciliation Daemon (500ms debounce, self-write filter) (P2-M3-01)."""

from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

from alberto.agents.bots.memory.markdown import (
    MarkdownManager,
    split_markdown_sections,
)
from alberto.agents.bots.memory.ops_db import is_tombstoned, memory_ops_db_path
from alberto.agents.bots.memory.scrubber import SecretScrubber
from alberto.agents.bots.memory.vector import VectorRepository
from alberto.core.config import Settings
from alberto.core.db import open_sqlite


class MarkdownReconciler:
    """Reconciles external Markdown edits safely without ever overwriting user files."""

    def __init__(
        self,
        *,
        settings: Settings,
        markdown: MarkdownManager,
        vector: VectorRepository,
    ) -> None:
        self._settings = settings
        self._markdown = markdown
        self._vector = vector
        self._scrubber = SecretScrubber()
        self._self_writes: dict[str, str] = {}

    def record_self_write(self, rel_path: str, content_hash: str) -> None:
        self._self_writes[rel_path.replace("\\", "/")] = content_hash

    async def reconcile_file(self, rel_path: str) -> dict[str, Any]:
        """Reconcile a Markdown file: self-write skip, secret quarantine, tombstone & sync."""
        norm_rel = rel_path.replace("\\", "/")
        full_path = self._markdown.resolve_jailed_path(norm_rel)
        if not full_path.is_file():
            return {"rel_path": norm_rel, "status": "missing"}

        raw_bytes = full_path.read_bytes()
        content_hash = hashlib.sha256(raw_bytes).hexdigest()

        # 1. Self-write hash filter
        if self._self_writes.get(norm_rel) == content_hash:
            return {"rel_path": norm_rel, "status": "self_write_skipped"}

        meta_db = memory_ops_db_path(self._settings, "meta")
        async with open_sqlite(meta_db, secure_file=True) as conn:
            async with conn.execute(
                "SELECT doc_id, content_hash FROM document_sync_state WHERE rel_path = ?",
                (norm_rel,),
            ) as cur:
                existing = await cur.fetchone()
        if existing is not None and str(existing["content_hash"]) == content_hash:
            return {"rel_path": norm_rel, "status": "unchanged"}

        raw_text = raw_bytes.decode("utf-8", errors="replace")

        # 2. Validate YAML frontmatter if present (never overwrite user file on parse_error!)
        if raw_text.startswith("---"):
            parts = raw_text.split("---", 2)
            if len(parts) >= 3:
                try:
                    loaded = yaml.safe_load(parts[1])
                    if loaded is not None and not isinstance(loaded, dict):
                        raise yaml.YAMLError("Frontmatter must be a YAML mapping")
                except yaml.YAMLError:
                    doc_id = (
                        str(existing["doc_id"])
                        if existing is not None
                        else f"err_{content_hash[:8]}"
                    )
                    await self._upsert_sync_state(
                        doc_id=doc_id,
                        rel_path=norm_rel,
                        scope="global",
                        owner_id="system",
                        content_hash=content_hash,
                        sync_status="parse_error",
                    )
                    return {"rel_path": norm_rel, "status": "parse_error"}

        doc = self._markdown.read_document(norm_rel)

        # 3. Anti-resurrection tombstone check
        if await is_tombstoned(self._settings, target_id=doc.doc_id):
            return {"rel_path": norm_rel, "doc_id": doc.doc_id, "status": "tombstoned_blocked"}

        # 4. Pre-index SecretScrubber check (quarantine without touching user file on disk!)
        scrub = self._scrubber.scrub(doc.raw_text)
        if scrub.had_secrets:
            await self._upsert_sync_state(
                doc_id=doc.doc_id,
                rel_path=norm_rel,
                scope=doc.scope,
                owner_id=doc.owner_id,
                content_hash=content_hash,
                sync_status="secret_quarantined",
            )
            return {
                "rel_path": norm_rel,
                "doc_id": doc.doc_id,
                "status": "secret_quarantined",
                "findings": list(scrub.findings),
            }

        # 5. Replace old vectors for this doc & upsert fresh section vectors
        await self._vector.delete_by_source_id(doc.doc_id)
        sections = split_markdown_sections(doc.body, default_heading=doc.title)
        scope_key = f"{doc.scope}:{doc.owner_id}"
        for sec in sections:
            await self._vector.upsert(
                vec_id=f"vec_{doc.doc_id}_{sec.anchor}",
                source_id=doc.doc_id,
                source_kind="markdown",
                scope_key=scope_key,
                document_text=f"{doc.title} — {sec.heading}: {sec.text}",
                metadata={"rel_path": norm_rel, "anchor": sec.anchor, "source_tier": 2},
            )

        await self._upsert_sync_state(
            doc_id=doc.doc_id,
            rel_path=norm_rel,
            scope=doc.scope,
            owner_id=doc.owner_id,
            content_hash=content_hash,
            sync_status="synced",
        )
        return {
            "rel_path": norm_rel,
            "doc_id": doc.doc_id,
            "status": "synced",
            "sections_indexed": len(sections),
        }

    async def boot_delta_scan(self) -> list[dict[str, Any]]:
        """Scan all Markdown files on boot and reconcile any whose SHA-256 drifted."""
        results: list[dict[str, Any]] = []
        for doc in self._markdown.list_documents():
            res = await self.reconcile_file(doc.rel_path)
            if res["status"] not in ("unchanged", "self_write_skipped"):
                results.append(res)
        return results

    @staticmethod
    def _resolve_md_rel_path(changed_path: str, md_root: Path) -> str | None:
        p = Path(changed_path)
        if p.suffix.lower() != ".md" or not p.is_file():
            return None
        try:
            return p.resolve().relative_to(md_root.resolve()).as_posix()
        except ValueError:
            return None

    async def reconcile_all(self) -> dict[str, int]:
        """Scan data/memory/markdown/**/*.md and reconcile any new/changed on-disk notes."""
        results = await self.boot_delta_scan()
        return {
            "checked": len(results),
            "synced": sum(1 for r in results if r.get("status") == "synced"),
        }

    async def watch_loop(self, stop_event: asyncio.Event, *, debounce_ms: int = 500) -> None:
        """Live watchfiles daemon with 500ms debounce."""
        from watchfiles import awatch

        md_root = self._settings.data_dir / "memory" / "markdown"
        async for changes in awatch(md_root, debounce=debounce_ms, stop_event=stop_event):
            for _change_type, changed_path in changes:
                rel = self._resolve_md_rel_path(changed_path, md_root)
                if rel is not None:
                    await self.reconcile_file(rel)

    async def _upsert_sync_state(
        self,
        *,
        doc_id: str,
        rel_path: str,
        scope: str,
        owner_id: str,
        content_hash: str,
        sync_status: str,
    ) -> None:
        meta_db = memory_ops_db_path(self._settings, "meta")
        async with open_sqlite(meta_db, secure_file=True) as conn:
            await conn.execute("BEGIN IMMEDIATE;")
            try:
                await conn.execute(
                    """
                    INSERT INTO document_sync_state(
                        doc_id, rel_path, scope, owner_id, content_hash, sync_status
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(rel_path) DO UPDATE SET
                        doc_id = excluded.doc_id,
                        content_hash = excluded.content_hash,
                        sync_status = excluded.sync_status,
                        version = document_sync_state.version + 1,
                        last_synced_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now'),
                        updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                    """,
                    (doc_id, rel_path, scope, owner_id, content_hash, sync_status),
                )
                await conn.execute("COMMIT;")
            except Exception:
                if conn.in_transaction:
                    await conn.execute("ROLLBACK;")
                raise
