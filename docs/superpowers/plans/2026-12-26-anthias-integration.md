# Anthias Home Assistant Integration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a custom Home Assistant integration for Anthias exposing the display schedule switch, schedule on/off time entities, and a display power switch implemented via a temporary 09:00–09:01 schedule override.

**Architecture:** A HACS-style `custom_components/anthias` integration with a UI config flow, a `DataUpdateCoordinator` that polls `/api/v2/info` and `/api/v2/device_settings`, and four entities (2 switches, 2 times). Override state and the saved normal schedule persist in HA storage so the display power switch survives restarts and the schedule entities keep showing the user's normal schedule.

**Tech Stack:** Python 3.13, Home Assistant custom integration APIs (`aiohttp`, `DataUpdateCoordinator`, `Store`, `ConfigFlow`, `SwitchEntity`, `TimeEntity`), pytest + `pytest-homeassistant-custom-component`, Nix flake dev shell with `uv` managing the Python venv.

**Spec:** `docs/superpowers/specs/2026-12-26-anthias-integration-design.md`

## Global Constraints

- Domain: `anthias`; directory: `custom_components/anthias/`.
- API base: `https://<host>/api/v2/` (default scheme `https://` if host has no scheme).
- Optional auth: `Authorization: Bearer <token>`; `verify_ssl` defaults to `false`.
- Override values: `display_power_schedule_enabled: true`, `display_power_on_time: "09:00"`, `display_power_off_time: "09:01"`, `display_power_days: "0,1,2,3,4,5,6"`.
- Entity set: display schedule switch, schedule on time, schedule off time, display power switch. No CEC support.
- Schedule entities always display/edit the effective normal schedule, never the 09:00–09:01 override.
- Poll interval: 30 seconds.
- Times sent to Anthias are `HH:MM`.
- All live tests against `10.1.10.139` must restore the device's original schedule state.
- Every task ends with a passing test run and a git commit.

## Review Focus

- Device settings changed outside HA while override is active (override drift): coordinator must clear override and trust device schedule rather than masking real changes forever.
- User edits schedule entities while override is active: update saved normal schedule only, do not PATCH the device override fields.
- API errors during display power off/on or schedule edits: raise `HomeAssistantError` and leave in-memory/store state unchanged.
- HA restart while override active: load saved normal schedule from `Store` and keep schedule entities showing it.
- Malformed/empty host input and auth/SSL combinations in config flow: normalize scheme/trailing slash; connect errors map to `cannot_connect`.

---

### Task 1: Project scaffold, Nix dev shell, and test harness

**Files:**
- Create: `flake.nix`, `.gitignore`, `pyproject.toml`, `README.md`
- Create: `tests/__init__.py`, `tests/conftest.py`, `tests/test_placeholder.py`

**Interfaces:**
- Produces: `nix develop -c uv run pytest` runs tests in the project venv; `enable_custom_integrations` autouse fixture available to all tests.

- [ ] **Step 1: Create `flake.nix`**

Flake with `nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable"`, `flake-utils` optional (avoid extra input: use `forAllSystems` inline). Dev shell packages: `python313`, `uv`, `git`, `jq`, `curl`. Include `nix flake lock` to create `flake.lock`.

- [ ] **Step 2: Create `pyproject.toml`**

Project metadata `name = "anthias-ha"`, `requires-python = ">=3.13"`. Dev dependencies: `homeassistant`, `pytest`, `pytest-asyncio`, `pytest-homeassistant-custom-component`, `ruff`, `aiohttp`. Configure pytest with `asyncio_mode = "auto"`, `testpaths = ["tests"]`. Generate `uv.lock` with `uv sync` (pin resolved versions in lock; ensure `homeassistant` and `pytest-homeassistant-custom-component` versions are compatible).

- [ ] **Step 3: Create `tests/conftest.py` and placeholder test**

```python
import pytest

pytest_plugins = "pytest_homeassistant_custom_component"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Enable loading custom integrations in all tests."""
    yield
```

`tests/test_placeholder.py`: `def test_pytest_runs(): assert True`.

- [ ] **Step 4: Verify env**

Run: `nix develop -c uv run pytest -q`
Expected: 1 passed.

- [ ] **Step 5: Commit**

```bash
git add flake.nix flake.lock pyproject.toml uv.lock .gitignore README.md tests
git commit -m "chore: scaffold nix dev environment and test harness"
```

---

### Task 2: API client and constants

**Files:**
- Create: `custom_components/anthias/__init__.py` (empty placeholder for now), `custom_components/anthias/const.py`, `custom_components/anthias/api.py`
- Test: `tests/test_api.py`

**Interfaces:**
- Produces in `const.py`:
  - `DOMAIN = "anthias"`, `CONF_API_TOKEN = "api_token"`, `CONF_VERIFY_SSL = "verify_ssl"`, `DEFAULT_VERIFY_SSL = False`
  - `UPDATE_INTERVAL = timedelta(seconds=30)`
  - `OVERRIDE_ON_TIME = "09:00"`, `OVERRIDE_OFF_TIME = "09:01"`, `OVERRIDE_DAYS = "0,1,2,3,4,5,6"`
  - `STORAGE_VERSION = 1`
- Produces in `api.py`:
  - `class AnthiasError(Exception)`; subclasses `AnthiasConnectionError`, `AnthiasApiError` (with `.message`)
  - `normalize_host(host: str) -> str` (strip whitespace/trailing slash, prepend `https://` if no `http://`/`https://`)
  - `class AnthiasClient(session, host, token=None, verify_ssl=False)` with `async get_info() -> dict[str, Any]`, `async get_device_settings() -> dict[str, Any]`, `async update_device_settings(payload: dict[str, Any]) -> None`.

- [ ] **Step 1: Write failing tests in `tests/test_api.py`**

Tests using `aioclient_mock` fixture and `async_get_clientsession(hass)`:
- `test_normalize_host`: `"10.1.10.139"` -> `"https://10.1.10.139"`, `"http://host:8000/"` -> `"http://host:8000"`.
- `test_get_device_settings_success`: mock `GET https://10.1.10.139/api/v2/device_settings` returning JSON; assert parsed dict; assert no Authorization header when token None.
- `test_get_info_sends_bearer_token`: token `"secret"` adds header `Authorization: Bearer secret`.
- `test_update_device_settings_patch`: mock `PATCH` with JSON body; assert `aioclient_mock.patch.call_args` body and success.
- `test_api_error_includes_message`: response 503 `{"message": "No HDMI-CEC adapter detected on this device."}` raises `AnthiasApiError` containing that message.
- `test_connection_error`: `aioclient_mock` raises `aiohttp.ClientError` -> `AnthiasConnectionError`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `nix develop -c uv run pytest tests/test_api.py -q`
Expected: FAIL (module/import not found).

- [ ] **Step 3: Implement `const.py` and `api.py`**

`AnthiasClient` stores normalized base URL and uses `self._session.request(method, f"{self._base_url}/api/v2/{path}", json=payload, headers=headers, ssl=self._verify_ssl, timeout=aiohttp.ClientTimeout(total=10))`. `update_device_settings` expects 2xx and ignores body. Error message extraction order: JSON `error`, `message`, `detail`, then HTTP status text; catch `aiohttp.ClientError` and `TimeoutError` -> `AnthiasConnectionError`.

- [ ] **Step 4: Run tests to verify pass**

Run: `nix develop -c uv run pytest tests/test_api.py -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add custom_components tests/test_api.py
git commit -m "feat: add Anthias v2 API client"
```

---

### Task 3: Config flow, manifest, and strings

**Files:**
- Create: `custom_components/anthias/manifest.json`, `custom_components/anthias/strings.json`, `custom_components/anthias/translations/en.json`, `custom_components/anthias/config_flow.py`
- Modify: `custom_components/anthias/__init__.py` (minimal `async_setup_entry`/`async_unload_entry` placeholder returning True until Task 4? Prefer implement final entry setup in Task 4; for config flow tests no init needed? HA loads config entries only on setup; config flow tests call directly so `__init__.py` can stay empty.)
- Test: `tests/test_config_flow.py`

**Interfaces:**
- Consumes: `AnthiasClient`, `normalize_host`, consts.
- Produces:
  - `AnthiasConfigFlow` (`domain=DOMAIN`, `VERSION = 1`), `async_step_user`.
  - Config entry `data = {CONF_HOST, CONF_API_TOKEN, CONF_VERIFY_SSL}`; `unique_id = info["mac_address"]` (fallback normalized host); `title = device_settings.get("player_name") or host`.
  - Manifest keys: `domain`, `name: "Anthias"`, `codeowners`, `config_flow: true`, `documentation`, `integration_type: "device"`, `iot_class: "local_polling"`, `requirements: []`, `version: "0.1.0"`.
  - Strings: config step/error/abort labels plus `entity.switch.schedule`, `entity.switch.display_power`, `entity.time.schedule_on_time`, `entity.time.schedule_off_time`.

- [ ] **Step 1: Write failing tests in `tests/test_config_flow.py`**

Use `hass`, `hass.config_entries.flow`, `aioclient_mock`:
- `test_user_flow_success`: mock info (`{"mac_address": "AA:BB", "display_power": "Not available", "anthias_version": "v2026.12.1", "device_model": "Generic x86_64 Device"}`) and settings (`{"player_name": "Lunrox", "display_power_schedule_enabled": False, "display_power_on_time": "09:00", "display_power_off_time": "09:01", "display_power_days": "0,1,2,3,4,5,6"}`); submit `{"host": "10.1.10.139", "api_token": "", "verify_ssl": False}`; assert entry created with title `"Lunrox"`, unique_id `"AA:BB"`, data includes host normalized or as entered (store normalized `https://10.1.10.139`).
- `test_user_flow_cannot_connect`: mock 500 or connection error; assert form errors `{"base": "cannot_connect"}`.
- `test_user_flow_already_configured`: same mac; assert abort `already_configured`.

- [ ] **Step 2: Run tests to verify fail**

Run: `nix develop -c uv run pytest tests/test_config_flow.py -q`
Expected: FAIL.

- [ ] **Step 3: Implement manifest, strings, config flow**

Config flow opens `async_get_clientsession(self.hass)`, validates client with `get_info()` and `get_device_settings()` (concurrently), catches `AnthiasConnectionError` -> `cannot_connect`, `AnthiasApiError` -> `cannot_connect`, `Exception` -> log exception + `unknown`. For `already_configured`, call `async_set_unique_id(mac); _abort_if_unique_id_configured()`.

- [ ] **Step 4: Verify**

Run: `nix develop -c uv run pytest tests/test_config_flow.py -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add custom_components tests/test_config_flow.py
git commit -m "feat: add Anthias config flow"
```

---

### Task 4: Coordinator with schedule override logic and persistence

**Files:**
- Create: `custom_components/anthias/coordinator.py`
- Modify: `custom_components/anthias/__init__.py`
- Test: `tests/test_coordinator.py`

**Interfaces:**
- Consumes: consts, `AnthiasClient`, `AnthiasError`.
- Produces:
  - `@dataclass(frozen=True) ScheduleState(enabled: bool, on_time: str, off_time: str, days: str)` with `as_payload() -> dict[str, Any]` mapping to Anthias field names.
  - `@dataclass(frozen=True) AnthiasData(info: dict[str, Any], schedule: ScheduleState, override_active: bool)`
  - `type AnthiasConfigEntry = ConfigEntry["AnthiasCoordinator"]`
  - `AnthiasCoordinator(hass, config_entry, client)` with:
    - `async_setup_entry(hass, entry)` creating client from entry data, coordinator, `await coordinator.async_config_entry_first_refresh()`, `entry.runtime_data = coordinator`, `await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)`.
    - `async_update_data`: concurrent `get_info` + `get_device_settings`; raises `UpdateFailed`.
    - `async_set_schedule(*, enabled: bool | None = None, on_time: str | None = None, off_time: str | None = None) -> None`
    - `async_set_display_power(on: bool) -> None`

- [ ] **Step 1: Write failing coordinator tests in `tests/test_coordinator.py`**

Use a `FakeClient` async fake tracking `patched_payloads`, togglable `settings`, `info`; create coordinator with mock config entry (`MockConfigEntry(domain=DOMAIN, entry_id="entry1")`), add to hass. Tests:
- `test_update_data_uses_device_schedule_when_no_override`: effective schedule matches device settings, `override_active is False`.
- `test_set_schedule_patches_device_when_no_override`: `await coord.async_set_schedule(enabled=True, on_time="08:00")` patches device with `{"display_power_schedule_enabled": True, "display_power_on_time": "08:00"}`.
- `test_display_power_off_saves_schedule_and_patches_override`: starting normal `enabled=False, on_time="08:00", off_time="18:00"`; `async_set_display_power(False)` patches `{"display_power_schedule_enabled": True, "display_power_on_time": "09:00", "display_power_off_time": "09:01", "display_power_days": "0,1,2,3,4,5,6"}`; `coordinator.data.override_active is True`; `coordinator.data.schedule` still equals normal saved schedule.
- `test_set_schedule_while_override_only_updates_saved_normal`: while override active, `async_set_schedule(enabled=True, on_time="07:00")` does NOT patch device; effective schedule reflects new normal; later `async_set_display_power(True)` patches device with updated normal schedule and clears override.
- `test_display_power_on_restores_normal_schedule`: after off then on, patched payload matches saved normal, `override_active is False`.
- `test_override_persists_across_restart`: after off, create new coordinator with same entry_id/hass store, first refresh loads override and saved normal, effective schedule equals saved normal.
- `test_external_device_change_clears_override`: override active, then device settings changed externally (e.g. `display_power_on_time: "10:00"`); next refresh sets `override_active False` and effective schedule is device schedule.
- `test_api_error_on_display_power_off_leaves_state_unchanged`: FakeClient raises `AnthiasApiError` on patch; assert raises and override remains False; no store override written (e.g. behavior unchanged on refresh).
- `test_api_error_on_set_schedule_raises`: translates to `HomeAssistantError`.
- `test_setup_and_unload_entry`: `async_setup_entry` stores coordinator in `entry.runtime_data` and forwards platforms; `async_unload_entry` unloads platforms and returns True.

Note: coordinator methods should translate `AnthiasError` into `HomeAssistantError` for entity-callable methods, while `_async_update_data` raises `UpdateFailed`.

- [ ] **Step 2: Run tests to verify fail**

Run: `nix develop -c uv run pytest tests/test_coordinator.py -q`
Expected: FAIL.

- [ ] **Step 3: Implement `coordinator.py` and `__init__.py`**

Persistence via `Store[dict[str, Any]](hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}")`; store shape `{"override_active": bool, "normal_schedule": {"enabled", "on_time", "off_time", "days"}}`. Load in `_async_setup`. After successful mutations update `self.data` and call `self.async_set_updated_data(...)`, and persist/`await self.async_request_refresh()` as appropriate. External-change check: override active AND raw schedule != expected override (`enabled=True, on_time=OVERRIDE_ON_TIME, off_time=OVERRIDE_OFF_TIME, days=OVERRIDE_DAYS`) => clear override and use raw device schedule.

- [ ] **Step 4: Verify**

Run: `nix develop -c uv run pytest tests/test_coordinator.py -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add custom_components tests/test_coordinator.py
git commit -m "feat: add Anthias coordinator with schedule override"
```

---

### Task 5: Switch and time entities

**Files:**
- Create: `custom_components/anthias/entity.py`, `custom_components/anthias/switch.py`, `custom_components/anthias/time.py`
- Modify: `custom_components/anthias/__init__.py` (`PLATFORMS = [Platform.SWITCH, Platform.TIME]`)
- Test: `tests/test_entities.py`

**Interfaces:**
- Consumes: coordinator data/methods, `AnthiasConfigEntry`.
- Produces:
  - `AnthiasEntity(CoordinatorEntity[AnthiasCoordinator])` with `_attr_has_entity_name = True`, `DeviceInfo(identifiers={(DOMAIN, mac_or_entry_id)}, name=player_name/entry title, model=info["device_model"], sw_version=info["anthias_version"])`, `unique_id` per entity `${entry.entry_id}_<key>`.
  - Switch platform: `AnthiasScheduleSwitch` (`translation_key="schedule"`, `is_on` from `data.schedule.enabled`), `AnthiasDisplayPowerSwitch` (`translation_key="display_power"`, `is_on = not data.override_active`, icon `mdi:monitor`).
  - Time platform: `AnthiasScheduleOnTime` and `AnthiasScheduleOffTime` (`translation_key="schedule_on_time"` / `"schedule_off_time"`), `native_value: dt_time` from effective schedule; `async_set_value` sends `value.strftime("%H:%M")`.

- [ ] **Step 1: Write failing entity tests in `tests/test_entities.py`**

Using `MockConfigEntry` config flow-style setup with `aioclient_mock` mocking GET/PATCH:
- `test_setup_creates_expected_entities`: after `hass.config_entries.async_setup(entry.entry_id)` + `async_block_till_done`, entity IDs exist: `switch.anthias_schedule`, `switch.anthias_display_power`, `time.anthias_schedule_on_time`, `time.anthias_schedule_off_time` (entity IDs may include device name; assert states keyed by platform/object or use `hass.states.async_entity_ids`). Note: with `has_entity_name` and device name `Lunrox`, entity IDs likely `switch.lunrox_schedule`, etc. Test should find entities via registry unique IDs and assert friendly names/states; specify expected friendly names `"Lunrox Schedule"`, `"Lunrox Display power"`, `"Lunrox Schedule on time"`, `"Lunrox Schedule off time"`.
- `test_schedule_switch_turns_on_and_off`: service `switch.turn_on` on schedule switch PATCHes `display_power_schedule_enabled: true`; state becomes `on`; turn_off -> `false`/`off`.
- `test_time_entities_update_device`: `time.set_value` on on-time to `07:30:00` PATCHes `display_power_on_time: "07:30"`; state `07:30:00`; off-time similarly.
- `test_display_power_off_and_on_roundtrip`: turn off display power PATCHes override; schedule switch/time states remain normal values; display power state `off`; turn on PATCHes normal schedule restored; display power `on`.
- `test_service_error_raises_home_assistant_error`: PATCH returns 500; calling `switch.turn_off` raises `HomeAssistantError` surfaced by service call (test via `pytest.raises(HomeAssistantError)` on entity method or service).
- `test_entities_unavailable_when_update_fails`: GET fails on refresh -> states `unavailable`.

- [ ] **Step 2: Run tests to verify fail**

Run: `nix develop -c uv run pytest tests/test_entities.py -q`
Expected: FAIL.

- [ ] **Step 3: Implement entity base, switch, time, and update `__init__.py`**

Ensure strings/translations have entity names; `async_add_entities`; `time` accepts `datetime.time` values; handle parse errors gracefully? Anthias guarantees `HH:MM`/`HH:MM:SS`; parse with `dt_util.parse_time` or `time.fromisoformat`; `strftime("%H:%M")`.

- [ ] **Step 4: Verify**

Run: `nix develop -c uv run pytest tests/test_entities.py -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add custom_components tests/test_entities.py
git commit -m "feat: add schedule and display power entities"
```

---

### Task 6: Live verification against 10.1.10.139 and docs

**Files:**
- Create: `tests/test_live.py`, `scripts/live_check.py` (optional wrapper if pytest socket config needs it), update `README.md`

**Interfaces:**
- Consumes: full integration via HA test harness and `AnthiasClient`.
- Produces: opt-in live test run with `ANTHIAS_LIVE_HOST=10.1.10.139` (skipped otherwise).

- [ ] **Step 1: Write live test**

`tests/test_live.py` skipped unless `ANTHIAS_LIVE_HOST` env is set. Test:
- Save original device settings via `AnthiasClient` (host from env, `verify_ssl=False`).
- Use HA test harness config flow + entry setup pointed at `10.1.10.139` (network allowed for live run; configure pytest-socket to allow host if needed).
- Verify entities exist with initial states matching device.
- Turn display power off; verify device settings have override payload and schedule entity states unchanged.
- Turn display power on; verify device settings restored to original schedule.
- Change schedule on-time via entity, verify device PATCH, then restore original via entity/finally.
- Finally always restore original schedule fields (`enabled`, `on_time`, `off_time`, `days`) in a `finally` block; do not change other settings.

- [ ] **Step 2: Run unit suite**

Run: `nix develop -c uv run pytest -q`
Expected: all unit tests pass, live test skipped.

- [ ] **Step 3: Run live suite**

Run: `ANTHIAS_LIVE_HOST=10.1.10.139 nix develop -c uv run pytest tests/test_live.py -q` (add `--allow-hosts=10.1.10.139` if pytest-socket blocks).
Expected: live tests pass against device. Afterwards verify with curl that device schedule matches original values (`display_power_schedule_enabled: false`, `on 09:00`, `off 09:01`, days all).

- [ ] **Step 4: Update README with install/config/entities/testing instructions and write final summary.**

- [ ] **Step 5: Run full verification**

Run: `nix develop -c uv run ruff check custom_components tests` and `nix develop -c uv run pytest -q -m "not live"` (or full suite with live env). Expected: clean.

- [ ] **Step 6: Commit and final review**

```bash
git add tests/test_live.py scripts README.md
git commit -m "test: add live verification against Anthias device"
```
