"""Time entities for the Anthias integration."""

from __future__ import annotations

from datetime import time as dt_time

from homeassistant.components.time import TimeEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import AnthiasConfigEntry, AnthiasCoordinator
from .entity import AnthiasEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AnthiasConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Anthias time entities."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            AnthiasScheduleOnTime(coordinator),
            AnthiasScheduleOffTime(coordinator),
        ]
    )


class AnthiasScheduleOnTime(AnthiasEntity, TimeEntity):
    """Time entity for the schedule on time."""

    _attr_translation_key = "schedule_on_time"

    def __init__(self, coordinator: AnthiasCoordinator) -> None:
        """Initialize the schedule on time entity."""
        super().__init__(coordinator, "schedule_on_time")

    @property
    def native_value(self) -> dt_time | None:
        """Return the schedule on time."""
        return dt_util.parse_time(self.coordinator.data.schedule.on_time)

    async def async_set_value(self, value: dt_time) -> None:
        """Update the schedule on time."""
        await self.coordinator.async_set_schedule(on_time=value.strftime("%H:%M"))


class AnthiasScheduleOffTime(AnthiasEntity, TimeEntity):
    """Time entity for the schedule off time."""

    _attr_translation_key = "schedule_off_time"

    def __init__(self, coordinator: AnthiasCoordinator) -> None:
        """Initialize the schedule off time entity."""
        super().__init__(coordinator, "schedule_off_time")

    @property
    def native_value(self) -> dt_time | None:
        """Return the schedule off time."""
        return dt_util.parse_time(self.coordinator.data.schedule.off_time)

    async def async_set_value(self, value: dt_time) -> None:
        """Update the schedule off time."""
        await self.coordinator.async_set_schedule(off_time=value.strftime("%H:%M"))
