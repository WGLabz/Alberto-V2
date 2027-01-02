"""Optional /api/v1/audio (STT/TTS) and /api/v1/push endpoints (P4-03)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import httpx
from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import StreamingResponse

from alberto.api.v1.auth import make_require_owner, make_require_user
from alberto.api.v1.errors import api_error as _api_error
from alberto.core.config import Settings
from alberto.core.vault import CredentialVault
from alberto.events.push import PushNotificationService
from alberto.hub.auth import AuthService
from alberto.models.api.auth import ClientSessionInfo
from alberto.models.api.v1 import (
    AudioConfigUpdateRequest,
    PushTestRequest,
    SpeechSynthesisRequest,
)
from alberto.stores.auth import get_system_setting, set_system_setting
from alberto.stores.registry import get_llm_endpoint

MAX_AUDIO_BYTES = 25 * 1024 * 1024
AUDIO_CONFIG_KEY = "audio_config"

_AUDIO_MIME = {
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
    "opus": "audio/opus",
    "aac": "audio/aac",
}


def create_audio_and_push_router(
    *,
    settings: Settings,
    auth: AuthService,
    push: PushNotificationService,
    vault: CredentialVault | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> APIRouter:
    """Create /api/v1/audio/* (STT/TTS) and /api/v1/push/* endpoints."""
    router = APIRouter(prefix="/api/v1", tags=["audio", "push"])
    require_user = make_require_user(auth)
    require_owner = make_require_owner(auth)

    async def _effective_audio_config() -> dict[str, Any]:
        saved: dict[str, Any] = {}
        try:
            stored = await get_system_setting(settings.control_db_path("auth"), AUDIO_CONFIG_KEY)
            if stored is not None:
                saved = stored
        except Exception:  # noqa: BLE001
            saved = {}

        endpoint_id = str(saved.get("llm_endpoint_id") or "").strip()
        override_base = str(saved.get("base_url") or "").strip()
        resolved_base = ""
        resolved_key = ""

        if endpoint_id:
            ep = await get_llm_endpoint(endpoint_id, settings)
            if ep is not None:
                resolved_base = str(ep.get("base_url") or "").strip()
                secret_ref = str(ep.get("api_key_vault_ref") or "").strip()
                if secret_ref and vault is not None:
                    try:
                        resolved_key = (await vault.get_secret(secret_ref)) or ""
                    except Exception:  # noqa: BLE001
                        resolved_key = ""

        if not resolved_base:
            resolved_base = (
                override_base or settings.audio_base_url or settings.default_llm_base_url
            )
        if not resolved_key:
            resolved_key = (
                settings.audio_api_key.get_secret_value().strip()
                or settings.default_llm_api_key.get_secret_value().strip()
            )

        tts_format = str(saved.get("tts_format") or "mp3").strip().lower()
        if tts_format not in _AUDIO_MIME:
            tts_format = "mp3"

        return {
            "base_url": resolved_base.rstrip("/"),
            "api_key": resolved_key,
            "llm_endpoint_id": endpoint_id,
            "stt_model": str(saved.get("stt_model") or settings.audio_stt_model).strip(),
            "tts_model": str(saved.get("tts_model") or settings.audio_tts_model).strip(),
            "tts_voice": str(saved.get("tts_voice") or settings.audio_tts_voice).strip(),
            "tts_format": tts_format,
            "source": "settings" if saved else "env",
        }

    def _auth_headers(api_key: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {api_key}"} if api_key else {}

    def _public_status(cfg: dict[str, Any]) -> dict[str, Any]:
        return {
            "base_url": cfg["base_url"],
            "llm_endpoint_id": cfg["llm_endpoint_id"],
            "stt_model": cfg["stt_model"],
            "tts_model": cfg["tts_model"],
            "tts_voice": cfg["tts_voice"],
            "tts_format": cfg["tts_format"],
            "source": cfg["source"],
        }

    @router.get("/audio/status")
    async def audio_status(
        _session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        cfg = await _effective_audio_config()
        return _public_status(cfg)

    @router.put("/audio/config")
    async def update_audio_config(
        body: AudioConfigUpdateRequest,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        auth_db = settings.control_db_path("auth")
        existing = await get_system_setting(auth_db, AUDIO_CONFIG_KEY) or {}
        next_cfg = dict(existing)

        if body.llm_endpoint_id is not None:
            ep_id = body.llm_endpoint_id.strip()
            if ep_id:
                ep = await get_llm_endpoint(ep_id, settings)
                if ep is None:
                    raise _api_error(404, "ENDPOINT_NOT_FOUND", f"LLM endpoint '{ep_id}' not found")
                next_cfg["llm_endpoint_id"] = ep_id
            else:
                next_cfg["llm_endpoint_id"] = ""
        if body.base_url is not None:
            next_cfg["base_url"] = body.base_url.strip().rstrip("/")
        if body.tts_model is not None:
            next_cfg["tts_model"] = body.tts_model.strip()
        if body.tts_voice is not None:
            next_cfg["tts_voice"] = body.tts_voice.strip()
        if body.tts_format is not None:
            next_cfg["tts_format"] = body.tts_format
        if body.stt_model is not None:
            next_cfg["stt_model"] = body.stt_model.strip()

        await set_system_setting(auth_db, AUDIO_CONFIG_KEY, next_cfg)
        cfg = await _effective_audio_config()
        return _public_status(cfg)

    @router.post("/audio/transcriptions")
    async def transcribe_audio(
        file: UploadFile = File(...),  # noqa: B008
        model: str | None = Form(default=None),  # noqa: B008
        language: str | None = Form(default=None),  # noqa: B008
        prompt: str | None = Form(default=None),  # noqa: B008
        _session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        raw = await file.read()
        if not raw:
            raise _api_error(400, "AUDIO_EMPTY", "Audio upload is empty")
        if len(raw) > MAX_AUDIO_BYTES:
            raise _api_error(413, "AUDIO_TOO_LARGE", "Audio upload exceeds 25 MB cap")

        cfg = await _effective_audio_config()
        base = cfg["base_url"]
        headers = _auth_headers(cfg["api_key"])
        chosen_model = (model or cfg["stt_model"]).strip()
        data: dict[str, str] = {"model": chosen_model}
        if language:
            data["language"] = language.strip()
        if prompt:
            data["prompt"] = prompt.strip()
        files = {
            "file": (
                file.filename or "audio.wav",
                raw,
                file.content_type or "audio/wav",
            )
        }
        try:
            if http_client is not None:
                resp = await http_client.post(
                    f"{base}/audio/transcriptions",
                    headers=headers,
                    data=data,
                    files=files,
                )
            else:
                async with httpx.AsyncClient(timeout=60.0) as client:
                    resp = await client.post(
                        f"{base}/audio/transcriptions",
                        headers=headers,
                        data=data,
                        files=files,
                    )
            resp.raise_for_status()
            payload = resp.json()
        except httpx.HTTPError as exc:
            raise _api_error(
                503,
                "AUDIO_STT_UNREACHABLE",
                f"STT backend error: {exc}",
                retryable=True,
            ) from exc

        return {
            "text": str(payload.get("text", "")),
            "model": chosen_model,
        }

    @router.post("/audio/speech")
    async def synthesize_speech(
        body: SpeechSynthesisRequest,
        _session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> StreamingResponse:
        cfg = await _effective_audio_config()
        base = cfg["base_url"]
        headers = _auth_headers(cfg["api_key"])
        chosen_format = body.response_format or cfg["tts_format"]
        req_json = {
            "model": (body.model or cfg["tts_model"]).strip(),
            "voice": (body.voice or cfg["tts_voice"]).strip(),
            "input": body.text,
            "response_format": chosen_format,
        }
        owned_client: httpx.AsyncClient | None = None
        client = http_client
        if client is None:
            owned_client = httpx.AsyncClient(timeout=60.0)
            client = owned_client
        try:
            req = client.build_request(
                "POST", f"{base}/audio/speech", headers=headers, json=req_json
            )
            resp = await client.send(req, stream=True)
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            if owned_client is not None:
                await owned_client.aclose()
            raise _api_error(
                503,
                "AUDIO_TTS_UNREACHABLE",
                f"TTS backend error: {exc}",
                retryable=True,
            ) from exc

        async def _iter_audio() -> AsyncIterator[bytes]:
            try:
                async for chunk in resp.aiter_bytes():
                    if chunk:
                        yield chunk
            finally:
                await resp.aclose()
                if owned_client is not None:
                    await owned_client.aclose()

        media_type = _AUDIO_MIME.get(chosen_format, "audio/mpeg")
        return StreamingResponse(_iter_audio(), media_type=media_type)

    @router.get("/push/status")
    async def push_status(
        _session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        return push.status_dict()

    @router.post("/push/test")
    async def push_test(
        body: PushTestRequest,
        _session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        try:
            return await push.send(
                title=body.title,
                body=body.body,
                priority=body.priority,
                tags=body.tags,
            )
        except httpx.HTTPError as exc:
            raise _api_error(
                502,
                "PUSH_DELIVERY_FAILED",
                f"Push provider error: {exc}",
                retryable=True,
            ) from exc

    return router
