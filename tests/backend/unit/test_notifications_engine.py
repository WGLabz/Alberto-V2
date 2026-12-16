"""Unit & WebSocket tests for the decoupled NotificationEngine and /api/v1/notifications/*."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from starlette.websockets import WebSocketDisconnect

from alberto.core.config import Settings
from alberto.hub.app import create_hub_app
from alberto.models.api.auth import UserInfo
from alberto.notifications import NotificationEngine


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        backup_dir=tmp_path / "backups",
        auth_username="admin",
        auth_password=SecretStr("secret-pass-123"),
    )


def _user(uid: str, role: str) -> UserInfo:
    return UserInfo(
        id=uid,
        username=uid,
        display_name=uid.title(),
        role=role,  # type: ignore[arg-type]
        enabled=True,
    )


def test_notification_engine_acl_and_replay() -> None:
    engine = NotificationEngine(history_size=50)
    owner = _user("usr_owner", "owner")
    adult = _user("usr_adult", "adult")
    child_a = _user("usr_child_a", "child")
    child_b = _user("usr_child_b", "child")

    # 1. Shared notification visible to everyone
    n1 = engine.publish(
        title="Oven Timer",
        body="Timer finished",
        kind="timer",
        severity="info",
        visibility="shared",
        owner_user_id="usr_owner",
    )
    # 2. Child A private notification — visible to Child A & owner, not Child B or Adult
    n2 = engine.publish(
        title="Homework",
        body="Finish math",
        kind="reminder",
        visibility="owner_only",
        owner_user_id="usr_child_a",
    )
    # 3. Owner private notification — NOT visible to Child A, Child B, or Adult
    n3 = engine.publish(
        title="Private Note",
        body="Secret",
        kind="alert",
        visibility="owner_only",
        owner_user_id="usr_owner",
    )

    assert [n.seq for n in engine.replay_since(0, viewer=owner)] == [n1.seq, n2.seq, n3.seq]
    assert [n.seq for n in engine.replay_since(0, viewer=adult)] == [n1.seq]
    assert [n.seq for n in engine.replay_since(0, viewer=child_a)] == [n2.seq]
    assert [n.seq for n in engine.replay_since(0, viewer=child_b)] == []

    # Catch-up with after_seq skips older frames
    assert [n.seq for n in engine.replay_since(n1.seq, viewer=owner)] == [n2.seq, n3.seq]
    assert [n.seq for n in engine.replay_since(n2.seq, viewer=child_a)] == []


def test_notifications_ws_and_rest_endpoints(tmp_path: Path) -> None:
    cfg = _make_settings(tmp_path)
    app = create_hub_app(settings=cfg)

    with TestClient(app) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "secret-pass-123"},
        )
        assert login.status_code == 200
        token = login.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        # Status endpoint before any notifications
        st0 = client.get("/api/v1/notifications/status", headers=headers)
        assert st0.status_code == 200
        assert st0.json()["connected_clients"] == 0

        # Invalid WS ticket rejected with 4401
        with pytest.raises(WebSocketDisconnect) as exc_info:
            with client.websocket_connect("/api/v1/notifications/ws?ticket=invalid-ticket"):
                pass
        assert exc_info.value.code == 4401

        # Trigger a test notification before connecting so after_id=0 replays it
        test_resp = client.post(
            "/api/v1/notifications/test",
            headers=headers,
            json={"title": "Test Chime", "body": "Hello from Hub", "kind": "timer"},
        )
        assert test_resp.status_code == 200
        body = test_resp.json()
        assert body["delivered"] is True
        sent = body["notification"]
        assert sent["title"] == "Test Chime"
        assert sent["seq"] >= 1

        # Mint WS ticket and connect with after_id=0
        t_resp = client.post("/api/v1/auth/ws-ticket", headers=headers)
        assert t_resp.status_code == 200
        ticket = t_resp.json()["ticket"]

        with client.websocket_connect(f"/api/v1/notifications/ws?ticket={ticket}&after_id=0") as ws:
            hello = ws.receive_json()
            assert hello["type"] == "connected"
            frame = ws.receive_json()
            assert frame["type"] == "notification"
            assert frame["seq"] == sent["seq"]
            assert frame["title"] == "Test Chime"
            assert frame["kind"] == "timer"

            ws.send_json({"type": "ping"})
            pong = ws.receive_json()
            assert pong["type"] == "pong"
