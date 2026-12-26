"""Base entity for the Anthias integration."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import AnthiasCoordinator


class AnthiasEntity(CoordinatorEntity[AnthiasCoordinator]):
    """Base class for Anthias entities."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: AnthiasCoordinator, key: str) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={
                (
                    DOMAIN,
                    str(
                        (coordinator.data.info.get("mac_address") if coordinator.data else None)
                        or entry.entry_id
                    ),
                )
            },
            name=entry.title,
            manufacturer="Anthias",
            model=coordinator.data.info.get("device_model")
            if coordinator.data
            else None,
            sw_version=coordinator.data.info.get("anthias_version")
            if coordinator.data
            else None,
        )
