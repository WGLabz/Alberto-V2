"""Domain-partitioned SQLite WAL connection factory and PRAGMA user_version migration runner."""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import aiosqlite

from alberto.core.config import ControlDbName, Settings, get_settings
from alberto.core.fs import enforce_secure_file, ensure_secure_dir

# backend/src/alberto/core/db.py -> backend/migrations is 3 parents up + "migrations"
MIGRATIONS_ROOT = Path(__file__).resolve().parents[3] / "migrations"
_MIGRATION_FILE_RE = re.compile(r"^(\d{4})_.+\.sql$")

CONTROL_DBS: tuple[tuple[ControlDbName, bool], ...] = (
    ("registry", False),
    ("vault", True),
    ("auth", True),
    ("automation", False),
    ("clock", False),
    ("runtime_state", False),
    ("audit_logs", False),
)

SQLITE_PRAGMAS: tuple[str, ...] = (
    "PRAGMA busy_timeout = 10000;",
    "PRAGMA synchronous = NORMAL;",
    "PRAGMA foreign_keys = ON;",
    "PRAGMA temp_store = MEMORY;",
)


def _prepare_db_parent(db_path: Path, *, secure_file: bool) -> None:
    if secure_file:
        ensure_secure_dir(db_path.parent, mode=0o700)
    else:
        db_path.parent.mkdir(parents=True, exist_ok=True)


def _maybe_secure_db_file(db_path: Path, *, secure_file: bool) -> None:
    if secure_file and db_path.exists():
        enforce_secure_file(db_path, mode=0o600)


@asynccontextmanager
async def open_sqlite(
    db_path: Path,
    *,
    secure_file: bool = False,
) -> AsyncIterator[aiosqlite.Connection]:
    """Open an aiosqlite connection configured with WAL mode, FK enforcement, and busy_timeout."""
    _prepare_db_parent(db_path, secure_file=secure_file)

    conn = await aiosqlite.connect(str(db_path), timeout=15.0, isolation_level=None)
    try:
        conn.row_factory = aiosqlite.Row
        for pragma in SQLITE_PRAGMAS:
            await conn.execute(pragma)
        async with conn.execute("PRAGMA journal_mode;") as cur:
            row = await cur.fetchone()
        if row is None or str(row[0]).lower() != "wal":
            await conn.execute("PRAGMA journal_mode = WAL;")
        _maybe_secure_db_file(db_path, secure_file=secure_file)
        yield conn
    finally:
        await conn.close()


def _discover_migrations(migrations_dir: Path) -> list[tuple[int, Path]]:
    if not migrations_dir.is_dir():
        raise FileNotFoundError(f"Migrations directory not found: {migrations_dir}")
    found: list[tuple[int, Path]] = []
    for path in sorted(migrations_dir.iterdir()):
        if not path.is_file():
            continue
        match = _MIGRATION_FILE_RE.match(path.name)
        if match:
            found.append((int(match.group(1)), path))
    found.sort(key=lambda item: item[0])
    return found


async def get_user_version(conn: aiosqlite.Connection) -> int:
    """Return SQLite PRAGMA user_version."""
    async with conn.execute("PRAGMA user_version;") as cursor:
        row = await cursor.fetchone()
    return int(row[0]) if row is not None else 0


async def apply_migrations(
    db_path: Path,
    migrations_dir: Path,
    *,
    secure_file: bool = False,
) -> int:
    """Apply pending numbered SQL migrations forward-only using PRAGMA user_version."""
    migrations = _discover_migrations(migrations_dir)
    async with open_sqlite(db_path, secure_file=secure_file) as conn:
        current = await get_user_version(conn)
        for version, sql_file in migrations:
            if version <= current:
                continue
            sql = sql_file.read_text(encoding="utf-8")
            script = f"BEGIN IMMEDIATE;\n{sql}\nPRAGMA user_version = {version};\nCOMMIT;"
            try:
                await conn.executescript(script)
            except Exception:
                if conn.in_transaction:
                    await conn.execute("ROLLBACK;")
                raise
            current = version
        return current


async def migrate_control_databases(
    settings: Settings | None = None,
    *,
    migrations_root: Path = MIGRATIONS_ROOT,
) -> dict[ControlDbName, int]:
    """Apply migrations across all 6 domain-split Control SQLite databases."""
    cfg = settings or get_settings()
    versions: dict[ControlDbName, int] = {}
    for db_name, secure in CONTROL_DBS:
        db_path = cfg.control_db_path(db_name)
        mig_dir = migrations_root / "control" / db_name
        versions[db_name] = await apply_migrations(db_path, mig_dir, secure_file=secure)
    return versions


async def migrate_bot_sessions_db(
    bot_id: str,
    settings: Settings | None = None,
    *,
    migrations_root: Path = MIGRATIONS_ROOT,
) -> int:
    """Apply migrations to a per-bot sessions.db file."""
    cfg = settings or get_settings()
    db_path = cfg.bot_sessions_db_path(bot_id)
    mig_dir = migrations_root / "bot" / "sessions"
    return await apply_migrations(db_path, mig_dir, secure_file=True)


def _cli() -> int:
    versions = asyncio.run(migrate_control_databases())
    for name, ver in versions.items():
        print(f"  control/{name}.db -> user_version={ver}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
