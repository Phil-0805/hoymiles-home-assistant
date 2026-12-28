"""Verify the documented Enduser indicators read and its availability boundary."""

import asyncio
from datetime import UTC, datetime, timedelta
import json
from unittest.mock import AsyncMock, Mock
from zoneinfo import ZoneInfo

import pytest
from homeassistant.components.sensor import SensorDeviceClass
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hoymiles_home.cloud_logging import CloudDiagnosticError
from custom_components.hoymiles_home.const import (
    DOMAIN,
    ENDUSER_INVERTER_INDICATORS_URL,
)
from custom_components.hoymiles_home.coordinator import HoymilesHomeCoordinator
from custom_components.hoymiles_home.diagnostics import async_get_config_entry_diagnostics
from custom_components.hoymiles_home.enduser_inverter import (
    EnduserInverterStatusPoller,
    InverterTarget,
    inverter_target,
    parse_inverter_status,
)
from custom_components.hoymiles_home.errors import HoymilesConnectionError
from custom_components.hoymiles_home.sensor import (
    HoymilesEnduserOperatingStatusSensor,
    async_setup_entry,
)
from test_enduser_profile import ok, ready
from test_installer_profile import ready as installer_ready

SERIAL = "ABCDEF001234"
INVERTER = {"type": 6, "id": 5, "station_id": 123, "sn": SERIAL}


def indicators(label="On-grid Mode", *, stamp="2026-12-27T13:30:00+00:00"):
    return {
        "invalid": 0,
        "last_data_time": stamp,
        "list": [
            {"key": "inv_state", "fmt_val": label, "val": "42"},
            {"key": "veps_a", "val": "230"},
        ],
    }


@pytest.mark.parametrize(
    ("label", "state"),
    [
        (" On-grid Mode ", "on_grid"),
        ("Netzgebundener Modus", "on_grid"),
        ("Off-Grid Mode", "off_grid"),
        ("Bypass Mode", "bypass"),
        ("EPS active", None),
        (42, None),
        ("", None),
    ],
)
def test_only_literal_inverter_modes_are_mapped(label, state):
    status = parse_inverter_status(indicators(label), UTC)
    assert (status.mode if status else None) == state
    if status:
        assert status.timestamp == datetime(2026, 12, 27, 13, 30, tzinfo=UTC)


@pytest.mark.parametrize(
    "changes",
    [
        {"invalid": 1},
        {"invalid": False},
        {"last_data_time": "2026-12-27"},
        {"last_data_time": "2026-12-27 90:22:11"},
        {"last_data_time": "2026-10-25 02:15:00"},
        {"list": [{"key": "veps_a", "val": "230"}, {"key": "grid_state", "val": "0"}]},
        {"list": [{"key": "inv_state", "val": "Off-grid Mode"}] * 2},
        {"list": [{"key": "inv_state"}] * 257},
    ],
)
def test_invalid_ambiguous_or_expired_source_data_yields_no_status(changes):
    assert parse_inverter_status(
        {**indicators(), **changes}, ZoneInfo("Europe/Berlin")
    ) is None


def test_json_text_and_local_timestamp_are_normalized():
    sample = parse_inverter_status(
        json.dumps(indicators(stamp="2026-12-27 14:30:00")),
        ZoneInfo("Europe/Berlin"),
    )
    assert sample.timestamp == datetime(2026, 12, 27, 13, 30, tzinfo=UTC)
    assert not sample.is_fresh(sample.timestamp + timedelta(minutes=4))
    assert not sample.is_fresh(sample.timestamp - timedelta(minutes=1))
    assert parse_inverter_status(None, UTC) is None


@pytest.mark.parametrize(
    ("tree", "expected"),
    [
        ([INVERTER], InverterTarget(5, SERIAL)),
        ([{"type": 9, "id": 2, "children": [INVERTER]}], InverterTarget(5, SERIAL)),
        ([{**INVERTER, "extend_data": {"id": "41", "sn": SERIAL.lower()}}],
         InverterTarget(41, SERIAL)),
        ([INVERTER, {**INVERTER, "id": 6}], None),
        ([{**INVERTER, "type": 12}], None),
        ([INVERTER, {**INVERTER, "id": 6, "type": 12}], None),
        ([{**INVERTER, "sid": 999}], None),
        ([{**INVERTER, "sn": "unverified"}], None),
    ],
)
def test_only_one_valid_storage_inverter_can_be_addressed(tree, expected):
    assert inverter_target(tree, 123) == expected


async def test_exact_enduser_storage_request_and_route_boundary():
    api = ready(ok({"id": 123, "classify": 5}), ok([INVERTER]), ok(indicators()))
    target = inverter_target(await api.async_device_tree(123), 123)
    data = await api.async_enduser_inverter_status(123, target)
    assert data == indicators()
    request = api._session.post.call_args
    assert request.args == (ENDUSER_INVERTER_INDICATORS_URL,)
    assert request.kwargs["json"] == {
        "sid": 123, "type": 6, "inv_list": [{"id": 5, "sn": SERIAL, "type": 6}]
    }
    assert request.kwargs["allow_redirects"] is False
    assert api._cloud_stage(ENDUSER_INVERTER_INDICATORS_URL) == "enduser_inverter_status"
    assert api.runtime.request.call_count == 3

    installer = installer_ready()
    with pytest.raises(CloudDiagnosticError, match="requires S-Miles Enduser"):
        await installer.async_enduser_inverter_status(123, target)
    installer._session.post.assert_not_called()
    pv = ready(ok({"id": 123, "classify": 1}))
    with pytest.raises(CloudDiagnosticError, match="requires an Enduser storage plant"):
        await pv.async_enduser_inverter_status(123, target)
    assert pv._session.post.call_count == 1


@pytest.mark.parametrize("enabled", [False, True])
async def test_optional_status_defaults_to_no_requests_and_surfaces_only_safe_data(hass, enabled):
    now = datetime.now(UTC)
    result = indicators("Off-grid Mode", stamp=now.isoformat(timespec="seconds"))
    api = Mock(
        profile="enduser",
        supports_home_features=False,
        async_live=AsyncMock(return_value={"con": 1}),
        async_device_tree=AsyncMock(return_value=[INVERTER]),
        async_enduser_inverter_status=AsyncMock(return_value=result),
        async_station_realtime=AsyncMock(return_value={}),
    )
    coordinator = HoymilesHomeCoordinator(
        hass, api, 123, enduser_inverter_status=enabled
    )
    entry = MockConfigEntry(domain=DOMAIN, data={"station_id": 123})
    entry.runtime_data = coordinator
    entry.add_to_hass(hass)
    add = Mock()
    try:
        coordinator.data = await coordinator._async_update_data()
        await async_setup_entry(hass, entry, add)
        if not enabled:
            assert add.call_count == 1
            api.async_device_tree.assert_not_awaited()
            api.async_enduser_inverter_status.assert_not_awaited()
            return

        sensor = add.call_args.args[0][0]
        assert isinstance(sensor, HoymilesEnduserOperatingStatusSensor)
        assert sensor.device_class is SensorDeviceClass.ENUM
        poller = coordinator.enduser_inverter_status
        await poller._task
        assert sensor.available and sensor.native_value == "off_grid"
        assert "source_timestamp" in sensor.extra_state_attributes
        diagnostics = await async_get_config_entry_diagnostics(hass, entry)
        assert diagnostics["enduser_inverter_status"] == {
            "enabled": True, "status": "available", "operating_mode": "off_grid"
        }
        assert SERIAL not in json.dumps(diagnostics)
        poller.start(datetime.now(UTC))
        api.async_device_tree.assert_awaited_once()
        api.async_enduser_inverter_status.assert_awaited_once()

        api.async_enduser_inverter_status.side_effect = HoymilesConnectionError("private")
        poller.start(poller._next_read)
        await poller._task
        assert not sensor.available and sensor.native_value is None
        assert not sensor.extra_state_attributes and poller.outcome == "request_failed"
        api.async_device_tree.assert_awaited_once()
    finally:
        await coordinator.async_shutdown()


async def test_optional_status_cancels_pending_read_on_unload(hass):
    started = asyncio.Event()

    async def hold_tree(station_id):
        started.set()
        await asyncio.Future()

    api = Mock(async_device_tree=AsyncMock(side_effect=hold_tree))
    notify = Mock()
    poller = EnduserInverterStatusPoller(hass, api, 123, UTC, lambda: True, notify)
    poller.start(datetime.now(UTC))
    try:
        await asyncio.wait_for(started.wait(), timeout=1)
    finally:
        await poller.async_shutdown()
    assert poller.sample is None and poller._task.cancelled()
    notify.assert_not_called()
