"""The Anthias integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import AnthiasClient
from .const import (
    CONF_API_TOKEN,
    CONF_HOST,
    CONF_VERIFY_SSL,
    DEFAULT_VERIFY_SSL,
)
from .coordinator import AnthiasConfigEntry, AnthiasCoordinator

PLATFORMS: list[Platform] = [Platform.SWITCH, Platform.TIME]


async def async_setup_entry(hass: HomeAssistant, entry: AnthiasConfigEntry) -> bool:
    """Set up Anthias from a config entry."""
    client = AnthiasClient(
        async_get_clientsession(hass),
        entry.data[CONF_HOST],
        token=entry.data.get(CONF_API_TOKEN) or None,
        verify_ssl=entry.data.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL),
    )
    coordinator = AnthiasCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
