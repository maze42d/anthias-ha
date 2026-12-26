"""Live integration tests against a real Anthias device.

Run with:
    ANTHIAS_LIVE_HOST=10.1.10.139 nix develop -c uv run pytest tests/test_live.py -q
"""

from __future__ import annotations

import os

import pytest
import pytest_socket
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from custom_components.anthias.api import AnthiasClient
from custom_components.anthias.const import (
    CONF_API_TOKEN,
    CONF_HOST,
    CONF_VERIFY_SSL,
    DOMAIN,
)

LIVE_HOST = os.environ.get("ANTHIAS_LIVE_HOST")

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(not LIVE_HOST, reason="ANTHIAS_LIVE_HOST is not set"),
]

SCHEDULE_FIELDS = (
    "display_power_schedule_enabled",
    "display_power_on_time",
    "display_power_off_time",
    "display_power_days",
)
OVERRIDE_PAYLOAD = {
    "display_power_schedule_enabled": True,
    "display_power_on_time": "09:00",
    "display_power_off_time": "09:01",
    "display_power_days": "0,1,2,3,4,5,6",
}


def _schedule_payload(settings: dict) -> dict:
    return {field: settings[field] for field in SCHEDULE_FIELDS}


def _time_state(value: str) -> str:
    return f"{value}:00" if len(value) == 5 else value


async def test_live_anthias_integration(hass):
    """Exercise config flow and all entities against the live device."""
    assert LIVE_HOST is not None
    pytest_socket.enable_socket()
    pytest_socket.socket_allow_hosts([LIVE_HOST])
    client = AnthiasClient(
        async_get_clientsession(hass), LIVE_HOST, verify_ssl=False
    )
    original = _schedule_payload(await client.get_device_settings())

    try:
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        assert result["type"] is FlowResultType.FORM
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_HOST: LIVE_HOST,
                CONF_API_TOKEN: "",
                CONF_VERIFY_SSL: False,
            },
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY
        entry = result["result"]
        await hass.async_block_till_done()
        assert entry.state is ConfigEntryState.LOADED

        registry = er.async_get(hass)
        schedule_id = registry.async_get_entity_id(
            "switch", DOMAIN, f"{entry.entry_id}_schedule"
        )
        display_power_id = registry.async_get_entity_id(
            "switch", DOMAIN, f"{entry.entry_id}_display_power"
        )
        on_time_id = registry.async_get_entity_id(
            "time", DOMAIN, f"{entry.entry_id}_schedule_on_time"
        )
        off_time_id = registry.async_get_entity_id(
            "time", DOMAIN, f"{entry.entry_id}_schedule_off_time"
        )
        assert all(
            (schedule_id, display_power_id, on_time_id, off_time_id)
        )

        assert hass.states.get(schedule_id).state == (
            "on" if original["display_power_schedule_enabled"] else "off"
        )
        expected_power = "off" if original == OVERRIDE_PAYLOAD else "on"
        assert hass.states.get(display_power_id).state == expected_power
        assert hass.states.get(on_time_id).state == _time_state(
            original["display_power_on_time"]
        )
        assert hass.states.get(off_time_id).state == _time_state(
            original["display_power_off_time"]
        )

        normal_entity_states = {
            schedule_id: hass.states.get(schedule_id).state,
            on_time_id: hass.states.get(on_time_id).state,
            off_time_id: hass.states.get(off_time_id).state,
        }

        # Display power off -> device override; schedule entities show override.
        await hass.services.async_call(
            "switch",
            "turn_off",
            {"entity_id": display_power_id},
            blocking=True,
        )
        assert _schedule_payload(await client.get_device_settings()) == OVERRIDE_PAYLOAD
        assert hass.states.get(display_power_id).state == "off"
        assert hass.states.get(schedule_id).state == "on"
        assert hass.states.get(on_time_id).state == "09:00:00"
        assert hass.states.get(off_time_id).state == "09:01:00"

        # Display power on -> device schedule and entities restored.
        await hass.services.async_call(
            "switch",
            "turn_on",
            {"entity_id": display_power_id},
            blocking=True,
        )
        assert _schedule_payload(await client.get_device_settings()) == original
        assert hass.states.get(display_power_id).state == "on"
        for entity_id, expected_state in normal_entity_states.items():
            assert hass.states.get(entity_id).state == expected_state

        # Editing schedule while display power is off exits forced-off mode.
        await hass.services.async_call(
            "switch",
            "turn_off",
            {"entity_id": display_power_id},
            blocking=True,
        )
        edited_on_time = "07:30" if original["display_power_on_time"] != "07:30" else "07:45"
        await hass.services.async_call(
            "time",
            "set_value",
            {"entity_id": on_time_id, "time": f"{edited_on_time}:00"},
            blocking=True,
        )
        settings = await client.get_device_settings()
        assert settings["display_power_on_time"] == edited_on_time
        assert hass.states.get(on_time_id).state == f"{edited_on_time}:00"
        assert hass.states.get(display_power_id).state == "on"

        await client.update_device_settings(original)
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()

        # Edit schedule on time through the entity and restore it.
        new_on_time = "07:30" if original["display_power_on_time"] != "07:30" else "07:45"
        await hass.services.async_call(
            "time",
            "set_value",
            {"entity_id": on_time_id, "time": f"{new_on_time}:00"},
            blocking=True,
        )
        settings = await client.get_device_settings()
        assert settings["display_power_on_time"] == new_on_time
        assert hass.states.get(on_time_id).state == f"{new_on_time}:00"

        await hass.services.async_call(
            "time",
            "set_value",
            {
                "entity_id": on_time_id,
                "time": _time_state(original["display_power_on_time"]),
            },
            blocking=True,
        )
        settings = await client.get_device_settings()
        assert settings["display_power_on_time"] == original["display_power_on_time"]

        # Toggle schedule switch on and off.
        await hass.services.async_call(
            "switch",
            "turn_on",
            {"entity_id": schedule_id},
            blocking=True,
        )
        assert (await client.get_device_settings())[
            "display_power_schedule_enabled"
        ] is True
        assert hass.states.get(schedule_id).state == "on"

        await hass.services.async_call(
            "switch",
            "turn_off",
            {"entity_id": schedule_id},
            blocking=True,
        )
        assert (await client.get_device_settings())[
            "display_power_schedule_enabled"
        ] is False
        assert hass.states.get(schedule_id).state == "off"
    finally:
        await client.update_device_settings(original)
