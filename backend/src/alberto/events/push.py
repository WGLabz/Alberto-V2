"""Optional background mobile push subscriber supporting ntfy and FCM HTTP v1 (P4-03)."""

from __future__ import annotations

from typing import Any

import httpx

from alberto.core.config import Settings
from alberto.core.logging import get_logger

logger = get_logger(__name__)

_NTFY_PRIORITY = {"low": "2", "default": "3", "high": "4", "urgent": "5"}


class PushNotificationService:
    """Sends push alerts via ntfy or FCM when configured; safe no-op when disabled."""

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
        if self._settings.push_provider == "ntfy":
            return bool(self._settings.ntfy_topic.strip())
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
            "ntfy_base_url": self._settings.ntfy_base_url
            if self._settings.push_provider == "ntfy"
            else None,
            "ntfy_topic_configured": bool(self._settings.ntfy_topic.strip()),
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
        """Deliver a push notification via the configured provider."""
        if not self.enabled:
            return {"delivered": False, "provider": self.provider, "reason": "disabled"}

        if self._settings.push_provider == "ntfy":
            return await self._send_ntfy(
                title=title, body=body, priority=priority, tags=tags or []
            )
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

    async def _send_ntfy(
        self,
        *,
        title: str,
        body: str,
        priority: str,
        tags: list[str],
    ) -> dict[str, Any]:
        base = self._settings.ntfy_base_url.rstrip("/")
        topic = self._settings.ntfy_topic.strip().lstrip("/")
        headers: dict[str, str] = {
            "Title": title,
            "Priority": _NTFY_PRIORITY.get(priority, "3"),
        }
        if tags:
            headers["Tags"] = ",".join(tags)
        token = self._settings.ntfy_token.get_secret_value().strip()
        if token:
            headers["Authorization"] = f"Bearer {token}"

        resp = await self._post(
            f"{base}/{topic}", headers=headers, content=body.encode("utf-8")
        )
        resp.raise_for_status()
        return {"delivered": True, "provider": "ntfy", "status_code": resp.status_code}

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
