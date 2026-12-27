"""Optional telemetry parsing, sample freshness and independent polling."""

import asyncio
import base64
from datetime import UTC, datetime
import gzip
import json
from pathlib import Path
import struct
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.util import dt as dt_util

from custom_components.hoymiles_home.api import (
    HoymilesHomeClient,
    HoymilesConnectionError,
)
from custom_components.hoymiles_home.coordinator import HoymilesHomeCoordinator
from custom_components.hoymiles_home.errors import (
    HoymilesAuthError,
    HoymilesRateLimitError,
    HoymilesTelemetryError,
)
from custom_components.hoymiles_home.module_data import decode_module_snapshot
from custom_components.hoymiles_home.module_polling import ModulePoller
from custom_components.hoymiles_home.sensor import (
    HoymilesInverterDetailSensor,
    async_setup_entry,
)
from custom_components.hoymiles_home.protobuf import ProtobufDecodeError
from zoneinfo import ZoneInfo

FIXTURE = json.loads(
    (Path(__file__).parents[1] / "fixtures/module_snapshot.json").read_text()
)
RAW = base64.b64decode(FIXTURE["raw_base64"])


@pytest.mark.parametrize("compressed", [False, True])
def test_same_fixture_used_for_independent_nodered_decoder(compressed):
    result = decode_module_snapshot(
        gzip.compress(RAW) if compressed else RAW, 123, "2026-10-29"
    )
    sample = result["inverters"][99]
    assert sample["time"] == "10:00"
    assert sample["temperature"] == 21
    assert sample["frequency"] == pytest.approx(49.99, abs=0.001)
    assert sample["voltage"] == 231


@pytest.mark.parametrize("station,date", [(124, "2026-10-29"), (123, "2026-10-28")])
def test_wrong_station_or_day_is_rejected(station, date):
    with pytest.raises(ProtobufDecodeError):
        decode_module_snapshot(RAW, station, date)


def test_corrupt_gzip_and_decompression_limit():
    with pytest.raises(ProtobufDecodeError):
        decode_module_snapshot(b"\x1f\x8bBAD", 123, "2026-10-29")
    with patch("custom_components.hoymiles_home.module_data.MAX_MODULE_BYTES", 30):
        with pytest.raises(ProtobufDecodeError):
            decode_module_snapshot(gzip.compress(b"x" * 10000), 123, "2026-10-29")


def small_field(tag, value):
    return bytes((tag, len(value))) + value


def snapshot_payload(*inverters):
    return (
        b"\x08\x7b"
        + small_field(0x12, b"2026-10-29")
        + b"".join(small_field(0x1A, record) for record in inverters)
    )


@pytest.mark.parametrize(
    "record,match",
    [
        (b"\x08\x00" + small_field(0x12, b""), "Invalid module map entry"),
        (
            b"\x08\x63" + small_field(0x12, small_field(0x32, b"invalid")),
            "Invalid module float data",
        ),
    ],
)
def test_snapshot_rejects_invalid_inverter_entries(record, match):
    with pytest.raises(ProtobufDecodeError, match=match):
        decode_module_snapshot(snapshot_payload(record), 123, "2026-10-29")


def test_snapshot_accepts_unpacked_float_and_omits_unusable_sample_times():
    unpacked = b"\x35" + struct.pack("<f", 24)
    payload = snapshot_payload(
        b"\x08\x63" + small_field(0x12, small_field(0x12, b"10:00") + unpacked),
        b"\x08\x64" + small_field(0x12, unpacked),
        b"\x08\x65" + small_field(0x12, small_field(0x12, b"25:00") + unpacked),
    )
    result = decode_module_snapshot(payload, 123, "2026-10-29")
    assert set(result["inverters"]) == {99}
    assert result["inverters"][99]["temperature"] == 24


async def test_optional_endpoint_is_read_only_and_scoped():
    api = HoymilesHomeClient(MagicMock(), "test@example.com", "secret")
    api.async_ensure_login = AsyncMock()
    api._async_binary_data = AsyncMock(return_value=RAW)
    result = await api.async_module_snapshot(123, "2026-10-29")
    assert result["inverters"][99]["temperature"] == 21
    api._async_binary_data.assert_awaited_once_with(
        "https://neapi.hoymiles.com/pvmc/api/0/module_data/dmdd_c",
        {"sid": 123, "date": "2026-10-29"},
    )


@pytest.mark.parametrize(
    "method,args",
    [
        ("async_module_values", (123, 99, 1, "2026-10-29")),
        ("async_module_snapshot", (123, "2026-10-29")),
        ("async_micro_details", (123, [99], "2026-10-29")),
    ],
)
async def test_chart_decode_failure_exposes_a_fixed_reason(method, args):
    api = HoymilesHomeClient(MagicMock(), "example@example.invalid", "synthetic")
    api.async_ensure_login = AsyncMock()
    api._async_binary_data = AsyncMock(return_value=b"\x00")
    with pytest.raises(HoymilesTelemetryError) as error:
        await getattr(api, method)(*args)
    assert error.value.reason == "invalid_protobuf"
    api._async_binary_data.assert_awaited_once()


@pytest.mark.parametrize("devices", [[True], [99, 99], [], [0]])
async def test_invalid_micro_chart_targets_never_call_api(devices):
    api = HoymilesHomeClient(MagicMock(), "example@example.invalid", "synthetic")
    api.async_ensure_login = AsyncMock()
    with pytest.raises(
        HoymilesConnectionError, match="Invalid microinverter chart target"
    ):
        await api.async_micro_details(123, devices, "2026-10-29")
    api.async_ensure_login.assert_not_awaited()
    api._session.post.assert_not_called()


@pytest.mark.parametrize(
    "error,expected",
    [
        (HoymilesAuthError("synthetic"), "authentication"),
        (HoymilesRateLimitError("synthetic", 120), "rate_limited"),
        (TimeoutError(), "timeout"),
    ],
)
async def test_module_batch_publishes_values_read_before_an_interruption(
    hass, freezer, error, expected
):
    freezer.move_to("2026-10-29 10:01:00+00:00")
    api = AsyncMock()
    api.async_module_values.side_effect = [
        {"MODULE_POWER": 42, "_sample_times": {"MODULE_POWER": "10:00"}},
        error,
    ]
    on_update = MagicMock()
    poller = ModulePoller(hass, api, 123, ZoneInfo("UTC"), False, on_update)
    try:
        inverters = [{"id": 99, "model_no": "HMS-800-2WB"}]
        await poller.start(inverters)
        assert poller.is_fresh(99, 1)
        assert poller.modules[99][1]["MODULE_POWER"] == 42
        assert poller.diagnostics(99, [1, 2])["pv_inputs"][1]["read_status"] == expected
        on_update.assert_called_once()
        if expected == "rate_limited":
            assert poller.start(inverters) is None
            assert api.async_module_values.await_count == 2
    finally:
        await poller.async_shutdown()


@pytest.mark.parametrize(
    "error,status",
    [
        (HoymilesAuthError("synthetic"), "authentication"),
        (HoymilesConnectionError("synthetic"), "connection"),
        (TimeoutError(), "timeout"),
    ],
)
async def test_optional_chart_failure_does_not_replace_already_read_details(
    hass, freezer, error, status
):
    freezer.move_to("2026-10-29 10:01:00+00:00")
    api = AsyncMock()
    api.async_module_snapshot.return_value = {
        "inverters": {99: {"temperature": 21, "time": "10:00"}}
    }
    api.async_micro_details.side_effect = error
    api.async_module_values.return_value = {}
    poller = ModulePoller(hass, api, 123, ZoneInfo("UTC"), True, MagicMock())
    try:
        await poller.start([{"id": 99, "model_no": "HMS-800-2WB"}])
        assert poller.detail_is_fresh(99)
        assert poller.details[99]["temperature"] == 21
        assert "frequency" not in poller.details[99]
        assert poller.diagnostics(99, [1])["detail_reads"]["micro_chart"] == status
    finally:
        await poller.async_shutdown()


async def test_slow_module_read_does_not_delay_live_refresh(hass):
    started, release = asyncio.Event(), asyncio.Event()
    api = AsyncMock()
    api.async_live.return_value = {"con": 1, "power": {"pv": 123}}
    api.async_station_realtime.return_value = {}

    async def slow(*args, **kwargs):
        started.set()
        await release.wait()
        return {
            "MODULE_POWER": 42,
            "_sample_times": {"MODULE_POWER": datetime.now(UTC).strftime("%H:%M")},
        }

    api.async_module_values.side_effect = slow
    coordinator = HoymilesHomeCoordinator(
        hass, api, 123, station_timezone=ZoneInfo("UTC")
    )
    coordinator.device_tree = [{"id": 99}]
    coordinator.inverters = [{"id": 99, "model_no": "HMS-800-2WB"}]
    with patch.object(coordinator, "_async_refresh_battery_settings", new=AsyncMock()):
        coordinator.data = await coordinator._async_update_data()
        await started.wait()
        second = await asyncio.wait_for(coordinator._async_update_data(), 0.5)
        assert second["live"]["power"]["pv"] == 123
        assert not release.is_set()
        release.set()
        await coordinator.module_polling.task
    assert coordinator.data["modules"][99][1]["MODULE_POWER"] == 42
    await coordinator.async_shutdown()


async def test_extra_endpoint_is_never_called_by_default(hass):
    api = AsyncMock()
    api.async_module_values.return_value = {}
    poller = ModulePoller(hass, api, 123, ZoneInfo("UTC"), False, MagicMock())
    await poller.start([{"id": 99, "model_no": "HMS-800-2WB"}])
    api.async_module_snapshot.assert_not_awaited()
    await poller.async_shutdown()


async def test_unsupported_extra_endpoint_keeps_regular_charts(hass):
    api = AsyncMock()
    api.async_module_snapshot.side_effect = HoymilesConnectionError("unavailable")
    api.async_micro_details.side_effect = HoymilesConnectionError("unavailable")
    api.async_module_values.return_value = {
        "MODULE_POWER": 42,
        "_sample_times": {"MODULE_POWER": datetime.now(UTC).strftime("%H:%M")},
    }
    poller = ModulePoller(hass, api, 123, ZoneInfo("UTC"), True, MagicMock())
    await poller.start([{"id": 99, "model_no": "HMS-800-2WB"}])
    assert poller.modules[99][1]["MODULE_POWER"] == 42
    assert poller.details_status == "unavailable"
    api.async_micro_details.assert_not_awaited()
    await poller.async_shutdown()


async def test_details_are_routed_only_to_known_inverter_and_expire(hass, freezer):
    freezer.move_to("2026-10-29 10:01:00+00:00")
    api = AsyncMock()
    api.async_module_values.return_value = {}
    api.async_module_snapshot.return_value = decode_module_snapshot(
        RAW, 123, "2026-10-29"
    )
    api.async_module_snapshot.return_value["inverters"][100] = {
        "time": "10:00",
        "temperature": 99,
    }
    coordinator = HoymilesHomeCoordinator(
        hass,
        api,
        123,
        inverter_details=True,
        station_timezone=await dt_util.async_get_time_zone("UTC"),
    )
    coordinator.inverters = [{"id": 99, "model_no": "HMS-800-2WB"}]
    coordinator.data = {"live": {"con": 1}}
    await coordinator.module_polling.start(coordinator.inverters)
    assert 100 not in coordinator.module_polling.details
    entities = []
    await async_setup_entry(
        hass,
        SimpleNamespace(
            entry_id="test", data={"station_id": 123}, runtime_data=coordinator,
            async_on_unload=MagicMock(),
        ),
        entities.extend,
    )
    extras = [
        entity for entity in entities if type(entity) is HoymilesInverterDetailSensor
    ]
    assert not any(
        entity.unique_id.endswith("_inverter_last_temperature") for entity in entities
    )
    assert len(extras) == 3
    assert (
        next(e for e in extras if e.unique_id.endswith("temperature")).native_value
        == 21
    )
    assert all(e.available for e in extras)
    freezer.move_to("2026-10-29 10:11:00+00:00")
    assert all(not e.available for e in extras)
    await coordinator.async_shutdown()


async def test_daily_energy_uses_station_timezone(hass):
    coordinator = HoymilesHomeCoordinator(
        hass,
        AsyncMock(),
        123,
        station_timezone=await dt_util.async_get_time_zone("Europe/Berlin"),
    )
    coordinator._energy_store.async_delay_save = MagicMock()
    coordinator._update_battery_energy({}, datetime(2026, 10, 29, 23, 30, tzinfo=UTC))
    assert coordinator._energy_date == "2026-10-30"


async def test_sparse_frequency_keeps_own_timestamp_until_expiry(hass, freezer):
    freezer.move_to("2026-10-29 10:01:00+00:00")
    api = AsyncMock()
    api.async_module_values.return_value = {}
    api.async_module_snapshot.return_value = {
        "inverters": {99: {"time": "10:00", "frequency": 50, "temperature": 20}}
    }
    poller = ModulePoller(hass, api, 123, ZoneInfo("UTC"), True, MagicMock())
    inverters = [{"id": 99, "model_no": "HMS-800-2WB"}]
    await poller._async_details(inverters, "2026-10-29")
    freezer.move_to("2026-10-29 10:06:00+00:00")
    api.async_module_snapshot.return_value = {
        "inverters": {99: {"time": "10:05", "frequency": None, "temperature": 21}}
    }
    await poller._async_details(inverters, "2026-10-29")
    assert poller.details[99]["frequency"] == 50
    assert poller.details[99]["frequency_sample_time"] == "2026-10-29T10:00:00+00:00"
    assert poller.detail_is_fresh(99, "frequency")
    assert poller.details[99]["temperature"] == 21
    freezer.move_to("2026-10-29 10:11:00+00:00")
    assert not poller.detail_is_fresh(99, "frequency")
    assert poller.detail_is_fresh(99, "temperature")
    api.async_module_snapshot.return_value = {"inverters": {}}
    await poller._async_details(inverters, "2026-10-29")
    assert not poller.detail_is_fresh(99, "frequency")
    assert poller.detail_is_fresh(99, "temperature")
    await poller.async_shutdown()
