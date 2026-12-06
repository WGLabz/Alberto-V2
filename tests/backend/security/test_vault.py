"""Security & unit tests for P0-07: MultiFernet CredentialVault & log redaction."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from alberto.core import (
    REDACTED,
    CredentialVault,
    Settings,
    migrate_control_databases,
    open_sqlite,
)
from alberto.core.logging import clear_registered_secrets, redact_secrets_processor


async def _make_vault(tmp_path: Path) -> tuple[Settings, CredentialVault]:
    cfg = Settings(_env_file=None, data_dir=tmp_path / "data", backup_dir=tmp_path / "backups")
    await migrate_control_databases(cfg)
    return cfg, CredentialVault.from_settings(cfg)


async def test_vault_scoped_encrypt_decrypt_and_ciphertext_at_rest(tmp_path: Path) -> None:
    cfg, vault = await _make_vault(tmp_path)
    secret_a = "ghp_personal_token_alpha_999"
    secret_b = "ghp_work_token_beta_888"

    await vault.put_secret("integration_instance", "int_gh_personal", "API_TOKEN", secret_a)
    await vault.put_secret("integration_instance", "int_gh_work", "API_TOKEN", secret_b)
    await vault.put_secret("llm_provider", "omlx-mini", "LLM_API_KEY", "omlx-secret-key-777")

    # Strict scope isolation
    assert (
        await vault.get_secret("integration_instance", "int_gh_personal", "API_TOKEN") == secret_a
    )
    assert await vault.get_secret("integration_instance", "int_gh_work", "API_TOKEN") == secret_b
    assert await vault.get_secret("llm_provider", "int_gh_personal", "API_TOKEN") is None
    assert await vault.get_owner_secrets("integration_instance", "int_gh_personal") == {
        "API_TOKEN": secret_a
    }

    # Verify raw vault.db stores ciphertext, never plaintext
    async with open_sqlite(cfg.control_db_path("vault")) as conn:
        async with conn.execute("SELECT encrypted_value, key_id FROM integration_credentials") as c:
            rows = await c.fetchall()
    assert len(rows) == 3
    for row in rows:
        blob = bytes(row["encrypted_value"])
        assert secret_a.encode() not in blob
        assert secret_b.encode() not in blob
        assert row["key_id"] == "k1"


async def test_vault_zero_downtime_key_rotation_and_prune(tmp_path: Path) -> None:
    cfg, vault = await _make_vault(tmp_path)
    await vault.put_secret("integration_instance", "int_tasks", "API_KEY", "secret-val-111")
    await vault.put_secret("llm_provider", "omlx-mini", "LLM_API_KEY", "secret-val-222")
    assert vault.active_key_id() == "k1"

    new_id, rotated_count = await vault.rotate_master_key(prune_unused=True)
    assert new_id == "k2"
    assert rotated_count == 2
    assert vault.active_key_id() == "k2"

    # Old key k1 must be pruned from master.key once zero rows reference it
    keyring = json.loads(cfg.master_key_path.read_text(encoding="utf-8"))
    assert keyring["active_key_id"] == "k2"
    assert list(keyring["keys"].keys()) == ["k2"]

    # Secrets decrypt identically after rotation
    assert (
        await vault.get_secret("integration_instance", "int_tasks", "API_KEY") == "secret-val-111"
    )
    assert await vault.get_secret("llm_provider", "omlx-mini", "LLM_API_KEY") == "secret-val-222"


async def test_vault_delete_and_log_redaction(tmp_path: Path) -> None:
    clear_registered_secrets()
    try:
        _, vault = await _make_vault(tmp_path)
        raw_secret = "sk-vault-live-secret-123456"
        await vault.put_secret("llm_provider", "openai-cloud", "LLM_API_KEY", raw_secret)

        # Log redactor automatically scrubs vault secrets even inside free-text events
        event: dict[str, Any] = {"event": f"request failed using {raw_secret}"}
        scrubbed = redact_secrets_processor(None, "error", event)
        assert raw_secret not in str(scrubbed["event"])
        assert REDACTED in str(scrubbed["event"])

        deleted = await vault.delete_owner_secrets("llm_provider", "openai-cloud")
        assert deleted == 1
        assert await vault.get_owner_secrets("llm_provider", "openai-cloud") == {}
    finally:
        clear_registered_secrets()
