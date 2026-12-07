"""Security tests for P0-15: single-owner .env auth, token rotation, QR pairing & ws-ticket."""

from __future__ import annotations

import time
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr

from alberto.api.v1.auth import create_auth_router
from alberto.core import Settings, migrate_control_databases, open_sqlite
from alberto.hub.auth import AuthError, AuthService


async def _make_auth_app(tmp_path: Path) -> tuple[Settings, AuthService, FastAPI]:
    cfg = Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        backup_dir=tmp_path / "backups",
        auth_username="owner",
        auth_password=SecretStr("ultra-strong-pass-42"),
    )
    await migrate_control_databases(cfg)
    auth = AuthService(cfg)
    app = FastAPI()
    app.include_router(create_auth_router(auth))
    return cfg, auth, app


async def test_owner_login_refresh_rotation_and_hash_at_rest(tmp_path: Path) -> None:
    cfg, _, app = await _make_auth_app(tmp_path)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://localhost:8000"
    ) as cli:
        # Wrong password -> 401
        bad = await cli.post(
            "/api/v1/auth/login",
            json={"username": "owner", "password": "wrong-password"},
        )
        assert bad.status_code == 401

        # Valid .env credentials -> 200
        ok = await cli.post(
            "/api/v1/auth/login",
            json={
                "username": "owner",
                "password": "ultra-strong-pass-42",
                "device_name": "Chrome Desktop",
                "platform": "web",
            },
        )
        assert ok.status_code == 200
        tokens = ok.json()
        refresh_1 = tokens["refresh_token"]

        # Verify refresh_token is SHA-256 hashed in auth.db (never plaintext)
        async with open_sqlite(cfg.control_db_path("auth")) as conn:
            async with conn.execute("SELECT refresh_token_hash FROM client_sessions") as cur:
                row = await cur.fetchone()
                assert row is not None
                assert row["refresh_token_hash"] != refresh_1
                assert len(str(row["refresh_token_hash"])) == 64

        # Refresh rotates token; replaying old refresh_1 -> 401
        refreshed = await cli.post("/api/v1/auth/refresh", json={"refresh_token": refresh_1})
        assert refreshed.status_code == 200
        assert refreshed.json()["refresh_token"] != refresh_1

        replay = await cli.post("/api/v1/auth/refresh", json={"refresh_token": refresh_1})
        assert replay.status_code == 401


async def test_qr_pairing_single_use_revocation_and_ws_ticket(tmp_path: Path) -> None:
    _, auth, app = await _make_auth_app(tmp_path)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://192.168.0.10:8000"
    ) as cli:
        web_login = await cli.post(
            "/api/v1/auth/login",
            json={"username": "owner", "password": "ultra-strong-pass-42"},
        )
        web_access = web_login.json()["access_token"]
        web_headers = {"Authorization": f"Bearer {web_access}"}

        # Mint 60s single-use QR pair code
        qr = await cli.post("/api/v1/auth/pair/qr", headers=web_headers)
        assert qr.status_code == 200
        pair_code = qr.json()["pair_code"]
        assert qr.json()["base_url"] == "http://192.168.0.10:8000"

        # Flutter mobile claims QR code -> gets independent ios session
        claimed = await cli.post(
            "/api/v1/auth/pair/claim",
            json={"pair_code": pair_code, "device_name": "iPhone 16", "platform": "ios"},
        )
        assert claimed.status_code == 200
        mobile_data = claimed.json()
        mobile_sid = mobile_data["session"]["id"]
        mobile_access = mobile_data["access_token"]
        mobile_refresh = mobile_data["refresh_token"]

        # Replaying same QR code fails (single-use)
        replay_qr = await cli.post(
            "/api/v1/auth/pair/claim",
            json={"pair_code": pair_code, "device_name": "Attacker", "platform": "android"},
        )
        assert replay_qr.status_code == 401

        # Expired QR code rejected
        qr2 = auth.create_qr_pair(base_url="http://192.168.0.10:8000")
        with pytest.raises(AuthError):
            await auth.claim_qr_pair(
                pair_code=qr2.pair_code,
                device_name="Late Phone",
                platform="ios",
                now_monotonic=time.monotonic() + 120.0,
            )

        # Both sessions appear in /sessions; revoking mobile immediately blocks access & refresh
        sessions_resp = await cli.get("/api/v1/auth/sessions", headers=web_headers)
        assert len(sessions_resp.json()["items"]) == 2

        rev = await cli.delete(f"/api/v1/auth/sessions/{mobile_sid}", headers=web_headers)
        assert rev.status_code == 200

        blocked_access = await cli.get(
            "/api/v1/auth/sessions",
            headers={"Authorization": f"Bearer {mobile_access}"},
        )
        assert blocked_access.status_code == 401

        blocked_refresh = await cli.post(
            "/api/v1/auth/refresh", json={"refresh_token": mobile_refresh}
        )
        assert blocked_refresh.status_code == 401

        # 30s single-use ws-ticket
        ws = await cli.post("/api/v1/auth/ws-ticket", headers=web_headers)
        assert ws.status_code == 200
        ticket = ws.json()["ticket"]
        assert auth.consume_ws_ticket(ticket) == web_login.json()["session"]["id"]
        with pytest.raises(AuthError):
            auth.consume_ws_ticket(ticket)
