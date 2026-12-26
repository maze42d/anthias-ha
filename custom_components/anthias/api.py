"""API client for Anthias devices."""

from __future__ import annotations

import logging
from typing import Any

import aiohttp

_LOGGER = logging.getLogger(__name__)


class AnthiasError(Exception):
    """Base error for Anthias API client."""


class AnthiasConnectionError(AnthiasError):
    """Error communicating with the Anthias device."""


class AnthiasApiError(AnthiasError):
    """Error returned by the Anthias API."""

    def __init__(self, message: str) -> None:
        """Initialize the API error."""
        super().__init__(message)
        self.message = message


def normalize_host(host: str) -> str:
    """Normalize an Anthias host into a base URL."""
    value = host.strip()
    if not value:
        raise ValueError("Host is required")
    if value.lower().startswith(("http://", "https://")):
        scheme, _, remainder = value.partition("://")
        host_part = remainder.strip().strip("/")
        if not host_part:
            raise ValueError("Host is required")
        return f"{scheme.lower()}://{host_part}"
    host_part = value.strip("/")
    if not host_part:
        raise ValueError("Host is required")
    return f"https://{host_part}"


class AnthiasClient:
    """Client for the Anthias v2 API."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        token: str | None = None,
        verify_ssl: bool = False,
    ) -> None:
        """Initialize the client."""
        self._session = session
        self._base_url = normalize_host(host)
        self._token = token
        self._verify_ssl = verify_ssl

    async def _request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
    ) -> Any:
        """Make a request to the Anthias API."""
        headers: dict[str, str] = {}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"

        url = f"{self._base_url}/api/v2/{path}"
        try:
            async with self._session.request(
                method,
                url,
                json=payload,
                headers=headers,
                ssl=self._verify_ssl,
                timeout=aiohttp.ClientTimeout(total=10),
            ) as response:
                body: Any = None
                try:
                    body = await response.json(content_type=None)
                except (ValueError, aiohttp.ContentTypeError):
                    body = await response.text()

                if response.status < 200 or response.status >= 300:
                    raise AnthiasApiError(
                        self._extract_message(
                            body, response.status, getattr(response, "reason", None)
                        )
                    )
                return body
        except AnthiasError:
            raise
        except (aiohttp.ClientError, TimeoutError) as err:
            raise AnthiasConnectionError(str(err) or err.__class__.__name__) from err

    @staticmethod
    def _extract_message(body: Any, status: int, reason: str | None) -> str:
        """Extract a useful error message from an API response."""
        if isinstance(body, dict):
            for key in ("error", "message", "detail"):
                value = body.get(key)
                if value:
                    return str(value)
        if isinstance(body, str) and body.strip():
            return body.strip()
        return f"HTTP {status} {reason or ''}".strip()

    async def get_info(self) -> dict[str, Any]:
        """Fetch device info."""
        return await self._request("GET", "info")

    async def get_device_settings(self) -> dict[str, Any]:
        """Fetch device settings."""
        return await self._request("GET", "device_settings")

    async def update_device_settings(self, payload: dict[str, Any]) -> None:
        """Update device settings."""
        await self._request("PATCH", "device_settings", payload)
