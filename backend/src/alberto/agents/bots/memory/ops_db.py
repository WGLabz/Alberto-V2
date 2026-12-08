"""Memory Agent domain-split SQLite ops (memory_meta.db, memory_queue.db, memory_audit.db)."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from alberto.core.config import Settings, get_settings
from alberto.core.db import MIGRATIONS_ROOT, apply_migrations, open_sqlite
from alberto.core.fs import ensure_secure_dir
from alberto.core.ids import new_ulid

MemoryOpsDbName = Literal["meta", "queue", "audit"]

BASELINE_ENTITY_TYPES: tuple[tuple[str, str], ...] = (
    ("Person", "Human individual, contact, or family member"),
    ("Project", "Software, personal, or household project"),
    ("Decision", "Recorded architectural or personal decision"),
    ("System", "Server, device, service, or software system"),
    ("Organization", "Company, team, or institution"),
    ("Preference", "Owner workflow or style preference"),
    ("Place", "Physical location or room"),
    ("Tool", "Software tool, integration, or library"),
)

BASELINE_PREDICATES: tuple[tuple[str, str, str], ...] = (
    ("WORKS_ON", "multi_active", "Subject works on project or task"),
    ("DECIDED", "multi_active", "Subject made a decision"),
    ("USES_TECHNOLOGY", "multi_active", "System or project uses technology"),
    ("PREFERS", "single_active", "Subject prefers a setting or approach"),
    ("LOCATED_IN", "single_active", "Subject is located in a place"),
    ("OWNED_BY", "single_active", "Asset or system is owned by subject"),
    ("DEPENDS_ON", "multi_active", "System or project depends on target"),
    ("REPLACED", "multi_active", "New choice replaced previous choice"),
    ("RELATED_TO", "multi_active", "General semantic relation"),
    ("HAS_ATTRIBUTE", "single_active", "Key-value attribute on entity"),
)


def memory_root(settings: Settings) -> Path:
    return settings.data_dir / "memory"


def memory_ops_db_path(settings: Settings, name: MemoryOpsDbName) -> Path:
    return memory_root(settings) / "ops" / f"memory_{name}.db"


def tombstones_journal_path(settings: Settings) -> Path:
    return memory_root(settings) / "journal" / "tombstones.jsonl"


async def migrate_memory_ops(
    settings: Settings | None = None,
    *,
    migrations_root: Path = MIGRATIONS_ROOT,
) -> dict[MemoryOpsDbName, int]:
    """Migrate memory_meta.db, memory_queue.db, and memory_audit.db + seed type_registry."""
    cfg = settings or get_settings()
    versions: dict[MemoryOpsDbName, int] = {}
    for name in ("meta", "queue", "audit"):
        db_path = memory_ops_db_path(cfg, name)
        mig_dir = migrations_root / "memory" / name
        versions[name] = await apply_migrations(db_path, mig_dir, secure_file=True)
    await seed_baseline_type_registry(cfg)
    return versions


async def seed_baseline_type_registry(settings: Settings) -> None:
    """Seed baseline entity_type and predicate rows into memory_meta.db."""
    meta_db = memory_ops_db_path(settings, "meta")
    async with open_sqlite(meta_db, secure_file=True) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            for name, desc in BASELINE_ENTITY_TYPES:
                await conn.execute(
                    """
                    INSERT OR IGNORE INTO type_registry(
                        kind, name, description, cardinality_mode, status, version
                    ) VALUES ('entity_type', ?, ?, 'multi_active', 'active', 1)
                    """,
                    (name, desc),
                )
            for name, card, desc in BASELINE_PREDICATES:
                await conn.execute(
                    """
                    INSERT OR IGNORE INTO type_registry(
                        kind, name, description, cardinality_mode, status, version
                    ) VALUES ('predicate', ?, ?, ?, 'active', 1)
                    """,
                    (name, desc, card),
                )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


_ENTITY_TYPE_SYNONYMS: dict[str, str] = {
    "human": "Person",
    "user": "Person",
    "individual": "Person",
    "contact": "Person",
    "family": "Person",
    "city": "Place",
    "country": "Place",
    "location": "Place",
    "room": "Place",
    "address": "Place",
    "company": "Organization",
    "team": "Organization",
    "org": "Organization",
    "employer": "Organization",
    "app": "Tool",
    "library": "Tool",
    "software": "Tool",
    "setting": "Preference",
    "habit": "Preference",
}


async def ensure_entity_type_registered(settings: Settings, entity_type: str) -> str:
    """Normalize synonym/PascalCase and idempotently register entity_type in type_registry."""
    raw = entity_type.strip()
    if not raw:
        return "Concept"
    low = raw.lower()
    if low in _ENTITY_TYPE_SYNONYMS:
        canonical = _ENTITY_TYPE_SYNONYMS[low]
    else:
        matched_base = next(
            (name for name, _ in BASELINE_ENTITY_TYPES if name.lower() == low),
            None,
        )
        if matched_base is not None:
            canonical = matched_base
        else:
            parts = [
                p
                for p in "".join(c if c.isalnum() else " " for c in raw).split()
                if p
            ]
            canonical = "".join(p[:1].upper() + p[1:] for p in parts) or "Concept"

    meta_db = memory_ops_db_path(settings, "meta")
    async with open_sqlite(meta_db, secure_file=True) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                """
                INSERT OR IGNORE INTO type_registry(
                    kind, name, description, cardinality_mode, status, version
                ) VALUES (
                    'entity_type', ?, 'Auto-registered entity type', 'multi_active', 'active', 1
                )
                """,
                (canonical,),
            )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise
    return canonical


async def ensure_predicate_registered(
    settings: Settings,
    predicate: str,
    *,
    cardinality_mode: str = "multi_active",
) -> str:
    """Normalize to UPPER_SNAKE_CASE and idempotently register a predicate in type_registry."""
    clean = "".join(c if c.isalnum() or c == "_" else "_" for c in predicate.strip().upper()).strip(
        "_"
    )
    while "__" in clean:
        clean = clean.replace("__", "_")
    if not clean:
        clean = "REMEMBERED_FACT"
    meta_db = memory_ops_db_path(settings, "meta")
    async with open_sqlite(meta_db, secure_file=True) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                """
                INSERT OR IGNORE INTO type_registry(
                    kind, name, description, cardinality_mode, status, version
                ) VALUES ('predicate', ?, 'Auto-registered memory predicate', ?, 'active', 1)
                """,
                (clean, cardinality_mode),
            )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise
    return clean


async def get_predicate_cardinality(settings: Settings, predicate: str) -> str:
    """Return 'single_active' or 'multi_active' for a registered predicate (raises if unknown)."""
    meta_db = memory_ops_db_path(settings, "meta")
    async with open_sqlite(meta_db, secure_file=True) as conn:
        async with conn.execute(
            "SELECT cardinality_mode FROM type_registry "
            "WHERE kind = 'predicate' AND name = ? AND status = 'active'",
            (predicate,),
        ) as cur:
            row = await cur.fetchone()
    if row is None:
        raise ValueError(f"Unregistered or inactive predicate: '{predicate}'")
    return str(row["cardinality_mode"])


async def validate_entity_type(settings: Settings, entity_type: str) -> None:
    """Ensure entity_type is registered and active in type_registry."""
    meta_db = memory_ops_db_path(settings, "meta")
    async with open_sqlite(meta_db, secure_file=True) as conn:
        async with conn.execute(
            "SELECT 1 FROM type_registry "
            "WHERE kind = 'entity_type' AND name = ? AND status = 'active'",
            (entity_type,),
        ) as cur:
            row = await cur.fetchone()
    if row is None:
        raise ValueError(f"Unregistered or inactive entity_type: '{entity_type}'")


def _append_tombstone_jsonl(path: Path, record: dict[str, Any]) -> None:
    ensure_secure_dir(path.parent, mode=0o700)
    line = (json.dumps(record, sort_keys=True) + "\n").encode("utf-8")
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        os.write(fd, line)
        os.fsync(fd)
    finally:
        os.close(fd)


async def write_tombstone(
    settings: Settings,
    *,
    target_id: str,
    target_kind: Literal["fact", "entity", "document", "scope"],
    scope: str,
    owner_id: str,
    content_fingerprint: str = "",
    deleted_by: str = "owner",
    backends_purged: dict[str, Any] | None = None,
) -> str:
    """Write durable tombstone to memory_meta.db (synchronous=FULL) AND tombstones.jsonl."""
    tmb_id = new_ulid("tmb")
    deleted_at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    meta_db = memory_ops_db_path(settings, "meta")
    async with open_sqlite(meta_db, secure_file=True) as conn:
        await conn.execute("PRAGMA synchronous = FULL;")
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                """
                INSERT INTO deletion_tombstones(
                    tombstone_id, target_id, target_kind, content_fingerprint,
                    scope, owner_id, deleted_by, deleted_at, backends_purged_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    tmb_id,
                    target_id,
                    target_kind,
                    content_fingerprint,
                    scope,
                    owner_id,
                    deleted_by,
                    deleted_at,
                    json.dumps(backends_purged or {}),
                ),
            )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise

    _append_tombstone_jsonl(
        tombstones_journal_path(settings),
        {
            "tombstone_id": tmb_id,
            "target_id": target_id,
            "target_kind": target_kind,
            "content_fingerprint": content_fingerprint,
            "scope": scope,
            "owner_id": owner_id,
            "deleted_by": deleted_by,
            "deleted_at": deleted_at,
        },
    )
    return tmb_id


async def is_tombstoned(
    settings: Settings,
    *,
    target_id: str | None = None,
    content_fingerprint: str | None = None,
) -> bool:
    """Return True if target_id or non-empty content_fingerprint has an active tombstone."""
    meta_db = memory_ops_db_path(settings, "meta")
    async with open_sqlite(meta_db, secure_file=True) as conn:
        if target_id:
            async with conn.execute(
                "SELECT 1 FROM deletion_tombstones WHERE target_id = ? LIMIT 1",
                (target_id,),
            ) as cur:
                if await cur.fetchone() is not None:
                    return True
        if content_fingerprint:
            async with conn.execute(
                "SELECT 1 FROM deletion_tombstones WHERE content_fingerprint = ? LIMIT 1",
                (content_fingerprint,),
            ) as cur:
                if await cur.fetchone() is not None:
                    return True
    return False


async def record_operation(
    settings: Settings,
    *,
    op_type: str,
    target_id: str,
    scope: str,
    owner_id: str,
    actor: str,
    job_id: str | None = None,
    before_hash: str | None = None,
    after_hash: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    """Append an audit row to memory_audit.db (never stores raw deleted text or secrets)."""
    audit_db = memory_ops_db_path(settings, "audit")
    created_at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    async with open_sqlite(audit_db, secure_file=True) as conn:
        await conn.execute(
            """
            INSERT INTO operation_journal(
                job_id, op_type, target_id, scope, owner_id, actor,
                before_hash, after_hash, metadata_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                job_id,
                op_type,
                target_id,
                scope,
                owner_id,
                actor,
                before_hash,
                after_hash,
                json.dumps(metadata or {}),
                created_at,
            ),
        )
