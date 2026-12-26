# Anthias Home Assistant Integration — Design

Date: 2026-12-26

## Intent

Provide a custom Home Assistant integration for an Anthias digital-signage
player so the display schedule and display power can be controlled from Home
Assistant. Tested against `10.1.10.139` (Anthias v2026.12.1, generic x86_64,
no HDMI-CEC adapter).

## Goals

- UI-configurable custom integration (`anthias` domain), one Anthias device per
  config entry.
- Entities:
  - **Display schedule switch**: `display_power_schedule_enabled`.
  - **Schedule on time** (`time` entity): `display_power_on_time`.
  - **Schedule off time** (`time` entity): `display_power_off_time`.
  - **Display power switch**: works without CEC by overriding the device
    schedule to 09:00–09:01 while "off", restoring the user's normal schedule
    when "on".
- CEC is ignored entirely; the display power switch always uses the schedule
  override mechanism.
- Support HTTPS with Anthias's default self-signed certificate (SSL
  verification toggle) and optional Bearer API token.
- Nix flake development environment, automated tests, and live verification
  against `10.1.10.139`.

## Non-goals

- HDMI-CEC / `POST /api/v2/display/{on,off}` support.
- Editing schedule weekdays (`display_power_days`) or assets.
- Cloud/remote access or discovery.

## Approaches

1. **Custom integration (chosen)** — config flow, coordinator, switch/time
   entities. Native device registry and state handling; testable with HA's
   test harness.
2. **YAML REST/template entities** — rejected: not a real integration, no
   config flow/device registry, brittle for the override/restore logic.

## Constraints

- Anthias API v2: `GET/PATCH /api/v2/device_settings`, `GET /api/v2/info`.
- `display_power_days` uses `0`–`6` (Mon–Sun); times are `HH:MM`.
- No direct display power state exists without CEC (`info.display_power` is
  `"Not available"`), so the display power switch state is derived from
  whether the schedule override is active.

## Design

### Files

```
custom_components/anthias/
  __init__.py       # entry setup/unload, coordinator in entry.runtime_data
  manifest.json     # domain anthias, config_flow, iot_class local_polling
  const.py          # DOMAIN, override constants, storage key/version
  api.py            # AnthiasClient: get_info, get_device_settings,
                    # update_device_settings
  coordinator.py    # polling, normal-vs-override schedule logic, Store persistence
  config_flow.py    # host, optional api_token, verify_ssl (default false)
  entity.py         # base CoordinatorEntity + DeviceInfo
  switch.py         # schedule switch + display power switch
  time.py           # schedule on/off time entities
  strings.json / translations/en.json
```

### Config flow

- User step: host (host/IP; `https://` assumed if no scheme), API token
  (optional), verify SSL (default false for self-signed certs).
- Validates with `GET /api/v2/device_settings` + `GET /api/v2/info`.
- Unique ID: `info.mac_address`, falling back to normalized host.
- Title: `player_name` from device settings, else host.

### Coordinator and schedule state

- `DataUpdateCoordinator` polls `info` + `device_settings` every 30 seconds.
- Errors raise `UpdateFailed`; entities become unavailable.
- Coordinator tracks:
  - Raw device schedule: `enabled`, `on_time`, `off_time`, `days`.
  - **Override state** (`override_active` + saved normal schedule), persisted
    with `homeassistant.helpers.storage.Store` under the config entry ID so it
    survives restarts.
  - **Effective (normal) schedule** shown by the schedule entities:
    - Override inactive: raw device schedule.
    - Override active: saved normal schedule (device override fields are
      masked from the schedule entities).
- Override values PATCHed to the device:
  `display_power_schedule_enabled: true`,
  `display_power_on_time: "09:00"`, `display_power_off_time: "09:01"`,
  `display_power_days: "0,1,2,3,4,5,6"`.
- External change detection: if override is active but raw device fields no
  longer match the override values (changed outside HA), clear the override
  and use the device's schedule as normal.

### Entities

- Device: name = player name, model = `device_model`, sw_version =
  `anthias_version`, identifiers = `(anthias, mac_or_host)`.
- **Display schedule switch**: `is_on` = effective `enabled`. Turning on/off
  updates normal schedule. When override inactive, PATCHes device setting;
  when override active, updates saved normal schedule only (does not touch the
  device override fields).
- **Schedule on/off time entities**: value = effective on/off time
  (`HH:MM:SS`). Setting updates normal schedule with the same override rule
  (PATCH device when inactive; saved normal schedule when active).
- **Display power switch**:
  - `is_on` = override inactive.
  - Turn off: if inactive, save current effective normal schedule, PATCH the
    device to the 09:00–09:01 override, mark override active, persist, refresh.
  - Turn on: if active, PATCH the device back to the saved normal schedule
    (`enabled`, `on_time`, `off_time`, `days`), clear override, persist,
    refresh.
  - API errors raise `HomeAssistantError` and leave state unchanged.

### Dev environment and tests

- `flake.nix` dev shell: Python, Home Assistant, pytest +
  pytest-homeassistant-custom-component, ruff.
- Unit tests: config flow success/errors, coordinator updates, schedule switch
  and time entities (normal + override-active behavior), display power
  switch override/restore, override persistence/external-change detection.
- Live verification against `10.1.10.139`: config flow, entity states, display
  power off/on round-trip, schedule entity values unchanged during override,
  original device state restored afterward.

## Calls made by builder

- No separate PyPI client library; a small `api.py` module suffices for a
  personal custom integration.
- `https` is the default scheme and `verify_ssl` defaults off because Anthias
  ships a self-signed certificate.
- Schedule entities do not show the 09:00–09:01 override values; they always
  show the user's normal schedule.
- Display power state is represented by override active/inactive, since
  Anthias exposes no direct display power state without CEC.
