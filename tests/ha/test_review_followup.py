"""Regression cases for control context, live scheduling and entity discovery."""

from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

from freezegun import freeze_time
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.update_coordinator import UpdateFailed
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hoymiles_home import async_unload_entry
from custom_components.hoymiles_home.api import HoymilesHomeClient, LiveDelay
from custom_components.hoymiles_home.battery import parse_work_mode_settings
from custom_components.hoymiles_home.binary_sensor import HoymilesConnectedSensor
from custom_components.hoymiles_home.const import DOMAIN
from custom_components.hoymiles_home.coordinator import HoymilesHomeCoordinator
from custom_components.hoymiles_home.device_settings import light_target
from custom_components.hoymiles_home.entity import station_device_info
from custom_components.hoymiles_home.errors import HoymilesConnectionError
from custom_components.hoymiles_home.sensor import (
    BATTERY_ENERGY_KEYS,
    STATION_SENSORS,
    HoymilesModuleSensor,
    HoymilesStationSensor,
    async_setup_entry,
)

SID = 123
CONTROLLER = {"type": 12, "sn": "ABCDEF000001", "sid": SID}
LIGHTING = {"ldb": 120, "sot": 300}
OUTPUT = {
    "action": 84,
    "phases": [],
    "values": {"total": 600},
    "limits": {"total": 800},
}
MODE = parse_work_mode_settings(
    {"code": 0, "data": {"mode": 2, "k_2": {"soc_l": 20, "soc_h": 90}}}
)


def client(profile="home"):
    api = HoymilesHomeClient(
        MagicMock(), "review@example.invalid", "synthetic", profile=profile
    )
    api.async_ensure_login = AsyncMock()
    return api


@pytest.mark.parametrize("feature", ["lighting", "output_power"])
@pytest.mark.parametrize(
    ("outcome", "reads", "sleeps"),
    [("confirmed", 3, 1), ("exhausted", 4, 2), ("permission_revoked", 2, 1)],
)
async def test_readback_retries_reads_only_and_rechecks_permission(
    hass, feature, outcome, reads, sleeps
):
    api = AsyncMock()
    coordinator = HoymilesHomeCoordinator(
        hass, api, SID, device_controls=True, battery_controls=True
    )
    coordinator.device_tree = [dict(CONTROLLER)]
    if feature == "lighting":
        manager = coordinator.device_settings
        read = api.async_light_display_settings
        write = api.async_write_light_display_settings
        initial = LIGHTING
        expected = {**LIGHTING, "ldb": 180}
        set_value = manager.async_set_lighting
        value = {"ldb": 180}
        api.async_heating_settings.return_value = {"enable": 0}
    else:
        manager = coordinator.output_settings
        read = api.async_output_power_settings
        write = api.async_write_output_power_settings
        initial = OUTPUT
        expected = {**OUTPUT, "values": {"total": 700}}
        set_value = manager.async_set_power
        value = 700

    read.return_value = initial
    assert await manager._async_refresh()
    api.reset_mock()
    read.side_effect = [
        initial,
        initial,
        expected if outcome == "confirmed" else initial,
        initial,
    ]

    async def wait(_seconds):
        if outcome == "permission_revoked":
            coordinator.device_controls = coordinator.battery_controls = False

    sleep = AsyncMock(side_effect=wait)
    try:
        with patch("custom_components.hoymiles_home.device_settings.asyncio.sleep", sleep):
            if outcome == "confirmed":
                await set_value(value)
            else:
                reason = "did not confirm" if outcome == "exhausted" else "disabled"
                with pytest.raises(HoymilesConnectionError, match=reason):
                    await set_value(value)
        write.assert_awaited_once()
        assert read.await_count == reads
        assert sleep.await_count == sleeps
        assert manager.available(feature) == (outcome == "confirmed")
    finally:
        await coordinator.async_shutdown()


@pytest.mark.parametrize(
    "feature", ["heating", "lighting", "cutoffs", "output", "mode", "legacy_mode"]
)
@pytest.mark.parametrize("change", ["unload", "permission", "station"])
async def test_preflight_guard_runs_after_account_budget(hass, feature, change):
    api = client()
    coordinator = HoymilesHomeCoordinator(
        hass, api, SID, device_controls=True, battery_controls=True
    )
    coordinator.device_tree = [dict(CONTROLLER)]
    device = coordinator.device_settings
    cutoffs = coordinator.cutoff_settings
    output = coordinator.output_settings
    api.async_heating_settings = AsyncMock(return_value={"enable": 0})
    api.async_light_display_settings = AsyncMock(return_value=LIGHTING)
    api.async_cutoff_settings = AsyncMock(return_value={"sl": 20, "sh": 90})
    api.async_output_power_settings = AsyncMock(return_value=OUTPUT)
    mode = {**MODE}
    if feature == "legacy_mode":
        mode["request_method"] = "station"
    api.async_battery_settings = AsyncMock(return_value=mode)
    coordinator.battery_settings = mode
    await device._async_refresh()
    await cutoffs._async_refresh()
    await output._async_refresh()
    operations = {
        "heating": (device.async_set_heating, (True,)),
        "lighting": (device.async_set_lighting, ({"ldb": 180},)),
        "cutoffs": (cutoffs.async_set_cutoff, ("sl", 25)),
        "output": (output.async_set_power, (700,)),
        "mode": (coordinator.async_set_battery_reserve_soc, (25,)),
        "legacy_mode": (coordinator.async_set_battery_reserve_soc, (25,)),
    }
    entered_budget = False

    @asynccontextmanager
    async def budget():
        nonlocal entered_budget
        entered_budget = True
        if change == "unload":
            await coordinator.async_shutdown()
        elif change == "permission":
            coordinator.device_controls = coordinator.battery_controls = False
        else:
            coordinator.station_id += 1
        yield

    api.runtime.request = budget
    operation, args = operations[feature]
    try:
        with pytest.raises(HoymilesConnectionError, match="disabled|target changed"):
            await operation(*args)
        assert entered_budget
        api._session.post.assert_not_called()
    finally:
        await coordinator.async_shutdown()


async def test_platform_unload_blocks_writes_and_failed_unload_restores_controls(
    hass, monkeypatch
):
    api = client()
    coordinator = HoymilesHomeCoordinator(hass, api, SID, device_controls=True)
    entry = MockConfigEntry(domain=DOMAIN, data={"station_id": SID})
    entry.add_to_hass(hass)
    entry.runtime_data = coordinator

    async def unload_platforms(*_):
        assert not coordinator.controls_active
        with pytest.raises(HoymilesConnectionError, match="disabled"):
            await coordinator.device_settings.async_set_heating(True)
        return False

    monkeypatch.setattr(
        type(hass.config_entries), "async_unload_platforms", unload_platforms
    )
    try:
        assert not await async_unload_entry(hass, entry)
        assert coordinator.controls_active
        api._session.post.assert_not_called()
    finally:
        await coordinator.async_shutdown()


@pytest.mark.parametrize("change", ["preflight", "readback"])
async def test_output_rejects_matching_value_from_changed_tree(hass, change):
    api = client()
    coordinator = HoymilesHomeCoordinator(hass, api, SID, battery_controls=True)
    coordinator.device_tree = [dict(CONTROLLER)]
    output = coordinator.output_settings
    output.target = output._target("output_power")
    output._store("output_power", OUTPUT)
    api.async_write_output_power_settings = AsyncMock()
    reads = 0

    async def read(_):
        nonlocal reads
        reads += 1
        if reads == (1 if change == "preflight" else 2):
            coordinator.device_tree[0]["sn"] = "ABCDEF000002"
            return {**OUTPUT, "values": {"total": 700}}
        return OUTPUT

    api.async_output_power_settings = AsyncMock(side_effect=read)
    try:
        with pytest.raises(HoymilesConnectionError, match="target changed"):
            await output.async_set_power(700)
        assert output.display_status() == "unavailable"
        expected_writes = 1 if change == "readback" else 0
        assert api.async_write_output_power_settings.await_count == expected_writes
    finally:
        await coordinator.async_shutdown()


async def test_failed_output_refresh_does_not_authorize_replacement_target(hass):
    api = client()
    coordinator = HoymilesHomeCoordinator(hass, api, SID, battery_controls=True)
    coordinator.device_tree = [dict(CONTROLLER)]
    output = coordinator.output_settings
    api.async_output_power_settings = AsyncMock(return_value=OUTPUT)
    try:
        assert await output._async_refresh()
        coordinator.device_tree[0]["sn"] = "ABCDEF000002"
        api.async_output_power_settings.side_effect = HoymilesConnectionError(
            "synthetic read failure"
        )
        assert not await output._async_refresh()
        api.async_output_power_settings.reset_mock()
        with pytest.raises(HoymilesConnectionError, match="target changed"):
            await output.async_set_power(700)
        api.async_output_power_settings.assert_not_awaited()
        api._session.post.assert_not_called()
    finally:
        await coordinator.async_shutdown()


@pytest.mark.parametrize("mobile", [False, True])
def test_device_target_accepts_only_one_address_on_valid_station_paths(mobile):
    address = {"dev_sn": CONTROLLER["sn"], "dtu_sn": "" if mobile else CONTROLLER["sn"]}
    tree = {"devices": [CONTROLLER]}
    assert light_target(tree, SID, mobile_addressing=mobile) == address
    for invalid in (
        {"devices": [CONTROLLER], "station_id": SID + 1},
        {"devices": [CONTROLLER], "station_id": str(SID)},
        {"unknown": [CONTROLLER]},
        [{**CONTROLLER, "sn": "000000000000"}],
        [CONTROLLER, {"type": 12, "sn": "invalid"}],
        [CONTROLLER, {**CONTROLLER, "station_id": SID + 1}],
        [CONTROLLER, {"type": "12"}],
        [CONTROLLER, {"children": "invalid"}],
    ):
        assert light_target(invalid, SID, mobile_addressing=mobile) is None


async def test_reserve_preflight_with_missing_upper_never_writes_even_with_tou(hass):
    api = client()
    partial = parse_work_mode_settings(
        {"code": 0, "data": {"mode": 2, "soc_l": 20, "k_3": {"mode": 1}}}
    )
    assert partial["active_settings"]["reserve_soc"] == 20
    assert partial["writable_modes"] == [8]
    api.async_battery_settings = AsyncMock(return_value=partial)
    coordinator = HoymilesHomeCoordinator(hass, api, SID, battery_controls=True)
    coordinator.battery_settings = MODE
    try:
        with pytest.raises(HoymilesConnectionError, match="Reserve SOC"):
            await coordinator.async_set_battery_reserve_soc(25)
        api._session.post.assert_not_called()
    finally:
        await coordinator.async_shutdown()


@pytest.mark.parametrize("profile", ["home", "installer", "enduser"])
@pytest.mark.parametrize("recovery", [False, True])
async def test_connected_without_measurements_can_recover(profile, recovery):
    api = client(profile)
    api._station_classifications[SID] = 5
    api._get_live_uri = AsyncMock(return_value="https://neapi.hoymiles.com/synthetic")
    block = "es" if profile == "enduser" else "power"
    empty = {"con": 1, block: None}
    good = {"con": 1, block: {"pp" if profile == "enduser" else "pv": 0}}
    api._json = AsyncMock(side_effect=[empty, good if recovery else empty])
    if recovery:
        assert (await api.async_live(SID))["power"]["pv"] == 0
    else:
        with pytest.raises(
            HoymilesConnectionError, match="measurements are not currently available"
        ):
            await api.async_live(SID)
    assert api._json.await_count == 2


@pytest.mark.parametrize(
    ("classification", "payload", "delay"),
    [
        (5, {"dly": 120_000}, 120_000),
        (5, {"con": 1, "es": None, "dly": 120_000}, 120_000),
        (5, {"con": 1, "es": {}, "dly": "120000"}, 120_000),
        (1, {"con": 1, "power": {}, "dly": 0}, 0),
    ],
)
async def test_enduser_sampleless_delay_keeps_the_live_uri(classification, payload, delay):
    api = client("enduser")
    api._station_classifications[SID] = classification
    uri = "https://neapi.hoymiles.com/synthetic"
    api._get_live_uri = AsyncMock(return_value=uri)
    api._json = AsyncMock(return_value=payload)

    assert await api.async_live(SID) == LiveDelay(delay)
    assert api._live_uri == uri
    api._get_live_uri.assert_awaited_once_with(SID)
    api._json.assert_awaited_once_with(uri, {"m": 0, "t": 1})


@pytest.mark.parametrize("delay", [-1, True, 1.5, "1e5", 2**63])
async def test_invalid_enduser_delay_uses_bounded_recovery(delay):
    api = client("enduser")
    api._station_classifications[SID] = 5
    api._get_live_uri = AsyncMock(return_value="https://neapi.hoymiles.com/synthetic")
    api._json = AsyncMock(
        side_effect=[{"dly": delay}, {"con": 1, "es": {"pp": 0}}]
    )

    assert (await api.async_live(SID))["power"]["pv"] == 0
    assert api._get_live_uri.await_count == 2
    assert api._json.await_count == 2


async def test_enduser_wait_allows_partial_setup_and_bounded_uri_recovery(hass):
    api = client("enduser")
    api._station_classifications[SID] = 5
    uri = "https://neapi.hoymiles.com/synthetic"
    renewed = uri + "-renewed"
    api._get_live_uri = AsyncMock(side_effect=[uri, renewed])
    api._json = AsyncMock(
        side_effect=[
            {"dly": 120_000},
            {"con": 1, "es": {}, "dly": 1000},
            {"con": 1, "es": {"pp": 0}},
        ]
    )
    api.async_validate_station = AsyncMock()
    api.async_station_realtime = AsyncMock(return_value={"today_eq": 42})
    with freeze_time("2026-12-18T08:00:00Z") as clock:
        coordinator = HoymilesHomeCoordinator(hass, api, SID, station_timezone=UTC)
        coordinator._start_background_reads = MagicMock()
        try:
            initial = await coordinator._async_update_data()
            assert initial["live"] == {}
            assert initial["live_available"] is False
            assert coordinator._live_unavailable_reason == "live_poll_delayed"
            assert coordinator.update_interval == timedelta(minutes=1)
            api.async_validate_station.assert_awaited_once_with(SID)

            clock.tick(timedelta(minutes=1))
            partial = await coordinator._async_update_data()
            assert partial["station"]["today_eq"] == 42
            assert partial["live_available"] is False
            assert api._json.await_count == 1
            assert api.async_station_realtime.await_count == 2
            assert coordinator._start_background_reads.call_count == 2

            clock.tick(timedelta(minutes=1))
            assert (await coordinator._async_update_data())["live_available"] is False
            assert coordinator.update_interval == timedelta(seconds=3)
            clock.tick(timedelta(seconds=2))
            assert (await coordinator._async_update_data())["live_available"] is False
            assert api._json.await_count == 2

            clock.tick(timedelta(seconds=1))
            recovered = await coordinator._async_update_data()
            assert recovered["live_available"] is True
            assert recovered["live"]["power"]["pv"] == 0
            assert coordinator._live_unavailable_reason is None
            assert api._json.await_count == 3
            assert api._get_live_uri.await_count == 2
            assert [call.args[0] for call in api._json.await_args_list] == [uri, uri, renewed]
            api.async_validate_station.assert_awaited_once_with(SID)
        finally:
            await coordinator.async_shutdown()


@pytest.mark.parametrize("measured_delay", [True, False])
@pytest.mark.parametrize("offline_at_next_poll", [True, False])
async def test_enduser_retains_display_through_the_reported_wait(
    hass, measured_delay, offline_at_next_poll
):
    api = client("enduser")
    api._station_classifications[SID] = 5
    uri = "https://neapi.hoymiles.com/synthetic"
    api._get_live_uri = AsyncMock(return_value=uri)
    sample = {
        "con": 1,
        "es": {"pp": 0, "bp": 1200, "lp": 1200, "gp": 0},
        "flow": [],
    }
    initial = (
        [{**sample, "dly": 87_000}]
        if measured_delay
        else [sample, {"dly": 84_000}]
    )
    final = {"con": 0} if offline_at_next_poll else sample
    api._json = AsyncMock(side_effect=[*initial, final])
    api.async_validate_station = AsyncMock()
    api.async_station_realtime = AsyncMock(return_value={"today_eq": 42})
    entry = MockConfigEntry(domain=DOMAIN, data={"station_id": SID})
    with freeze_time("2026-12-18T08:00:00Z") as clock:
        coordinator = HoymilesHomeCoordinator(hass, api, SID, station_timezone=UTC)
        coordinator._start_background_reads = MagicMock()
        description = next(item for item in STATION_SENSORS if item.key == "battery_power")
        sensor = HoymilesStationSensor(coordinator, entry, description)
        connection = HoymilesConnectedSensor(coordinator, entry)
        try:
            await coordinator.async_refresh()
            assert sensor.available and sensor.native_value == -1200
            if not measured_delay:
                clock.tick(timedelta(seconds=3))
                await coordinator.async_refresh()
            clock.tick(timedelta(seconds=60 if measured_delay else 57))
            await coordinator.async_refresh()
            assert coordinator.data["live_available"] is False
            assert sensor.available and sensor.native_value == -1200
            assert connection.available and connection.is_on
            assert sensor.extra_state_attributes["last_confirmed_at"] == (
                "2026-12-18T08:00:00+00:00"
            )
            assert coordinator.data["station"]["today_eq"] == 42
            assert coordinator.data["battery_energy"]["discharge_wh"] == 0
            assert coordinator.update_interval == timedelta(seconds=27)
            assert api._json.await_count == len(initial)

            clock.tick(timedelta(seconds=27))
            await coordinator.async_refresh()
            assert sensor.available is not offline_at_next_poll
            assert connection.available and connection.is_on is not offline_at_next_poll
            assert coordinator.data["live_last_confirmed_at"] is None
            assert coordinator.data["battery_energy"]["discharge_wh"] == 0
            assert api._json.await_count == len(initial) + 1
            api._get_live_uri.assert_awaited_once_with(SID)
        finally:
            await coordinator.async_shutdown()


async def test_repeated_waits_expire_the_original_enduser_sample(hass):
    api = client("enduser")
    sample = {"con": 1, "power": {"pv": 10, "bat": -1200, "load": 1200}, "soc": 35}
    api.async_live = AsyncMock(
        side_effect=[sample, *[LiveDelay(120_000)] * 3, sample]
    )
    api.async_validate_station = AsyncMock()
    api.async_station_realtime = AsyncMock(return_value={"today_eq": 42})
    entry = MockConfigEntry(domain=DOMAIN, data={"station_id": SID})
    with freeze_time("2026-12-18T08:00:00Z") as clock:
        coordinator = HoymilesHomeCoordinator(hass, api, SID, station_timezone=UTC)
        coordinator._start_background_reads = MagicMock()
        description = next(item for item in STATION_SENSORS if item.key == "battery_power")
        sensor = HoymilesStationSensor(coordinator, entry, description)
        try:
            await coordinator.async_refresh()
            for seconds in (3, 120, 120):
                clock.tick(timedelta(seconds=seconds))
                await coordinator.async_refresh()
                assert sensor.available and sensor.native_value == -1200
                assert sensor.extra_state_attributes["last_confirmed_at"] == (
                    "2026-12-18T08:00:00+00:00"
                )
            assert coordinator.update_interval == timedelta(seconds=57)
            clock.tick(timedelta(seconds=57))
            await coordinator.async_refresh()
            assert not sensor.available
            assert api.async_live.await_count == 4

            clock.tick(timedelta(seconds=63))
            await coordinator.async_refresh()
            assert sensor.available
            assert coordinator.data["live_last_confirmed_at"] is None
            assert coordinator.data["battery_energy"]["discharge_wh"] == 0
        finally:
            await coordinator.async_shutdown()


async def test_failed_enduser_station_validation_preserves_the_live_wait(hass):
    api = client("enduser")
    api.async_live = AsyncMock(return_value=LiveDelay(120_000))
    api.async_validate_station = AsyncMock(
        side_effect=[HoymilesConnectionError("synthetic validation failure"), None]
    )
    api.async_station_realtime = AsyncMock(return_value={"today_eq": 42})
    with freeze_time("2026-12-18T08:00:00Z") as clock:
        coordinator = HoymilesHomeCoordinator(hass, api, SID, station_timezone=UTC)
        try:
            with pytest.raises(UpdateFailed, match="synthetic validation failure"):
                await coordinator._async_update_data()
            api.async_station_realtime.assert_not_awaited()

            clock.tick(timedelta(minutes=1))
            partial = await coordinator._async_update_data()
            assert partial["station"]["today_eq"] == 42
            assert partial["live_available"] is False
            api.async_live.assert_awaited_once_with(SID)
            assert api.async_validate_station.await_count == 2
        finally:
            await coordinator.async_shutdown()


async def test_long_live_hint_keeps_totals_and_jobs_running(hass):
    api = client()
    first = {"con": 1, "power": {"pv": 10, "bat": 1200}, "dly": 86_400_000}
    second = {"con": 1, "power": {"pv": 20, "bat": 1200}}
    api.async_live = AsyncMock(side_effect=[first, second])
    api.async_station_realtime = AsyncMock(return_value={"today_eq": 42})
    api.async_validate_station = AsyncMock()
    with freeze_time("2026-12-18T08:00:00Z") as clock:
        coordinator = HoymilesHomeCoordinator(hass, api, SID, station_timezone=UTC)
        coordinator.device_tree = [dict(CONTROLLER)]
        coordinator._start_background_reads = MagicMock()
        try:
            assert (await coordinator._async_update_data())["live"] == first
            assert coordinator.update_interval == timedelta(minutes=1)
            clock.tick(timedelta(minutes=1))
            partial = await coordinator._async_update_data()
            assert partial["live_available"] is False
            assert partial["station"]["today_eq"] == 42
            assert partial["battery_energy"]["charge_wh"] == 0
            assert coordinator._live_unavailable_reason == "live_poll_delayed"
            api.async_live.assert_awaited_once()
            api.async_validate_station.assert_not_awaited()
            assert api.async_station_realtime.await_count == 2
            assert coordinator._start_background_reads.call_count == 2
            clock.tick(timedelta(hours=23, minutes=59))
            assert (await coordinator._async_update_data())["live"] == second
            assert coordinator.update_interval == timedelta(seconds=3)
        finally:
            await coordinator.async_shutdown()


@pytest.mark.parametrize("recovers", [False, True])
async def test_pv_only_capability_retry_is_delayed_and_bounded(hass, recovers):
    api = client()
    error = HoymilesConnectionError("synthetic transport failure")
    match = [{"sid": SID, "battery_capability": "pv_without_battery"}]
    api.async_list_stations = AsyncMock(
        side_effect=[error, error, match if recovers else error]
    )
    coordinator = HoymilesHomeCoordinator(hass, api, SID)
    coordinator.device_tree = [{"type": 3, "id": 42}]
    try:
        with freeze_time("2026-12-18T08:00:00Z") as clock:
            await coordinator._async_check_battery_capability()
            clock.tick(timedelta(seconds=59))
            await coordinator._async_check_battery_capability()
            api.async_list_stations.assert_awaited_once()
            clock.tick(timedelta(seconds=1))
            await coordinator._async_check_battery_capability()
            clock.tick(timedelta(minutes=3))
            await coordinator._async_check_battery_capability()
            clock.tick(timedelta(hours=24))
            await coordinator._async_check_battery_capability()
        assert api.async_list_stations.await_count == 3
        assert coordinator.battery_reads_applicable is not recovers
    finally:
        await coordinator.async_shutdown()


async def test_late_hmt_model_recovery_adds_only_missing_ports(hass):
    api = client()
    coordinator = HoymilesHomeCoordinator(hass, api, SID)
    unknown = {"id": 42, "type": 3, "_model_discovery": {"retryable": True}}
    coordinator.inverters = [unknown]
    entry = MockConfigEntry(domain=DOMAIN, data={"station_id": SID})
    entry.add_to_hass(hass)
    entry.runtime_data = coordinator
    entities = []
    try:
        await async_setup_entry(hass, entry, entities.extend)
        original = {
            item.unique_id for item in entities if isinstance(item, HoymilesModuleSensor)
        }
        assert len(original) == 12
        coordinator._model_retry_count = 1
        coordinator.data = {}
        api.async_enrich_inverters = AsyncMock(
            return_value=[{**unknown, "model_no": "HMT-2250-6T"}]
        )
        await coordinator._async_enrich_inverter_models()
        coordinator.async_update_listeners()
        module_ids = [
            item.unique_id for item in entities if isinstance(item, HoymilesModuleSensor)
        ]
        new = set(module_ids) - original
        assert len(module_ids) == 18
        assert len(set(module_ids)) == 18
        assert new == {
            f"{entry.entry_id}_42_pv{port}_{field}"
            for port in (5, 6)
            for field in ("power", "voltage", "current")
        }
    finally:
        await coordinator.async_shutdown()


async def test_installer_registers_inverter_identity_without_module_sensors(hass):
    coordinator = HoymilesHomeCoordinator(hass, client("installer"), SID)
    coordinator.inverters = [{"id": 42, "type": 3, "model_no": "HMS-800-2WB"}]
    entry = MockConfigEntry(domain=DOMAIN, data={"station_id": SID})
    entry.add_to_hass(hass)
    entry.runtime_data = coordinator
    registry = dr.async_get(hass)
    parent = registry.async_get_or_create(
        config_entry_id=entry.entry_id, **station_device_info(SID)
    )
    entities = []
    try:
        await async_setup_entry(hass, entry, entities.extend)
        assert not any(isinstance(item, HoymilesModuleSensor) for item in entities)
        device = next(
            item
            for item in dr.async_entries_for_config_entry(registry, entry.entry_id)
            if (DOMAIN, "inverter_42") in item.identifiers
        )
        assert device is not None and device.via_device_id == parent.id
        assert device.model == "HMS-800-2WB"
    finally:
        await coordinator.async_shutdown()


async def test_direction_change_pauses_daily_battery_energy_until_local_midnight(hass):
    with freeze_time("2026-12-18T20:00:00Z") as clock:
        coordinator = HoymilesHomeCoordinator(
            hass,
            client("enduser"),
            SID,
            station_timezone=UTC,
            reverse_enduser_battery_flow=True,
        )
        coordinator._energy_store.async_load = AsyncMock(
            return_value={
                **coordinator._energy_store_data(),
                "reverse_enduser_battery_flow": False,
                "enduser_battery_sampled": True,
                "charge_wh": 1200,
                "discharge_wh": 50,
                "consumption_wh": 2000,
            }
        )
        await coordinator.async_initialize()
        live = {"con": 1, "power": {"bat": -1200, "load": 1200}}
        cutoff = datetime.now(UTC) + timedelta(days=1)
        coordinator._next_energy_save = cutoff
        try:
            coordinator._update_battery_energy(live, datetime.now(UTC))
            clock.tick(timedelta(seconds=3))
            energy = coordinator._update_battery_energy(live, datetime.now(UTC))
            assert energy["consumption_wh"] == 2001
            assert energy["enduser_battery_sampled"] is False
            assert energy["charge_wh"] == energy["discharge_wh"] == 0
            coordinator.data = {"live": live, "battery_energy": energy}
            entry = MockConfigEntry(domain=DOMAIN, data={"station_id": SID})
            for description in STATION_SENSORS:
                if description.key in BATTERY_ENERGY_KEYS:
                    sensor = HoymilesStationSensor(coordinator, entry, description)
                    assert not sensor.available
            paused_store = coordinator._energy_store_data()
        finally:
            await coordinator.async_shutdown()

        restarted = HoymilesHomeCoordinator(
            hass,
            client("enduser"),
            SID,
            station_timezone=UTC,
            reverse_enduser_battery_flow=True,
        )
        restarted._energy_store.async_load = AsyncMock(return_value=paused_store)
        restarted._next_energy_save = cutoff
        try:
            await restarted.async_initialize()
            assert restarted._enduser_battery_direction_changed_today
            clock.tick(timedelta(hours=4))
            restarted._update_battery_energy(live, datetime.now(UTC))
            clock.tick(timedelta(seconds=3))
            energy = restarted._update_battery_energy(live, datetime.now(UTC))
            assert energy["enduser_battery_sampled"] is True
            assert energy["discharge_wh"] == 1
            assert not restarted._enduser_battery_direction_changed_today
        finally:
            await restarted.async_shutdown()
