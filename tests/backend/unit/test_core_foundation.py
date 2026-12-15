"""Unit tests for P0-05: alberto.core config, fs ACLs, ULIDs, and secret-redacting logging."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from alberto.core import (
    REDACTED,
    Settings,
    atomic_write_bytes,
    configure_logging,
    enforce_secure_file,
    ensure_secure_dir,
    new_ulid,
    register_secret_for_redaction,
    verify_secure_mode,
)
from alberto.core.logging import clear_registered_secrets, get_logger, redact_secrets_processor


def test_settings_loads_alberto_env_and_ignores_vite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "\n".join(
            [
                "ALBERTO_ENV=test",
                "ALBERTO_PORT=8088",
                f"ALBERTO_DATA_DIR={tmp_path / 'data'}",
                f"ALBERTO_BACKUP_DIR={tmp_path / 'backups'}",
                "ALBERTO_DEFAULT_LLM_API_KEY=super-secret-omlx-key",
                "ALBERTO_AUTH_PASSWORD=super-secret-owner-pass",
                "VITE_API_BASE_URL=http://localhost:8088/api/v1",
            ]
        ),
        encoding="utf-8",
    )
    for key in (
        "ALBERTO_ENV",
        "ALBERTO_PORT",
        "ALBERTO_DATA_DIR",
        "ALBERTO_BACKUP_DIR",
        "ALBERTO_DEFAULT_LLM_API_KEY",
        "ALBERTO_AUTH_PASSWORD",
    ):
        monkeypatch.delenv(key, raising=False)

    settings = Settings(_env_file=env_file)
    assert settings.env == "test"
    assert settings.port == 8088
    assert settings.data_dir == tmp_path / "data"
    assert settings.control_db_path("registry") == tmp_path / "data" / "control" / "registry.db"
    assert (
        settings.bot_sessions_db_path("tasks-bot")
        == tmp_path / "data" / "bots" / "tasks-bot" / "sessions.db"
    )
    assert settings.master_key_path == tmp_path / "data" / "control" / "master.key"

    # Secrets must not appear in repr()
    rendered = repr(settings)
    assert "super-secret-omlx-key" not in rendered
    assert "super-secret-owner-pass" not in rendered
    assert settings.default_llm_api_key.get_secret_value() == "super-secret-omlx-key"


def test_settings_rejects_inverted_worker_ports() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, worker_port_min=8200, worker_port_max=8100)


def test_fs_secure_helpers_and_atomic_write(tmp_path: Path) -> None:
    sec_dir = ensure_secure_dir(tmp_path / "control", mode=0o700)
    assert sec_dir.is_dir()
    assert verify_secure_mode(sec_dir, 0o700)

    target = sec_dir / "master.key"
    atomic_write_bytes(target, b"key-material-v1", mode=0o600)
    assert target.read_bytes() == b"key-material-v1"
    assert verify_secure_mode(target, 0o600)

    enforce_secure_file(target, mode=0o600)
    with pytest.raises(FileNotFoundError):
        enforce_secure_file(tmp_path / "does-not-exist.key")


def test_ulid_generation() -> None:
    bare = new_ulid()
    assert len(bare) == 26
    prefixed = new_ulid("agt")
    assert prefixed.startswith("agt_")
    assert len(prefixed) == 30
    assert new_ulid("agt") != prefixed


def test_logging_redacts_keys_and_registered_secrets() -> None:
    configure_logging(level="INFO", json_logs=True)
    clear_registered_secrets()
    try:
        register_secret_for_redaction("fernet-raw-secret-999")
        event: dict[str, Any] = {
            "event": "connecting with fernet-raw-secret-999",
            "api_key": "plain-api-key",
            "nested": {
                "authorization": "Bearer xyz",
                "safe": "ok",
                "leaked": "prefix-fernet-raw-secret-999-suffix",
            },
        }
        scrubbed = redact_secrets_processor(None, "info", event)
        assert scrubbed["api_key"] == REDACTED
        assert "fernet-raw-secret-999" not in str(scrubbed["event"])
        assert scrubbed["nested"]["authorization"] == REDACTED
        assert scrubbed["nested"]["safe"] == "ok"
        assert "fernet-raw-secret-999" not in scrubbed["nested"]["leaked"]
    finally:
        clear_registered_secrets()


def test_logging_writes_structlog_to_stderr(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(level="INFO", json_logs=False)
    log = get_logger("test.stderr")
    try:
        raise RuntimeError("boom_detail")
    except RuntimeError:
        log.exception("worker_execute_failed", error_type="RuntimeError")

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "worker_execute_failed" in captured.err
    assert "RuntimeError: boom_detail" in captured.err
