"""Optional external FCM HTTP v1 push subscriber (native WebSocket push is always active)."""

from __future__ import annotations

from typing import Any

import httpx

from alberto.core.config import Settings
from alberto.core.logging import get_logger

logger = get_logger(__name__)


class PushNotificationService:
    """Sends optional external FCM push alerts when configured; safe no-op when disabled."""

    def __init__(
        self,
        settings: Settings,
        *,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._settings = settings
        self._http = http_client

    @property
    def provider(self) -> str:
        return self._settings.push_provider

    @property
    def enabled(self) -> bool:
        if self._settings.push_provider == "fcm":
            return bool(
                self._settings.fcm_server_url.strip()
                and self._settings.fcm_device_token.get_secret_value().strip()
            )
        return False

    def status_dict(self) -> dict[str, Any]:
        return {
            "provider": self._settings.push_provider,
            "enabled": self.enabled,
            "ws_push_enabled": True,
            "fcm_configured": bool(
                self._settings.fcm_server_url.strip()
                and self._settings.fcm_device_token.get_secret_value().strip()
            ),
        }

    async def send(
        self,
        *,
        title: str,
        body: str,
        priority: str = "default",
        tags: list[str] | None = None,
        data: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Deliver an external push notification via FCM if configured."""
        _ = (priority, tags)
        if not self.enabled:
            return {"delivered": False, "provider": self.provider, "reason": "disabled"}
        if self._settings.push_provider == "fcm":
            return await self._send_fcm(title=title, body=body, data=data or {})
        return {"delivered": False, "provider": self.provider, "reason": "unsupported"}

    async def _post(
        self,
        url: str,
        *,
        headers: dict[str, str],
        content: bytes | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> httpx.Response:
        if self._http is not None:
            return await self._http.post(
                url, headers=headers, content=content, json=json_body
            )
        async with httpx.AsyncClient(timeout=10.0) as client:
            return await client.post(
                url, headers=headers, content=content, json=json_body
            )

    async def _send_fcm(
        self,
        *,
        title: str,
        body: str,
        data: dict[str, str],
    ) -> dict[str, Any]:
        headers = {"Content-Type": "application/json"}
        bearer = self._settings.fcm_bearer_token.get_secret_value().strip()
        if bearer:
            headers["Authorization"] = f"Bearer {bearer}"

        payload = {
            "message": {
                "token": self._settings.fcm_device_token.get_secret_value().strip(),
                "notification": {"title": title, "body": body},
                "data": data,
            }
        }
        resp = await self._post(
            self._settings.fcm_server_url.strip(), headers=headers, json_body=payload
        )
        resp.raise_for_status()
        return {"delivered": True, "provider": "fcm", "status_code": resp.status_code}
