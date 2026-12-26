"""Tests for the Anthias config flow."""

import aiohttp
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.anthias.const import (
    CONF_API_TOKEN,
    CONF_HOST,
    CONF_VERIFY_SSL,
    DOMAIN,
)

INFO_URL = "https://10.1.10.139/api/v2/info"
SETTINGS_URL = "https://10.1.10.139/api/v2/device_settings"
INFO = {
    "mac_address": "AA:BB",
    "display_power": "Not available",
    "anthias_version": "v2026.12.1",
    "device_model": "Generic x86_64 Device",
}
SETTINGS = {
    "player_name": "Lunrox",
    "display_power_schedule_enabled": False,
    "display_power_on_time": "09:00",
    "display_power_off_time": "09:01",
    "display_power_days": "0,1,2,3,4,5,6",
}
USER_INPUT = {
    CONF_HOST: "10.1.10.139",
    CONF_API_TOKEN: "",
    CONF_VERIFY_SSL: False,
}


async def test_user_flow_success(hass, aioclient_mock):
    aioclient_mock.get(INFO_URL, json=INFO)
    aioclient_mock.get(SETTINGS_URL, json=SETTINGS)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Lunrox"
    assert result["data"] == {
        CONF_HOST: "https://10.1.10.139",
        CONF_API_TOKEN: "",
        CONF_VERIFY_SSL: False,
    }
    assert result["result"].unique_id == "AA:BB"


async def test_user_flow_cannot_connect(hass, aioclient_mock):
    aioclient_mock.get(INFO_URL, status=500, json={"error": "boom"})
    aioclient_mock.get(SETTINGS_URL, json=SETTINGS)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_user_flow_invalid_host(hass, aioclient_mock):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    flow_id = result["flow_id"]
    for host in ("", "   ", "/", "http://", "https://"):
        result = await hass.config_entries.flow.async_configure(
            flow_id, {**USER_INPUT, CONF_HOST: host}
        )
        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == {"base": "invalid_host"}

    assert aioclient_mock.call_count == 0


async def test_user_flow_connection_error(hass, aioclient_mock):
    aioclient_mock.get(INFO_URL, exc=aiohttp.ClientError("boom"))
    aioclient_mock.get(SETTINGS_URL, json=SETTINGS)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_user_flow_token_and_ssl_settings(hass, aioclient_mock):
    aioclient_mock.get(INFO_URL, json=INFO)
    aioclient_mock.get(SETTINGS_URL, json=SETTINGS)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_HOST: "HTTPS://10.1.10.139/",
            CONF_API_TOKEN: "secret",
            CONF_VERIFY_SSL: True,
        },
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {
        CONF_HOST: "https://10.1.10.139",
        CONF_API_TOKEN: "secret",
        CONF_VERIFY_SSL: True,
    }
    assert aioclient_mock.call_count >= 2
    for _method, _url, _data, headers in aioclient_mock.mock_calls:
        assert headers["Authorization"] == "Bearer secret"


async def test_user_flow_fallback_unique_id_and_title(hass, aioclient_mock):
    aioclient_mock.get(INFO_URL, json={"device_model": "Generic x86_64 Device"})
    aioclient_mock.get(SETTINGS_URL, json={})

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "https://10.1.10.139"
    assert result["result"].unique_id == "https://10.1.10.139"


async def test_user_flow_already_configured(hass, aioclient_mock):
    MockConfigEntry(domain=DOMAIN, unique_id="AA:BB").add_to_hass(hass)
    aioclient_mock.get(INFO_URL, json=INFO)
    aioclient_mock.get(SETTINGS_URL, json=SETTINGS)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
