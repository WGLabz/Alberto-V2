"""Harvest, alias fusion, user-override lock, and provenance methods for GraphRepository."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Any


def _iso_now(dt: datetime | None = None) -> str:
    return (dt or datetime.now(UTC)).astimezone(UTC).isoformat().replace("+00:00", "Z")


class GraphHarvestMixin:
    """Mixin encapsulating Harvest alias, lock, vetting, purge, and provenance SQL helpers."""

    _conn: sqlite3.Connection

    def _ensure_harvest_columns(self) -> None:
        """Idempotently add additive Harvest/lock columns on existing graph DBs."""
        ent_cols = {
            str(r["name"]) for r in self._conn.execute("PRAGMA table_info(Entity)").fetchall()
        }
        if "locked_fields_json" not in ent_cols:
            self._conn.execute(
                "ALTER TABLE Entity ADD COLUMN locked_fields_json TEXT NOT NULL DEFAULT '[]'"
            )
        if "sources_json" not in ent_cols:
            self._conn.execute(
                "ALTER TABLE Entity ADD COLUMN sources_json TEXT NOT NULL DEFAULT '[]'"
            )
        fact_cols = {
            str(r["name"]) for r in self._conn.execute("PRAGMA table_info(Fact)").fetchall()
        }
        if "user_locked" not in fact_cols:
            self._conn.execute("ALTER TABLE Fact ADD COLUMN user_locked INTEGER NOT NULL DEFAULT 0")
        if "last_confirmed_at" not in fact_cols:
            self._conn.execute("ALTER TABLE Fact ADD COLUMN last_confirmed_at TEXT")
        if "sources_json" not in fact_cols:
            self._conn.execute(
                "ALTER TABLE Fact ADD COLUMN sources_json TEXT NOT NULL DEFAULT '[]'"
            )

    def add_alias(
        self,
        *,
        entity_id: str,
        kind: str,
        value: str,
        scope: str,
        owner_id: str,
    ) -> None:
        k = kind.strip().lower()
        v = value.strip().lower()
        if not k or not v:
            return
        self._conn.execute(
            """
            INSERT INTO EntityAlias(entity_id, kind, value, scope, owner_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(kind, value, scope, owner_id) DO UPDATE SET
                entity_id = excluded.entity_id
            """,
            (entity_id, k, v, scope, owner_id, _iso_now()),
        )
        self._conn.commit()

    def find_entity_by_alias(
        self, kind: str, value: str, *, scope: str, owner_id: str
    ) -> str | None:
        row = self._conn.execute(
            """
            SELECT a.entity_id FROM EntityAlias a
            JOIN Entity e ON e.id = a.entity_id AND e.status = 'active'
            WHERE a.kind = ? AND a.value = ? AND a.scope = ? AND a.owner_id = ?
            LIMIT 1
            """,
            (kind.strip().lower(), value.strip().lower(), scope, owner_id),
        ).fetchone()
        return str(row["entity_id"]) if row is not None else None

    def get_entity_card_info(self, entity_id: str) -> dict[str, Any] | None:
        """Return compact entity card fields (type, name, properties) for recall formatting."""
        row = self._conn.execute(
            "SELECT entity_type, canonical_name, properties_json FROM Entity "
            "WHERE id = ? AND status = 'active'",
            (entity_id,),
        ).fetchone()
        if row is None:
            return None
        try:
            props = json.loads(str(row["properties_json"] or "{}"))
        except ValueError:
            props = {}
        return {
            "entity_type": str(row["entity_type"]),
            "canonical_name": str(row["canonical_name"]),
            "properties": props if isinstance(props, dict) else {},
        }

    def get_facts_provenance_meta(self, fact_ids: list[str]) -> dict[str, dict[str, Any]]:
        """Return additive provenance/freshness metadata for a batch of fact IDs."""
        if not fact_ids:
            return {}
        placeholders = ",".join("?" for _ in fact_ids)
        rows = self._conn.execute(
            f"SELECT id, subject_id, source_type, source_ref, recorded_at, last_confirmed_at "  # noqa: S608
            f"FROM Fact WHERE id IN ({placeholders})",
            fact_ids,
        ).fetchall()
        return {
            str(r["id"]): {
                "subject_id": str(r["subject_id"] or ""),
                "source_type": str(r["source_type"] or ""),
                "source_ref": str(r["source_ref"] or ""),
                "recorded_at": str(r["recorded_at"] or ""),
                "last_confirmed_at": str(r["last_confirmed_at"] or ""),
            }
            for r in rows
        }

    def list_item_provenance_aliases(self) -> list[dict[str, str]]:
        """Return all EntityAlias rows with kind='item:<agent_id>' for reverse vetting."""
        rows = self._conn.execute(
            "SELECT entity_id, kind, value, scope, owner_id FROM EntityAlias "
            "WHERE kind LIKE 'item:%'"
        ).fetchall()
        return [
            {
                "entity_id": str(r["entity_id"]),
                "agent_id": str(r["kind"])[len("item:") :],
                "item_key": str(r["value"]),
                "scope": str(r["scope"]),
                "owner_id": str(r["owner_id"]),
            }
            for r in rows
        ]

    def _decrement_related_for_facts(self, fact_rows: list[sqlite3.Row]) -> None:
        for r in fact_rows:
            obj_id = str(r["object_id"] or "")
            if not obj_id:
                continue
            self._conn.execute(
                """
                UPDATE RELATED
                SET active_fact_count = MAX(0, active_fact_count - 1)
                WHERE src_entity_id = ? AND dst_entity_id = ? AND predicate = ?
                  AND scope = ? AND owner_id = ?
                """,
                (r["subject_id"], obj_id, r["predicate"], r["scope"], r["owner_id"]),
            )
        self._conn.execute("DELETE FROM RELATED WHERE active_fact_count <= 0")

    def close_stale_harvested_facts_for_entity(
        self, entity_id: str, *, now_iso: str, agent_id: str | None = None
    ) -> list[str]:
        """Close active non-locked harvested facts on an entity whose source item vanished."""
        clauses = [
            "subject_id = ?",
            "status = 'active'",
            "source_type = 'harvest'",
            "COALESCE(user_locked, 0) = 0",
        ]
        params: list[Any] = [entity_id]
        if agent_id:
            src_tag = f"integration:{agent_id}"
            clauses.append("(source_ref = ? OR sources_json LIKE ?)")
            params.extend([src_tag, f"%{src_tag}%"])
        where = " AND ".join(clauses)
        rows = self._conn.execute(
            f"SELECT id, subject_id, object_id, predicate, scope, owner_id "  # noqa: S608
            f"FROM Fact WHERE {where}",
            params,
        ).fetchall()
        ids = [str(r["id"]) for r in rows]
        if not ids:
            return []
        ph = ",".join("?" for _ in ids)
        self._conn.execute(
            f"UPDATE Fact SET status = 'closed', valid_to = COALESCE(valid_to, ?) "  # noqa: S608
            f"WHERE id IN ({ph})",
            [now_iso, *ids],
        )
        self._decrement_related_for_facts(rows)
        self._conn.commit()
        return ids

    def delete_item_provenance_alias(
        self, *, agent_id: str, item_key: str, scope: str, owner_id: str
    ) -> int:
        """Remove a stale `item:<agent_id>` provenance alias after reverse-vetting."""
        cur = self._conn.execute(
            "DELETE FROM EntityAlias WHERE kind = ? AND value = ? AND scope = ? AND owner_id = ?",
            (f"item:{agent_id}", item_key, scope, owner_id),
        )
        self._conn.commit()
        return int(cur.rowcount or 0)

    def purge_harvested_facts(self, *, agent_id: str | None = None) -> list[str]:
        """Delete non-locked harvested facts (for one agent_id or all; respects user_locked)."""
        clauses = ["source_type = 'harvest'", "COALESCE(user_locked, 0) = 0"]
        params: list[Any] = []
        if agent_id:
            src_tag = f"integration:{agent_id}"
            clauses.append("(source_ref = ? OR source_ref LIKE ? OR sources_json LIKE ?)")
            params.extend([src_tag, f"%{agent_id}%", f"%{agent_id}%"])
        where = " AND ".join(clauses)
        rows = self._conn.execute(
            f"SELECT id, subject_id, object_id, predicate, scope, owner_id, status "  # noqa: S608
            f"FROM Fact WHERE {where}",
            params,
        ).fetchall()
        ids = [str(r["id"]) for r in rows]
        if not ids:
            return []
        active_rows = [r for r in rows if str(r["status"]) == "active"]
        for fid in ids:
            self._conn.execute("DELETE FROM ABOUT_SUBJECT WHERE fact_id = ?", (fid,))
            self._conn.execute("DELETE FROM ABOUT_OBJECT WHERE fact_id = ?", (fid,))
            self._conn.execute("DELETE FROM Fact WHERE id = ?", (fid,))
        if active_rows:
            self._decrement_related_for_facts(active_rows)
        self._conn.commit()
        return ids

    def purge_harvest_only_entities(self, *, agent_id: str | None = None) -> list[str]:
        """Delete unlocked harvest-only non-Person entities with no remaining facts."""
        if agent_id:
            self._conn.execute(
                "DELETE FROM EntityAlias WHERE kind = ?",
                (f"item:{agent_id}",),
            )
        else:
            self._conn.execute("DELETE FROM EntityAlias WHERE kind LIKE 'item:%'")

        rows = self._conn.execute(
            "SELECT id, sources_json, locked_fields_json FROM Entity WHERE entity_type != 'Person'"
        ).fetchall()
        target_tag = f"integration:{agent_id}" if agent_id else None
        del_eids: list[str] = []
        for r in rows:
            eid = str(r["id"])
            try:
                srcs = json.loads(str(r["sources_json"] or "[]"))
                locks = json.loads(str(r["locked_fields_json"] or "[]"))
            except ValueError:
                continue
            if locks or not srcs:
                continue
            if target_tag is not None:
                if srcs != [target_tag]:
                    continue
            elif not all(str(s).startswith(("integration:", "harvest:", "harvest_")) for s in srcs):
                continue
            ref = self._conn.execute(
                "SELECT 1 FROM Fact WHERE subject_id = ? OR object_id = ? LIMIT 1",
                (eid, eid),
            ).fetchone()
            if ref is None:
                del_eids.append(eid)

        for eid in del_eids:
            self._conn.execute("DELETE FROM EntityAlias WHERE entity_id = ?", (eid,))
            self._conn.execute("DELETE FROM Entity WHERE id = ?", (eid,))
        self._conn.commit()
        return del_eids

    def release_lock(
        self,
        *,
        target_type: str,
        target_id: str,
        field: str | None = None,
    ) -> bool:
        """Release user-override lock(s) on an Entity or Fact so Harvest may update it again."""
        if target_type == "fact":
            cur = self._conn.execute(
                "UPDATE Fact SET user_locked = 0 WHERE id = ?",
                (target_id,),
            )
            self._conn.commit()
            return cur.rowcount > 0
        if target_type == "entity":
            row = self._conn.execute(
                "SELECT locked_fields_json FROM Entity WHERE id = ?",
                (target_id,),
            ).fetchone()
            if row is None:
                return False
            if field is None:
                new_locked: list[str] = []
            else:
                cur_locked = set(json.loads(str(row["locked_fields_json"] or "[]")))
                cur_locked.discard(field)
                new_locked = sorted(cur_locked)
            self._conn.execute(
                "UPDATE Entity SET locked_fields_json = ?, updated_at = ? WHERE id = ?",
                (json.dumps(new_locked), _iso_now(), target_id),
            )
            self._conn.commit()
            return True
        return False

    def prune_stale_harvested_facts(self, *, older_than_days: int = 180) -> int:
        """Expire unreferenced, non-locked harvested facts older than N days (D25)."""
        cutoff = _iso_now(datetime.now(UTC) - timedelta(days=max(30, int(older_than_days))))
        cur = self._conn.execute(
            """
            UPDATE Fact
            SET status = 'expired', valid_to = COALESCE(valid_to, ?)
            WHERE source_type = 'harvest'
              AND status = 'active'
              AND user_locked = 0
              AND COALESCE(last_confirmed_at, recorded_at) < ?
            """,
            (_iso_now(), cutoff),
        )
        self._conn.commit()
        return cur.rowcount
