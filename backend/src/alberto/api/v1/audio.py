"""Optional /api/v1/audio (STT/TTS) and /api/v1/push endpoints (P4-03)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import httpx
from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import StreamingResponse

from alberto.api.v1.auth import make_require_owner
from alberto.api.v1.errors import api_error as _api_error
from alberto.core.config import Settings
from alberto.events.push import PushNotificationService
from alberto.hub.auth import AuthService
from alberto.models.api.auth import ClientSessionInfo
from alberto.models.api.v1 import PushTestRequest, SpeechSynthesisRequest

MAX_AUDIO_BYTES = 25 * 1024 * 1024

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
    http_client: httpx.AsyncClient | None = None,
) -> APIRouter:
    """Create /api/v1/audio/* (STT/TTS) and /api/v1/push/* endpoints."""
    router = APIRouter(prefix="/api/v1", tags=["audio", "push"])
    require_owner = make_require_owner(auth)

    def _audio_endpoint() -> tuple[str, dict[str, str]]:
        base = (settings.audio_base_url or settings.default_llm_base_url).rstrip("/")
        key = (
            settings.audio_api_key.get_secret_value().strip()
            or settings.default_llm_api_key.get_secret_value().strip()
        )
        headers: dict[str, str] = {}
        if key:
            headers["Authorization"] = f"Bearer {key}"
        return base, headers

    @router.get("/audio/status")
    async def audio_status(
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        base, _ = _audio_endpoint()
        return {
            "base_url": base,
            "stt_model": settings.audio_stt_model,
            "tts_model": settings.audio_tts_model,
            "tts_voice": settings.audio_tts_voice,
        }

    @router.post("/audio/transcriptions")
    async def transcribe_audio(
        file: UploadFile = File(...),  # noqa: B008
        model: str | None = Form(default=None),  # noqa: B008
        language: str | None = Form(default=None),  # noqa: B008
        prompt: str | None = Form(default=None),  # noqa: B008
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        raw = await file.read()
        if not raw:
            raise _api_error(400, "AUDIO_EMPTY", "Audio upload is empty")
        if len(raw) > MAX_AUDIO_BYTES:
            raise _api_error(413, "AUDIO_TOO_LARGE", "Audio upload exceeds 25 MB cap")

        base, headers = _audio_endpoint()
        chosen_model = (model or settings.audio_stt_model).strip()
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
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> StreamingResponse:
        base, headers = _audio_endpoint()
        req_json = {
            "model": (body.model or settings.audio_tts_model).strip(),
            "voice": (body.voice or settings.audio_tts_voice).strip(),
            "input": body.text,
            "response_format": body.response_format,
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

        media_type = _AUDIO_MIME.get(body.response_format, "audio/mpeg")
        return StreamingResponse(_iter_audio(), media_type=media_type)

    @router.get("/push/status")
    async def push_status(
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
    ) -> dict[str, Any]:
        return push.status_dict()

    @router.post("/push/test")
    async def push_test(
        body: PushTestRequest,
        _session: ClientSessionInfo = Depends(require_owner),  # noqa: B008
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
