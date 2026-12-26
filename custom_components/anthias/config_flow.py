"""Config flow for the Anthias integration."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import (
    AnthiasApiError,
    AnthiasClient,
    AnthiasConnectionError,
    normalize_host,
)
from .const import (
    CONF_API_TOKEN,
    CONF_VERIFY_SSL,
    DEFAULT_VERIFY_SSL,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)


class AnthiasConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Anthias."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the user step."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                host = normalize_host(user_input[CONF_HOST])
            except ValueError:
                errors["base"] = "invalid_host"
            else:
                token = user_input.get(CONF_API_TOKEN) or None
                verify_ssl = user_input.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL)
                client = AnthiasClient(
                    async_get_clientsession(self.hass),
                    host,
                    token=token,
                    verify_ssl=verify_ssl,
                )
                try:
                    info, settings = await asyncio.gather(
                        client.get_info(),
                        client.get_device_settings(),
                    )
                except (AnthiasConnectionError, AnthiasApiError):
                    errors["base"] = "cannot_connect"
                except Exception:
                    _LOGGER.exception("Unexpected error connecting to Anthias")
                    errors["base"] = "unknown"
                else:
                    unique_id = str(info.get("mac_address") or host)
                    await self.async_set_unique_id(unique_id)
                    self._abort_if_unique_id_configured()
                    return self.async_create_entry(
                        title=settings.get("player_name") or host,
                        data={
                            CONF_HOST: host,
                            CONF_API_TOKEN: user_input.get(CONF_API_TOKEN, ""),
                            CONF_VERIFY_SSL: verify_ssl,
                        },
                    )

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_HOST): str,
                    vol.Optional(CONF_API_TOKEN, default=""): str,
                    vol.Optional(
                        CONF_VERIFY_SSL, default=DEFAULT_VERIFY_SSL
                    ): bool,
                }
            ),
            errors=errors,
        )
