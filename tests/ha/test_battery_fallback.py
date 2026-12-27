"""Battery fallback survives the lifetime of Python exception variables."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.hoymiles_home.api import (
    HoymilesAuthError,
    HoymilesConnectionError,
    HoymilesHomeClient,
)
from custom_components.hoymiles_home.coordinator import HoymilesHomeCoordinator
from custom_components.hoymiles_home.const import BATTERY_SETTINGS_MAX_POLLS


def fallback_client():
    api = HoymilesHomeClient(MagicMock(), "test@example.com", "password")
    api.async_ensure_login = AsyncMock()
    api._async_work_mode_settings = AsyncMock(
        side_effect=HoymilesConnectionError("command 83 unsupported")
    )
    api._async_verify_battery_settings = AsyncMock(
        side_effect=lambda station_id, settings: settings
    )
    api.async_device_tree = AsyncMock(
        return_value=[
            {
                "type": 12,
                "sn": "TEST-BATTERY",
                "dtu_sn": "TEST-DTU",
            }
        ]
    )
    return api


async def test_station_fallback_returns_settings_after_work_mode_error():
    api = fallback_client()
    api._async_battery_settings_request = AsyncMock(return_value={"readable": True})
    result = await api.async_battery_settings(123)
    assert result["readable"] is True
    assert result["work_mode_request_error"] == "command 83 unsupported"
    api.async_device_tree.assert_not_awaited()


async def test_device_fallback_returns_settings_after_station_error():
    api = fallback_client()
    api._async_battery_settings_request = AsyncMock(
        side_effect=[
            HoymilesConnectionError("device list is empty"),
            {"readable": True},
        ]
    )
    result = await api.async_battery_settings(123)
    assert result["readable"] is True
    assert result["work_mode_request_error"] == "command 83 unsupported"
    assert api._async_battery_settings_request.await_args.args[1] == "device"


@pytest.mark.parametrize("has_target", [True, False])
async def test_exhausted_fallback_raises_connection_error_with_station_cause(
    has_target,
):
    api = fallback_client()
    station_error = HoymilesConnectionError("device list is empty")
    api._async_battery_settings_request = AsyncMock(
        side_effect=[
            station_error,
            HoymilesConnectionError("device unavailable"),
        ]
    )
    if not has_target:
        api.async_device_tree.return_value = []
    with pytest.raises(
        HoymilesConnectionError, match="command 83 unsupported"
    ) as caught:
        await api.async_battery_settings(123)
    assert caught.value.__cause__ is station_error


async def test_work_mode_success_needs_no_fallback():
    api = fallback_client()
    api._async_work_mode_settings = AsyncMock(return_value={"readable": True})
    api._async_battery_settings_request = AsyncMock()
    assert await api.async_battery_settings(123) == {"readable": True}
    api._async_battery_settings_request.assert_not_awaited()


async def test_auth_failure_is_not_treated_as_unsupported_work_mode():
    api = fallback_client()
    api._async_work_mode_settings.side_effect = HoymilesAuthError("login required")
    api._async_battery_settings_request = AsyncMock()
    with pytest.raises(HoymilesAuthError):
        await api.async_battery_settings(123)
    api._async_battery_settings_request.assert_not_awaited()


async def test_exhausted_fallback_is_handled_by_background_refresh(hass):
    api = fallback_client()
    api.async_device_tree.return_value = []
    api._async_battery_settings_request = AsyncMock(
        side_effect=HoymilesConnectionError("device list is empty")
    )
    coordinator = HoymilesHomeCoordinator(hass, api, 123)
    await coordinator._async_refresh_battery_settings()
    assert coordinator.battery_settings["readable"] is False
    assert "command 83 unsupported" in coordinator.battery_settings["error"]


def cloud_result(data):
    return {"status": 0, "data": data}


@pytest.mark.parametrize(
    "source", ["station_action_1013", "station_user_settings", "unverified_action_1013"]
)
async def test_legacy_read_uses_only_verified_reserve_values(source):
    api = HoymilesHomeClient(MagicMock(), "example@example.invalid", "synthetic")
    api.async_ensure_login = AsyncMock()
    api._async_work_mode_settings = AsyncMock(
        side_effect=HoymilesConnectionError("Command 83 unavailable")
    )
    api.async_device_tree = AsyncMock(
        return_value=[{"type": 12, "sn": "SYNTHETIC", "dtu_sn": "DEVICE"}]
    )
    snapshot = cloud_result(
        {"code": 0, "data": {"mode": 1, "data": {"k_1": {"reserve_soc": 22}}}}
    )
    station_addressing = source == "station_action_1013"
    if station_addressing:
        replies = [cloud_result(73), cloud_result({"code": 2}), snapshot]
        probes = [HoymilesConnectionError("Probe unavailable")] * 5
    else:
        replies = [
            cloud_result({"code": 1, "message": "device list is empty"}),
            snapshot,
        ]
        evidence = (
            {"k_1": {"reserve_soc": 35}} if source == "station_user_settings" else {}
        )
        probes = [cloud_result(evidence)] + [cloud_result({})] * 4
    api._json = AsyncMock(side_effect=[*replies, *probes])
    with patch("custom_components.hoymiles_home.api.asyncio.sleep", new=AsyncMock()):
        settings = await api.async_battery_settings(123)
    assert settings["readable"] is True
    assert settings["reserve_soc_source"] == source
    assert settings["request_method"] == ("station" if station_addressing else "device")
    expected = {
        "station_action_1013": 22,
        "station_user_settings": 35,
        "unverified_action_1013": None,
    }[source]
    assert settings["active_settings"].get("reserve_soc") == expected
    assert settings["mode_settings"][1].get("reserve_soc") == expected
    assert settings["writable"] is (expected is not None)
    if expected is None:
        assert settings["unverified_action_1013_reserve_soc"] == 22
    if station_addressing:
        api.async_device_tree.assert_not_awaited()
        assert [call.args[1] for call in api._json.await_args_list[1:3]] == [
            {"id": "73"}
        ] * 2
    else:
        api.async_device_tree.assert_awaited_once_with(123)
        assert api._json.await_args_list[1].args[1]["dev_sn"] == "SYNTHETIC"


@pytest.mark.parametrize(
    "status,count,match",
    [
        ([], 1, "invalid status"),
        ({"code": 2}, BATTERY_SETTINGS_MAX_POLLS, "timed out"),
    ],
)
async def test_legacy_read_stops_on_invalid_or_unfinished_status(status, count, match):
    api = fallback_client()
    api._json = AsyncMock(
        side_effect=[cloud_result("job"), *([cloud_result(status)] * count)]
    )
    with patch(
        "custom_components.hoymiles_home.api.asyncio.sleep", new=AsyncMock()
    ) as wait:
        with pytest.raises(HoymilesConnectionError, match=match):
            await api.async_battery_settings(123)
    assert wait.await_count == count
    assert api._json.await_count == count + 1
    api.async_device_tree.assert_not_awaited()
