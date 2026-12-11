"""Derived VectorRepository & Blue/Green IndexManager (P1-M2-01, SQLite WAL fallback per R-03)."""

from __future__ import annotations

import json
import math
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from alberto.agents.bots.memory.embeddings import EmbeddingProvider
from alberto.agents.bots.memory.ops_db import memory_ops_db_path
from alberto.core.config import Settings, get_settings
from alberto.core.db import open_sqlite
from alberto.core.fs import ensure_secure_dir
from alberto.core.ids import new_ulid

_VECTOR_STORE_DDL = """
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;

CREATE TABLE IF NOT EXISTS vector_entries (
    collection_name TEXT NOT NULL,
    vec_id          TEXT NOT NULL,
    source_id       TEXT NOT NULL,
    source_kind     TEXT NOT NULL,
    scope_key       TEXT NOT NULL,
    sensitivity     TEXT NOT NULL DEFAULT 'standard',
    status          TEXT NOT NULL DEFAULT 'active',
    valid_to_epoch  INTEGER NOT NULL DEFAULT 9999999999,
    document_text   TEXT NOT NULL,
    embedding_json  TEXT NOT NULL,
    metadata_json   TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (collection_name, vec_id)
);
CREATE INDEX IF NOT EXISTS idx_vec_col_scope
    ON vector_entries(collection_name, scope_key, status);
CREATE INDEX IF NOT EXISTS idx_vec_source
    ON vector_entries(source_id);
"""


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    if len(a) != len(b) or not a:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


@dataclass(frozen=True)
class VectorHit:
    vec_id: str
    source_id: str
    source_kind: str
    scope_key: str
    document_text: str
    score: float
    metadata: dict[str, Any]


class VectorRepository:
    """Disposable derived vector index with blue/green generation swap and pre-filtered search.

    ponytail: SQLite WAL vector store avoids Chroma 1.5.9 Windows/Py3.13 native segfault (R-03)
    while enforcing identical blue/green index_generations, scope_key IN, and epoch filters.
    """

    def __init__(
        self,
        settings: Settings,
        embedder: EmbeddingProvider,
        index_db_path: Path | None = None,
    ) -> None:
        self._settings = settings
        self._embedder = embedder
        db_path = index_db_path or (settings.data_dir / "memory" / "index" / "vectors.db")
        ensure_secure_dir(db_path.parent, mode=0o700)
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(_VECTOR_STORE_DDL)
        self._conn.commit()
        self._active_collection = "mem_gen_default"

    @classmethod
    def from_settings(
        cls, embedder: EmbeddingProvider, settings: Settings | None = None
    ) -> VectorRepository:
        return cls(settings or get_settings(), embedder)

    @property
    def active_collection(self) -> str:
        return self._active_collection

    def get_vector_overview(self, *, limit: int = 100) -> dict[str, Any]:
        """Return embedding model metadata, counts by kind, and source-linked vector entries."""
        rows = self._conn.execute(
            """
            SELECT vec_id, source_id, source_kind, scope_key, status,
                   document_text, embedding_json, metadata_json
            FROM vector_entries
            WHERE collection_name = ?
            ORDER BY rowid DESC
            LIMIT ?
            """,
            (self._active_collection, limit),
        ).fetchall()
        count_rows = self._conn.execute(
            """
            SELECT source_kind, COUNT(*) AS cnt
            FROM vector_entries
            WHERE collection_name = ?
            GROUP BY source_kind
            """,
            (self._active_collection,),
        ).fetchall()
        by_kind = {str(r["source_kind"]): int(r["cnt"]) for r in count_rows}
        total = sum(by_kind.values())

        entries: list[dict[str, Any]] = []
        for r in rows:
            try:
                emb = json.loads(str(r["embedding_json"] or "[]"))
                dims = len(emb) if isinstance(emb, list) else 0
            except json.JSONDecodeError:
                dims = 0
            try:
                meta = json.loads(str(r["metadata_json"] or "{}"))
            except json.JSONDecodeError:
                meta = {}
            entries.append(
                {
                    "vec_id": str(r["vec_id"]),
                    "source_id": str(r["source_id"]),
                    "source_kind": str(r["source_kind"]),
                    "scope_key": str(r["scope_key"]),
                    "status": str(r["status"]),
                    "document_text": str(r["document_text"]),
                    "dims": dims,
                    "metadata": meta,
                }
            )
        return {
            "active_collection": self._active_collection,
            "model_name": self._embedder.model_name,
            "dimensions": self._embedder.dimensions,
            "provider": type(self._embedder).__name__,
            "total_vectors": total,
            "by_kind": by_kind,
            "entries": entries,
        }

    def close(self) -> None:
        self._conn.close()

    async def upsert(
        self,
        *,
        vec_id: str,
        source_id: str,
        source_kind: str,
        scope_key: str,
        document_text: str,
        sensitivity: str = "standard",
        status: str = "active",
        valid_to_epoch: int = 9_999_999_999,
        metadata: dict[str, Any] | None = None,
        collection_name: str | None = None,
    ) -> None:
        col = collection_name or self._active_collection
        embedding = (await self._embedder.embed_texts([document_text]))[0]
        self._conn.execute(
            """
            INSERT INTO vector_entries(
                collection_name, vec_id, source_id, source_kind, scope_key,
                sensitivity, status, valid_to_epoch, document_text, embedding_json, metadata_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(collection_name, vec_id) DO UPDATE SET
                scope_key = excluded.scope_key,
                sensitivity = excluded.sensitivity,
                status = excluded.status,
                valid_to_epoch = excluded.valid_to_epoch,
                document_text = excluded.document_text,
                embedding_json = excluded.embedding_json,
                metadata_json = excluded.metadata_json
            """,
            (
                col,
                vec_id,
                source_id,
                source_kind,
                scope_key,
                sensitivity,
                status,
                int(valid_to_epoch),
                document_text,
                json.dumps(embedding),
                json.dumps(metadata or {}),
            ),
        )
        self._conn.commit()

    async def delete_by_source_id(self, source_id: str) -> int:
        cur = self._conn.execute(
            "DELETE FROM vector_entries WHERE source_id = ? OR vec_id = ?",
            (source_id, source_id),
        )
        self._conn.commit()
        return cur.rowcount

    async def query(
        self,
        *,
        query_text: str,
        authorized_scope_keys: set[str],
        include_historical: bool = False,
        include_restricted: bool = False,
        min_valid_to_epoch: int | None = None,
        min_score: float = 0.0,
        limit: int = 20,
    ) -> list[VectorHit]:
        if not authorized_scope_keys:
            return []
        rows = self._conn.execute(
            "SELECT * FROM vector_entries WHERE collection_name = ?",
            (self._active_collection,),
        ).fetchall()
        if not rows:
            return []
        q_vec = (await self._embedder.embed_texts([query_text]))[0]

        hits: list[VectorHit] = []
        for r in rows:
            if str(r["scope_key"]) not in authorized_scope_keys:
                continue
            if not include_historical and str(r["status"]) not in ("active", "disputed"):
                continue
            if not include_restricted and str(r["sensitivity"]) == "restricted":
                continue
            if min_valid_to_epoch is not None and int(r["valid_to_epoch"]) <= min_valid_to_epoch:
                continue
            vec = [float(x) for x in json.loads(str(r["embedding_json"]))]
            score = _cosine_similarity(q_vec, vec)
            if score <= 0.0 or (min_score > 0.0 and score < min_score):
                continue
            hits.append(
                VectorHit(
                    vec_id=str(r["vec_id"]),
                    source_id=str(r["source_id"]),
                    source_kind=str(r["source_kind"]),
                    scope_key=str(r["scope_key"]),
                    document_text=str(r["document_text"]),
                    score=round(score, 6),
                    metadata=dict(json.loads(str(r["metadata_json"] or "{}"))),
                )
            )
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:limit]

    async def rebuild_blue_green(self, records: list[dict[str, Any]]) -> str:
        """Build fresh collection generation, swap active atomically, and drop retired rows."""
        gen_id = new_ulid("gen")
        new_col = f"mem_{gen_id}"
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")

        meta_db = memory_ops_db_path(self._settings, "meta")
        async with open_sqlite(meta_db, secure_file=True) as conn:
            await conn.execute(
                """
                INSERT INTO index_generations(
                    generation_id, collection_name, embedding_model,
                    embedding_dimensions, status, vector_count, created_at
                ) VALUES (?, ?, ?, ?, 'building', 0, ?)
                """,
                (gen_id, new_col, self._embedder.model_name, self._embedder.dimensions, now),
            )

        for rec in records:
            await self.upsert(
                vec_id=str(rec["vec_id"]),
                source_id=str(rec["source_id"]),
                source_kind=str(rec["source_kind"]),
                scope_key=str(rec["scope_key"]),
                document_text=str(rec["document_text"]),
                sensitivity=str(rec.get("sensitivity", "standard")),
                status=str(rec.get("status", "active")),
                valid_to_epoch=int(rec.get("valid_to_epoch", 9_999_999_999)),
                metadata=dict(rec.get("metadata") or {}),
                collection_name=new_col,
            )

        old_col = self._active_collection
        self._active_collection = new_col

        # Drop retired collection rows
        if old_col != new_col:
            self._conn.execute("DELETE FROM vector_entries WHERE collection_name = ?", (old_col,))
            self._conn.commit()

        async with open_sqlite(meta_db, secure_file=True) as conn:
            await conn.execute("BEGIN IMMEDIATE;")
            try:
                await conn.execute(
                    "UPDATE index_generations SET status = 'retired' "
                    "WHERE status = 'active' AND generation_id != ?",
                    (gen_id,),
                )
                await conn.execute(
                    "UPDATE index_generations SET status = 'active', vector_count = ?, "
                    "activated_at = ? WHERE generation_id = ?",
                    (len(records), now, gen_id),
                )
                await conn.execute("COMMIT;")
            except Exception:
                if conn.in_transaction:
                    await conn.execute("ROLLBACK;")
                raise
        return new_col
