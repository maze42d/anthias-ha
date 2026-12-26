# Anthias Home Assistant Integration — Design

Date: 2026-12-26

## Intent

Provide a custom Home Assistant integration for an Anthias digital-signage
player so the display can be controlled from Home Assistant. The primary
goal is a switch entity that turns the display schedule on/off on
`10.1.10.139` (Anthias v2026.12.1, generic x86_64, no HDMI-CEC adapter).
On CEC-capable devices, also expose direct display power on/off.

## Goals

- UI-configurable custom integration (`anthias` domain) for one Anthias device
  per config entry.
- `switch` entity for the display schedule (`display_power_schedule_enabled`
  on `PATCH /api/v2/device_settings`), reflecting the real device state.
- On devices whose `/api/v2/info` reports display power support, a second
  `switch` entity calling `POST /api/v2/display/{on,off}`.
- Support HTTPS with Anthias's default self-signed certificate (SSL
  verification toggle) and optional Bearer API token.
- Nix flake development environment, automated tests, and a live verification
  against `10.1.10.139`.

## Non-goals

- Editing schedule times/weekdays, assets, backups, or other settings
  (future work).
- Cloud/remote access, discovery, or HACS packaging metadata beyond a
  standard `custom_components/anthias` layout.

## Approaches

1. **Custom integration (chosen)** — Python integration with config flow,
   coordinator, and switch platform. Native device registry/state handling,
   testable with HA's test harness.
2. **YAML REST/template switch** — rejected: not a real integration, no config
   flow or device registry, brittle templating.

## Constraints

- Anthias API v2 base URL `https://<host>/api/v2/`; auth optional locally
  (`Authorization: Bearer <token>`, HTTPS only).
- `POST /api/v2/display/{on,off}` only works with HDMI-CEC; returns 503
  otherwise. Tested on `10.1.10.139`: 503 "No HDMI-CEC adapter detected".
- No PyPI library for Anthias; use HA's shared `aiohttp` client session.

## Design

### Files

```
custom_components/anthias/
  __init__.py       # entry setup/unload, coordinator in entry.runtime_data
  manifest.json     # domain anthias, config_flow, iot_class local_polling
  const.py
  api.py            # AnthiasClient (aiohttp): get_info, get_device_settings,
                    # update_device_settings, set_display_power
  coordinator.py    # polls info + device_settings every 30s
  config_flow.py    # host, optional api_token, verify_ssl (default false)
  entity.py         # base CoordinatorEntity + DeviceInfo
  switch.py         # schedule switch; display power switch when CEC-capable
  strings.json / translations/en.json
```

### Config flow

- User step: host (host/IP, optional scheme defaulting to `https://`),
  API token (optional), verify SSL (default false, for self-signed certs).
- Validates by fetching `/api/v2/device_settings` and `/api/v2/info`.
- Unique ID: `info.mac_address`, falling back to normalized host if absent.
- Title: `player_name` from device settings, else host.

### Coordinator

- `DataUpdateCoordinator` polling `info` + `device_settings` every 30 seconds.
- Errors raise `UpdateFailed`; entities become unavailable. First refresh uses
  `async_config_entry_first_refresh`.

### Entities

- Device: name = player name, model = `device_model`, sw_version =
  `anthias_version`, identifiers = `(anthias, mac_or_host)`.
- **Display schedule** switch (always created): `is_on` =
  `display_power_schedule_enabled`. Turn on/off PATCHes only that field; API
  errors raise `HomeAssistantError` with the API message.
- **Display power** switch (only when `info.display_power` indicates CEC
  support, i.e. not `"Not available"`): calls
  `POST /api/v2/display/{on,off}`, state derived from `info.display_power`
  and updated optimistically after a successful command, then refreshed.

### Dev environment and tests

- `flake.nix` dev shell: Python, Home Assistant, pytest + pytest-homeassistant-
  custom-component, ruff, aiohttp test tooling.
- Unit tests: config flow success/errors, coordinator updates, switch
  turn_on/turn_off and state, CEC switch gating.
- Live test script/run against `10.1.10.139`: config flow, switch state, toggle
  on and back to original state.

## Calls made by builder

- No separate PyPI client library; a small `api.py` module is appropriate for
  a personal custom integration and avoids publishing/pinning overhead.
- Use `https` by default with `verify_ssl` off by default because Anthias ships
  a self-signed certificate.

## Left to builder

- Exact Nix flake pinning and Python/HA versions available from nixpkgs.
- Test fixtures/mocking approach.
