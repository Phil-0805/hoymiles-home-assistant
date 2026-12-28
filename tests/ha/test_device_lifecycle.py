"""Verify optional topology reads, user-driven cleanup, and the profile repair."""

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, Mock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState, current_entry
from homeassistant.exceptions import ConfigEntryError, ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr, issue_registry as ir
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hoymiles_home import (
    async_remove_config_entry_device,
    async_remove_entry,
    async_setup_entry,
)
from custom_components.hoymiles_home.cloud_logging import CloudDiagnosticError
from custom_components.hoymiles_home.const import DOMAIN
from custom_components.hoymiles_home.coordinator import HoymilesHomeCoordinator
from custom_components.hoymiles_home.errors import HoymilesConnectionError
from custom_components.hoymiles_home.sensor import async_setup_entry as setup_sensor

CURRENT = {"id": 4, "type": 3, "station_id": 123}
STALE = {"id": 5, "type": 3, "station_id": 123}
HOME_INVERTER = {**CURRENT, "model": "HMS-800-2WB", "sn": "ABCDEF000004"}
HOME_ADDITION = {**STALE, "model": "HMT-2250-6T", "sn": "ABCDEF000005"}


def account(hass, profile="installer", state=ConfigEntryState.NOT_LOADED):
    entry = MockConfigEntry(
        domain=DOMAIN,
        state=state,
        data={
            "username": "synthetic@example.invalid",
            "password": "synthetic",
            "station_id": 123,
            "client_profile": profile,
        },
    )
    entry.add_to_hass(hass)
    return entry


@pytest.fixture
def api():
    return Mock(
        profile="installer",
        supports_home_features=False,
        async_live=AsyncMock(return_value={"con": 1}),
        async_battery_settings=AsyncMock(return_value={"readable": False}),
        async_station_realtime=AsyncMock(return_value={}),
        async_device_tree=AsyncMock(return_value=[CURRENT]),
    )


@pytest.fixture
def entry_in_setup(hass):
    entry = account(hass, state=ConfigEntryState.SETUP_IN_PROGRESS)
    token = current_entry.set(entry)
    try:
        yield entry
    finally:
        current_entry.reset(token)


@pytest.mark.parametrize("response", [[CURRENT, STALE], [], HoymilesConnectionError("Offline")])
async def test_installer_discovery_rechecks_without_reloading(hass, api, response):
    entry = account(hass)
    coordinator = entry.runtime_data = HoymilesHomeCoordinator(hass, api, 123)
    registry = dr.async_get(hass)
    parent = registry.async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, "station_123")}
    )
    try:
        coordinator.data = await coordinator._async_update_data()
        await setup_sensor(hass, entry, Mock())
        assert registry.async_get_device_by_identifier((DOMAIN, "inverter_4"), entry.entry_id)
        assert coordinator._device_tree_task is None
        deadline = coordinator._device_tree_refresh_at

        if isinstance(response, Exception):
            api.async_device_tree.side_effect = response
        else:
            api.async_device_tree.return_value = response
        coordinator._device_tree_refresh_at = datetime.now(UTC) - timedelta(seconds=1)
        coordinator.data = await coordinator._async_update_data()
        await coordinator._device_tree_task
        assert coordinator.last_update_success
        assert coordinator._device_tree_refresh_at >= deadline

        added = registry.async_get_device_by_identifier((DOMAIN, "inverter_5"), entry.entry_id)
        if response == [CURRENT, STALE]:
            assert added is not None and added.via_device_id == parent.id
        else:
            assert added is None and coordinator.device_tree == [CURRENT]
        await coordinator._async_update_data()
        assert api.async_device_tree.await_count == 2
    finally:
        await coordinator.async_shutdown()


async def test_installer_unload_cancels_pending_discovery(hass, api):
    started = asyncio.Event()

    async def hold_tree(station_id):
        started.set()
        await asyncio.Future()

    coordinator = HoymilesHomeCoordinator(hass, api, 123)
    coordinator.data = await coordinator._async_update_data()
    api.async_device_tree.side_effect = hold_tree
    coordinator._device_tree_refresh_at = datetime.now(UTC)
    await coordinator._async_update_data()
    try:
        await asyncio.wait_for(started.wait(), timeout=1)
    finally:
        await coordinator.async_shutdown()
    assert coordinator._device_tree_task.cancelled()
    assert coordinator.inverters == [CURRENT]


@pytest.mark.parametrize(
    "candidate",
    [
        [{"id": 1, "type": 2, "devices": [HOME_INVERTER, HOME_ADDITION]}],
        [HOME_ADDITION],
        [{**HOME_INVERTER, "sn": "ABCDEF111111"}, HOME_ADDITION],
        [HOME_INVERTER, {**HOME_ADDITION, "station_id": 456}],
        [HOME_INVERTER, HOME_ADDITION, HOME_ADDITION],
        [HOME_INVERTER, {**HOME_ADDITION, "sn": HOME_INVERTER["sn"].lower()}],
        [HOME_INVERTER, {**HOME_ADDITION, "sn": 123}],
        [HOME_INVERTER, HOME_ADDITION, {"id": 222, "type": 12}],
    ],
)
async def test_read_only_home_discovers_only_valid_additions(hass, api, candidate):
    api.profile = "home"
    api.supports_home_features = True
    initial = [{"id": 1, "type": 2, "devices": [HOME_INVERTER]}]
    api.async_device_tree.side_effect = [initial, candidate]
    api.async_enrich_inverters = AsyncMock(return_value=[HOME_INVERTER])
    entry = account(hass, profile="home")
    coordinator = entry.runtime_data = HoymilesHomeCoordinator(hass, api, 123)
    add_entities = Mock()
    try:
        with patch.object(coordinator.module_polling, "start"):
            coordinator.data = await coordinator._async_update_data()
            await setup_sensor(hass, entry, add_entities)
            add_entities.reset_mock()
            coordinator._device_tree_refresh_at = datetime.now(UTC)
            coordinator.data = await coordinator._async_update_data()
            await coordinator._device_tree_task

        if len(candidate) == 1 and candidate[0]["type"] == 2:
            assert coordinator.inverters == [HOME_INVERTER, HOME_ADDITION]
            assert coordinator.data["device_tree"] == candidate
            add_entities.assert_called_once()
            new_entities = add_entities.call_args.args[0]
            assert len(new_entities) == 6 * 3
            assert all(f"{entry.entry_id}_5_pv" in item.unique_id for item in new_entities)
        else:
            assert coordinator.device_tree == initial
            assert coordinator.inverters == [HOME_INVERTER]
            add_entities.assert_not_called()
        assert api.async_device_tree.await_count == 2
        api.async_enrich_inverters.assert_awaited_once()
    finally:
        await coordinator.async_shutdown()


@pytest.mark.parametrize("storage_changed", [False, True])
async def test_home_hybrid_discovery_requires_unchanged_storage(hass, api, storage_changed):
    api.profile = "home"
    api.supports_home_features = True
    storage = {"id": 9, "type": 12, "sn": "ABCDEF000009", "station_id": 123}
    initial = [HOME_INVERTER, storage]
    fresh_storage = {**storage, "sn": "ABCDEF000099"} if storage_changed else storage
    api.async_device_tree.side_effect = [initial, [HOME_INVERTER, fresh_storage, HOME_ADDITION]]
    api.async_enrich_inverters = AsyncMock(return_value=[HOME_INVERTER])
    coordinator = HoymilesHomeCoordinator(hass, api, 123, device_controls=True)
    try:
        coordinator.data = await coordinator._async_update_data()
        assert coordinator._device_tree_refresh_at is not None
        await coordinator._async_refresh_device_tree()
        assert coordinator.inverters == (
            [HOME_INVERTER] if storage_changed else [HOME_INVERTER, HOME_ADDITION]
        )
        assert not coordinator._is_standalone_hms()
    finally:
        await coordinator.async_shutdown()


@pytest.mark.parametrize("confirmed", [False, True])
async def test_home_replacement_requires_two_matching_reads(hass, api, confirmed):
    api.profile = "home"
    api.supports_home_features = True
    initial = [HOME_INVERTER]
    replacement = [HOME_ADDITION]
    api.async_device_tree.side_effect = [
        initial, replacement, replacement if confirmed else initial,
        [{**HOME_INVERTER, "sn": "ABCDEF111111"}, HOME_ADDITION],
        [HOME_INVERTER, HOME_ADDITION],
    ]
    api.async_enrich_inverters = AsyncMock(return_value=initial)
    entry = account(hass, profile="home")
    coordinator = entry.runtime_data = HoymilesHomeCoordinator(hass, api, 123)
    add_entities = Mock()
    try:
        coordinator.data = await coordinator._async_update_data()
        await setup_sensor(hass, entry, add_entities)
        original_sensors = add_entities.call_args.args[0]
        add_entities.reset_mock()

        await coordinator._async_refresh_device_tree()
        assert coordinator.inverters == initial
        add_entities.assert_not_called()
        await coordinator._async_refresh_device_tree()

        if not confirmed:
            assert coordinator.inverters == initial
            add_entities.assert_not_called()
            return

        assert coordinator.inverters == replacement
        assert coordinator.data["retired_inverter_ids"] == {4}
        assert all(not sensor.available for sensor in original_sensors)
        add_entities.assert_called_once()
        add_entities.reset_mock()

        # A returning numeric ID with a different serial must not take over HA entities.
        await coordinator._async_refresh_device_tree()
        assert coordinator.inverters == replacement
        add_entities.assert_not_called()

        await coordinator._async_refresh_device_tree()
        assert coordinator.inverters == [HOME_ADDITION, HOME_INVERTER]
        assert coordinator.data["retired_inverter_ids"] == set()
        add_entities.assert_called_once()
        assert [entity.unique_id for entity in add_entities.call_args.args[0]] == [
            entity.unique_id for entity in original_sensors
        ]
    finally:
        await coordinator.async_shutdown()


@pytest.mark.parametrize("same_gateway", [True, False])
async def test_read_only_home_discovers_first_inverter(hass, api, same_gateway):
    api.profile = "home"
    api.supports_home_features = True
    gateway = {"id": 1, "type": 2, "station_id": 123}
    initial = [gateway]
    updated = [{**gateway, "id": 1 if same_gateway else 2, "devices": [HOME_INVERTER]}]
    api.async_device_tree.side_effect = [initial, updated]
    entry = account(hass, profile="home")
    coordinator = entry.runtime_data = HoymilesHomeCoordinator(hass, api, 123)
    add_entities = Mock()
    try:
        with patch.object(coordinator.module_polling, "start"):
            coordinator.data = await coordinator._async_update_data()
            await setup_sensor(hass, entry, add_entities)
            assert coordinator.inverters == []
            assert coordinator._device_tree_refresh_at is not None
            add_entities.reset_mock()
            coordinator._device_tree_refresh_at = datetime.now(UTC) - timedelta(seconds=1)
            coordinator.data = await coordinator._async_update_data()
            await coordinator._device_tree_task
            await coordinator._async_update_data()

        assert api.async_device_tree.await_count == 2
        if same_gateway:
            assert coordinator.inverters == [HOME_INVERTER]
            assert coordinator.device_tree == updated
            add_entities.assert_called_once()
            sensors = add_entities.call_args.args[0]
            assert len(sensors) == 2 * 3
            assert all(f"{entry.entry_id}_4_pv" in item.unique_id for item in sensors)
        else:
            assert coordinator.inverters == []
            assert coordinator.device_tree == initial
            add_entities.assert_not_called()
    finally:
        await coordinator.async_shutdown()


async def test_home_last_inverter_disappears_with_confirmed_gateway(hass, api):
    api.profile = "home"
    api.supports_home_features = True
    entry = account(hass, profile="home", state=ConfigEntryState.LOADED)
    coordinator = entry.runtime_data = HoymilesHomeCoordinator(hass, api, 123)
    gateway = {"id": 1, "type": 2, "sn": "ABCDEF000001", "station_id": 123}
    coordinator.device_tree = [{**gateway, "devices": [HOME_INVERTER]}]
    coordinator.inverters = [HOME_INVERTER]
    registry = dr.async_get(hass)
    parent = registry.async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, "station_123")}
    )
    device = registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, "inverter_4")},
        via_device_id=parent.id,
    )
    api.async_device_tree.return_value = [gateway]
    try:
        await coordinator._async_refresh_device_tree()
        assert coordinator.inverters == [HOME_INVERTER]
        await coordinator._async_refresh_device_tree()
        assert coordinator.inverters == []
        assert await async_remove_config_entry_device(hass, entry, device)
    finally:
        await coordinator.async_shutdown()


@pytest.mark.parametrize("control", ["battery_controls", "device_controls", "sleep_controls"])
async def test_home_discovery_adds_pv_inverters_with_write_options(hass, api, control):
    api.profile = "home"
    api.supports_home_features = True
    api.async_device_tree.side_effect = [[HOME_INVERTER], [HOME_INVERTER, HOME_ADDITION]]
    api.async_enrich_inverters = AsyncMock(return_value=[HOME_INVERTER])
    coordinator = HoymilesHomeCoordinator(hass, api, 123, **{control: True})
    try:
        with patch.object(coordinator, "_start_background_reads") as start:
            coordinator.data = await coordinator._async_update_data()
        assert coordinator._device_tree_refresh_at is not None
        start.assert_called_once()
        assert coordinator._is_standalone_hms()
        await coordinator._async_refresh_device_tree()
        assert coordinator.inverters == [HOME_INVERTER, HOME_ADDITION]
        assert coordinator.data["device_tree"] == [HOME_INVERTER, HOME_ADDITION]
        assert not coordinator._is_standalone_hms()
        assert api.async_device_tree.await_count == 2
    finally:
        await coordinator.async_shutdown()


async def test_home_discovery_discards_a_response_after_permission_changes(hass, api):
    api.profile = "home"
    api.supports_home_features = True
    coordinator = HoymilesHomeCoordinator(hass, api, 123)
    coordinator.device_tree = [HOME_INVERTER]
    coordinator.inverters = [HOME_INVERTER]

    async def change_permissions(station_id):
        coordinator.battery_controls = True
        return [HOME_INVERTER, HOME_ADDITION]

    api.async_device_tree.side_effect = change_permissions
    try:
        await coordinator._async_refresh_device_tree()
        assert coordinator.device_tree == [HOME_INVERTER]
        assert coordinator.inverters == [HOME_INVERTER]
        api.async_device_tree.assert_awaited_once_with(123)
    finally:
        await coordinator.async_shutdown()


@pytest.mark.parametrize(
    "fresh",
    [
        [CURRENT],
        [CURRENT, STALE],
        [],
        [{"id": 4, "type": 3, "sid": 999}],
        [{"id": 4, "type": 3, "station_id": True}],
        HoymilesConnectionError("Offline"),
    ],
)
async def test_stale_inverter_needs_two_matching_station_trees(hass, api, fresh):
    entry = account(hass, state=ConfigEntryState.LOADED)
    coordinator = entry.runtime_data = HoymilesHomeCoordinator(hass, api, 123)
    coordinator.device_tree = [CURRENT]
    coordinator.inverters = [CURRENT]
    registry = dr.async_get(hass)
    parent = registry.async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, "station_123")}
    )
    stale = registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, "inverter_5")},
        via_device_id=parent.id,
    )
    active = registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, "inverter_4")},
        via_device_id=parent.id,
    )
    try:
        assert not await async_remove_config_entry_device(hass, entry, parent)
        assert not await async_remove_config_entry_device(hass, entry, active)
        api.async_device_tree.assert_not_awaited()
        if isinstance(fresh, Exception):
            api.async_device_tree.side_effect = fresh
        else:
            api.async_device_tree.return_value = fresh
        assert await async_remove_config_entry_device(hass, entry, stale) is (fresh == [CURRENT])
        api.async_device_tree.assert_awaited_once_with(123)
        assert registry.async_get(stale.id) is stale  # HA owns the actual deletion.
    finally:
        await coordinator.async_shutdown()


@pytest.mark.parametrize(
    "condition",
    [
        "unloading", "child", "different_entry", "detached", "foreign_station",
        "station_changed", "inverter_returned",
    ],
)
async def test_stale_cleanup_keeps_devices_outside_the_safe_removal_scope(
    hass, api, condition
):
    entry = account(hass, state=ConfigEntryState.LOADED)
    coordinator = entry.runtime_data = HoymilesHomeCoordinator(hass, api, 123)
    coordinator.device_tree = [CURRENT]
    coordinator.inverters = [CURRENT]
    registry = dr.async_get(hass)
    station_owner = account(hass) if condition == "foreign_station" else entry
    parent = registry.async_get_or_create(
        config_entry_id=station_owner.entry_id, identifiers={(DOMAIN, "station_123")}
    )
    owner = account(hass).entry_id if condition == "different_entry" else entry.entry_id
    inverter = registry.async_get_or_create(
        config_entry_id=owner,
        identifiers={(DOMAIN, "inverter_5")},
        via_device_id=None if condition == "detached" else parent.id,
    )
    async def change_state(station_id):
        if condition == "unloading":
            coordinator.unloading = True
        elif condition == "station_changed":
            registry.async_update_device(parent.id, new_identifiers={(DOMAIN, "station_456")})
        elif condition == "inverter_returned":
            coordinator.inverters = [CURRENT, STALE]
        return [CURRENT]

    api.async_device_tree.side_effect = change_state
    if condition == "child":
        registry.async_get_or_create(
            config_entry_id=owner,
            identifiers={(DOMAIN, "child")},
            via_device_id=inverter.id,
        )
    try:
        assert not await async_remove_config_entry_device(hass, entry, inverter)
        if condition in {"detached", "different_entry", "foreign_station"}:
            api.async_device_tree.assert_not_awaited()
        else:
            api.async_device_tree.assert_awaited_once_with(123)
    finally:
        await coordinator.async_shutdown()


@pytest.mark.parametrize("fresh_state", ["matching", "changed_controller", "changed_inverter"])
async def test_home_hybrid_stale_cleanup_requires_stable_neighbors(hass, api, fresh_state):
    api.profile = "home"
    api.supports_home_features = True
    entry = account(hass, profile="home", state=ConfigEntryState.LOADED)
    coordinator = entry.runtime_data = HoymilesHomeCoordinator(hass, api, 123)
    storage = {"id": 9, "type": 12, "sn": "ABCDEF000009", "station_id": 123}
    coordinator.device_tree = [HOME_INVERTER, storage]
    coordinator.inverters = [HOME_INVERTER]
    registry = dr.async_get(hass)
    parent = registry.async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, "station_123")}
    )
    device = registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, "inverter_5")},
        via_device_id=parent.id,
    )
    fresh = {
        "matching": [HOME_INVERTER, storage],
        "changed_controller": [HOME_INVERTER, {**storage, "sn": "ABCDEF000099"}],
        "changed_inverter": [{**HOME_INVERTER, "id": 6}, storage],
    }
    api.async_device_tree.return_value = fresh[fresh_state]
    try:
        permitted = await async_remove_config_entry_device(hass, entry, device)
        assert permitted is (fresh_state == "matching")
        api.async_device_tree.assert_awaited_once_with(123)
        assert registry.async_get(device.id) is device
    finally:
        await coordinator.async_shutdown()


@pytest.mark.parametrize("resolution", ["reload", "remove"])
@pytest.mark.parametrize("reason", ["home_app_required", "account_action_required"])
async def test_explicit_login_requirement_creates_and_clears_repair(
    hass, api, entry_in_setup, resolution, reason
):
    entry = entry_in_setup
    registry = ir.async_get(hass)
    issue_id = f"{reason}_{entry.entry_id}"
    with (
        patch("custom_components.hoymiles_home.HoymilesHomeClient", return_value=api),
        patch.object(hass.config_entries, "async_forward_entry_setups", new=AsyncMock()),
    ):
        api.async_live.side_effect = CloudDiagnosticError("cloud_rejected", "Offline")
        with pytest.raises(ConfigEntryNotReady):
            await async_setup_entry(hass, entry)
        assert registry.async_get_issue(DOMAIN, issue_id) is None

        api.async_live.side_effect = CloudDiagnosticError(reason, "Synthetic")
        with pytest.raises(ConfigEntryError) as error:
            await async_setup_entry(hass, entry)
        assert error.value.translation_key == reason
        issue = registry.async_get_issue(DOMAIN, issue_id)
        assert issue.translation_key == reason and not issue.data

        if resolution == "remove":
            await async_remove_entry(hass, entry)
        else:
            api.async_live.side_effect = None
            assert await async_setup_entry(hass, entry)
            await entry.runtime_data.async_shutdown()
        assert registry.async_get_issue(DOMAIN, issue_id) is None
