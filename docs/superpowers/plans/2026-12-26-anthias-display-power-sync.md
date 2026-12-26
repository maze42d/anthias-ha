# Anthias Display Power Entity Sync Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make every Anthias entity mirror the device's actual API schedule, derive display power state from API-reported display power when usable (falling back to the override schedule), and make display-power toggles visibly update the schedule entities.

**Architecture:** The coordinator stops masking the 09:00–09:01 override and exposes the raw device schedule. It persists only the saved normal schedule needed to restore when display power is turned back on. A pure helper module-level set in `coordinator.py` parses `info.display_power` and infers state from the schedule; the display-power switch uses it. Schedule edits while forced off PATCH the device directly and clear the saved normal schedule, ending forced-off mode.

**Tech Stack:** Python 3.13, Home Assistant custom integration, `aiohttp`, `DataUpdateCoordinator`, `pytest` + `pytest-homeassistant-custom-component`, Nix dev shell + `uv`, Ruff.

**Spec:** `docs/superpowers/specs/2026-12-26-anthias-integration-design.md`

## Global Constraints

- Anthias API v2: `GET /api/v2/info`, `GET/PATCH /api/v2/device_settings`.
- No HDMI-CEC; never call `POST /api/v2/display/{on|off}`.
- Override payload is exactly:
  `display_power_schedule_enabled: true`, `display_power_on_time: "09:00"`,
  `display_power_off_time: "09:01"`, `display_power_days: "0,1,2,3,4,5,6"`.
- Schedule entities always show the device's actual schedule from the API; no masking.
- Display power state: use `info.display_power` when boolean or string `"True"`/`"False"` (case-insensitive); anything else falls back to off iff raw schedule equals the override schedule.
- Schedule edits while display power is off apply directly to the device; any edit leaving the schedule different from the override clears the saved normal schedule and ends forced-off mode.
- Persist only `normal_schedule` in `Store` under `anthias.<entry_id>` with `STORAGE_VERSION = 1`.
- Display-power actions remain schedule-override based; API `display_power` affects reported state only.
- Test commands: `nix develop -c uv run pytest -q` and `nix develop -c uv run ruff check custom_components tests`.
- Live test must restore the original device schedule in `finally`; host is `10.1.10.139`.

## Review Focus

1. `info.display_power` diagnostics (`"Not available"`, `"Mixed"`, `"CEC error"`, `None`, non-boolean values) must fall back to schedule inference, while bool and case-insensitive `"true"`/`"false"` parse correctly — pinned in Task 1.
2. Missing saved normal schedule while the device is still on the override (lost Store/fresh install) must let "on" restore the display by disabling the schedule with current times/days — pinned in Task 2.
3. External schedule changes while forced off must clear the persisted normal schedule, update all entities on next poll, and not restore stale data later — pinned in Task 2.
4. Schedule edits during override: a substantive edit must apply directly and end forced-off mode; a no-op edit that leaves the override intact must preserve the saved normal schedule — pinned in Task 2.
5. PATCH failures and in-flight poll races must not lose or overwrite the saved normal schedule or report a wrong state — pinned in Task 2.

---

### Task 1: Pure display-power state helpers

**Files:**
- Modify: `custom_components/anthias/coordinator.py`
- Test: `tests/test_coordinator.py`

**Interfaces:**
- Consumes: existing `ScheduleState`, `_override_schedule()` in `custom_components/anthias/coordinator.py`.
- Produces:
  - `reported_display_power(info: dict[str, Any]) -> bool | None`
  - `is_override_schedule(schedule: ScheduleState) -> bool`
  - `display_power_is_on(info: dict[str, Any], schedule: ScheduleState) -> bool`

- [ ] **Step 1: Write failing helper tests in `tests/test_coordinator.py`**

Import the three helpers from `custom_components.anthias.coordinator`, then add:

```python
OVERRIDE_SCHEDULE = ScheduleState(
    enabled=True,
    on_time="09:00",
    off_time="09:01",
    days="0,1,2,3,4,5,6",
)
NORMAL_SCHEDULE = ScheduleState(
    enabled=False,
    on_time="08:00",
    off_time="18:00",
    days="0,1,2,3,4,5",
)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (True, True),
        (False, False),
        ("True", True),
        ("false", False),
        (" true ", True),
        ("Not available", None),
        ("Mixed", None),
        ("CEC error", None),
        (None, None),
        (1, None),
    ],
)
def test_reported_display_power(value, expected):
    assert reported_display_power({"display_power": value}) is expected


def test_is_override_schedule():
    assert is_override_schedule(OVERRIDE_SCHEDULE) is True
    assert is_override_schedule(NORMAL_SCHEDULE) is False


@pytest.mark.parametrize(
    ("info_value", "schedule", "expected"),
    [
        ("Not available", OVERRIDE_SCHEDULE, False),
        ("Not available", NORMAL_SCHEDULE, True),
        ("False", NORMAL_SCHEDULE, False),
        ("True", OVERRIDE_SCHEDULE, True),
    ],
)
def test_display_power_is_on(info_value, schedule, expected):
    assert (
        display_power_is_on({"display_power": info_value}, schedule) is expected
    )
```

- [ ] **Step 2: Run the helper tests and verify they fail**

Run: `nix develop -c uv run pytest tests/test_coordinator.py -q`
Expected: collection/import failure because the helper names do not exist yet.

- [ ] **Step 3: Implement the helpers in `custom_components/anthias/coordinator.py`**

Add module-level functions:

```python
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
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `nix develop -c uv run pytest tests/test_coordinator.py -q`
Expected: all existing tests plus new helper tests pass.

- [ ] **Step 5: Commit**

```bash
git add custom_components/anthias/coordinator.py tests/test_coordinator.py
git commit -m "feat: add display power state helpers"
```

---

### Task 2: Show actual device schedule and sync display power entities

**Files:**
- Modify: `custom_components/anthias/coordinator.py`
- Modify: `custom_components/anthias/switch.py`
- Test: `tests/test_coordinator.py`
- Test: `tests/test_entities.py`

**Interfaces:**
- Consumes: Task 1 helpers `is_override_schedule`, `display_power_is_on`.
- Produces:
  - `AnthiasData(info: dict[str, Any], schedule: ScheduleState)` — `override_active` removed.
  - `AnthiasCoordinator._saved_normal: ScheduleState | None` — persisted as `normal_schedule`; `_override_active` removed.
  - `AnthiasDisplayPowerSwitch.is_on` uses `display_power_is_on(coordinator.data.info, coordinator.data.schedule)`.

- [ ] **Step 1: Update coordinator tests for the new semantics in `tests/test_coordinator.py`**

Update existing tests and add these cases. Exact expected states:

```python
async def test_display_power_off_saves_schedule_and_patches_override(hass):
    client = FakeClient(settings=make_settings())
    coordinator, _entry = await make_coordinator(hass, client)

    await coordinator.async_set_display_power(False)

    assert client.patched_payloads == [
        {
            "display_power_schedule_enabled": True,
            "display_power_on_time": "09:00",
            "display_power_off_time": "09:01",
            "display_power_days": "0,1,2,3,4,5,6",
        }
    ]
    assert coordinator.data.schedule == OVERRIDE_SCHEDULE


async def test_display_power_on_restores_normal_schedule(hass):
    client = FakeClient(settings=make_settings())
    coordinator, _entry = await make_coordinator(hass, client)
    await coordinator.async_set_display_power(False)

    await coordinator.async_set_display_power(True)

    assert client.patched_payloads[-1] == NORMAL_SCHEDULE.as_payload()
    assert coordinator.data.schedule == NORMAL_SCHEDULE


async def test_display_power_off_twice_preserves_saved_schedule(hass):
    client = FakeClient(settings=make_settings())
    coordinator, _entry = await make_coordinator(hass, client)
    await coordinator.async_set_display_power(False)
    client.patched_payloads.clear()

    await coordinator.async_set_display_power(False)

    assert client.patched_payloads == []
    await coordinator.async_set_display_power(True)
    assert client.patched_payloads[-1] == NORMAL_SCHEDULE.as_payload()


async def test_display_power_on_without_saved_schedule_disables_schedule(hass):
    client = FakeClient(settings=OVERRIDE_SCHEDULE.as_payload())
    coordinator, _entry = await make_coordinator(hass, client)

    await coordinator.async_set_display_power(True)

    assert client.patched_payloads == [
        {
            "display_power_schedule_enabled": False,
            "display_power_on_time": "09:00",
            "display_power_off_time": "09:01",
            "display_power_days": "0,1,2,3,4,5,6",
        }
    ]
    assert coordinator.data.schedule.enabled is False


async def test_schedule_edit_while_override_applies_directly(hass):
    client = FakeClient(settings=make_settings())
    coordinator, _entry = await make_coordinator(hass, client)
    await coordinator.async_set_display_power(False)
    client.patched_payloads.clear()

    await coordinator.async_set_schedule(on_time="07:00")

    assert client.patched_payloads == [{"display_power_on_time": "07:00"}]
    assert coordinator.data.schedule == ScheduleState(
        enabled=True,
        on_time="07:00",
        off_time="09:01",
        days="0,1,2,3,4,5,6",
    )
    await coordinator.async_set_display_power(False)
    assert client.patched_payloads[-1] == OVERRIDE_SCHEDULE.as_payload()
    await coordinator.async_set_display_power(True)
    assert client.patched_payloads[-1] == {
        "display_power_schedule_enabled": True,
        "display_power_on_time": "07:00",
        "display_power_off_time": "09:01",
        "display_power_days": "0,1,2,3,4,5,6",
    }


async def test_noop_schedule_edit_while_override_preserves_saved_schedule(hass):
    client = FakeClient(settings=make_settings())
    coordinator, _entry = await make_coordinator(hass, client)
    await coordinator.async_set_display_power(False)

    await coordinator.async_set_schedule(on_time="09:00")

    await coordinator.async_set_display_power(True)
    assert client.patched_payloads[-1] == NORMAL_SCHEDULE.as_payload()


async def test_external_change_clears_persisted_saved_schedule(hass):
    client = FakeClient(settings=make_settings())
    coordinator, _entry = await make_coordinator(hass, client)
    await coordinator.async_set_display_power(False)
    client.settings.update(
        make_settings(
            display_power_schedule_enabled=True,
            display_power_on_time="10:00",
            display_power_off_time="20:00",
        )
    )
    await coordinator.async_refresh()
    assert coordinator.data.schedule == ScheduleState(
        enabled=True,
        on_time="10:00",
        off_time="20:00",
        days="0,1,2,3,4,5",
    )
    client.settings.update(OVERRIDE_SCHEDULE.as_payload())
    fresh_entry = MockConfigEntry(domain=DOMAIN, entry_id="entry1")
    fresh_entry.add_to_hass(hass)
    fresh_coordinator = AnthiasCoordinator(hass, fresh_entry, client)
    await fresh_coordinator._async_setup()
    await fresh_coordinator.async_refresh()
    await fresh_coordinator.async_set_display_power(True)
    assert client.patched_payloads[-1] == {
        "display_power_schedule_enabled": False,
        "display_power_on_time": "09:00",
        "display_power_off_time": "09:01",
        "display_power_days": "0,1,2,3,4,5,6",
    }


async def test_override_persists_across_restart(hass):
    client = FakeClient(settings=make_settings())
    coordinator, _entry = await make_coordinator(hass, client)
    await coordinator.async_set_display_power(False)

    fresh_entry = MockConfigEntry(domain=DOMAIN, entry_id="entry1")
    fresh_entry.add_to_hass(hass)
    coordinator2 = AnthiasCoordinator(hass, fresh_entry, client)
    await coordinator2._async_setup()
    await coordinator2.async_refresh()

    assert coordinator2.data.schedule == OVERRIDE_SCHEDULE
    await coordinator2.async_set_display_power(True)
    assert client.patched_payloads[-1] == NORMAL_SCHEDULE.as_payload()
```

Also update existing tests:

- `test_update_data_uses_device_schedule_when_no_override`: remove the
  `override_active` assertion; assert only `data.schedule == NORMAL_SCHEDULE`.
- `test_set_schedule_patches_device_when_no_override`: unchanged expectations.
- Remove `test_set_schedule_while_override_only_updates_saved_normal`; replaced
  by the direct-edit tests above.
- `test_in_flight_poll_does_not_clear_new_override`: after gather, assert
  `coordinator.data.schedule == OVERRIDE_SCHEDULE` and device settings equal
  `OVERRIDE_SCHEDULE.as_payload()`; then call `async_set_display_power(True)` and
  assert the restored payload is `NORMAL_SCHEDULE.as_payload()`.
- `test_external_device_change_clears_override`: assert
  `coordinator.data.schedule == ScheduleState(enabled=True, on_time="10:00",
  off_time="09:01", days="0,1,2,3,4,5,6")` (no `override_active`).
- `test_api_error_on_display_power_off_leaves_state_unchanged`: assert data
  schedule remains `NORMAL_SCHEDULE`; restart coordinator and assert
  `data.schedule == NORMAL_SCHEDULE` (no stale saved schedule effect).
- `test_api_error_on_display_power_on_preserves_override`: after failed on,
  assert data schedule remains `OVERRIDE_SCHEDULE`; set `fail_patch=False`, turn
  on, and assert `NORMAL_SCHEDULE.as_payload()` restored.
- `test_api_error_on_set_schedule_preserves_state`: assert schedule stays
  `NORMAL_SCHEDULE`; add a case while override active: off, set `fail_patch`,
  `async_set_schedule(on_time="07:00")` raises, device stays override and
  turning on still restores `NORMAL_SCHEDULE`.
- Remove all remaining `override_active` references.

- [ ] **Step 2: Update entity tests in `tests/test_entities.py`**

First extend `FakeDevice` so info is mutable and served dynamically:

```python
class FakeDevice:
    def __init__(self, settings=None, info=None):
        self.settings = make_settings() if settings is None else dict(settings)
        self.info = dict(INFO) if info is None else dict(info)
        ...

    def register(self, aioclient_mock):
        async def get_info(method, url, data):
            return AiohttpClientMockResponse(method, url, json=dict(self.info))

        ...
        aioclient_mock.get(INFO_URL, side_effect=get_info)
```

Update/add service tests with these assertions:

```python
async def test_display_power_off_and_on_roundtrip(hass, aioclient_mock):
    _entry, device = await setup_entry(hass, aioclient_mock)

    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": DISPLAY_POWER_ENTITY}, blocking=True
    )
    assert device.patches[-1] == {
        "display_power_schedule_enabled": True,
        "display_power_on_time": "09:00",
        "display_power_off_time": "09:01",
        "display_power_days": "0,1,2,3,4,5,6",
    }
    assert hass.states.get(DISPLAY_POWER_ENTITY).state == "off"
    assert hass.states.get(SCHEDULE_ENTITY).state == "on"
    assert hass.states.get(ON_TIME_ENTITY).state == "09:00:00"
    assert hass.states.get(OFF_TIME_ENTITY).state == "09:01:00"

    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": DISPLAY_POWER_ENTITY}, blocking=True
    )
    assert hass.states.get(DISPLAY_POWER_ENTITY).state == "on"
    assert hass.states.get(SCHEDULE_ENTITY).state == "off"
    assert hass.states.get(ON_TIME_ENTITY).state == "08:00:00"
    assert hass.states.get(OFF_TIME_ENTITY).state == "18:00:00"


async def test_schedule_edit_while_display_off_applies_directly(
    hass, aioclient_mock
):
    _entry, device = await setup_entry(hass, aioclient_mock)
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": DISPLAY_POWER_ENTITY}, blocking=True
    )

    await hass.services.async_call(
        "time",
        "set_value",
        {"entity_id": ON_TIME_ENTITY, "time": "06:45:00"},
        blocking=True,
    )

    assert device.patches[-1] == {"display_power_on_time": "06:45"}
    assert hass.states.get(DISPLAY_POWER_ENTITY).state == "on"
    assert hass.states.get(SCHEDULE_ENTITY).state == "on"
    assert hass.states.get(ON_TIME_ENTITY).state == "06:45:00"
    assert hass.states.get(OFF_TIME_ENTITY).state == "09:01:00"


async def test_schedule_switch_off_while_display_off_ends_override(
    hass, aioclient_mock
):
    _entry, device = await setup_entry(hass, aioclient_mock)
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": DISPLAY_POWER_ENTITY}, blocking=True
    )

    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": SCHEDULE_ENTITY}, blocking=True
    )

    assert device.patches[-1] == {"display_power_schedule_enabled": False}
    assert hass.states.get(DISPLAY_POWER_ENTITY).state == "on"
    assert hass.states.get(SCHEDULE_ENTITY).state == "off"
    assert hass.states.get(ON_TIME_ENTITY).state == "09:00:00"
    assert hass.states.get(OFF_TIME_ENTITY).state == "09:01:00"


async def test_entities_follow_external_device_schedule_change(
    hass, aioclient_mock
):
    entry, device = await setup_entry(hass, aioclient_mock)
    override = {
        "display_power_schedule_enabled": True,
        "display_power_on_time": "09:00",
        "display_power_off_time": "09:01",
        "display_power_days": "0,1,2,3,4,5,6",
    }
    device.settings.update(override)
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(DISPLAY_POWER_ENTITY).state == "off"
    assert hass.states.get(SCHEDULE_ENTITY).state == "on"
    assert hass.states.get(ON_TIME_ENTITY).state == "09:00:00"

    device.settings.update(
        {
            "display_power_schedule_enabled": True,
            "display_power_on_time": "10:00",
            "display_power_off_time": "20:00",
            "display_power_days": "0,1,2,3,4",
        }
    )
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(DISPLAY_POWER_ENTITY).state == "on"
    assert hass.states.get(SCHEDULE_ENTITY).state == "on"
    assert hass.states.get(ON_TIME_ENTITY).state == "10:00:00"
    assert hass.states.get(OFF_TIME_ENTITY).state == "20:00:00"


async def test_display_power_uses_api_reading_and_falls_back(
    hass, aioclient_mock
):
    device = FakeDevice(info={**INFO, "display_power": "False"})
    entry, _device = await setup_entry(hass, aioclient_mock, device=device)
    assert hass.states.get(DISPLAY_POWER_ENTITY).state == "off"

    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": DISPLAY_POWER_ENTITY}, blocking=True
    )
    assert device.patches == []
    assert hass.states.get(DISPLAY_POWER_ENTITY).state == "off"

    device.info["display_power"] = "True"
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(DISPLAY_POWER_ENTITY).state == "on"

    device.info["display_power"] = "Not available"
    device.settings.update(
        {
            "display_power_schedule_enabled": True,
            "display_power_on_time": "09:00",
            "display_power_off_time": "09:01",
            "display_power_days": "0,1,2,3,4,5,6",
        }
    )
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(DISPLAY_POWER_ENTITY).state == "off"
```

Update `test_service_error_raises_home_assistant_error` to also assert the
display power state remains `on`, the schedule stays `off`, schedule times stay
`08:00:00`/`18:00:00`, and `device.settings` is unchanged after the failed
turn-off. Keep the existing setup/switch/time/unavailable tests.

- [ ] **Step 3: Run tests and verify they fail**

Run: `nix develop -c uv run pytest tests/test_coordinator.py tests/test_entities.py -q`
Expected: failures/errors on removed `override_active`, old expected entity
states, and new helper behavior not wired yet.

- [ ] **Step 4: Implement coordinator changes in `custom_components/anthias/coordinator.py`**

- `AnthiasData`: fields `info: dict[str, Any]`, `schedule: ScheduleState`; remove `override_active`.
- `__init__`: remove `_override_active`; keep `_saved_normal` and `_lock`.
- `_async_setup`: load `stored.get("normal_schedule")`; if it is a dict with
  keys `enabled`, `on_time`, `off_time`, `days`, construct `ScheduleState`;
  otherwise leave `_saved_normal = None`. Ignore legacy `override_active`.
- `_async_save_state`: persist `{"normal_schedule": {...} | None}`.
- `_async_update_data` (inside lock): fetch `info` and `settings`; build raw
  schedule; if `_saved_normal is not None and not is_override_schedule(raw_schedule)`,
  set `_saved_normal = None` and `await self._async_save_state()`; return
  `AnthiasData(info=info, schedule=raw_schedule)`.
- `async_set_schedule` (inside lock): build `new_schedule` from
  `self.data.schedule` plus provided fields; PATCH payload as before; on
  `AnthiasError` raise `HomeAssistantError`; after successful PATCH, if
  `_saved_normal is not None and not is_override_schedule(new_schedule)`, clear
  `_saved_normal` and `await self._async_save_state()`. Call
  `await self.async_refresh()` after releasing the lock.
- `async_set_display_power` (inside lock):
  - Require `self.data` else `HomeAssistantError`.
  - `on=False`: if `is_override_schedule(self.data.schedule)` return; PATCH
    `_override_schedule().as_payload()` (raise `HomeAssistantError` on
    `AnthiasError`); after success set `_saved_normal = self.data.schedule`
    and save state.
  - `on=True`: if not `is_override_schedule(self.data.schedule)` return;
    `normal = self._saved_normal or ScheduleState(enabled=False,
    on_time=self.data.schedule.on_time,
    off_time=self.data.schedule.off_time,
    days=self.data.schedule.days)`; PATCH `normal.as_payload()` (raise
    `HomeAssistantError` on `AnthiasError`); after success set
    `_saved_normal = None` and save state.
  - Call `await self.async_refresh()` after releasing the lock; preserve the
    lock serialization so polls cannot race mutations.

- [ ] **Step 5: Implement entity wiring in `custom_components/anthias/switch.py`**

Import `display_power_is_on` from `.coordinator` and set:

```python
@property
def is_on(self) -> bool:
    """Return whether the display is on according to the API state."""
    return display_power_is_on(
        self.coordinator.data.info, self.coordinator.data.schedule
    )
```

Leave schedule/time entities reading `coordinator.data.schedule` (now raw
device schedule). Update docstrings that still describe masking.

- [ ] **Step 6: Run full unit tests and lint**

Run:
`nix develop -c uv run pytest -q`
`nix develop -c uv run ruff check custom_components tests`
Expected: all unit tests pass (`1 skipped` live remains skipped), Ruff clean.

- [ ] **Step 7: Commit**

```bash
git add custom_components/anthias/coordinator.py custom_components/anthias/switch.py tests/test_coordinator.py tests/test_entities.py
git commit -m "feat: sync display power entities with actual device state"
```

---

### Task 3: Update documentation, live verification, and final checks

**Files:**
- Modify: `README.md`
- Modify: `tests/test_live.py`

**Interfaces:**
- Consumes: Task 2 entity behavior and coordinator state.
- Produces: user-facing documentation and live test matching actual behavior.

- [ ] **Step 1: Update `README.md` entity description**

Replace the display-power bullet with wording that states:

- Schedule entities always show the device's actual schedule, including the
  temporary 09:00–09:01 override while display power is off.
- Turning display power off visibly updates the schedule switch/times to the
  override; turning it on restores the saved normal schedule.
- Display power state comes from `info.display_power` when Anthias reports
  `True`/`False`, otherwise inferred from whether the schedule is the override.
- Editing schedule entities while display power is off applies the edit and
  exits forced-off mode.

- [ ] **Step 2: Update `tests/test_live.py` for visible entity changes**

In `test_live_anthias_integration`:

- Derive initial display power expectation:
  `expected_power = "off" if original == OVERRIDE_PAYLOAD else "on"` and assert
  the display-power entity state equals it.
- After turning display power off, assert device payload equals
  `OVERRIDE_PAYLOAD`, entity states are display power `off`, schedule `on`,
  on time `09:00:00`, off time `09:01:00`.
- After turning display power on, assert device payload equals `original`,
  entity states are display power `on`, and schedule/times equal the original
  entity states captured after setup.
- Add a live cycle: turn display power off, set on-time entity to a value
  different from `09:00` (e.g. `07:30` or `07:45`), assert device
  `display_power_on_time` equals that value and entity display power is `on`
  (override ended); then restore original schedule through the client and call
  `await entry.runtime_data.async_refresh()` before the remaining schedule
  switch/time checks.
- Keep `finally: await client.update_device_settings(original)` unchanged.

- [ ] **Step 3: Run full verification**

Run:
`nix develop -c uv run pytest -q`
`nix develop -c uv run ruff check custom_components tests`
Expected: unit tests pass, live skipped, Ruff clean.

Run live:
`ANTHIAS_LIVE_HOST=10.1.10.139 nix develop -c uv run pytest tests/test_live.py -q`
Expected: `1 passed`.

Verify device schedule restored:
`curl -ksS -m 10 https://10.1.10.139/api/v2/device_settings | jq '{display_power_schedule_enabled, display_power_on_time, display_power_off_time, display_power_days}'`
Expected original values (currently `false`, `09:00`, `09:01`, `0,1,2,3,4,5,6`).

- [ ] **Step 4: Commit**

```bash
git add README.md tests/test_live.py
git commit -m "docs: document display power entity sync and live-check it"
```
