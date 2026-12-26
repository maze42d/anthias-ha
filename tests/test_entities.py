"""Tests for the Anthias switch and time entities."""

import pytest
from homeassistant.exceptions import HomeAssistantError
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMockResponse,
)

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
SCHEDULE_ENTITY = "switch.lunrox_schedule"
DISPLAY_POWER_ENTITY = "switch.lunrox_display_power"
ON_TIME_ENTITY = "time.lunrox_schedule_on_time"
OFF_TIME_ENTITY = "time.lunrox_schedule_off_time"


def make_settings(**overrides):
    settings = {
        "player_name": "Lunrox",
        "display_power_schedule_enabled": False,
        "display_power_on_time": "08:00",
        "display_power_off_time": "18:00",
        "display_power_days": "0,1,2,3,4,5",
    }
    settings.update(overrides)
    return settings


class FakeDevice:
    """Stateful Anthias HTTP mock."""

    def __init__(self, settings=None, info=None):
        self.settings = make_settings() if settings is None else dict(settings)
        self.info = dict(INFO) if info is None else dict(info)
        self.patches = []
        self.fail_patch = False

    def register(self, aioclient_mock):
        async def get_info(method, url, data):
            return AiohttpClientMockResponse(method, url, json=dict(self.info))

        async def get_settings(method, url, data):
            return AiohttpClientMockResponse(method, url, json=dict(self.settings))

        async def patch_settings(method, url, data):
            self.patches.append(dict(data))
            if self.fail_patch:
                return AiohttpClientMockResponse(
                    method, url, status=500, json={"error": "PATCH failed"}
                )
            self.settings.update(data)
            return AiohttpClientMockResponse(method, url, json={"message": "ok"})

        aioclient_mock.get(INFO_URL, side_effect=get_info)
        aioclient_mock.get(SETTINGS_URL, side_effect=get_settings)
        aioclient_mock.patch(SETTINGS_URL, side_effect=patch_settings)


async def setup_entry(hass, aioclient_mock, device=None):
    device = device or FakeDevice()
    device.register(aioclient_mock)
    entry = MockConfigEntry(
        domain=DOMAIN,
        entry_id="entry1",
        title="Lunrox",
        data={
            CONF_HOST: "https://10.1.10.139",
            CONF_API_TOKEN: "",
            CONF_VERIFY_SSL: False,
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry, device


async def test_setup_creates_expected_entities(hass, aioclient_mock):
    await setup_entry(hass, aioclient_mock)

    expected = {
        SCHEDULE_ENTITY: ("off", "Lunrox Schedule"),
        DISPLAY_POWER_ENTITY: ("on", "Lunrox Display power"),
        ON_TIME_ENTITY: ("08:00:00", "Lunrox Schedule on time"),
        OFF_TIME_ENTITY: ("18:00:00", "Lunrox Schedule off time"),
    }
    for entity_id, (state_value, friendly_name) in expected.items():
        state = hass.states.get(entity_id)
        assert state is not None, entity_id
        assert state.state == state_value
        assert state.attributes["friendly_name"] == friendly_name


async def test_schedule_switch_turns_on_and_off(hass, aioclient_mock):
    _entry, device = await setup_entry(hass, aioclient_mock)

    await hass.services.async_call(
        "switch",
        "turn_on",
        {"entity_id": SCHEDULE_ENTITY},
        blocking=True,
    )

    assert device.patches[-1] == {"display_power_schedule_enabled": True}
    assert device.settings["display_power_schedule_enabled"] is True
    assert hass.states.get(SCHEDULE_ENTITY).state == "on"

    await hass.services.async_call(
        "switch",
        "turn_off",
        {"entity_id": SCHEDULE_ENTITY},
        blocking=True,
    )

    assert device.patches[-1] == {"display_power_schedule_enabled": False}
    assert hass.states.get(SCHEDULE_ENTITY).state == "off"


async def test_time_entities_update_device(hass, aioclient_mock):
    _entry, device = await setup_entry(hass, aioclient_mock)

    await hass.services.async_call(
        "time",
        "set_value",
        {"entity_id": ON_TIME_ENTITY, "time": "07:30:00"},
        blocking=True,
    )

    assert device.patches[-1] == {"display_power_on_time": "07:30"}
    assert device.settings["display_power_on_time"] == "07:30"
    assert hass.states.get(ON_TIME_ENTITY).state == "07:30:00"

    await hass.services.async_call(
        "time",
        "set_value",
        {"entity_id": OFF_TIME_ENTITY, "time": "21:15:00"},
        blocking=True,
    )

    assert device.patches[-1] == {"display_power_off_time": "21:15"}
    assert device.settings["display_power_off_time"] == "21:15"
    assert hass.states.get(OFF_TIME_ENTITY).state == "21:15:00"


async def test_display_power_off_and_on_roundtrip(hass, aioclient_mock):
    _entry, device = await setup_entry(hass, aioclient_mock)

    await hass.services.async_call(
        "switch",
        "turn_off",
        {"entity_id": DISPLAY_POWER_ENTITY},
        blocking=True,
    )

    assert device.patches[-1] == {
        "display_power_schedule_enabled": True,
        "display_power_on_time": "09:00",
        "display_power_off_time": "09:01",
        "display_power_days": "0,1,2,3,4,5,6",
    }
    assert hass.states.get(DISPLAY_POWER_ENTITY).state == "off"
    assert hass.states.get(SCHEDULE_ENTITY).state == "on"
    assert hass.states.get(ON_TIME_ENTITY).state == "09:00:00"
    assert hass.states.get(OFF_TIME_ENTITY).state == "09:01:00"

    await hass.services.async_call(
        "switch",
        "turn_on",
        {"entity_id": DISPLAY_POWER_ENTITY},
        blocking=True,
    )

    assert device.patches[-1] == {
        "display_power_schedule_enabled": False,
        "display_power_on_time": "08:00",
        "display_power_off_time": "18:00",
        "display_power_days": "0,1,2,3,4,5",
    }
    assert device.settings["display_power_schedule_enabled"] is False
    assert hass.states.get(DISPLAY_POWER_ENTITY).state == "on"
    assert hass.states.get(SCHEDULE_ENTITY).state == "off"
    assert hass.states.get(ON_TIME_ENTITY).state == "08:00:00"
    assert hass.states.get(OFF_TIME_ENTITY).state == "18:00:00"


async def test_schedule_edit_while_display_off_applies_directly(
    hass, aioclient_mock
):
    _entry, device = await setup_entry(hass, aioclient_mock)
    await hass.services.async_call(
        "switch",
        "turn_off",
        {"entity_id": DISPLAY_POWER_ENTITY},
        blocking=True,
    )

    await hass.services.async_call(
        "time",
        "set_value",
        {"entity_id": ON_TIME_ENTITY, "time": "06:45:00"},
        blocking=True,
    )

    assert device.patches[-1] == {"display_power_on_time": "06:45"}
    assert hass.states.get(DISPLAY_POWER_ENTITY).state == "on"
    assert hass.states.get(SCHEDULE_ENTITY).state == "on"
    assert hass.states.get(ON_TIME_ENTITY).state == "06:45:00"
    assert hass.states.get(OFF_TIME_ENTITY).state == "09:01:00"


async def test_schedule_switch_off_while_display_off_ends_override(
    hass, aioclient_mock
):
    _entry, device = await setup_entry(hass, aioclient_mock)
    await hass.services.async_call(
        "switch",
        "turn_off",
        {"entity_id": DISPLAY_POWER_ENTITY},
        blocking=True,
    )

    await hass.services.async_call(
        "switch",
        "turn_off",
        {"entity_id": SCHEDULE_ENTITY},
        blocking=True,
    )

    assert device.patches[-1] == {"display_power_schedule_enabled": False}
    assert hass.states.get(DISPLAY_POWER_ENTITY).state == "on"
    assert hass.states.get(SCHEDULE_ENTITY).state == "off"
    assert hass.states.get(ON_TIME_ENTITY).state == "09:00:00"
    assert hass.states.get(OFF_TIME_ENTITY).state == "09:01:00"


async def test_entities_follow_external_device_schedule_change(
    hass, aioclient_mock
):
    entry, device = await setup_entry(hass, aioclient_mock)
    override = {
        "display_power_schedule_enabled": True,
        "display_power_on_time": "09:00",
        "display_power_off_time": "09:01",
        "display_power_days": "0,1,2,3,4,5,6",
    }
    device.settings.update(override)
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(DISPLAY_POWER_ENTITY).state == "off"
    assert hass.states.get(SCHEDULE_ENTITY).state == "on"
    assert hass.states.get(ON_TIME_ENTITY).state == "09:00:00"

    device.settings.update(
        {
            "display_power_schedule_enabled": True,
            "display_power_on_time": "10:00",
            "display_power_off_time": "20:00",
            "display_power_days": "0,1,2,3,4",
        }
    )
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(DISPLAY_POWER_ENTITY).state == "on"
    assert hass.states.get(SCHEDULE_ENTITY).state == "on"
    assert hass.states.get(ON_TIME_ENTITY).state == "10:00:00"
    assert hass.states.get(OFF_TIME_ENTITY).state == "20:00:00"


async def test_display_power_uses_api_reading_and_falls_back(
    hass, aioclient_mock
):
    device = FakeDevice(info={**INFO, "display_power": "False"})
    entry, _device = await setup_entry(hass, aioclient_mock, device=device)
    assert hass.states.get(DISPLAY_POWER_ENTITY).state == "off"

    await hass.services.async_call(
        "switch",
        "turn_on",
        {"entity_id": DISPLAY_POWER_ENTITY},
        blocking=True,
    )
    assert device.patches == []
    assert hass.states.get(DISPLAY_POWER_ENTITY).state == "off"

    device.info["display_power"] = "True"
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(DISPLAY_POWER_ENTITY).state == "on"

    device.info["display_power"] = "Not available"
    device.settings.update(
        {
            "display_power_schedule_enabled": True,
            "display_power_on_time": "09:00",
            "display_power_off_time": "09:01",
            "display_power_days": "0,1,2,3,4,5,6",
        }
    )
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(DISPLAY_POWER_ENTITY).state == "off"


async def test_service_error_raises_home_assistant_error(hass, aioclient_mock):
    _entry, device = await setup_entry(hass, aioclient_mock)
    settings_before = dict(device.settings)
    device.fail_patch = True

    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "switch",
            "turn_off",
            {"entity_id": DISPLAY_POWER_ENTITY},
            blocking=True,
        )

    assert device.settings == settings_before
    assert hass.states.get(DISPLAY_POWER_ENTITY).state == "on"
    assert hass.states.get(SCHEDULE_ENTITY).state == "off"
    assert hass.states.get(ON_TIME_ENTITY).state == "08:00:00"
    assert hass.states.get(OFF_TIME_ENTITY).state == "18:00:00"


async def test_entities_unavailable_when_update_fails(hass, aioclient_mock):
    entry, _device = await setup_entry(hass, aioclient_mock)
    aioclient_mock.clear_requests()
    aioclient_mock.get(INFO_URL, json=INFO)
    aioclient_mock.get(SETTINGS_URL, status=500, json={"error": "boom"})

    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    for entity_id in (
        SCHEDULE_ENTITY,
        DISPLAY_POWER_ENTITY,
        ON_TIME_ENTITY,
        OFF_TIME_ENTITY,
    ):
        assert hass.states.get(entity_id).state == "unavailable"
