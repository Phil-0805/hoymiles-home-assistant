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
        assert coordinator._installer_tree_task is None
        deadline = coordinator._installer_tree_refresh_at

        if isinstance(response, Exception):
            api.async_device_tree.side_effect = response
        else:
            api.async_device_tree.return_value = response
        coordinator._installer_tree_refresh_at = datetime.now(UTC) - timedelta(seconds=1)
        coordinator.data = await coordinator._async_update_data()
        await coordinator._installer_tree_task
        assert coordinator.last_update_success
        assert coordinator._installer_tree_refresh_at >= deadline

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
    coordinator._installer_tree_refresh_at = datetime.now(UTC)
    await coordinator._async_update_data()
    try:
        await asyncio.wait_for(started.wait(), timeout=1)
    finally:
        await coordinator.async_shutdown()
    assert coordinator._installer_tree_task.cancelled()
    assert coordinator.inverters == [CURRENT]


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


@pytest.mark.parametrize("condition", ["unloading", "child", "different_entry", "detached"])
async def test_stale_cleanup_keeps_devices_outside_the_safe_removal_scope(
    hass, api, condition
):
    entry = account(hass, state=ConfigEntryState.LOADED)
    coordinator = entry.runtime_data = HoymilesHomeCoordinator(hass, api, 123)
    coordinator.device_tree = [CURRENT]
    coordinator.inverters = [CURRENT]
    registry = dr.async_get(hass)
    parent = registry.async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, "station_123")}
    )
    owner = account(hass).entry_id if condition == "different_entry" else entry.entry_id
    inverter = registry.async_get_or_create(
        config_entry_id=owner,
        identifiers={(DOMAIN, "inverter_5")},
        via_device_id=None if condition == "detached" else parent.id,
    )
    if condition == "unloading":
        async def change_state(station_id):
            coordinator.unloading = True
            return [CURRENT]

        api.async_device_tree.side_effect = change_state
    elif condition == "child":
        registry.async_get_or_create(
            config_entry_id=owner,
            identifiers={(DOMAIN, "child")},
            via_device_id=inverter.id,
        )
    try:
        assert not await async_remove_config_entry_device(hass, entry, inverter)
        if condition in {"detached", "different_entry"}:
            api.async_device_tree.assert_not_awaited()
    finally:
        await coordinator.async_shutdown()


@pytest.mark.parametrize("resolution", ["reload", "remove"])
async def test_explicit_home_app_requirement_creates_and_clears_repair(
    hass, api, entry_in_setup, resolution
):
    entry = entry_in_setup
    registry = ir.async_get(hass)
    issue_id = f"home_app_required_{entry.entry_id}"
    with (
        patch("custom_components.hoymiles_home.HoymilesHomeClient", return_value=api),
        patch.object(hass.config_entries, "async_forward_entry_setups", new=AsyncMock()),
    ):
        api.async_live.side_effect = CloudDiagnosticError("cloud_rejected", "Offline")
        with pytest.raises(ConfigEntryNotReady):
            await async_setup_entry(hass, entry)
        assert registry.async_get_issue(DOMAIN, issue_id) is None

        api.async_live.side_effect = CloudDiagnosticError("home_app_required", "Synthetic")
        with pytest.raises(ConfigEntryError) as error:
            await async_setup_entry(hass, entry)
        assert error.value.translation_key == "home_app_required"
        issue = registry.async_get_issue(DOMAIN, issue_id)
        assert issue.translation_key == "home_app_required" and not issue.data

        if resolution == "remove":
            await async_remove_entry(hass, entry)
        else:
            api.async_live.side_effect = None
            assert await async_setup_entry(hass, entry)
            await entry.runtime_data.async_shutdown()
        assert registry.async_get_issue(DOMAIN, issue_id) is None
