"""Unit & API tests for P4-03 Push Notifications (ntfy/FCM) and /api/v1/audio (STT/TTS)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from alberto.core.config import Settings
from alberto.core.db import migrate_control_databases
from alberto.events.push import PushNotificationService
from alberto.hub.app import create_hub_app


def _make_settings(tmp_path: Path, **overrides: Any) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        backup_dir=tmp_path / "backups",
        auth_username="admin",
        auth_password=SecretStr("secret-pass-123"),
        **overrides,
    )


@pytest.mark.asyncio
async def test_push_service_ntfy_fcm_and_disabled(tmp_path: Path) -> None:
    captured: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, json={"id": "ok"})

    mock_http = httpx.AsyncClient(transport=httpx.MockTransport(_handler))

    # Disabled by default -> safe no-op
    disabled = PushNotificationService(_make_settings(tmp_path), http_client=mock_http)
    assert disabled.enabled is False
    res_off = await disabled.send(title="Hi", body="Test")
    assert res_off["delivered"] is False
    assert len(captured) == 0

    # ntfy delivery
    ntfy_cfg = _make_settings(
        tmp_path,
        push_provider="ntfy",
        ntfy_base_url="https://ntfy.example.local",
        ntfy_topic="alberto-alerts",
        ntfy_token=SecretStr("tk_ntfy_123"),
    )
    ntfy = PushNotificationService(ntfy_cfg, http_client=mock_http)
    assert ntfy.enabled is True
    res_ntfy = await ntfy.send(
        title="Approval Needed",
        body="Delete issue #42",
        priority="high",
        tags=["warning"],
    )
    assert res_ntfy["delivered"] is True
    assert str(captured[-1].url) == "https://ntfy.example.local/alberto-alerts"
    assert captured[-1].headers["Title"] == "Approval Needed"
    assert captured[-1].headers["Priority"] == "4"
    assert captured[-1].headers["Authorization"] == "Bearer tk_ntfy_123"

    # FCM HTTP v1 delivery
    fcm_cfg = _make_settings(
        tmp_path,
        push_provider="fcm",
        fcm_server_url="https://fcm.googleapis.com/v1/projects/demo/messages:send",
        fcm_bearer_token=SecretStr("fcm_oauth_tok"),
        fcm_device_token=SecretStr("dev_token_abc"),
    )
    fcm = PushNotificationService(fcm_cfg, http_client=mock_http)
    assert fcm.enabled is True
    res_fcm = await fcm.send(title="Reminder", body="Standup in 5m", data={"kind": "schedule"})
    assert res_fcm["delivered"] is True
    body_json = json.loads(captured[-1].content.decode("utf-8"))
    assert body_json["message"]["token"] == "dev_token_abc"
    assert body_json["message"]["notification"]["title"] == "Reminder"
    assert captured[-1].headers["Authorization"] == "Bearer fcm_oauth_tok"
    await mock_http.aclose()


@pytest.mark.asyncio
async def test_audio_stt_tts_and_push_v1_endpoints(tmp_path: Path) -> None:
    def _upstream(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/audio/transcriptions"):
            return httpx.Response(200, json={"text": "Remind me at 6pm"})
        if request.url.path.endswith("/audio/speech"):
            return httpx.Response(
                200, content=b"FAKE_MP3_BYTES", headers={"content-type": "audio/mpeg"}
            )
        if request.url.path.endswith("/alberto-test"):
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(404)

    settings = _make_settings(
        tmp_path,
        push_provider="ntfy",
        ntfy_base_url="http://ntfy.test",
        ntfy_topic="alberto-test",
        audio_base_url="http://audio.test/v1",
        audio_stt_model="whisper-large-v3-turbo",
        audio_tts_model="kokoro",
    )
    await migrate_control_databases(settings)
    upstream_client = httpx.AsyncClient(transport=httpx.MockTransport(_upstream))
    app = create_hub_app(settings, http_client=upstream_client)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        login = await client.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "secret-pass-123"},
        )
        assert login.status_code == 200
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        # Audio status
        st = await client.get("/api/v1/audio/status", headers=headers)
        assert st.status_code == 200
        assert st.json()["stt_model"] == "whisper-large-v3-turbo"
        assert st.json()["tts_model"] == "kokoro"

        # STT transcription
        stt = await client.post(
            "/api/v1/audio/transcriptions",
            headers=headers,
            files={"file": ("voice.wav", b"RIFF....WAVE", "audio/wav")},
        )
        assert stt.status_code == 200
        assert stt.json()["text"] == "Remind me at 6pm"

        # TTS speech synthesis
        tts = await client.post(
            "/api/v1/audio/speech",
            headers=headers,
            json={"text": "Hello from Alberto", "response_format": "mp3"},
        )
        assert tts.status_code == 200
        assert tts.headers["content-type"].startswith("audio/mpeg")
        assert tts.content == b"FAKE_MP3_BYTES"

        # Push status & test
        ps = await client.get("/api/v1/push/status", headers=headers)
        assert ps.status_code == 200
        assert ps.json()["enabled"] is True
        pt = await client.post(
            "/api/v1/push/test",
            headers=headers,
            json={"title": "Ping", "body": "Testing ntfy"},
        )
        assert pt.status_code == 200
        assert pt.json()["delivered"] is True

    await upstream_client.aclose()
