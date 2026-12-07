"""P3-01: WS /api/v1/ws/village snapshot, ticket auth, and ring-buffer replay tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from alberto.core.config import Settings
from alberto.hub.app import create_hub_app


def test_village_ws_ticket_snapshot_and_replay(tmp_path: Path) -> None:
    cfg = Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        backup_dir=tmp_path / "backups",
        auth_username="owner",
        auth_password="strong-password-123",
    )
    app = create_hub_app(cfg)
    with TestClient(app) as client:
        # 1. Missing ticket rejected (4401)
        with pytest.raises(Exception):  # noqa: B017
            with client.websocket_connect("/api/v1/ws/village"):
                pass

        # 2. Login & mint ws-ticket
        login = client.post(
            "/api/v1/auth/login",
            json={"username": "owner", "password": "strong-password-123"},
        )
        assert login.status_code == 200
        token = login.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        # Pre-publish 2 events before WS connects to test replay
        bus = app.state.village_bus
        ev1 = bus.publish("bot.status_changed", {"agent_id": "master", "status": "online"})
        ev2 = bus.publish("mesh.message_routed", {"from": "master", "to": "browser-agent"})
        assert ev1["event_id"] == 1
        assert ev2["event_id"] == 2

        t_resp = client.post("/api/v1/auth/ws-ticket", headers=headers)
        assert t_resp.status_code == 200
        ticket = t_resp.json()["ticket"]

        # 3. Connect with since_event_id=1 -> snapshot + replay ev2 + live ev3 + pong
        with client.websocket_connect(
            f"/api/v1/ws/village?ticket={ticket}&since_event_id=1"
        ) as ws:
            snap = ws.receive_json()
            assert snap["type"] == "village.snapshot"
            assert snap["v"] == 1
            assert isinstance(snap["data"]["agents"], list)

            replayed = ws.receive_json()
            assert replayed["event_id"] == 2
            assert replayed["type"] == "mesh.message_routed"

            ws.send_json({"type": "ping"})
            pong = ws.receive_json()
            assert pong["type"] == "pong"

            bus.publish("helper.invoked", {"helper": "format_date"})
            live = ws.receive_json()
            assert live["event_id"] == 3
            assert live["type"] == "helper.invoked"
