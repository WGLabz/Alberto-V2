"""MultiFernet encrypted credential vault (data/control/vault.db + master.key)."""

from __future__ import annotations

import hashlib
import hmac
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from cryptography.fernet import Fernet, MultiFernet

from alberto.core.config import Settings, get_settings
from alberto.core.fs import atomic_write_bytes
from alberto.core.logging import register_secret_for_redaction
from alberto.stores.vault import (
    delete_owner_credentials,
    fetch_encrypted_secret,
    fetch_owner_encrypted_secrets,
    rotate_encrypted_credentials,
    upsert_encrypted_secret,
)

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

    def derive_subkey(self, purpose: str) -> str:
        """Derive a stable, purpose-bound HMAC-SHA256 subkey from the Vault keyring."""
        active_id, keys = self._load_or_init_keyring()
        root_key = keys[active_id].encode("utf-8")
        return hmac.new(root_key, purpose.encode("utf-8"), hashlib.sha256).hexdigest()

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

        await upsert_encrypted_secret(
            self._vault_db_path,
            owner_type=owner_type,
            owner_id=owner_id,
            secret_key=secret_key,
            ciphertext=ciphertext,
            key_id=active_id,
            expires_at=expires_at,
        )

    async def get_secret(
        self,
        owner_type: OwnerType,
        owner_id: str,
        secret_key: str,
    ) -> str | None:
        """Decrypt a single secret scoped strictly to (owner_type, owner_id, secret_key)."""
        blob = await fetch_encrypted_secret(
            self._vault_db_path,
            owner_type=owner_type,
            owner_id=owner_id,
            secret_key=secret_key,
        )
        if blob is None:
            return None
        active_id, keys = self._load_or_init_keyring()
        mf = self._build_multi_fernet(active_id, keys)
        plaintext = mf.decrypt(blob).decode("utf-8")
        register_secret_for_redaction(plaintext)
        return plaintext

    async def get_owner_secrets(
        self,
        owner_type: OwnerType,
        owner_id: str,
    ) -> dict[str, str]:
        """Return all decrypted secrets for a single (owner_type, owner_id) scope."""
        rows = await fetch_owner_encrypted_secrets(
            self._vault_db_path, owner_type=owner_type, owner_id=owner_id
        )
        if not rows:
            return {}
        active_id, keys = self._load_or_init_keyring()
        mf = self._build_multi_fernet(active_id, keys)
        result: dict[str, str] = {}
        for secret_key, blob in rows:
            plaintext = mf.decrypt(blob).decode("utf-8")
            register_secret_for_redaction(plaintext)
            result[secret_key] = plaintext
        return result

    async def delete_owner_secrets(
        self,
        owner_type: OwnerType,
        owner_id: str,
    ) -> int:
        """Delete all secrets belonging to (owner_type, owner_id); returns deleted count."""
        return await delete_owner_credentials(
            self._vault_db_path, owner_type=owner_type, owner_id=owner_id
        )

    async def rotate_master_key(self, *, prune_unused: bool = True) -> tuple[str, int]:
        """Zero-downtime MultiFernet rotation: add k(N+1), re-encrypt rows, prune unused keys."""
        _, keys = self._load_or_init_keyring()
        new_id = self._next_key_id(keys)
        new_key = Fernet.generate_key().decode("ascii")
        updated_keys = {**keys, new_id: new_key}
        # Persist new key alongside existing keys first so crashes mid-rotation remain recoverable
        self._save_keyring({"active_key_id": new_id, "keys": updated_keys})
        mf = self._build_multi_fernet(new_id, updated_keys)

        rotated, in_use = await rotate_encrypted_credentials(
            self._vault_db_path, new_key_id=new_id, rotate_fn=mf.rotate
        )

        if prune_unused:
            pruned_keys = {
                kid: kval for kid, kval in updated_keys.items() if kid == new_id or kid in in_use
            }
            self._save_keyring({"active_key_id": new_id, "keys": pruned_keys})

        return new_id, rotated
