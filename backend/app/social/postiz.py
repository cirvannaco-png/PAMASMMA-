"""Server-side Postiz public API adapter for PAMASMMA."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.config import get_settings


class PostizNotConfigured(RuntimeError):
    """Raised when Postiz credentials have not been installed."""


class PostizConfigurationError(RuntimeError):
    """Raised when the configured Postiz endpoint is unsafe or malformed."""


class PostizAPIError(RuntimeError):
    def __init__(self, status_code: int, message: str = "Postiz request failed") -> None:
        super().__init__(message)
        self.status_code = status_code


class PostizClient:
    """Small typed boundary; API keys never leave the backend."""

    def __init__(self, api_key: str | None = None, api_url: str | None = None) -> None:
        settings = get_settings()
        configured_key = (
            settings.postiz_api_key.get_secret_value() if settings.postiz_api_key else ""
        )
        self.api_key = (api_key or configured_key).strip()
        self.api_url = (api_url or settings.postiz_api_url).rstrip("/")
        parsed_url = urlsplit(self.api_url)
        local_http = (
            parsed_url.scheme == "http"
            and parsed_url.hostname in {"localhost", "127.0.0.1"}
            and not settings.is_production
        )
        if not parsed_url.hostname or (parsed_url.scheme != "https" and not local_http):
            raise PostizConfigurationError(
                "POSTIZ_API_URL must use HTTPS outside local development."
            )
        if not self.api_key:
            raise PostizNotConfigured("Postiz API key is not configured.")

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> Any:
        try:
            async with httpx.AsyncClient(
                base_url=self.api_url,
                timeout=httpx.Timeout(20.0, connect=5.0),
                headers={"Authorization": self.api_key, "Accept": "application/json"},
            ) as client:
                response = await client.request(
                    method,
                    path,
                    params=params,
                    json=json_body,
                )
        except httpx.TimeoutException as exc:
            raise PostizAPIError(504, "Postiz request timed out.") from exc
        except httpx.HTTPError as exc:
            raise PostizAPIError(502, "Postiz is temporarily unreachable.") from exc

        if response.status_code >= 400:
            # Do not echo provider response bodies: they may contain account metadata.
            message = (
                "Postiz rejected the request."
                if response.status_code < 500
                else "Postiz is temporarily unavailable."
            )
            raise PostizAPIError(response.status_code, message)
        if response.status_code == 204 or not response.content:
            return {}
        try:
            return response.json()
        except ValueError as exc:
            raise PostizAPIError(502, "Postiz returned an invalid response.") from exc

    async def me(self) -> dict[str, Any]:
        result = await self.request("GET", "/public/v1/me")
        if not isinstance(result, dict):
            raise PostizAPIError(502, "Postiz returned an unexpected account response.")
        return result

    async def integrations(self) -> list[dict[str, Any]]:
        result = await self.request("GET", "/public/v1/integrations")
        if not isinstance(result, list):
            raise PostizAPIError(502, "Postiz returned an unexpected integrations response.")
        return [
            {
                "id": str(item.get("id", "")),
                "name": str(item.get("name") or item.get("identifier") or "Social account"),
                "identifier": str(item.get("identifier", "")),
                "picture": item.get("picture"),
                "disabled": bool(item.get("disabled", False)),
                "profile": item.get("profile"),
            }
            for item in result
            if isinstance(item, dict) and item.get("id")
        ]

    async def posts(self, start_date: str, end_date: str) -> Any:
        return await self.request(
            "GET",
            "/public/v1/posts",
            params={"startDate": start_date, "endDate": end_date},
        )

    async def create_draft(
        self,
        integration_ids: list[str],
        content: str,
        *,
        title: str | None = None,
    ) -> Any:
        del title  # Postiz uses provider-specific settings for platform titles.
        if not integration_ids:
            raise ValueError("At least one connected Postiz channel is required.")
        if not content.strip():
            raise ValueError("Post content cannot be empty.")
        publish_date = (datetime.now(UTC) + timedelta(minutes=15)).isoformat()
        body = {
            "type": "draft",
            "creationMethod": "API",
            "date": publish_date,
            "shortLink": False,
            "tags": [],
            "posts": [
                {
                    "integration": {"id": integration_id},
                    "value": [{"content": content.strip(), "image": [], "delay": 0}],
                    "settings": {},
                }
                for integration_id in integration_ids
            ],
        }
        return await self.request("POST", "/public/v1/posts", json_body=body)
