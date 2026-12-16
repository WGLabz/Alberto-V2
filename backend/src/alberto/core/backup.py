"""Unified Passphrase-Encrypted Whole-System Backup & Anti-Resurrection Restore (P2-06)."""

from __future__ import annotations

import base64
import io
import json
import secrets
import sqlite3
import tarfile
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from argon2.low_level import Type as Argon2Type
from argon2.low_level import hash_secret_raw
from cryptography.fernet import Fernet

from alberto.agents.bots.memory.graph import GraphRepository
from alberto.agents.bots.memory.markdown import MarkdownManager
from alberto.agents.bots.memory.ops_db import tombstones_journal_path
from alberto.core.config import Settings
from alberto.core.fs import atomic_write_bytes, ensure_secure_dir

_MAGIC = b"ALBERTO_BACKUP_V1\n"
_CONTROL_BACKUP_DBS = ("registry", "vault", "auth", "automation", "clock")


def _derive_fernet_key(passphrase: str, salt: bytes) -> bytes:
    raw = hash_secret_raw(
        secret=passphrase.encode("utf-8"),
        salt=salt,
        time_cost=2,
        memory_cost=65536,
        parallelism=1,
        hash_len=32,
        type=Argon2Type.ID,
    )
    return base64.urlsafe_b64encode(raw)


def _vacuum_sqlite_snapshot(src_db: Path, dst_db: Path) -> None:
    dst_db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(src_db))
    try:
        escaped = str(dst_db).replace("'", "''")
        conn.execute(f"VACUUM INTO '{escaped}';")
    finally:
        conn.close()


def create_encrypted_backup(
    settings: Settings,
    passphrase: str,
    *,
    backup_dir: Path | None = None,
) -> Path:
    """Create one Argon2id+Fernet encrypted whole-system snapshot (skips runtime_state.db)."""
    out_dir = backup_dir or settings.backup_dir
    ensure_secure_dir(out_dir, mode=0o700)
    ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    archive_path = out_dir / f"alberto_backup_{ts}.enc"

    buf = io.BytesIO()
    with (
        tempfile.TemporaryDirectory(prefix="alberto-bkp-") as tmp,
        tarfile.open(fileobj=buf, mode="w:gz") as tar,
    ):
        stage = Path(tmp)

        # 1. Consistent VACUUM INTO snapshots of critical control DBs (skip runtime_state.db!)
        for db_name in _CONTROL_BACKUP_DBS:
            src = settings.control_db_path(db_name)  # type: ignore[arg-type]
            if src.is_file():
                snap = stage / "control" / f"{db_name}.db"
                _vacuum_sqlite_snapshot(src, snap)
                tar.add(snap, arcname=f"control/{db_name}.db")

        # 2. master.key (wrapped inside passphrase-encrypted archive)
        if settings.master_key_path.is_file():
            tar.add(settings.master_key_path, arcname="control/master.key")

        # 3. Per-bot sessions.db snapshots
        if settings.bots_dir.is_dir():
            for sess_db in settings.bots_dir.glob("*/sessions.db"):
                bot_id = sess_db.parent.name
                snap = stage / "bots" / bot_id / "sessions.db"
                _vacuum_sqlite_snapshot(sess_db, snap)
                tar.add(snap, arcname=f"bots/{bot_id}/sessions.db")

        # 4. Memory Agent stores (memory_meta.db, memory_graph.db, markdown/, tombstones.jsonl)
        mem_root = settings.data_dir / "memory"
        for rel_db in ("ops/memory_meta.db", "graph/memory_graph.db"):
            src = mem_root / rel_db
            if src.is_file():
                snap = stage / "memory" / rel_db
                _vacuum_sqlite_snapshot(src, snap)
                tar.add(snap, arcname=f"memory/{rel_db}")

        md_dir = mem_root / "markdown"
        if md_dir.is_dir():
            for md_file in md_dir.rglob("*.md"):
                rel = md_file.relative_to(mem_root).as_posix()
                tar.add(md_file, arcname=f"memory/{rel}")

        tmb_file = tombstones_journal_path(settings)
        if tmb_file.is_file():
            tar.add(tmb_file, arcname="memory/journal/tombstones.jsonl")

        # 5. Household user personality.md files (data/users/<id>/personality.md)
        users_dir = settings.data_dir / "users"
        if users_dir.is_dir():
            for pfile in users_dir.rglob("*.md"):
                rel = pfile.relative_to(settings.data_dir).as_posix()
                tar.add(pfile, arcname=rel)

    salt = secrets.token_bytes(16)
    key = _derive_fernet_key(passphrase, salt)
    ciphertext = Fernet(key).encrypt(buf.getvalue())
    header = json.dumps({"salt_b64": base64.b64encode(salt).decode("ascii"), "ts": ts}).encode(
        "utf-8"
    )
    payload = _MAGIC + header + b"\n" + ciphertext
    atomic_write_bytes(archive_path, payload, mode=0o600)
    return archive_path


def _read_tombstones_file(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    items: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            items.append(dict(json.loads(line)))
    return items


def restore_encrypted_backup(
    archive_path: Path,
    passphrase: str,
    settings: Settings,
) -> dict[str, Any]:
    """Decrypt archive, restore files, and replay host tombstones to prevent resurrection."""
    raw = archive_path.read_bytes()
    if not raw.startswith(_MAGIC):
        raise ValueError("Invalid Alberto backup archive magic header")
    rest = raw[len(_MAGIC) :]
    header_bytes, ciphertext = rest.split(b"\n", 1)
    header = json.loads(header_bytes.decode("utf-8"))
    salt = base64.b64decode(header["salt_b64"])
    key = _derive_fernet_key(passphrase, salt)
    plaintext_tar = Fernet(key).decrypt(ciphertext)

    # 1. Preserve latest host tombstones BEFORE overwriting /data/memory/!
    tmb_path = tombstones_journal_path(settings)
    host_tombstones = _read_tombstones_file(tmb_path)

    # 2. Safe tar extraction strictly inside settings.data_dir
    ensure_secure_dir(settings.data_dir, mode=0o700)
    extracted = 0
    with tarfile.open(fileobj=io.BytesIO(plaintext_tar), mode="r:gz") as tar:
        for member in tar.getmembers():
            if member.name.startswith("/") or ".." in Path(member.name).parts:
                raise ValueError(f"Unsafe path in backup archive: {member.name}")
            tar.extract(member, path=settings.data_dir, filter="data")
            extracted += 1

    # 3. Merge host tombstones with restored tombstones & replay against restored Graph/Markdown!
    restored_tombstones = _read_tombstones_file(tmb_path)
    merged_by_id = {t["tombstone_id"]: t for t in [*restored_tombstones, *host_tombstones]}
    merged_list = sorted(merged_by_id.values(), key=lambda x: str(x.get("deleted_at", "")))

    replayed = 0
    if merged_list:
        lines = "\n".join(json.dumps(t, sort_keys=True) for t in merged_list) + "\n"
        atomic_write_bytes(tmb_path, lines.encode("utf-8"), mode=0o600)

        graph_db = settings.data_dir / "memory" / "graph" / "memory_graph.db"
        if graph_db.is_file():
            graph = GraphRepository.from_settings(settings)
            try:
                for tmb in merged_list:
                    tid = str(tmb["target_id"])
                    kind = str(tmb.get("target_kind", "fact"))
                    if kind == "fact":
                        deleted, _, _ = graph.delete_fact(tid)
                        if deleted:
                            replayed += 1
                    elif kind == "entity":
                        if graph.delete_entity(tid):
                            replayed += 1
            finally:
                graph.close()

        md = MarkdownManager.from_settings(settings)
        tombstoned_doc_ids = {
            str(t["target_id"]) for t in merged_list if t.get("target_kind") == "document"
        }
        if tombstoned_doc_ids:
            for doc in md.list_documents():
                if doc.doc_id in tombstoned_doc_ids:
                    if md.delete_document(doc.rel_path):
                        replayed += 1

    return {
        "restored_files": extracted,
        "tombstones_preserved": len(merged_list),
        "tombstones_replayed": replayed,
    }
