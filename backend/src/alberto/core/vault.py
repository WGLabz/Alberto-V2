"""MultiFernet encrypted credential vault (data/control/vault.db + master.key)."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from cryptography.fernet import Fernet, MultiFernet

from alberto.core.config import Settings, get_settings
from alberto.core.db import open_sqlite
from alberto.core.fs import atomic_write_bytes
from alberto.core.logging import register_secret_for_redaction

OwnerType = Literal["integration_instance", "llm_provider"]


class CredentialVault:
    """Scoped MultiFernet secret store backed by vault.db and master.key (0600)."""

    def __init__(self, vault_db_path: Path, master_key_path: Path) -> None:
        self._vault_db_path = vault_db_path
        self._master_key_path = master_key_path

    @classmethod
    def from_settings(cls, settings: Settings | None = None) -> CredentialVault:
        cfg = settings or get_settings()
        return cls(
            vault_db_path=cfg.control_db_path("vault"),
            master_key_path=cfg.master_key_path,
        )

    def _load_or_init_keyring(self) -> tuple[str, dict[str, str]]:
        if not self._master_key_path.exists():
            initial_key = Fernet.generate_key().decode("ascii")
            payload = {"active_key_id": "k1", "keys": {"k1": initial_key}}
            self._save_keyring(payload)
            return "k1", {"k1": initial_key}

        raw = json.loads(self._master_key_path.read_text(encoding="utf-8"))
        active_key_id = str(raw["active_key_id"])
        keys = {str(k): str(v) for k, v in dict(raw["keys"]).items()}
        if active_key_id not in keys:
            raise ValueError(f"Active key '{active_key_id}' missing from {self._master_key_path}")
        return active_key_id, keys

    def _save_keyring(self, payload: Mapping[str, object]) -> None:
        encoded = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
        atomic_write_bytes(self._master_key_path, encoded, mode=0o600)

    @staticmethod
    def _build_multi_fernet(active_key_id: str, keys: dict[str, str]) -> MultiFernet:
        ordered = [Fernet(keys[active_key_id].encode("ascii"))]
        for kid, kval in keys.items():
            if kid != active_key_id:
                ordered.append(Fernet(kval.encode("ascii")))
        return MultiFernet(ordered)

    @staticmethod
    def _next_key_id(keys: dict[str, str]) -> str:
        nums = [int(k[1:]) for k in keys if k.startswith("k") and k[1:].isdigit()]
        return f"k{(max(nums) if nums else 0) + 1}"

    def active_key_id(self) -> str:
        active, _ = self._load_or_init_keyring()
        return active

    async def put_secret(
        self,
        owner_type: OwnerType,
        owner_id: str,
        secret_key: str,
        plaintext: str,
        *,
        expires_at: str | None = None,
    ) -> None:
        """Encrypt and upsert a secret scoped strictly to (owner_type, owner_id, secret_key)."""
        register_secret_for_redaction(plaintext)
        active_id, keys = self._load_or_init_keyring()
        mf = self._build_multi_fernet(active_id, keys)
        ciphertext = mf.encrypt(plaintext.encode("utf-8"))

        async with open_sqlite(self._vault_db_path, secure_file=True) as conn:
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
                    (owner_type, owner_id, secret_key, ciphertext, active_id, expires_at),
                )
                await conn.execute("COMMIT;")
            except Exception:
                if conn.in_transaction:
                    await conn.execute("ROLLBACK;")
                raise

    async def get_secret(
        self,
        owner_type: OwnerType,
        owner_id: str,
        secret_key: str,
    ) -> str | None:
        """Decrypt a single secret scoped strictly to (owner_type, owner_id, secret_key)."""
        async with open_sqlite(self._vault_db_path, secure_file=True) as conn:
            async with conn.execute(
                """
                SELECT encrypted_value FROM integration_credentials
                WHERE owner_type = ? AND owner_id = ? AND secret_key = ?
                """,
                (owner_type, owner_id, secret_key),
            ) as cur:
                row = await cur.fetchone()
        if row is None:
            return None
        active_id, keys = self._load_or_init_keyring()
        mf = self._build_multi_fernet(active_id, keys)
        plaintext = mf.decrypt(bytes(row["encrypted_value"])).decode("utf-8")
        register_secret_for_redaction(plaintext)
        return plaintext

    async def get_owner_secrets(
        self,
        owner_type: OwnerType,
        owner_id: str,
    ) -> dict[str, str]:
        """Return all decrypted secrets for a single (owner_type, owner_id) scope."""
        async with open_sqlite(self._vault_db_path, secure_file=True) as conn:
            async with conn.execute(
                """
                SELECT secret_key, encrypted_value FROM integration_credentials
                WHERE owner_type = ? AND owner_id = ?
                ORDER BY secret_key ASC
                """,
                (owner_type, owner_id),
            ) as cur:
                rows = await cur.fetchall()
        if not rows:
            return {}
        active_id, keys = self._load_or_init_keyring()
        mf = self._build_multi_fernet(active_id, keys)
        result: dict[str, str] = {}
        for row in rows:
            plaintext = mf.decrypt(bytes(row["encrypted_value"])).decode("utf-8")
            register_secret_for_redaction(plaintext)
            result[str(row["secret_key"])] = plaintext
        return result

    async def delete_owner_secrets(
        self,
        owner_type: OwnerType,
        owner_id: str,
    ) -> int:
        """Delete all secrets belonging to (owner_type, owner_id); returns deleted count."""
        async with open_sqlite(self._vault_db_path, secure_file=True) as conn:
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

    async def rotate_master_key(self, *, prune_unused: bool = True) -> tuple[str, int]:
        """Zero-downtime MultiFernet rotation: add k(N+1), re-encrypt rows, prune unused keys."""
        _, keys = self._load_or_init_keyring()
        new_id = self._next_key_id(keys)
        new_key = Fernet.generate_key().decode("ascii")
        updated_keys = {**keys, new_id: new_key}
        # Persist new key alongside existing keys first so crashes mid-rotation remain recoverable
        self._save_keyring({"active_key_id": new_id, "keys": updated_keys})
        mf = self._build_multi_fernet(new_id, updated_keys)

        rotated = 0
        async with open_sqlite(self._vault_db_path, secure_file=True) as conn:
            await conn.execute("BEGIN IMMEDIATE;")
            try:
                async with conn.execute(
                    """
                    SELECT owner_type, owner_id, secret_key, encrypted_value
                    FROM integration_credentials
                    WHERE key_id != ?
                    """,
                    (new_id,),
                ) as cur:
                    rows = await cur.fetchall()

                for row in rows:
                    rotated_blob = mf.rotate(bytes(row["encrypted_value"]))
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
                            new_id,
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

        if prune_unused:
            pruned_keys = {
                kid: kval for kid, kval in updated_keys.items() if kid == new_id or kid in in_use
            }
            self._save_keyring({"active_key_id": new_id, "keys": pruned_keys})

        return new_id, rotated
