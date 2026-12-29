"""Canonical ALBERTO_* configuration loader (reads shared root .env)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/src/alberto/core/config.py -> repo root is 4 parents up
REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_ENV_FILE = REPO_ROOT / ".env"

ControlDbName = Literal[
    "registry",
    "vault",
    "auth",
    "automation",
    "clock",
    "runtime_state",
    "audit_logs",
]


class Settings(BaseSettings):
    """Application settings loaded from environment and shared root .env."""

    model_config = SettingsConfigDict(
        env_prefix="ALBERTO_",
        env_file=DEFAULT_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Core host & paths
    env: Literal["development", "production", "test"] = "development"
    host: str = "0.0.0.0"  # noqa: S104
    port: int = Field(default=8000, ge=1, le=65535)
    data_dir: Path = Path("./data")
    backup_dir: Path = Path("./data/backups")
    log_level: str = "INFO"

    # Loopback worker pool
    worker_host: str = "127.0.0.1"
    worker_port_min: int = Field(default=8100, ge=1024, le=65535)
    worker_port_max: int = Field(default=8199, ge=1024, le=65535)
    max_parallel_delegations: int = Field(default=2, ge=1, le=16)
    default_task_timeout_sec: int = Field(default=120, ge=5, le=3600)
    worker_idle_reap_sec: int = Field(default=300, ge=0, le=86400)
    lazy_boot_specialists: bool = True
    launcher_socket: str | None = None

    # Default local inference endpoint (Mac mini 16 GB oMLX)
    default_llm_endpoint_id: str = "omlx-mini"
    default_llm_provider: str = "openai_compatible"
    default_llm_base_url: str = "http://192.168.1.50:8000/v1"
    default_llm_api_key: SecretStr = SecretStr("change-me-local-omlx-key")
    default_llm_model: str = "mlx-community/Qwen3-8B-4bit"

    # Decoupled memory embedding endpoint
    memory_embedding_endpoint_id: str = "omlx-mini"
    memory_embedding_model: str = "BAAI/bge-m3"
    memory_embedding_dimensions: int = Field(default=1024, ge=64, le=8192)

    # Opt-in neural reranker (Mac mini oMLX POST /v1/rerank, BKL-02)
    memory_rerank_enabled: bool = False
    memory_rerank_model: str = "BAAI/bge-reranker-v2-m3"
    memory_rerank_top_k: int = Field(default=20, ge=1, le=50)

    # Household .env primary owner auth, rate limits & session lifetimes
    auth_username: str = "admin"
    auth_password: SecretStr = SecretStr("change-me-strong-password")
    access_token_ttl_min: int = Field(default=15, ge=1, le=1440)
    refresh_token_ttl_days: int = Field(default=90, ge=1, le=365)
    ws_ticket_ttl_sec: int = Field(default=30, ge=5, le=300)
    qr_pair_ttl_sec: int = Field(default=60, ge=15, le=600)
    auth_rate_limit_max_attempts: int = Field(default=10, ge=1, le=1000)
    auth_rate_limit_window_sec: int = Field(default=60, ge=5, le=3600)

    # OAuth, LAN/VPN public URL, CORS, webhooks & timezone
    public_base_url: str = ""
    public_callback_url: str = "http://localhost:8000/api/v1/oauth/callback"
    mobile_callback_scheme: str = "butler://oauth/callback"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    webhook_secret: SecretStr = SecretStr("")
    house_timezone: str = "Asia/Kolkata"

    # Optional external FCM push notifications (in-app WebSocket push is always active)
    push_provider: Literal["none", "fcm"] = "none"
    fcm_server_url: str = ""
    fcm_bearer_token: SecretStr = SecretStr("")
    fcm_device_token: SecretStr = SecretStr("")

    # Optional server-side audio STT/TTS (OpenAI-compatible Whisper/Kokoro, P4-03)
    audio_base_url: str = ""
    audio_api_key: SecretStr = SecretStr("")
    audio_stt_model: str = "whisper-large-v3-turbo"
    audio_tts_model: str = "kokoro"
    audio_tts_voice: str = "alloy"

    # Optional non-LLM Telegram channel adapter (long-polling, P2-05)
    telegram_bot_token: SecretStr = SecretStr("")
    telegram_allowed_chat_ids: str = ""
    telegram_hmac_secret: SecretStr = SecretStr("")
    telegram_poll_timeout_sec: int = Field(default=25, ge=1, le=60)

    # Periodic MCP tool drift sweep (0 disables background sweep; default 6h)
    mcp_drift_check_sec: int = Field(default=21600, ge=0, le=604800)

    @model_validator(mode="after")
    def _validate_and_resolve_paths(self) -> Settings:
        if self.worker_port_min > self.worker_port_max:
            raise ValueError("ALBERTO_WORKER_PORT_MIN must be <= ALBERTO_WORKER_PORT_MAX")
        if not self.data_dir.is_absolute():
            self.data_dir = (REPO_ROOT / self.data_dir).resolve()
        if not self.backup_dir.is_absolute():
            self.backup_dir = (REPO_ROOT / self.backup_dir).resolve()
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def telegram_allowed_chat_id_set(self) -> set[int]:
        out: set[int] = set()
        for tok in self.telegram_allowed_chat_ids.split(","):
            clean = tok.strip()
            if clean and (clean.isdigit() or (clean.startswith("-") and clean[1:].isdigit())):
                out.add(int(clean))
        return out

    @property
    def control_dir(self) -> Path:
        return self.data_dir / "control"

    @property
    def bots_dir(self) -> Path:
        return self.data_dir / "bots"

    @property
    def files_dir(self) -> Path:
        return self.data_dir / "files"

    @property
    def master_key_path(self) -> Path:
        return self.control_dir / "master.key"

    def control_db_path(self, name: ControlDbName) -> Path:
        return self.control_dir / f"{name}.db"

    def bot_dir(self, bot_id: str) -> Path:
        return self.bots_dir / bot_id

    def bot_sessions_db_path(self, bot_id: str) -> Path:
        return self.bot_dir(bot_id) / "sessions.db"

    def bot_checkpoints_db_path(self, bot_id: str) -> Path:
        return self.bot_dir(bot_id) / "checkpoints.db"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached singleton Settings instance."""
    return Settings()
