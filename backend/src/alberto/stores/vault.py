"""SQLite store for data/control/vault.db (integration_credentials)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from alberto.core.db import open_sqlite


async def upsert_encrypted_secret(
    vault_db_path: Path,
    *,
    owner_type: str,
    owner_id: str,
    secret_key: str,
    ciphertext: bytes,
    key_id: str,
    expires_at: str | None = None,
) -> None:
    async with open_sqlite(vault_db_path, secure_file=True) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                """
                INSERT INTO integration_credentials(
                    owner_type, owner_id, secret_key, encrypted_value, key_id, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(owner_type, owner_id, secret_key) DO UPDATE SET
                    encrypted_value = excluded.encrypted_value,
                    key_id = excluded.key_id,
                    expires_at = excluded.expires_at,
                    updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                """,
                (owner_type, owner_id, secret_key, ciphertext, key_id, expires_at),
            )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


async def fetch_encrypted_secret(
    vault_db_path: Path, *, owner_type: str, owner_id: str, secret_key: str
) -> bytes | None:
    async with open_sqlite(vault_db_path, secure_file=True) as conn:
        async with conn.execute(
            """
            SELECT encrypted_value FROM integration_credentials
            WHERE owner_type = ? AND owner_id = ? AND secret_key = ?
            """,
            (owner_type, owner_id, secret_key),
        ) as cur:
            row = await cur.fetchone()
    return bytes(row["encrypted_value"]) if row is not None else None


async def fetch_owner_encrypted_secrets(
    vault_db_path: Path, *, owner_type: str, owner_id: str
) -> list[tuple[str, bytes]]:
    async with open_sqlite(vault_db_path, secure_file=True) as conn:
        async with conn.execute(
            """
            SELECT secret_key, encrypted_value FROM integration_credentials
            WHERE owner_type = ? AND owner_id = ?
            ORDER BY secret_key ASC
            """,
            (owner_type, owner_id),
        ) as cur:
            rows = await cur.fetchall()
    return [(str(r["secret_key"]), bytes(r["encrypted_value"])) for r in rows]


async def delete_owner_credentials(
    vault_db_path: Path, *, owner_type: str, owner_id: str
) -> int:
    async with open_sqlite(vault_db_path, secure_file=True) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            cur = await conn.execute(
                """
                DELETE FROM integration_credentials
                WHERE owner_type = ? AND owner_id = ?
                """,
                (owner_type, owner_id),
            )
            deleted = cur.rowcount
            await conn.execute("COMMIT;")
            return deleted
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


async def rotate_encrypted_credentials(
    vault_db_path: Path,
    *,
    new_key_id: str,
    rotate_fn: Callable[[bytes], bytes],
) -> tuple[int, set[str]]:
    """Re-encrypt all rows not yet on new_key_id; returns (rotated_count, in_use_key_ids)."""
    rotated = 0
    async with open_sqlite(vault_db_path, secure_file=True) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            async with conn.execute(
                """
                SELECT owner_type, owner_id, secret_key, encrypted_value
                FROM integration_credentials
                WHERE key_id != ?
                """,
                (new_key_id,),
            ) as cur:
                rows = await cur.fetchall()

            for row in rows:
                rotated_blob = rotate_fn(bytes(row["encrypted_value"]))
                await conn.execute(
                    """
                    UPDATE integration_credentials
                    SET encrypted_value = ?,
                        key_id = ?,
                        updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                    WHERE owner_type = ? AND owner_id = ? AND secret_key = ?
                    """,
                    (
                        rotated_blob,
                        new_key_id,
                        row["owner_type"],
                        row["owner_id"],
                        row["secret_key"],
                    ),
                )
                rotated += 1

            async with conn.execute(
                "SELECT DISTINCT key_id FROM integration_credentials"
            ) as cur:
                in_use = {str(r["key_id"]) for r in await cur.fetchall()}

            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise
    return rotated, in_use
