"""Data update coordinator and schedule override logic for Anthias."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
)

from .api import AnthiasClient, AnthiasError
from .const import (
    DOMAIN,
    OVERRIDE_DAYS,
    OVERRIDE_OFF_TIME,
    OVERRIDE_ON_TIME,
    STORAGE_VERSION,
    UPDATE_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class ScheduleState:
    """The user-visible display schedule."""

    enabled: bool
    on_time: str
    off_time: str
    days: str

    def as_payload(self) -> dict[str, Any]:
        """Return the Anthias device_settings payload for this schedule."""
        return {
            "display_power_schedule_enabled": self.enabled,
            "display_power_on_time": self.on_time,
            "display_power_off_time": self.off_time,
            "display_power_days": self.days,
        }


@dataclass(frozen=True)
class AnthiasData:
    """Data from an Anthias device."""

    info: dict[str, Any]
    schedule: ScheduleState
    override_active: bool


type AnthiasConfigEntry = ConfigEntry[AnthiasCoordinator]


def _normalize_time(value: Any) -> str:
    """Normalize an API time value to HH:MM."""
    text = str(value)
    return text[:5] if len(text) >= 5 else text


def _schedule_from_settings(settings: dict[str, Any]) -> ScheduleState:
    """Build a ScheduleState from Anthias device settings."""
    return ScheduleState(
        enabled=bool(settings.get("display_power_schedule_enabled", False)),
        on_time=_normalize_time(settings.get("display_power_on_time", "00:00")),
        off_time=_normalize_time(settings.get("display_power_off_time", "00:00")),
        days=str(settings.get("display_power_days", "")),
    )


def _override_schedule() -> ScheduleState:
    """Return the override schedule used to force the display off."""
    return ScheduleState(
        enabled=True,
        on_time=OVERRIDE_ON_TIME,
        off_time=OVERRIDE_OFF_TIME,
        days=OVERRIDE_DAYS,
    )


def reported_display_power(info: dict[str, Any]) -> bool | None:
    """Return a usable on/off reading from info.display_power, if any."""
    value = info.get("display_power")
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized == "true":
            return True
        if normalized == "false":
            return False
    return None


def is_override_schedule(schedule: ScheduleState) -> bool:
    """Return whether schedule is exactly the forced-off override."""
    return schedule == _override_schedule()


def display_power_is_on(
    info: dict[str, Any], schedule: ScheduleState
) -> bool:
    """Return display power state from API reading or schedule fallback."""
    reported = reported_display_power(info)
    if reported is not None:
        return reported
    return not is_override_schedule(schedule)


class AnthiasCoordinator(DataUpdateCoordinator[AnthiasData]):
    """Coordinator for a single Anthias device."""

    config_entry: AnthiasConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: AnthiasConfigEntry,
        client: AnthiasClient,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=f"{DOMAIN}_{config_entry.entry_id}",
            update_interval=UPDATE_INTERVAL,
        )
        self.client = client
        self._store: Store[dict[str, Any]] = Store(
            hass,
            STORAGE_VERSION,
            f"{DOMAIN}.{config_entry.entry_id}",
        )
        self._override_active = False
        self._saved_normal: ScheduleState | None = None
        self._lock = asyncio.Lock()

    async def _async_setup(self) -> None:
        """Load persisted override state."""
        stored = await self._store.async_load()
        if not stored:
            return
        self._override_active = bool(stored.get("override_active", False))
        normal = stored.get("normal_schedule")
        if (
            self._override_active
            and isinstance(normal, dict)
            and all(
                key in normal
                for key in ("enabled", "on_time", "off_time", "days")
            )
        ):
            self._saved_normal = ScheduleState(
                enabled=bool(normal["enabled"]),
                on_time=_normalize_time(normal["on_time"]),
                off_time=_normalize_time(normal["off_time"]),
                days=str(normal["days"]),
            )
        else:
            self._override_active = False
            self._saved_normal = None

    async def _async_save_state(self) -> None:
        """Persist override state."""
        normal = None
        if self._saved_normal is not None:
            normal = {
                "enabled": self._saved_normal.enabled,
                "on_time": self._saved_normal.on_time,
                "off_time": self._saved_normal.off_time,
                "days": self._saved_normal.days,
            }
        await self._store.async_save(
            {
                "override_active": self._override_active,
                "normal_schedule": normal,
            }
        )

    async def _async_update_data(self) -> AnthiasData:
        """Fetch device info and settings."""
        async with self._lock:
            try:
                info, settings = await asyncio.gather(
                    self.client.get_info(),
                    self.client.get_device_settings(),
                )
            except AnthiasError as err:
                raise UpdateFailed(str(err)) from err

            raw_schedule = _schedule_from_settings(settings)

            if self._override_active:
                if (
                    self._saved_normal is None
                    or raw_schedule != _override_schedule()
                ):
                    self._override_active = False
                    self._saved_normal = None
                    await self._async_save_state()
                    effective = raw_schedule
                else:
                    effective = self._saved_normal
            else:
                effective = raw_schedule

            return AnthiasData(
                info=info,
                schedule=effective,
                override_active=self._override_active,
            )

    async def async_set_schedule(
        self,
        *,
        enabled: bool | None = None,
        on_time: str | None = None,
        off_time: str | None = None,
    ) -> None:
        """Update the user-visible display schedule."""
        async with self._lock:
            if self.data is None:
                raise HomeAssistantError("Anthias data is not available")

            current = self.data.schedule
            new_schedule = ScheduleState(
                enabled=current.enabled if enabled is None else enabled,
                on_time=current.on_time if on_time is None else on_time,
                off_time=current.off_time if off_time is None else off_time,
                days=current.days,
            )

            if self._override_active:
                self._saved_normal = new_schedule
                await self._async_save_state()
                self.async_set_updated_data(
                    AnthiasData(
                        info=self.data.info,
                        schedule=new_schedule,
                        override_active=True,
                    )
                )
                return

            payload: dict[str, Any] = {}
            if enabled is not None:
                payload["display_power_schedule_enabled"] = enabled
            if on_time is not None:
                payload["display_power_on_time"] = on_time
            if off_time is not None:
                payload["display_power_off_time"] = off_time

            if payload:
                try:
                    await self.client.update_device_settings(payload)
                except AnthiasError as err:
                    raise HomeAssistantError(str(err)) from err

        await self.async_refresh()

    async def async_set_display_power(self, on: bool) -> None:
        """Turn the display power override on or off."""
        async with self._lock:
            if self.data is None:
                raise HomeAssistantError("Anthias data is not available")

            if on:
                if not self._override_active:
                    return
                normal = self._saved_normal or self.data.schedule
                try:
                    await self.client.update_device_settings(normal.as_payload())
                except AnthiasError as err:
                    raise HomeAssistantError(str(err)) from err
                self._override_active = False
                self._saved_normal = None
                await self._async_save_state()
            else:
                if self._override_active:
                    return
                normal = self.data.schedule
                try:
                    await self.client.update_device_settings(
                        _override_schedule().as_payload()
                    )
                except AnthiasError as err:
                    raise HomeAssistantError(str(err)) from err
                self._override_active = True
                self._saved_normal = normal
                await self._async_save_state()

        await self.async_refresh()
