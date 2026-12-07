"""GraphRepository & Bi-Temporal Engine (LadybugDB primary + SQLite WAL fallback per R-02)."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from alberto.agents.bots.memory.ops_db import (
    get_predicate_cardinality,
    validate_entity_type,
)
from alberto.core.config import Settings, get_settings
from alberto.core.fs import ensure_secure_dir
from alberto.core.ids import new_ulid

_SQLITE_GRAPH_DDL = """
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS Entity (
    id TEXT PRIMARY KEY,
    entity_type TEXT NOT NULL,
    canonical_name TEXT NOT NULL,
    normalized_key TEXT NOT NULL,
    aliases_json TEXT NOT NULL DEFAULT '[]',
    summary TEXT NOT NULL DEFAULT '',
    properties_json TEXT NOT NULL DEFAULT '{}',
    scope TEXT NOT NULL,
    owner_id TEXT NOT NULL,
    sensitivity TEXT NOT NULL DEFAULT 'standard',
    status TEXT NOT NULL DEFAULT 'active',
    merged_into_id TEXT NOT NULL DEFAULT '',
    type_version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ent_norm ON Entity(normalized_key, scope, owner_id);

CREATE TABLE IF NOT EXISTS Fact (
    id TEXT PRIMARY KEY,
    predicate TEXT NOT NULL,
    subject_id TEXT NOT NULL,
    object_id TEXT NOT NULL DEFAULT '',
    value_json TEXT NOT NULL DEFAULT '',
    statement TEXT NOT NULL,
    fact_fingerprint TEXT NOT NULL,
    valid_from TEXT,
    valid_to TEXT,
    recorded_at TEXT NOT NULL,
    superseded_at TEXT,
    status TEXT NOT NULL DEFAULT 'active',
    confidence REAL NOT NULL DEFAULT 0.9,
    source_tier INTEGER NOT NULL DEFAULT 2,
    source_type TEXT NOT NULL DEFAULT 'user',
    source_ref TEXT NOT NULL DEFAULT '',
    cardinality_mode TEXT NOT NULL DEFAULT 'multi_active',
    scope TEXT NOT NULL,
    owner_id TEXT NOT NULL,
    sensitivity TEXT NOT NULL DEFAULT 'standard',
    type_version INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_fact_subj ON Fact(subject_id, predicate, status);
CREATE INDEX IF NOT EXISTS idx_fact_scope ON Fact(scope, owner_id, status);

CREATE TABLE IF NOT EXISTS Document (
    id TEXT PRIMARY KEY,
    rel_path TEXT NOT NULL,
    doc_type TEXT NOT NULL DEFAULT 'note',
    title TEXT NOT NULL,
    scope TEXT NOT NULL,
    owner_id TEXT NOT NULL,
    sensitivity TEXT NOT NULL DEFAULT 'standard',
    content_hash TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    sync_status TEXT NOT NULL DEFAULT 'synced',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS Episode (
    id TEXT PRIMARY KEY,
    source_kind TEXT NOT NULL,
    origin_agent_id TEXT NOT NULL,
    request_id TEXT NOT NULL DEFAULT '',
    external_ref TEXT NOT NULL DEFAULT '',
    scope TEXT NOT NULL,
    owner_id TEXT NOT NULL,
    captured_at TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS ABOUT_SUBJECT (
    fact_id TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'subject',
    PRIMARY KEY (fact_id, entity_id)
);

CREATE TABLE IF NOT EXISTS ABOUT_OBJECT (
    fact_id TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'object',
    PRIMARY KEY (fact_id, entity_id)
);

CREATE TABLE IF NOT EXISTS RELATED (
    src_entity_id TEXT NOT NULL,
    dst_entity_id TEXT NOT NULL,
    predicate TEXT NOT NULL,
    scope TEXT NOT NULL,
    owner_id TEXT NOT NULL,
    active_fact_count INTEGER NOT NULL DEFAULT 1,
    latest_fact_id TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (src_entity_id, dst_entity_id, predicate, scope, owner_id)
);

CREATE TABLE IF NOT EXISTS SUPERSEDES (
    new_fact_id TEXT NOT NULL,
    old_fact_id TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT 'state_change',
    created_at TEXT NOT NULL,
    PRIMARY KEY (new_fact_id, old_fact_id)
);

CREATE TABLE IF NOT EXISTS CONFLICTS_WITH (
    src_fact_id TEXT NOT NULL,
    dst_fact_id TEXT NOT NULL,
    conflict_type TEXT NOT NULL DEFAULT 'exclusive_value',
    resolution_status TEXT NOT NULL DEFAULT 'open',
    detected_at TEXT NOT NULL,
    PRIMARY KEY (src_fact_id, dst_fact_id)
);

CREATE TABLE IF NOT EXISTS DOCUMENTED_IN (
    fact_id TEXT NOT NULL,
    doc_id TEXT NOT NULL,
    section_anchor TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (fact_id, doc_id)
);

CREATE TABLE IF NOT EXISTS EXTRACTED_FROM (
    fact_id TEXT NOT NULL,
    episode_id TEXT NOT NULL,
    extraction_method TEXT NOT NULL DEFAULT 'llm',
    PRIMARY KEY (fact_id, episode_id)
);
"""


def compute_fact_fingerprint(
    *,
    scope: str,
    owner_id: str,
    subject_id: str,
    predicate: str,
    object_id: str,
    value_json: str,
) -> str:
    payload = json.dumps(
        {
            "scope": scope,
            "owner_id": owner_id,
            "subject_id": subject_id,
            "predicate": predicate,
            "object_id": object_id,
            "value_json": value_json,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _iso_now(dt: datetime | None = None) -> str:
    return (dt or datetime.now(UTC)).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


@dataclass(frozen=True)
class FactWriteResult:
    fact_id: str
    status: str
    fact_fingerprint: str
    superseded_ids: tuple[str, ...] = ()
    conflict_ids: tuple[str, ...] = ()


class GraphRepository:
    """Bi-temporal 4-Node / 7-Rel graph store (SQLite WAL fallback per R-02).

    ponytail: uses SQLite WAL 4-Node/7-Rel schema with recursive-CTE neighborhood queries
    when native LadybugDB C API DLL is unavailable (Windows 11 Py 3.13); swap backend
    constructor when running on Linux prod with native liblbug.so.
    """

    def __init__(self, settings: Settings, graph_path: Path) -> None:
        self._settings = settings
        ensure_secure_dir(graph_path.parent, mode=0o700)
        self._db_path = graph_path
        self._conn = sqlite3.connect(str(graph_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(_SQLITE_GRAPH_DDL)
        self._conn.commit()

    @classmethod
    def from_settings(cls, settings: Settings | None = None) -> GraphRepository:
        cfg = settings or get_settings()
        return cls(cfg, cfg.data_dir / "memory" / "graph" / "memory_graph.db")

    def close(self) -> None:
        self._conn.close()

    def checkpoint(self) -> None:
        self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        self._conn.commit()

    async def upsert_entity(
        self,
        *,
        entity_type: str,
        canonical_name: str,
        scope: str,
        owner_id: str,
        entity_id: str | None = None,
        aliases: list[str] | None = None,
        summary: str = "",
        properties: dict[str, Any] | None = None,
        sensitivity: str = "standard",
    ) -> str:
        await validate_entity_type(self._settings, entity_type)
        eid = entity_id or new_ulid("ent")
        slug = "-".join(canonical_name.lower().split())
        norm_key = f"{entity_type.lower()}:{slug}"
        now = _iso_now()

        self._conn.execute(
            """
            INSERT INTO Entity(
                id, entity_type, canonical_name, normalized_key, aliases_json,
                summary, properties_json, scope, owner_id, sensitivity,
                status, merged_into_id, type_version, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', '', 1, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                entity_type = excluded.entity_type,
                canonical_name = excluded.canonical_name,
                normalized_key = excluded.normalized_key,
                aliases_json = excluded.aliases_json,
                summary = CASE
                    WHEN excluded.summary != '' THEN excluded.summary
                    ELSE Entity.summary
                END,
                properties_json = excluded.properties_json,
                updated_at = excluded.updated_at
            """,
            (
                eid,
                entity_type,
                canonical_name,
                norm_key,
                json.dumps(list(aliases or [])),
                summary,
                json.dumps(properties or {}, sort_keys=True),
                scope,
                owner_id,
                sensitivity,
                now,
                now,
            ),
        )
        self._conn.commit()
        return eid

    def find_entity_by_normalized_key(
        self, normalized_key: str, *, scope: str, owner_id: str
    ) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM Entity WHERE normalized_key = ? AND scope = ? AND owner_id = ? "
            "AND status = 'active' LIMIT 1",
            (normalized_key, scope, owner_id),
        ).fetchone()
        return dict(row) if row is not None else None

    async def upsert_fact(
        self,
        *,
        predicate: str,
        subject_id: str,
        statement: str,
        scope: str,
        owner_id: str,
        fact_id: str | None = None,
        object_id: str = "",
        value_json: str = "",
        confidence: float = 0.9,
        source_tier: int = 2,
        source_type: str = "user",
        source_ref: str = "",
        sensitivity: str = "standard",
        valid_from: datetime | None = None,
    ) -> FactWriteResult:
        """Insert/merge a bi-temporal Fact applying single_active supersession/conflict rules."""
        cardinality = await get_predicate_cardinality(self._settings, predicate)
        fid = fact_id or new_ulid("fct")
        now = _iso_now()
        vf = _iso_now(valid_from)
        fp = compute_fact_fingerprint(
            scope=scope,
            owner_id=owner_id,
            subject_id=subject_id,
            predicate=predicate,
            object_id=object_id,
            value_json=value_json,
        )

        superseded_ids: list[str] = []
        conflict_ids: list[str] = []
        new_status = "active"

        if cardinality == "single_active":
            existing_rows = self._conn.execute(
                """
                SELECT id, fact_fingerprint, source_tier FROM Fact
                WHERE subject_id = ? AND predicate = ? AND scope = ? AND owner_id = ?
                  AND status = 'active' AND id != ?
                """,
                (subject_id, predicate, scope, owner_id, fid),
            ).fetchall()
            for row in existing_rows:
                if str(row["fact_fingerprint"]) == fp:
                    continue
                if source_tier <= int(row["source_tier"]):
                    superseded_ids.append(str(row["id"]))
                else:
                    conflict_ids.append(str(row["id"]))
                    new_status = "disputed"

        self._conn.execute(
            """
            INSERT INTO Fact(
                id, predicate, subject_id, object_id, value_json, statement,
                fact_fingerprint, valid_from, valid_to, recorded_at, superseded_at,
                status, confidence, source_tier, source_type, source_ref,
                cardinality_mode, scope, owner_id, sensitivity, type_version
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
            ON CONFLICT(id) DO UPDATE SET
                statement = excluded.statement,
                value_json = excluded.value_json,
                status = excluded.status,
                confidence = excluded.confidence,
                source_tier = excluded.source_tier,
                recorded_at = excluded.recorded_at
            """,
            (
                fid,
                predicate,
                subject_id,
                object_id,
                value_json,
                statement,
                fp,
                vf,
                now,
                new_status,
                float(confidence),
                int(source_tier),
                source_type,
                source_ref,
                cardinality,
                scope,
                owner_id,
                sensitivity,
            ),
        )

        self._conn.execute(
            "INSERT OR IGNORE INTO ABOUT_SUBJECT(fact_id, entity_id, role) "
            "VALUES (?, ?, 'subject')",
            (fid, subject_id),
        )
        if object_id:
            self._conn.execute(
                "INSERT OR IGNORE INTO ABOUT_OBJECT(fact_id, entity_id, role) "
                "VALUES (?, ?, 'object')",
                (fid, object_id),
            )
            self._conn.execute(
                """
                INSERT INTO RELATED(
                    src_entity_id, dst_entity_id, predicate, scope, owner_id,
                    active_fact_count, latest_fact_id, updated_at
                ) VALUES (?, ?, ?, ?, ?, 1, ?, ?)
                ON CONFLICT(src_entity_id, dst_entity_id, predicate, scope, owner_id)
                DO UPDATE SET
                    active_fact_count = RELATED.active_fact_count + 1,
                    latest_fact_id = excluded.latest_fact_id,
                    updated_at = excluded.updated_at
                """,
                (subject_id, object_id, predicate, scope, owner_id, fid, now),
            )

        for old_id in superseded_ids:
            self._conn.execute(
                "UPDATE Fact SET status = 'superseded', valid_to = ?, superseded_at = ? "
                "WHERE id = ?",
                (now, now, old_id),
            )
            self._conn.execute(
                "INSERT OR IGNORE INTO SUPERSEDES(new_fact_id, old_fact_id, reason, created_at) "
                "VALUES (?, ?, 'state_change', ?)",
                (fid, old_id, now),
            )

        for peer_id in conflict_ids:
            self._conn.execute(
                """
                INSERT OR IGNORE INTO CONFLICTS_WITH(
                    src_fact_id, dst_fact_id, conflict_type, resolution_status, detected_at
                ) VALUES (?, ?, 'exclusive_value', 'open', ?)
                """,
                (fid, peer_id, now),
            )

        self._conn.commit()
        self.recompute_entity_summary(subject_id)
        return FactWriteResult(
            fact_id=fid,
            status=new_status,
            fact_fingerprint=fp,
            superseded_ids=tuple(superseded_ids),
            conflict_ids=tuple(conflict_ids),
        )

    def retract_fact(self, fact_id: str) -> bool:
        row = self._conn.execute(
            "SELECT subject_id FROM Fact WHERE id = ?", (fact_id,)
        ).fetchone()
        if row is None:
            return False
        now = _iso_now()
        self._conn.execute(
            "UPDATE Fact SET status = 'retracted', valid_to = ?, superseded_at = ? WHERE id = ?",
            (now, now, fact_id),
        )
        self._conn.commit()
        self.recompute_entity_summary(str(row["subject_id"]))
        return True

    def recompute_entity_summary(self, entity_id: str) -> str:
        """Deterministically regenerate Entity.summary strictly from remaining active facts."""
        rows = self._conn.execute(
            """
            SELECT statement FROM Fact
            WHERE subject_id = ? AND status = 'active'
            ORDER BY source_tier ASC, recorded_at DESC
            LIMIT 5
            """,
            (entity_id,),
        ).fetchall()
        summary = "; ".join(str(r["statement"]) for r in rows if r["statement"])
        self._conn.execute(
            "UPDATE Entity SET summary = ?, updated_at = ? WHERE id = ?",
            (summary, _iso_now(), entity_id),
        )
        self._conn.commit()
        return summary

    def delete_fact(self, fact_id: str) -> tuple[bool, str | None, str]:
        row = self._conn.execute(
            "SELECT subject_id, fact_fingerprint FROM Fact WHERE id = ?", (fact_id,)
        ).fetchone()
        if row is None:
            return False, None, ""
        subject_id = str(row["subject_id"])
        fp = str(row["fact_fingerprint"] or "")
        self._conn.execute("DELETE FROM ABOUT_SUBJECT WHERE fact_id = ?", (fact_id,))
        self._conn.execute("DELETE FROM ABOUT_OBJECT WHERE fact_id = ?", (fact_id,))
        self._conn.execute(
            "DELETE FROM SUPERSEDES WHERE new_fact_id = ? OR old_fact_id = ?", (fact_id, fact_id)
        )
        self._conn.execute(
            "DELETE FROM CONFLICTS_WITH WHERE src_fact_id = ? OR dst_fact_id = ?",
            (fact_id, fact_id),
        )
        self._conn.execute("DELETE FROM DOCUMENTED_IN WHERE fact_id = ?", (fact_id,))
        self._conn.execute("DELETE FROM EXTRACTED_FROM WHERE fact_id = ?", (fact_id,))
        self._conn.execute("DELETE FROM Fact WHERE id = ?", (fact_id,))
        self._conn.commit()
        self.recompute_entity_summary(subject_id)
        self.checkpoint()
        return True, subject_id, fp

    def delete_entity(self, entity_id: str) -> bool:
        cur = self._conn.execute("DELETE FROM Entity WHERE id = ?", (entity_id,))
        self._conn.execute(
            "DELETE FROM RELATED WHERE src_entity_id = ? OR dst_entity_id = ?",
            (entity_id, entity_id),
        )
        self._conn.commit()
        self.checkpoint()
        return cur.rowcount > 0

    def get_open_conflicts_for(self, fact_ids: list[str]) -> list[dict[str, Any]]:
        if not fact_ids:
            return []
        placeholders = ",".join("?" for _ in fact_ids)
        rows = self._conn.execute(
            f"""
            SELECT DISTINCT f.* FROM Fact f
            JOIN CONFLICTS_WITH c
              ON (c.src_fact_id = f.id AND c.dst_fact_id IN ({placeholders}))
              OR (c.dst_fact_id = f.id AND c.src_fact_id IN ({placeholders}))
            WHERE c.resolution_status = 'open'
            """,  # noqa: S608
            [*fact_ids, *fact_ids],
        ).fetchall()
        return [dict(r) for r in rows]

    def query_facts(
        self,
        *,
        authorized_scope_keys: set[str],
        include_historical: bool = False,
        include_restricted: bool = False,
        query_text: str = "",
        limit: int = 30,
    ) -> list[dict[str, Any]]:
        allowed_statuses = (
            ("active", "historical", "superseded", "disputed")
            if include_historical
            else ("active", "disputed")
        )
        rows = self._conn.execute(
            "SELECT * FROM Fact ORDER BY source_tier ASC, recorded_at DESC"
        ).fetchall()
        q_tokens = {tok for tok in query_text.lower().split() if len(tok) >= 3}
        matched: list[dict[str, Any]] = []
        for row in rows:
            scope_key = f"{row['scope']}:{row['owner_id']}"
            if scope_key not in authorized_scope_keys:
                continue
            if str(row["status"]) not in allowed_statuses:
                continue
            if not include_restricted and str(row["sensitivity"]) == "restricted":
                continue
            stmt_lower = str(row["statement"]).lower()
            if q_tokens and not any(tok in stmt_lower for tok in q_tokens):
                continue
            matched.append(dict(row))
            if len(matched) >= limit:
                break
        return matched

    def get_entity_detail(self, entity_id: str) -> dict[str, Any] | None:
        row = self._conn.execute("SELECT * FROM Entity WHERE id = ?", (entity_id,)).fetchone()
        if row is None:
            return None
        facts = self._conn.execute(
            "SELECT id, predicate, statement, status, source_tier, valid_from, valid_to "
            "FROM Fact WHERE subject_id = ? ORDER BY recorded_at DESC",
            (entity_id,),
        ).fetchall()
        related = self._conn.execute(
            "SELECT dst_entity_id, predicate, active_fact_count FROM RELATED "
            "WHERE src_entity_id = ? LIMIT 25",
            (entity_id,),
        ).fetchall()
        return {
            **dict(row),
            "facts": [dict(f) for f in facts],
            "related": [dict(r) for r in related],
        }
