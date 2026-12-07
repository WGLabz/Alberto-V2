"""Phase 0 Exit Gate (P0-18): Consolidated security smoke suite.

Validates:
  1. Specialist receives 403 on /internal/mcp/master
  2. Sibling worker receives 401 on wrong/missing Bearer token
  3. Invalid QR pair code & revoked client_sessions receive 401
  4. Zero plaintext secrets in registry.db, vault.db, and redacted logs
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
from pydantic import SecretStr

from alberto.core import REDACTED, Settings, open_sqlite
from alberto.core.logging import clear_registered_secrets, redact_secrets_processor
from alberto.hub import create_hub_app
from alberto.models.domain.llm import LLMEndpointConfig, ModelRuntimeSpec
from alberto.models.domain.worker import WorkerBootBundle
from alberto.worker import create_worker_app


async def test_phase0_security_smoke_suite(tmp_path: Path) -> None:
    clear_registered_secrets()
    secret_llm_key = "sk-smoke-ultra-secret-llm-key-999"
    secret_owner_pw = "owner-smoke-secret-password-888"

    cfg = Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        backup_dir=tmp_path / "backups",
        auth_username="admin",
        auth_password=SecretStr(secret_owner_pw),
        default_llm_api_key=SecretStr(secret_llm_key),
    )

    hub_app = create_hub_app(cfg)
    async with hub_app.router.lifespan_context(hub_app):
        hub_app.state.hub.register_worker(
            agent_id="master",
            role="master",
            base_url="http://127.0.0.1:8100",
            worker_bearer_token="master-tok",
            hub_token="hub-master-tok",
        )
        hub_app.state.hub.register_worker(
            agent_id="tasks-bot",
            role="specialist",
            base_url="http://127.0.0.1:8101",
            worker_bearer_token="tasks-tok",
            hub_token="hub-tasks-tok",
        )

        # Secrets via /api/v1/llm-endpoints -> encrypted in vault.db, NEVER registry.db
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=hub_app), base_url="http://localhost:8000"
        ) as cli:
            # 1. Specialist gets 403 on /internal/mcp/master
            spec_403 = await cli.post(
                "/internal/mcp/master",
                headers={"Authorization": "Bearer hub-tasks-tok"},
                json={"tool": "discover_agents", "arguments": {}},
            )
            assert spec_403.status_code == 403

            # 2. Invalid QR claim -> 401
            bad_qr = await cli.post(
                "/api/v1/auth/pair/claim",
                json={
                    "pair_code": "invalid-qr-code-00000000",
                    "device_name": "X",
                    "platform": "ios",
                },
            )
            assert bad_qr.status_code == 401

            # 3. Login -> create LLM endpoint with secret -> revoke session -> 401
            login = await cli.post(
                "/api/v1/auth/login",
                json={"username": "admin", "password": secret_owner_pw},
            )
            assert login.status_code == 200
            access = login.json()["access_token"]
            sid = login.json()["session"]["id"]
            headers = {"Authorization": f"Bearer {access}"}

            ep = await cli.post(
                "/api/v1/llm-endpoints",
                headers=headers,
                json={
                    "id": "cloud-smoke",
                    "display_name": "Cloud Smoke",
                    "provider_type": "openai",
                    "default_model": "gpt-4o-mini",
                    "api_key": secret_llm_key,
                },
            )
            assert ep.status_code == 200

            rev = await cli.delete(f"/api/v1/auth/sessions/{sid}", headers=headers)
            assert rev.status_code == 200
            after_rev = await cli.get("/api/v1/bootstrap", headers=headers)
            assert after_rev.status_code == 401

        # 4. Sibling worker port rejects wrong Bearer token with 401
        bundle = WorkerBootBundle(
            agent_id="tasks-bot",
            agent_name="Tasks Bot",
            role="specialist",
            runtime_type="langgraph_agent",
            model_spec=ModelRuntimeSpec(
                primary=LLMEndpointConfig(
                    endpoint_id="omlx-mini",
                    provider_type="openai_compatible",
                    model_name="gemma-4-12B-it-qat-4bit",
                    base_url="http://192.168.0.8:8000/v1",
                    api_key=SecretStr("apikey"),
                )
            ),
            checkpoints_db_path=cfg.bot_checkpoints_db_path("tasks-bot"),
            sessions_db_path=cfg.bot_sessions_db_path("tasks-bot"),
            worker_port=8101,
        )
        worker_app = create_worker_app(bundle, bearer_token="tasks-tok", graph_override=object())
        async with worker_app.router.lifespan_context(worker_app):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=worker_app), base_url="http://127.0.0.1:8101"
            ) as wcli:
                sib_401 = await wcli.get(
                    "/internal/sessions",
                    headers={"Authorization": "Bearer sibling-other-tok"},
                )
                assert sib_401.status_code == 401

        # 5. Zero plaintext secrets in registry.db, vault.db, or structured logs
        reg_raw = cfg.control_db_path("registry").read_bytes()
        assert secret_llm_key.encode() not in reg_raw
        assert secret_owner_pw.encode() not in reg_raw

        async with open_sqlite(cfg.control_db_path("vault")) as conn:
            async with conn.execute("SELECT encrypted_value FROM integration_credentials") as cur:
                rows = await cur.fetchall()
        assert len(rows) == 1
        assert secret_llm_key.encode() not in bytes(rows[0]["encrypted_value"])

        log_event: dict[str, Any] = {
            "event": f"leak check {secret_llm_key} {secret_owner_pw}",
            "api_key": secret_llm_key,
        }
        scrubbed = redact_secrets_processor(None, "info", log_event)
        assert secret_llm_key not in str(scrubbed)
        assert secret_owner_pw not in str(scrubbed)
        assert scrubbed["api_key"] == REDACTED
