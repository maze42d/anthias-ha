# Anthias Home Assistant Integration

Custom Home Assistant integration for [Anthias](https://anthias.screenly.io/)
digital signage players.

## Entities

- **Display schedule** switch — enables/disables the device's display power
  schedule (`display_power_schedule_enabled`).
- **Schedule on time** (`time`) — sets `display_power_on_time`.
- **Schedule off time** (`time`) — sets `display_power_off_time`.
- **Display power** switch — turns the display off without CEC by temporarily
  overriding the device schedule to 09:00–09:01 and restoring the saved normal
  schedule when turned back on. Schedule entities always show the device's
  actual schedule, so turning display power off updates them to the override
  (schedule on, 09:00–09:01) and turning it on restores them. Display power
  state comes from `info.display_power` when Anthias reports `True`/`False`,
  otherwise it is inferred from whether the schedule is the override. Editing
  schedule entities while display power is off applies the edit directly and
  exits forced-off mode.

## Installation

Copy `custom_components/anthias` into your Home Assistant configuration
directory's `custom_components/` folder, then restart Home Assistant. Add the
integration from **Settings → Devices & services → Add integration → Anthias**
and enter the device's host/IP, optional API token, and whether to verify SSL
(default off for Anthias's self-signed certificate).

## Development

```bash
nix develop
uv sync
uv run pytest
uv run ruff check custom_components tests
```

### Live test against a device

```bash
ANTHIAS_LIVE_HOST=10.1.10.139 nix develop -c uv run pytest tests/test_live.py -q
```

The live test reads the device's original schedule, exercises the config flow
and all entities, and restores the original schedule in a `finally` block.
