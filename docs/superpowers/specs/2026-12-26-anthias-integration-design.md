# Anthias Home Assistant Integration — Design

Date: 2026-12-26 (revised: display-power state and entity synchronization)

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
    schedule to 09:00–09:01 while "off", restoring the saved normal schedule
    when "on".
- All schedule entities mirror the device's actual schedule from the API; the
  display power toggle visibly updates them.
- Display power state refreshes from API-reported state on every poll, so
  external changes update the switch without a manual reload.
- CEC is ignored entirely; the display power switch always uses the schedule
  override mechanism for actions.
- Support HTTPS with Anthias's default self-signed certificate (SSL
  verification toggle) and optional Bearer API token.
- Nix flake development environment, automated tests, and live verification
  against `10.1.10.139`.

## Non-goals

- HDMI-CEC / `POST /api/v2/display/{on,off}` support.
- Editing schedule weekdays (`display_power_days`) or assets.
- Cloud/remote access or discovery.

## API findings (checked 2026-12-26 on `10.1.10.139`)

- `GET /api/v2/info` includes `display_power`, a string or null. Anthias fills
  it from a periodic display query (CEC or supported external display
  control). On this x86 device with no CEC adapter it permanently reads
  `"Not available"`.
- Values `"True"`/`"False"` (and booleans) indicate the actual display state
  when Anthias can query the display. Diagnostic strings such as
  `"Not available"`, `"Unknown"`, `"Mixed"`, or `"CEC error"` do not indicate
  a usable on/off state.
- `POST /api/v2/display/{on|off}` is CEC-only, returns 503 on this device, and
  has no GET counterpart.
- No API exposes the viewer's blanking state or last applied schedule state.
  The only always-available API signal is the schedule configuration in
  `/api/v2/device_settings`.

## Approaches

1. **Custom integration (chosen)** — config flow, coordinator, switch/time
   entities. Native device registry and state handling; testable with HA's
   test harness.
2. **YAML REST/template entities** — rejected: not a real integration, no
   config flow/device registry, brittle for the override/restore logic.

### Display-power state approaches (revised)

1. **Option A (chosen)** — schedule entities always show the actual device
   schedule. Display power uses `info.display_power` when it is a usable
   boolean (`True`/`False`); otherwise it is off when the device schedule
   matches the override schedule and on otherwise. Editing a schedule entity
   while off applies the edit directly and exits forced-off mode.
2. **Option B** — same entity sync, but always infer display power from the
   override schedule and ignore `info.display_power`. Simpler, but discards
   usable API state on display-capable hardware.
3. **Option C** — only trust `info.display_power`. Rejected: on this device the
   display power switch would be permanently unknown/unusable.

## Constraints

- Anthias API v2: `GET/PATCH /api/v2/device_settings`, `GET /api/v2/info`.
- `display_power_days` uses `0`–`6` (Mon–Sun); times are `HH:MM`.
- The fixed override schedule is
  `display_power_schedule_enabled: true`,
  `display_power_on_time: "09:00"`,
  `display_power_off_time: "09:01"`,
  `display_power_days: "0,1,2,3,4,5,6"`.
- Schedule entities represent the device's actual schedule, including the
  override while display power is off. There is no hidden/masked schedule.

## Design

### Files

```
custom_components/anthias/
  __init__.py       # entry setup/unload, coordinator in entry.runtime_data
  manifest.json     # domain anthias, config_flow, iot_class local_polling
  const.py          # DOMAIN, override constants, storage key/version
  api.py            # AnthiasClient: get_info, get_device_settings,
                    # update_device_settings
  coordinator.py    # polling, override save/restore logic, Store persistence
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
- Host validation rejects blank/scheme-only hosts and normalizes uppercase
  schemes; shows `invalid_host` on bad input.
- Unique ID: `info.mac_address`, falling back to normalized host.
- Title: `player_name` from device settings, else host.

### Coordinator and schedule state

- `DataUpdateCoordinator` polls `info` + `device_settings` every 30 seconds.
- Errors raise `UpdateFailed`; entities become unavailable.
- A single `asyncio.Lock` serializes polling/drift reconciliation with PATCHes
  and local state mutations; `async_refresh()` is called after releasing it.
- Coordinator state:
  - Raw device schedule from API: `enabled`, `on_time`, `off_time`, `days`.
    This is exposed unchanged as `AnthiasData.schedule`.
  - **Saved normal schedule** (`_saved_normal`, persisted via `Store` under
    `anthias.<entry_id>` as `normal_schedule`) used only to restore the user's
    schedule when display power is turned back on.
- Poll reconciliation:
  - If a saved normal schedule exists but the device's raw schedule no longer
    matches the override schedule (changed outside HA), clear the saved normal
    schedule from memory and Store. The schedule entities show the new raw
    schedule and display power becomes on.
  - If raw schedule matches the override schedule, keep any saved normal
    schedule (needed for restore).
- Display power state helper:
  - Parse `info.display_power`: boolean or case-insensitive string
    `"True"`/`"False"` yields on/off.
  - Any other value (including `"Not available"`, `None`, diagnostics) falls
    back to: display power is off iff the raw schedule equals the override
    schedule; on otherwise.
- Fallback when turning display power on while off but no saved normal
  schedule exists (e.g. Store lost): PATCH the device schedule to disabled
  (`enabled=false`) with the device's current times/days. Anthias restores the
  display when a schedule is disabled while the display is blanked.
- Pathological external override schedule left on device with fresh storage:
  display power shows off; turning it on applies the disabled fallback.

### Entities

- Device: name = player name, model = `device_model`, sw_version =
  `anthias_version`, identifiers = `(anthias, mac_or_host)`.
- **Display schedule switch**: `is_on` = raw device `enabled`. Turning on/off
  applies the change to the device schedule (see schedule edits below).
- **Schedule on/off time entities**: value = raw device on/off time
  (`HH:MM:SS`). Setting applies the change to the device schedule.
- **Display power switch**:
  - `is_on` = API display power state as defined above (on every
    coordinator refresh).
  - Turn off: if the raw schedule is already the override schedule, no-op.
    Otherwise save the current raw schedule as `_saved_normal`, then PATCH the
    override schedule. (PATCH failure raises `HomeAssistantError` and leaves
    device, saved schedule, and Store unchanged.) Refresh; schedule entities
    now show override values (`enabled=true`, `09:00`, `09:01`) and display
    power shows off.
  - Turn on: if the raw schedule is not the override schedule, no-op.
    Otherwise PATCH the saved normal schedule (or disabled fallback above) to
    the device. (PATCH failure raises `HomeAssistantError` and preserves the
    override and saved schedule.) Clear `_saved_normal`, persist, refresh;
    schedule entities return to restored values and display power shows on.
  - API errors raise `HomeAssistantError` and leave state unchanged.
- **Schedule edits while display power is off**:
  - An edit is applied directly to the device schedule using the currently
    displayed (override) values as the base.
  - If the resulting schedule is no longer the override schedule, clear the
    saved normal schedule (both memory and Store); forced-off mode ends and
    display power becomes on. The edit becomes the new normal schedule.
  - A no-op edit that leaves the schedule equal to the override keeps the
    saved normal schedule unchanged.
- Display power actions remain schedule-override based even when
  `info.display_power` reports a boolean state; CEC power commands are not
  used. (If API state says off while the schedule is not overridden, turning
  the switch on is a no-op.)

### Dev environment and tests

- `flake.nix` dev shell: Python, Home Assistant, pytest +
  pytest-homeassistant-custom-component, ruff.
- Unit tests: config flow success/errors, coordinator updates, schedule switch
  and time entities, display power override/restore, entity updates on toggle,
  schedule edits during off mode, persistence/external-change detection,
  `info.display_power` precedence and fallback, API error rollback.
- Live verification against `10.1.10.139`: config flow, entity states, display
  power off/on round-trip with schedule entity values following the override,
  schedule edit behavior, original device schedule restored in `finally`.

## Calls made by builder

- No separate PyPI client library; a small `api.py` module suffices for a
  personal custom integration.
- `https` is the default scheme and `verify_ssl` defaults off because Anthias
  ships a self-signed certificate.
- On Lunrox `info.display_power` is permanently `"Not available"`, so the
  schedule override remains the display-power signal; `display_power` is used
  automatically on devices where Anthias reports a boolean.
- The device's current schedule is the single source of truth for the three
  schedule entities; only the restore schedule is stored locally.
- Inherent ambiguity accepted: a normal schedule that exactly equals the
  override values (enabled, 09:00–09:01, all days) is indistinguishable from
  forced-off mode via the API; display power shows off in that case.
