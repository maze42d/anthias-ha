# Anthias Home Assistant Integration

Custom Home Assistant integration for [Anthias](https://anthias.screenly.io/)
digital signage players.

## Entities

- **Display schedule** switch — enables/disables the device's display power
  schedule (`display_power_schedule_enabled`).
- **Schedule on time** (`time`) — sets `display_power_on_time`.
- **Schedule off time** (`time`) — sets `display_power_off_time`.
- **Display power** switch — turns the display off without CEC by temporarily
  overriding the device schedule to 09:00–09:01 and restoring the normal
  schedule when turned back on. The schedule entities keep showing the user's
  normal schedule while the override is active.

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
