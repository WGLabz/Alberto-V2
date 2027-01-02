"""GraphRepository & Bi-Temporal Engine (LadybugDB primary + SQLite WAL fallback per R-02)."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from alberto.agents.bots.memory.graph_harvest import GraphHarvestMixin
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

CREATE TABLE IF NOT EXISTS EntityAlias (
    entity_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    value TEXT NOT NULL,
    scope TEXT NOT NULL,
    owner_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (kind, value, scope, owner_id)
);
CREATE INDEX IF NOT EXISTS idx_entity_alias_eid ON EntityAlias(entity_id);
"""


def _normalize_statement(text: str) -> str:
    return " ".join(text.strip().lower().split())


def compute_fact_fingerprint(
    *,
    scope: str,
    owner_id: str,
    subject_id: str,
    predicate: str,
    object_id: str,
    value_json: str,
    statement: str = "",
) -> str:
    payload: dict[str, str] = {
        "scope": scope,
        "owner_id": owner_id,
        "subject_id": subject_id,
        "predicate": predicate,
        "object_id": object_id,
        "value_json": value_json,
    }
    if not object_id and not value_json and statement:
        payload["statement_norm"] = _normalize_statement(statement)
    raw = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _iso_now(dt: datetime | None = None) -> str:
    return (dt or datetime.now(UTC)).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


@dataclass(frozen=True)
class FactWriteResult:
    fact_id: str
    status: str
    fact_fingerprint: str
    superseded_ids: tuple[str, ...] = ()
    conflict_ids: tuple[str, ...] = ()
    locked_conflict: dict[str, Any] | None = None


class GraphRepository(GraphHarvestMixin):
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
        self._ensure_harvest_columns()
        self._conn.commit()
        self.deduplicate_active_facts()

    def deduplicate_active_facts(self) -> int:
        """Remove exact duplicate active facts sharing (scope, owner, subject, predicate, stmt)."""
        rows = self._conn.execute(
            """
            SELECT id, scope, owner_id, subject_id, predicate, object_id, value_json, statement
            FROM Fact
            WHERE status = 'active'
            ORDER BY source_tier ASC, recorded_at ASC
            """
        ).fetchall()
        seen: set[tuple[str, str, str, str, str, str, str]] = set()
        dup_ids: list[str] = []
        for r in rows:
            key = (
                str(r["scope"]),
                str(r["owner_id"]),
                str(r["subject_id"]),
                str(r["predicate"]),
                str(r["object_id"] or ""),
                str(r["value_json"] or ""),
                _normalize_statement(str(r["statement"] or "")),
            )
            if key in seen:
                dup_ids.append(str(r["id"]))
            else:
                seen.add(key)
        for did in dup_ids:
            self._conn.execute("DELETE FROM ABOUT_SUBJECT WHERE fact_id = ?", (did,))
            self._conn.execute("DELETE FROM ABOUT_OBJECT WHERE fact_id = ?", (did,))
            self._conn.execute("DELETE FROM Fact WHERE id = ?", (did,))
        if dup_ids:
            self._conn.commit()
        return len(dup_ids)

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
        origin: str = "chat",
        source: str | None = None,
        conflicts_out: list[dict[str, Any]] | None = None,
    ) -> str:
        await validate_entity_type(self._settings, entity_type)
        eid = entity_id or new_ulid("ent")
        now = _iso_now()

        existing = self._conn.execute(
            "SELECT entity_type, canonical_name, summary, properties_json, "
            "locked_fields_json, sources_json, scope, owner_id FROM Entity WHERE id = ?",
            (eid,),
        ).fetchone()

        eff_type = entity_type
        eff_name = canonical_name
        eff_summary = summary
        eff_scope = scope
        eff_owner_id = owner_id
        eff_props: dict[str, Any] = dict(properties or {})
        locked_fields: set[str] = set()
        sources: set[str] = set()

        if existing is not None:
            locked_fields = set(json.loads(str(existing["locked_fields_json"] or "[]")))
            sources = set(json.loads(str(existing["sources_json"] or "[]")))
            prev_props = json.loads(str(existing["properties_json"] or "{}"))
            if not isinstance(prev_props, dict):
                prev_props = {}

            if origin == "user":
                if eff_type != str(existing["entity_type"]):
                    locked_fields.add("entity_type")
                if eff_name != str(existing["canonical_name"]):
                    locked_fields.add("canonical_name")
                if eff_summary and eff_summary != str(existing["summary"]):
                    locked_fields.add("summary")
                for pk, pv in eff_props.items():
                    if prev_props.get(pk) != pv:
                        locked_fields.add(f"properties.{pk}")
                merged_props = {**prev_props, **eff_props}
            elif origin == "harvest":
                eff_scope = str(existing["scope"])
                eff_owner_id = str(existing["owner_id"])
                if "entity_type" in locked_fields and eff_type != str(existing["entity_type"]):
                    if conflicts_out is not None:
                        conflicts_out.append(
                            {
                                "entity_id": eid,
                                "field": "entity_type",
                                "locked_value": existing["entity_type"],
                                "proposed_value": eff_type,
                                "source": source or "",
                            }
                        )
                    eff_type = str(existing["entity_type"])
                if "canonical_name" in locked_fields and eff_name != str(
                    existing["canonical_name"]
                ):
                    if conflicts_out is not None:
                        conflicts_out.append(
                            {
                                "entity_id": eid,
                                "field": "canonical_name",
                                "locked_value": existing["canonical_name"],
                                "proposed_value": eff_name,
                                "source": source or "",
                            }
                        )
                    eff_name = str(existing["canonical_name"])
                if (
                    "summary" in locked_fields
                    and eff_summary
                    and eff_summary != str(existing["summary"])
                ):
                    if conflicts_out is not None:
                        conflicts_out.append(
                            {
                                "entity_id": eid,
                                "field": "summary",
                                "locked_value": existing["summary"],
                                "proposed_value": eff_summary,
                                "source": source or "",
                            }
                        )
                    eff_summary = str(existing["summary"])
                merged_props = dict(prev_props)
                for pk, pv in eff_props.items():
                    if f"properties.{pk}" in locked_fields and prev_props.get(pk) != pv:
                        if conflicts_out is not None:
                            conflicts_out.append(
                                {
                                    "entity_id": eid,
                                    "field": f"properties.{pk}",
                                    "locked_value": prev_props.get(pk),
                                    "proposed_value": pv,
                                    "source": source or "",
                                }
                            )
                        continue
                    merged_props[pk] = pv
            else:
                merged_props = {**prev_props, **eff_props} if eff_props else prev_props
            eff_props = merged_props

        if source:
            sources.add(source)

        slug = "-".join(eff_name.lower().split())
        norm_key = f"{eff_type.lower()}:{slug}"

        self._conn.execute(
            """
            INSERT INTO Entity(
                id, entity_type, canonical_name, normalized_key, aliases_json,
                summary, properties_json, locked_fields_json, sources_json,
                scope, owner_id, sensitivity,
                status, merged_into_id, type_version, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', '', 1, ?, ?)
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
                locked_fields_json = excluded.locked_fields_json,
                sources_json = excluded.sources_json,
                scope = excluded.scope,
                owner_id = excluded.owner_id,
                updated_at = excluded.updated_at
            """,
            (
                eid,
                eff_type,
                eff_name,
                norm_key,
                json.dumps(list(aliases or [])),
                eff_summary,
                json.dumps(eff_props, sort_keys=True),
                json.dumps(sorted(locked_fields)),
                json.dumps(sorted(sources)),
                eff_scope,
                eff_owner_id,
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
        origin: str = "chat",
        source: str | None = None,
    ) -> FactWriteResult:
        """Insert/merge bi-temporal Fact with supersession, conflict & lock rules."""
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
            statement=statement,
        )

        # Idempotent deduplication: if an identical active fact already exists, update in place
        norm_stmt = _normalize_statement(statement)
        active_matches = self._conn.execute(
            """
            SELECT id, fact_fingerprint, statement, confidence, source_tier,
                   user_locked, sources_json
            FROM Fact
            WHERE subject_id = ? AND predicate = ? AND scope = ? AND owner_id = ?
              AND status = 'active'
            ORDER BY source_tier ASC, recorded_at ASC
            """,
            (subject_id, predicate, scope, owner_id),
        ).fetchall()
        for existing in active_matches:
            same_fp = str(existing["fact_fingerprint"]) == fp and bool(object_id or value_json)
            same_stmt = _normalize_statement(str(existing["statement"])) == norm_stmt
            if same_fp or same_stmt:
                existing_id = str(existing["id"])
                if origin == "harvest" and int(existing["user_locked"] or 0) == 1 and not same_stmt:
                    return FactWriteResult(
                        fact_id=existing_id,
                        status="locked_conflict",
                        fact_fingerprint=fp,
                        locked_conflict={
                            "fact_id": existing_id,
                            "subject_id": subject_id,
                            "predicate": predicate,
                            "locked_value": str(existing["statement"]),
                            "proposed_value": statement,
                            "source": source or "",
                        },
                    )
                srcs = set(json.loads(str(existing["sources_json"] or "[]")))
                if source:
                    srcs.add(source)
                best_conf = max(float(existing["confidence"]), float(confidence))
                if len(srcs) >= 2:
                    best_conf = max(best_conf, 0.95)
                best_tier = min(int(existing["source_tier"]), int(source_tier))
                new_locked = 1 if origin == "user" else int(existing["user_locked"] or 0)
                self._conn.execute(
                    "UPDATE Fact SET confidence = ?, source_tier = ?, fact_fingerprint = ?, "
                    "last_confirmed_at = ?, sources_json = ?, user_locked = ? WHERE id = ?",
                    (
                        best_conf,
                        best_tier,
                        fp,
                        now,
                        json.dumps(sorted(srcs)),
                        new_locked,
                        existing_id,
                    ),
                )
                self._conn.commit()
                return FactWriteResult(
                    fact_id=existing_id,
                    status="active",
                    fact_fingerprint=fp,
                )

        # User-override lock guard for harvest origin (Python-enforced, D11)
        if origin == "harvest":
            locked_rows = self._conn.execute(
                """
                SELECT id, object_id, statement, status FROM Fact
                WHERE subject_id = ? AND predicate = ? AND scope = ? AND owner_id = ?
                  AND user_locked = 1
                """,
                (subject_id, predicate, scope, owner_id),
            ).fetchall()
            for lrow in locked_rows:
                if cardinality == "single_active" or str(lrow["object_id"] or "") == object_id:
                    return FactWriteResult(
                        fact_id=str(lrow["id"]),
                        status="locked_conflict",
                        fact_fingerprint=fp,
                        locked_conflict={
                            "fact_id": str(lrow["id"]),
                            "subject_id": subject_id,
                            "predicate": predicate,
                            "locked_value": str(lrow["statement"]),
                            "proposed_value": statement,
                            "source": source or "",
                        },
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

        init_sources = json.dumps([source] if source else [])
        init_locked = 1 if origin == "user" else 0
        self._conn.execute(
            """
            INSERT INTO Fact(
                id, predicate, subject_id, object_id, value_json, statement,
                fact_fingerprint, valid_from, valid_to, recorded_at, superseded_at,
                status, confidence, source_tier, source_type, source_ref,
                cardinality_mode, scope, owner_id, sensitivity, type_version,
                user_locked, last_confirmed_at, sources_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                statement = excluded.statement,
                value_json = excluded.value_json,
                status = excluded.status,
                confidence = excluded.confidence,
                source_tier = excluded.source_tier,
                recorded_at = excluded.recorded_at,
                last_confirmed_at = excluded.last_confirmed_at,
                user_locked = CASE
                    WHEN excluded.user_locked = 1 THEN 1
                    ELSE Fact.user_locked
                END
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
                source_type if origin != "harvest" else "harvest",
                source or source_ref,
                cardinality,
                scope,
                owner_id,
                sensitivity,
                init_locked,
                now,
                init_sources,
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
        row = self._conn.execute("SELECT subject_id FROM Fact WHERE id = ?", (fact_id,)).fetchone()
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

    def get_fact_scope(self, fact_id: str) -> tuple[str, str] | None:
        """Return (scope, owner_id) for a fact ID, or None if not found."""
        row = self._conn.execute(
            "SELECT scope, owner_id FROM Fact WHERE id = ?", (fact_id,)
        ).fetchone()
        if row is None:
            return None
        return str(row["scope"] or "global"), str(row["owner_id"] or "system")

    def get_entity_scope(self, entity_id: str) -> tuple[str, str] | None:
        """Return (scope, owner_id) for an entity ID, or None if not found."""
        row = self._conn.execute(
            "SELECT scope, owner_id FROM Entity WHERE id = ?", (entity_id,)
        ).fetchone()
        if row is None:
            return None
        return str(row["scope"] or "global"), str(row["owner_id"] or "system")

    def retract_matching_facts(
        self,
        *,
        subject_id: str,
        predicate: str,
        scope: str,
        owner_id: str,
        object_id: str | None = None,
    ) -> int:
        """Retract active facts matching (subject_id, predicate, scope, owner_id[, object_id])."""
        if object_id is not None:
            rows = self._conn.execute(
                "SELECT id FROM Fact WHERE subject_id = ? AND predicate = ? "
                "AND scope = ? AND owner_id = ? AND object_id = ? AND status = 'active'",
                (subject_id, predicate, scope, owner_id, object_id),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT id FROM Fact WHERE subject_id = ? AND predicate = ? "
                "AND scope = ? AND owner_id = ? AND status = 'active'",
                (subject_id, predicate, scope, owner_id),
            ).fetchall()
        count = 0
        for r in rows:
            if self.retract_fact(str(r["id"])):
                count += 1
        return count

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
        _stop = {
            "the",
            "and",
            "for",
            "are",
            "was",
            "were",
            "has",
            "have",
            "had",
            "who",
            "what",
            "when",
            "where",
            "why",
            "how",
            "from",
            "with",
            "this",
            "that",
            "about",
            "into",
            "your",
            "you",
            "can",
            "does",
            "did",
            "not",
            "but",
            "all",
            "any",
            "our",
            "out",
            "now",
        }
        q_tokens = {tok.strip("?!.,;:\"'()[]") for tok in query_text.lower().split()}
        q_tokens = {tok for tok in q_tokens if len(tok) >= 3 and tok not in _stop}
        matched: list[dict[str, Any]] = []
        if query_text.strip() and not q_tokens:
            return []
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

    def get_entity_detail(
        self,
        entity_id: str,
        *,
        authorized_scope_keys: set[str] | None = None,
    ) -> dict[str, Any] | None:
        row = self._conn.execute("SELECT * FROM Entity WHERE id = ?", (entity_id,)).fetchone()
        if row is None:
            return None
        if (
            authorized_scope_keys is not None
            and f"{row['scope']}:{row['owner_id']}" not in authorized_scope_keys
        ):
            return None
        facts = self._conn.execute(
            "SELECT id, predicate, statement, scope, owner_id, "
            "status, source_tier, valid_from, valid_to "
            "FROM Fact WHERE subject_id = ? ORDER BY recorded_at DESC",
            (entity_id,),
        ).fetchall()
        filtered_facts = [
            dict(f)
            for f in facts
            if authorized_scope_keys is None
            or f"{f['scope']}:{f['owner_id']}" in authorized_scope_keys
        ]
        related = self._conn.execute(
            "SELECT dst_entity_id, predicate, active_fact_count FROM RELATED "
            "WHERE src_entity_id = ? LIMIT 25",
            (entity_id,),
        ).fetchall()
        return {
            **dict(row),
            "facts": filtered_facts,
            "related": [dict(r) for r in related],
        }

    def list_entity_index(
        self,
        *,
        authorized_scope_keys: set[str],
        limit: int = 50,
    ) -> list[dict[str, str]]:
        """Return compact active entity catalog (id, canonical_name, entity_type) for reuse."""
        rows = self._conn.execute(
            "SELECT id, canonical_name, entity_type, scope, owner_id "
            "FROM Entity WHERE status = 'active' ORDER BY updated_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        out: list[dict[str, str]] = []
        for r in rows:
            if f"{r['scope']}:{r['owner_id']}" not in authorized_scope_keys:
                continue
            out.append(
                {
                    "id": str(r["id"]),
                    "canonical_name": str(r["canonical_name"]),
                    "entity_type": str(r["entity_type"]),
                }
            )
        return out

    def get_graph_snapshot(
        self,
        *,
        authorized_scope_keys: set[str],
        as_of: str | None = None,
        entity_id: str | None = None,
        include_historical: bool = True,
        limit_entities: int = 80,
        limit_facts: int = 500,
    ) -> dict[str, Any]:
        """Return interactive knowledge graph nodes, edges, facts, and bi-temporal timeline."""
        ent_rows = self._conn.execute(
            "SELECT id, entity_type, canonical_name, summary, properties_json, "
            "locked_fields_json, scope, owner_id, status "
            "FROM Entity WHERE status = 'active' ORDER BY updated_at DESC LIMIT ?",
            (limit_entities,),
        ).fetchall()
        entities_by_id: dict[str, dict[str, Any]] = {}
        for r in ent_rows:
            if f"{r['scope']}:{r['owner_id']}" not in authorized_scope_keys:
                continue
            try:
                props_val = json.loads(str(r["properties_json"] or "{}"))
            except ValueError:
                props_val = {}
            try:
                locked_val = json.loads(str(r["locked_fields_json"] or "[]"))
            except ValueError:
                locked_val = []
            entities_by_id[str(r["id"])] = {
                "id": str(r["id"]),
                "label": str(r["canonical_name"]),
                "entity_type": str(r["entity_type"]),
                "summary": str(r["summary"] or ""),
                "properties": props_val if isinstance(props_val, dict) else {},
                "locked_fields": locked_val if isinstance(locked_val, list) else [],
                "fact_count": 0,
                "active_fact_count": 0,
            }

        fact_rows = self._conn.execute(
            "SELECT id, predicate, subject_id, object_id, statement, status, "
            "source_tier, confidence, valid_from, valid_to, recorded_at, superseded_at, "
            "user_locked, scope, owner_id FROM Fact ORDER BY recorded_at DESC LIMIT ?",
            (limit_facts,),
        ).fetchall()

        timeline_set: set[str] = set()
        scoped_facts: list[dict[str, Any]] = []
        for r in fact_rows:
            if f"{r['scope']}:{r['owner_id']}" not in authorized_scope_keys:
                continue
            fdict = dict(r)
            for ts_key in ("recorded_at", "valid_from", "superseded_at"):
                val = fdict.get(ts_key)
                if val:
                    timeline_set.add(str(val))
            scoped_facts.append(fdict)

        def _effective_start(fact: dict[str, Any]) -> str:
            return str(fact.get("valid_from") or fact.get("recorded_at") or "")

        def _is_active_at(fact: dict[str, Any], ts: str | None) -> bool:
            if ts is None:
                return str(fact["status"]) in ("active", "disputed")
            start = _effective_start(fact)
            if start and start > ts:
                return False
            v_to = str(fact.get("valid_to") or "")
            if v_to and v_to <= ts:
                return False
            if not v_to:
                sup = str(fact.get("superseded_at") or "")
                if sup and sup <= ts:
                    return False
            return True

        filtered_facts: list[dict[str, Any]] = []
        for fact in scoped_facts:
            start = _effective_start(fact)
            if as_of is not None and start and start > as_of:
                continue
            active_now = _is_active_at(fact, as_of)
            if not include_historical and not active_now:
                continue
            fact_out = {
                "id": str(fact["id"]),
                "predicate": str(fact["predicate"]),
                "subject_id": str(fact["subject_id"]),
                "object_id": str(fact["object_id"] or ""),
                "statement": str(fact["statement"]),
                "status": str(fact["status"]),
                "source_tier": int(fact["source_tier"]),
                "confidence": float(fact["confidence"]),
                "valid_from": fact["valid_from"],
                "valid_to": fact["valid_to"],
                "recorded_at": str(fact["recorded_at"]),
                "superseded_at": fact["superseded_at"],
                "active_at_as_of": active_now,
                "user_locked": bool(fact.get("user_locked")),
            }
            filtered_facts.append(fact_out)

        # Hydrate any entities referenced by facts that fell outside limit_entities
        # (also handles case-insensitive ID matches like lowercase ULIDs)
        lower_to_canonical: dict[str, str] = {eid.lower(): eid for eid in entities_by_id}
        missing_lower = {
            nid.lower()
            for f in filtered_facts
            for nid in (f["subject_id"], f["object_id"])
            if nid and nid.lower() not in lower_to_canonical
        }
        if missing_lower:
            ph = ",".join("?" for _ in missing_lower)
            cols = (
                "id, entity_type, canonical_name, summary, properties_json, "
                "locked_fields_json, scope, owner_id"
            )
            extra_sql = f"SELECT {cols} FROM Entity WHERE status = 'active' AND LOWER(id) IN ({ph})"  # noqa: S608, E501
            extra_rows = self._conn.execute(extra_sql, tuple(missing_lower)).fetchall()
            for r in extra_rows:
                if f"{r['scope']}:{r['owner_id']}" not in authorized_scope_keys:
                    continue
                eid = str(r["id"])
                try:
                    props_val = json.loads(str(r["properties_json"] or "{}"))
                except ValueError:
                    props_val = {}
                try:
                    locked_val = json.loads(str(r["locked_fields_json"] or "[]"))
                except ValueError:
                    locked_val = []
                entities_by_id[eid] = {
                    "id": eid,
                    "label": str(r["canonical_name"]),
                    "entity_type": str(r["entity_type"]),
                    "summary": str(r["summary"] or ""),
                    "properties": props_val if isinstance(props_val, dict) else {},
                    "locked_fields": locked_val if isinstance(locked_val, list) else [],
                    "fact_count": 0,
                    "active_fact_count": 0,
                }
                lower_to_canonical[eid.lower()] = eid

        # Normalize fact subject/object IDs to their canonical Entity IDs
        for f in filtered_facts:
            if f["subject_id"] and f["subject_id"].lower() in lower_to_canonical:
                f["subject_id"] = lower_to_canonical[f["subject_id"].lower()]
            if f["object_id"] and f["object_id"].lower() in lower_to_canonical:
                f["object_id"] = lower_to_canonical[f["object_id"].lower()]

        # Aggregate edges from RELATED + entity-to-entity facts
        edge_map: dict[tuple[str, str, str], dict[str, Any]] = {}
        rel_rows = self._conn.execute(
            "SELECT src_entity_id, dst_entity_id, predicate, scope, owner_id, active_fact_count "
            "FROM RELATED LIMIT 250"
        ).fetchall()
        for r in rel_rows:
            if f"{r['scope']}:{r['owner_id']}" not in authorized_scope_keys:
                continue
            src = str(r["src_entity_id"])
            dst = str(r["dst_entity_id"])
            pred = str(r["predicate"])
            if src in entities_by_id and dst in entities_by_id:
                edge_map[(src, dst, pred)] = {
                    "id": f"e:{src}:{pred}:{dst}",
                    "source": src,
                    "target": dst,
                    "predicate": pred,
                    "fact_count": int(r["active_fact_count"]),
                    "active": as_of is None,
                }

        for fact in filtered_facts:
            subj = fact["subject_id"]
            obj = fact["object_id"]
            if subj in entities_by_id:
                entities_by_id[subj]["fact_count"] += 1
                if fact["active_at_as_of"]:
                    entities_by_id[subj]["active_fact_count"] += 1
            if subj and obj and subj in entities_by_id and obj in entities_by_id:
                key = (subj, obj, fact["predicate"])
                if key not in edge_map:
                    edge_map[key] = {
                        "id": f"e:{subj}:{fact['predicate']}:{obj}",
                        "source": subj,
                        "target": obj,
                        "predicate": fact["predicate"],
                        "fact_count": 0,
                        "active": False,
                    }
                edge_map[key]["fact_count"] = max(edge_map[key]["fact_count"], 1)
                if fact["active_at_as_of"]:
                    edge_map[key]["active"] = True

        # Optional 1-hop neighborhood filter
        if entity_id:
            neighbor_ids = {entity_id}
            for e in edge_map.values():
                if e["source"] == entity_id:
                    neighbor_ids.add(e["target"])
                elif e["target"] == entity_id:
                    neighbor_ids.add(e["source"])
            filtered_facts = [
                f
                for f in filtered_facts
                if f["subject_id"] in neighbor_ids or f["object_id"] in neighbor_ids
            ]
            nodes = [n for nid, n in entities_by_id.items() if nid in neighbor_ids]
            edges = [
                e
                for e in edge_map.values()
                if e["source"] in neighbor_ids and e["target"] in neighbor_ids
            ]
        else:
            nodes = list(entities_by_id.values())
            edges = list(edge_map.values())

        return {
            "as_of": as_of,
            "entity_id": entity_id,
            "nodes": nodes,
            "edges": edges,
            "facts": filtered_facts,
            "timeline_points": sorted(timeline_set),
        }

    @staticmethod
    def _row_to_place(row: sqlite3.Row) -> dict[str, Any]:
        try:
            aliases = json.loads(str(row["aliases_json"] or "[]"))
            if not isinstance(aliases, list):
                aliases = []
        except Exception:
            aliases = []
        try:
            props = json.loads(str(row["properties_json"] or "{}"))
            if not isinstance(props, dict):
                props = {}
        except Exception:
            props = {}
        raw_lat = props.get("lat")
        raw_lon = props.get("lon")
        lat: float | None = None
        lon: float | None = None
        if isinstance(raw_lat, (int, float)) and isinstance(raw_lon, (int, float)):
            lat = float(raw_lat)
            lon = float(raw_lon)
        return {
            "id": str(row["id"]),
            "name": str(row["canonical_name"]),
            "aliases": [str(a).strip() for a in aliases if str(a).strip()],
            "lat": lat,
            "lon": lon,
            "pinned": lat is not None and lon is not None,
            "address": str(props.get("address") or ""),
            "category": str(props.get("category") or "other"),
            "is_default_origin": bool(props.get("is_default_origin", False)),
            "pin_source": str(
                props.get("pin_source") or ("map_pin" if lat is not None else "graph")
            ),
            "scope": str(row["scope"]),
            "owner_id": str(row["owner_id"]),
            "summary": str(row["summary"] or ""),
            "updated_at": str(row["updated_at"]),
        }

    def list_places(
        self,
        *,
        authorized_scope_keys: set[str],
        include_unpinned: bool = True,
    ) -> list[dict[str, Any]]:
        """List active Place entities visible to authorized_scope_keys."""
        rows = self._conn.execute(
            "SELECT * FROM Entity WHERE entity_type = 'Place' AND status = 'active' "
            "ORDER BY updated_at DESC"
        ).fetchall()
        places: list[dict[str, Any]] = []
        for row in rows:
            if f"{row['scope']}:{row['owner_id']}" not in authorized_scope_keys:
                continue
            item = self._row_to_place(row)
            if not include_unpinned and not item["pinned"]:
                continue
            places.append(item)
        places.sort(
            key=lambda p: (
                not p["is_default_origin"],
                not p["pinned"],
                p["name"].lower(),
            )
        )
        return places

    def get_place(
        self,
        entity_id: str,
        *,
        authorized_scope_keys: set[str],
    ) -> dict[str, Any] | None:
        """Fetch a single active Place entity if within authorized_scope_keys."""
        row = self._conn.execute(
            "SELECT * FROM Entity WHERE id = ? AND entity_type = 'Place' AND status = 'active'",
            (entity_id,),
        ).fetchone()
        if row is None:
            return None
        if f"{row['scope']}:{row['owner_id']}" not in authorized_scope_keys:
            return None
        return self._row_to_place(row)

    def get_entity_properties(self, entity_id: str) -> dict[str, Any]:
        """Return parsed properties_json dict for an Entity row (empty dict if missing)."""
        row = self._conn.execute(
            "SELECT properties_json FROM Entity WHERE id = ?",
            (entity_id,),
        ).fetchone()
        if row is None:
            return {}
        try:
            parsed = json.loads(str(row["properties_json"] or "{}"))
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}

    def clear_default_origin(
        self,
        *,
        scope: str,
        owner_id: str,
        exclude_id: str | None = None,
    ) -> None:
        """Unset is_default_origin on other Place entities in the same (scope, owner_id)."""
        rows = self._conn.execute(
            "SELECT id, properties_json FROM Entity "
            "WHERE entity_type = 'Place' AND status = 'active' AND scope = ? AND owner_id = ?",
            (scope, owner_id),
        ).fetchall()
        now = _iso_now()
        changed = False
        for row in rows:
            eid = str(row["id"])
            if exclude_id and eid == exclude_id:
                continue
            try:
                props = json.loads(str(row["properties_json"] or "{}"))
            except json.JSONDecodeError:
                continue
            if isinstance(props, dict) and props.get("is_default_origin"):
                props["is_default_origin"] = False
                self._conn.execute(
                    "UPDATE Entity SET properties_json = ?, updated_at = ? WHERE id = ?",
                    (json.dumps(props, sort_keys=True), now, eid),
                )
                changed = True
        if changed:
            self._conn.commit()
