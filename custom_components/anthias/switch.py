"""Switch entities for the Anthias integration."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import (
    AnthiasConfigEntry,
    AnthiasCoordinator,
    display_power_is_on,
)
from .entity import AnthiasEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AnthiasConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Anthias switch entities."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            AnthiasScheduleSwitch(coordinator),
            AnthiasDisplayPowerSwitch(coordinator),
        ]
    )


class AnthiasScheduleSwitch(AnthiasEntity, SwitchEntity):
    """Switch for the Anthias display schedule."""

    _attr_translation_key = "schedule"

    def __init__(self, coordinator: AnthiasCoordinator) -> None:
        """Initialize the schedule switch."""
        super().__init__(coordinator, "schedule")

    @property
    def is_on(self) -> bool:
        """Return whether the schedule is enabled."""
        return self.coordinator.data.schedule.enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable the display schedule."""
        await self.coordinator.async_set_schedule(enabled=True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable the display schedule."""
        await self.coordinator.async_set_schedule(enabled=False)


class AnthiasDisplayPowerSwitch(AnthiasEntity, SwitchEntity):
    """Switch that turns the display on/off via schedule override."""

    _attr_translation_key = "display_power"
    _attr_icon = "mdi:monitor"

    def __init__(self, coordinator: AnthiasCoordinator) -> None:
        """Initialize the display power switch."""
        super().__init__(coordinator, "display_power")

    @property
    def is_on(self) -> bool:
        """Return whether the display is on according to the API state."""
        return display_power_is_on(
            self.coordinator.data.info, self.coordinator.data.schedule
        )

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Restore the normal schedule and turn the display on."""
        await self.coordinator.async_set_display_power(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Force the display off via schedule override."""
        await self.coordinator.async_set_display_power(False)
