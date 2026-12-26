"""Tests for the Anthias API client."""

import aiohttp
import pytest
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from custom_components.anthias.api import (
    AnthiasApiError,
    AnthiasClient,
    AnthiasConnectionError,
    normalize_host,
)


def test_normalize_host():
    assert normalize_host("10.1.10.139") == "https://10.1.10.139"
    assert normalize_host("http://host:8000/") == "http://host:8000"
    assert normalize_host(" https://host/ ") == "https://host"
    assert normalize_host("HTTPS://Host/") == "https://Host"


@pytest.mark.parametrize("host", ["", "   ", "/", "http://", "https://", "http:///"])
def test_normalize_host_rejects_empty(host):
    with pytest.raises(ValueError):
        normalize_host(host)


async def test_get_device_settings_success(hass, aioclient_mock):
    settings = {
        "player_name": "Lunrox",
        "display_power_schedule_enabled": False,
        "display_power_on_time": "09:00",
        "display_power_off_time": "09:01",
        "display_power_days": "0,1,2,3,4,5,6",
    }
    aioclient_mock.get(
        "https://10.1.10.139/api/v2/device_settings",
        json=settings,
    )
    client = AnthiasClient(async_get_clientsession(hass), "10.1.10.139")

    result = await client.get_device_settings()

    assert result == settings
    method, url, _data, headers = aioclient_mock.mock_calls[0]
    assert method == "GET"
    assert str(url) == "https://10.1.10.139/api/v2/device_settings"
    assert "Authorization" not in headers


async def test_get_info_sends_bearer_token(hass, aioclient_mock):
    aioclient_mock.get("https://10.1.10.139/api/v2/info", json={"mac_address": "AA:BB"})
    client = AnthiasClient(
        async_get_clientsession(hass), "10.1.10.139", token="secret"
    )

    result = await client.get_info()

    assert result == {"mac_address": "AA:BB"}
    _method, _url, _data, headers = aioclient_mock.mock_calls[0]
    assert headers["Authorization"] == "Bearer secret"


async def test_update_device_settings_patch(hass, aioclient_mock):
    aioclient_mock.patch(
        "https://10.1.10.139/api/v2/device_settings",
        json={"message": "ok"},
    )
    client = AnthiasClient(async_get_clientsession(hass), "10.1.10.139")
    payload = {"display_power_schedule_enabled": True}

    await client.update_device_settings(payload)

    method, url, data, _headers = aioclient_mock.mock_calls[0]
    assert method == "PATCH"
    assert str(url) == "https://10.1.10.139/api/v2/device_settings"
    assert data == payload


async def test_api_error_includes_message(hass, aioclient_mock):
    aioclient_mock.get(
        "https://10.1.10.139/api/v2/info",
        status=503,
        json={"message": "No HDMI-CEC adapter detected on this device."},
    )
    client = AnthiasClient(async_get_clientsession(hass), "10.1.10.139")

    with pytest.raises(AnthiasApiError) as exc_info:
        await client.get_info()

    assert "No HDMI-CEC adapter detected on this device." in str(exc_info.value)
    assert exc_info.value.message == "No HDMI-CEC adapter detected on this device."


async def test_connection_error(hass, aioclient_mock):
    aioclient_mock.get("https://10.1.10.139/api/v2/info", exc=aiohttp.ClientError("boom"))
    client = AnthiasClient(async_get_clientsession(hass), "10.1.10.139")

    with pytest.raises(AnthiasConnectionError):
        await client.get_info()


class _FakeResponse:
    status = 200
    reason = "OK"

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def json(self, content_type=None):
        return {"ok": True}


class _RecordingSession:
    def __init__(self):
        self.kwargs = None

    def request(self, method, url, **kwargs):
        self.kwargs = kwargs
        return _FakeResponse()


async def test_verify_ssl_forwarded_to_request():
    session = _RecordingSession()
    client = AnthiasClient(session, "10.1.10.139", verify_ssl=True)

    assert await client.get_info() == {"ok": True}
    assert session.kwargs["ssl"] is True
