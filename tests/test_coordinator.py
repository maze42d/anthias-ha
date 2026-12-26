"""Tests for the Anthias coordinator and override logic."""

import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.exceptions import HomeAssistantError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.anthias import PLATFORMS
from custom_components.anthias.api import AnthiasApiError
from custom_components.anthias.const import (
    CONF_API_TOKEN,
    CONF_HOST,
    CONF_VERIFY_SSL,
    DOMAIN,
)
from custom_components.anthias.coordinator import (
    AnthiasCoordinator,
    ScheduleState,
    display_power_is_on,
    is_override_schedule,
    reported_display_power,
)

INFO = {
    "mac_address": "AA:BB",
    "display_power": "Not available",
    "anthias_version": "v2026.12.1",
    "device_model": "Generic x86_64 Device",
}

OVERRIDE_SCHEDULE = ScheduleState(
    enabled=True,
    on_time="09:00",
    off_time="09:01",
    days="0,1,2,3,4,5,6",
)
NORMAL_SCHEDULE = ScheduleState(
    enabled=False,
    on_time="08:00",
    off_time="18:00",
    days="0,1,2,3,4,5",
)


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


def schedule_fields(settings):
    return {
        "display_power_schedule_enabled": settings[
            "display_power_schedule_enabled"
        ],
        "display_power_on_time": settings["display_power_on_time"],
        "display_power_off_time": settings["display_power_off_time"],
        "display_power_days": settings["display_power_days"],
    }


class FakeClient:
    """Fake Anthias client for coordinator tests."""

    def __init__(self, settings=None, info=None):
        self.settings = make_settings() if settings is None else dict(settings)
        self.info = dict(INFO) if info is None else dict(info)
        self.patched_payloads = []
        self.fail_patch = False
        self.fail_get = False

    async def get_info(self):
        if self.fail_get:
            raise AnthiasApiError("get_info failed")
        return dict(self.info)

    async def get_device_settings(self):
        if self.fail_get:
            raise AnthiasApiError("get_device_settings failed")
        return dict(self.settings)

    async def update_device_settings(self, payload):
        if self.fail_patch:
            raise AnthiasApiError("PATCH failed")
        self.patched_payloads.append(dict(payload))
        self.settings.update(payload)


class BlockingClient(FakeClient):
    """Fake client whose next get_device_settings can be held in flight."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.block_next = False
        self.get_started = asyncio.Event()
        self.release_get = asyncio.Event()

    async def get_device_settings(self):
        if self.block_next:
            self.block_next = False
            snapshot = await super().get_device_settings()
            self.get_started.set()
            await self.release_get.wait()
            return snapshot
        return await super().get_device_settings()


async def make_coordinator(hass, client, entry_id="entry1"):
    entry = MockConfigEntry(domain=DOMAIN, entry_id=entry_id)
    entry.add_to_hass(hass)
    coordinator = AnthiasCoordinator(hass, entry, client)
    await coordinator._async_setup()
    await coordinator.async_refresh()
    return coordinator, entry


async def make_fresh_coordinator(hass, client, entry_id="entry1"):
    fresh_entry = MockConfigEntry(domain=DOMAIN, entry_id=entry_id)
    fresh_entry.add_to_hass(hass)
    coordinator = AnthiasCoordinator(hass, fresh_entry, client)
    await coordinator._async_setup()
    await coordinator.async_refresh()
    return coordinator


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (True, True),
        (False, False),
        ("True", True),
        ("false", False),
        (" true ", True),
        ("Not available", None),
        ("Mixed", None),
        ("CEC error", None),
        (None, None),
        (1, None),
    ],
)
def test_reported_display_power(value, expected):
    assert reported_display_power({"display_power": value}) is expected


def test_is_override_schedule():
    assert is_override_schedule(OVERRIDE_SCHEDULE) is True
    assert is_override_schedule(NORMAL_SCHEDULE) is False


@pytest.mark.parametrize(
    ("info_value", "schedule", "expected"),
    [
        ("Not available", OVERRIDE_SCHEDULE, False),
        ("Not available", NORMAL_SCHEDULE, True),
        ("False", NORMAL_SCHEDULE, False),
        ("True", OVERRIDE_SCHEDULE, True),
    ],
)
def test_display_power_is_on(info_value, schedule, expected):
    assert (
        display_power_is_on({"display_power": info_value}, schedule) is expected
    )


async def test_update_data_uses_device_schedule_when_no_override(hass):
    client = FakeClient()
    coordinator, _entry = await make_coordinator(hass, client)

    assert coordinator.data.schedule == NORMAL_SCHEDULE


async def test_update_data_failure_marks_update_failed(hass):
    client = FakeClient()
    coordinator, _entry = await make_coordinator(hass, client)
    client.fail_get = True

    await coordinator.async_refresh()

    assert coordinator.last_update_success is False


async def test_set_schedule_patches_device_when_no_override(hass):
    client = FakeClient(settings=make_settings(display_power_on_time="07:00"))
    coordinator, _entry = await make_coordinator(hass, client)

    await coordinator.async_set_schedule(enabled=True, on_time="08:00")

    assert client.patched_payloads == [
        {
            "display_power_schedule_enabled": True,
            "display_power_on_time": "08:00",
        }
    ]
    assert coordinator.data.schedule.enabled is True
    assert coordinator.data.schedule.on_time == "08:00"


async def test_display_power_off_saves_schedule_and_patches_override(hass):
    client = FakeClient(settings=make_settings())
    coordinator, _entry = await make_coordinator(hass, client)

    await coordinator.async_set_display_power(False)

    assert client.patched_payloads == [
        {
            "display_power_schedule_enabled": True,
            "display_power_on_time": "09:00",
            "display_power_off_time": "09:01",
            "display_power_days": "0,1,2,3,4,5,6",
        }
    ]
    assert coordinator.data.schedule == OVERRIDE_SCHEDULE


async def test_display_power_on_restores_normal_schedule(hass):
    client = FakeClient(settings=make_settings())
    coordinator, _entry = await make_coordinator(hass, client)
    await coordinator.async_set_display_power(False)

    await coordinator.async_set_display_power(True)

    assert client.patched_payloads[-1] == NORMAL_SCHEDULE.as_payload()
    assert coordinator.data.schedule == NORMAL_SCHEDULE


async def test_display_power_off_twice_preserves_saved_schedule(hass):
    client = FakeClient(settings=make_settings())
    coordinator, _entry = await make_coordinator(hass, client)
    await coordinator.async_set_display_power(False)
    client.patched_payloads.clear()

    await coordinator.async_set_display_power(False)

    assert client.patched_payloads == []
    await coordinator.async_set_display_power(True)
    assert client.patched_payloads[-1] == NORMAL_SCHEDULE.as_payload()


async def test_display_power_on_without_saved_schedule_disables_schedule(hass):
    client = FakeClient(settings=OVERRIDE_SCHEDULE.as_payload())
    coordinator, _entry = await make_coordinator(hass, client)

    await coordinator.async_set_display_power(True)

    assert client.patched_payloads == [
        {
            "display_power_schedule_enabled": False,
            "display_power_on_time": "09:00",
            "display_power_off_time": "09:01",
            "display_power_days": "0,1,2,3,4,5,6",
        }
    ]
    assert coordinator.data.schedule.enabled is False


async def test_schedule_edit_while_override_applies_directly(hass):
    client = FakeClient(settings=make_settings())
    coordinator, _entry = await make_coordinator(hass, client)
    await coordinator.async_set_display_power(False)
    client.patched_payloads.clear()

    await coordinator.async_set_schedule(on_time="07:00")

    assert client.patched_payloads == [{"display_power_on_time": "07:00"}]
    assert coordinator.data.schedule == ScheduleState(
        enabled=True,
        on_time="07:00",
        off_time="09:01",
        days="0,1,2,3,4,5,6",
    )
    await coordinator.async_set_display_power(False)
    assert client.patched_payloads[-1] == OVERRIDE_SCHEDULE.as_payload()
    await coordinator.async_set_display_power(True)
    assert client.patched_payloads[-1] == {
        "display_power_schedule_enabled": True,
        "display_power_on_time": "07:00",
        "display_power_off_time": "09:01",
        "display_power_days": "0,1,2,3,4,5,6",
    }


async def test_noop_schedule_edit_while_override_preserves_saved_schedule(hass):
    client = FakeClient(settings=make_settings())
    coordinator, _entry = await make_coordinator(hass, client)
    await coordinator.async_set_display_power(False)

    await coordinator.async_set_schedule(on_time="09:00")

    await coordinator.async_set_display_power(True)
    assert client.patched_payloads[-1] == NORMAL_SCHEDULE.as_payload()


async def test_external_change_clears_persisted_saved_schedule(hass):
    client = FakeClient(settings=make_settings())
    coordinator, _entry = await make_coordinator(hass, client)
    await coordinator.async_set_display_power(False)
    client.settings.update(
        make_settings(
            display_power_schedule_enabled=True,
            display_power_on_time="10:00",
            display_power_off_time="20:00",
        )
    )
    await coordinator.async_refresh()
    assert coordinator.data.schedule == ScheduleState(
        enabled=True,
        on_time="10:00",
        off_time="20:00",
        days="0,1,2,3,4,5",
    )
    client.settings.update(OVERRIDE_SCHEDULE.as_payload())
    fresh_coordinator = await make_fresh_coordinator(hass, client)
    await fresh_coordinator.async_set_display_power(True)
    assert client.patched_payloads[-1] == {
        "display_power_schedule_enabled": False,
        "display_power_on_time": "09:00",
        "display_power_off_time": "09:01",
        "display_power_days": "0,1,2,3,4,5,6",
    }


async def test_in_flight_poll_does_not_clear_new_override(hass):
    client = BlockingClient(settings=make_settings())
    coordinator, _entry = await make_coordinator(hass, client)
    client.block_next = True
    poll_task = asyncio.create_task(coordinator.async_refresh())
    await client.get_started.wait()

    mutation_task = asyncio.create_task(coordinator.async_set_display_power(False))
    await asyncio.sleep(0)
    client.release_get.set()
    await asyncio.gather(poll_task, mutation_task)

    assert coordinator.data.schedule == OVERRIDE_SCHEDULE
    assert schedule_fields(client.settings) == OVERRIDE_SCHEDULE.as_payload()
    await coordinator.async_set_display_power(True)
    assert client.patched_payloads[-1] == NORMAL_SCHEDULE.as_payload()


async def test_override_persists_across_restart(hass):
    client = FakeClient(settings=make_settings())
    coordinator, _entry = await make_coordinator(hass, client)
    await coordinator.async_set_display_power(False)

    coordinator2 = await make_fresh_coordinator(hass, client)

    assert coordinator2.data.schedule == OVERRIDE_SCHEDULE
    await coordinator2.async_set_display_power(True)
    assert client.patched_payloads[-1] == NORMAL_SCHEDULE.as_payload()


async def test_external_device_change_clears_override(hass):
    client = FakeClient(settings=make_settings())
    coordinator, _entry = await make_coordinator(hass, client)
    await coordinator.async_set_display_power(False)
    client.settings["display_power_on_time"] = "10:00"

    await coordinator.async_refresh()

    assert coordinator.data.schedule == ScheduleState(
        enabled=True,
        on_time="10:00",
        off_time="09:01",
        days="0,1,2,3,4,5,6",
    )


async def test_api_error_on_display_power_off_leaves_state_unchanged(hass):
    client = FakeClient(settings=make_settings())
    coordinator, _entry = await make_coordinator(hass, client)
    client.fail_patch = True

    with pytest.raises(HomeAssistantError):
        await coordinator.async_set_display_power(False)

    assert coordinator.data.schedule == NORMAL_SCHEDULE
    client.fail_patch = False
    coordinator2 = await make_fresh_coordinator(hass, client)
    assert coordinator2.data.schedule == NORMAL_SCHEDULE


async def test_api_error_on_display_power_on_preserves_override(hass):
    client = FakeClient(settings=make_settings())
    coordinator, _entry = await make_coordinator(hass, client)
    await coordinator.async_set_display_power(False)
    client.fail_patch = True

    with pytest.raises(HomeAssistantError):
        await coordinator.async_set_display_power(True)

    assert coordinator.data.schedule == OVERRIDE_SCHEDULE
    client.fail_patch = False
    await coordinator.async_set_display_power(True)
    assert client.patched_payloads[-1] == NORMAL_SCHEDULE.as_payload()


async def test_api_error_on_set_schedule_preserves_state(hass):
    client = FakeClient(settings=make_settings())
    coordinator, _entry = await make_coordinator(hass, client)
    client.fail_patch = True

    with pytest.raises(HomeAssistantError):
        await coordinator.async_set_schedule(enabled=True, on_time="07:00")

    assert coordinator.data.schedule == NORMAL_SCHEDULE
    client.fail_patch = False
    coordinator2 = await make_fresh_coordinator(hass, client)
    assert coordinator2.data.schedule == NORMAL_SCHEDULE


async def test_api_error_on_schedule_edit_while_override_preserves_saved_schedule(
    hass,
):
    client = FakeClient(settings=make_settings())
    coordinator, _entry = await make_coordinator(hass, client)
    await coordinator.async_set_display_power(False)
    client.fail_patch = True

    with pytest.raises(HomeAssistantError):
        await coordinator.async_set_schedule(on_time="07:00")

    assert coordinator.data.schedule == OVERRIDE_SCHEDULE
    assert schedule_fields(client.settings) == OVERRIDE_SCHEDULE.as_payload()
    client.fail_patch = False
    await coordinator.async_set_display_power(True)
    assert client.patched_payloads[-1] == NORMAL_SCHEDULE.as_payload()


async def test_setup_and_unload_entry(hass, aioclient_mock):
    aioclient_mock.get("https://10.1.10.139/api/v2/info", json=INFO)
    aioclient_mock.get(
        "https://10.1.10.139/api/v2/device_settings",
        json=make_settings(),
    )
    entry = MockConfigEntry(
        domain=DOMAIN,
        entry_id="entry1",
        data={
            CONF_HOST: "https://10.1.10.139",
            CONF_API_TOKEN: "",
            CONF_VERIFY_SSL: False,
        },
    )
    entry.add_to_hass(hass)
    with (
        patch.object(
            hass.config_entries,
            "async_forward_entry_setups",
            AsyncMock(return_value=True),
        ) as forward,
        patch.object(
            hass.config_entries,
            "async_unload_platforms",
            AsyncMock(return_value=True),
        ) as unload,
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert isinstance(entry.runtime_data, AnthiasCoordinator)
        forward.assert_awaited_once_with(entry, PLATFORMS)
        assert await hass.config_entries.async_unload(entry.entry_id)
        unload.assert_awaited_once_with(entry, PLATFORMS)
