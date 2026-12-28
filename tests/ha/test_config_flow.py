"""Exercise setup using Home Assistant's flow manager and real selectors."""

import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import SOURCE_RECONFIGURE, SOURCE_USER
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hoymiles_home import async_reload_entry
from custom_components.hoymiles_home.api import (
    HoymilesAuthError,
    HoymilesConnectionError,
)
from custom_components.hoymiles_home.cloud_logging import CloudDiagnosticError
from custom_components.hoymiles_home.config_flow import HoymilesHomeConfigFlow
from custom_components.hoymiles_home.const import DOMAIN

CREDENTIALS = {"username": "User@example.com", "password": "test-password"}


async def login(hass, credentials=CREDENTIALS):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["step_id"] == "user"
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], credentials
    )


async def test_selects_station_and_preserves_existing_entry_schema(hass, client):
    result = await login(hass)
    assert result["step_id"] == "select_station"
    selector = next(iter(result["data_schema"].schema.values()))
    assert selector.config["options"] == [
        {"value": "123", "label": "Home (123)"},
        {"value": "456", "label": "Home (456)"},
    ]
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"station_id": "456"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {**CREDENTIALS, "station_id": 456}
    assert result["result"].unique_id == "user@example.com_456"
    client.async_device_tree.assert_awaited_once_with(456)
    await hass.async_block_till_done()


async def test_allows_manual_id_in_dropdown(hass, client):
    result = await login(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"station_id": "789"}
    )
    assert result["data"]["station_id"] == 789
    client.async_device_tree.assert_awaited_once_with(789)
    await hass.async_block_till_done()


@pytest.mark.parametrize("discovery", [[], HoymilesConnectionError("Unavailable")])
async def test_discovery_fallback_keeps_working_manual_setup(hass, client, discovery):
    if isinstance(discovery, Exception):
        client.async_list_stations.side_effect = discovery
    else:
        client.async_list_stations.return_value = discovery
    result = await login(hass)
    assert result["step_id"] == "manual_station"
    assert result["errors"]["base"] in {"no_stations", "discovery_failed"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"station_id": 123}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    client.async_login.assert_awaited_once()
    await hass.async_block_till_done()


@pytest.mark.parametrize("station_id", ["not-an-id", "0", "-2", "1_2", "123.0"])
async def test_rejects_invalid_custom_ids_without_api_call(hass, client, station_id):
    result = await login(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"station_id": station_id}
    )
    assert result["step_id"] == "select_station"
    assert result["errors"] == {"station_id": "invalid_station_id"}
    client.async_device_tree.assert_not_awaited()


async def test_rejects_empty_device_tree_then_allows_retry(hass, client):
    client.async_device_tree.side_effect = [[], [{"id": 111}]]
    result = await login(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"station_id": "123"}
    )
    assert result["errors"] == {"base": "invalid_station"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"station_id": "456"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()


@pytest.mark.parametrize("username", ["user@example.com", "other@example.invalid"])
async def test_existing_manual_entry_is_not_duplicated(hass, client, username):
    MockConfigEntry(
        domain=DOMAIN,
        unique_id="user@example.com_123",
        data={**CREDENTIALS, "station_id": 123},
    ).add_to_hass(hass)
    result = await login(hass, {**CREDENTIALS, "username": username})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"station_id": "123"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1


async def test_concurrent_flows_reserve_same_station_across_accounts(hass, client):
    first = await login(hass)
    second = await login(hass, {**CREDENTIALS, "username": "other@example.invalid"})
    manager = hass.config_entries.flow
    finish = manager.async_finish_flow
    finishing, release = asyncio.Event(), asyncio.Event()

    async def hold_first_creation(flow, result):
        if (
            result["flow_id"] == first["flow_id"]
            and result["type"] is FlowResultType.CREATE_ENTRY
        ):
            finishing.set()
            await release.wait()
        return await finish(flow, result)

    with patch.object(manager, "async_finish_flow", side_effect=hold_first_creation):
        pending = asyncio.create_task(
            manager.async_configure(first["flow_id"], {"station_id": "123"})
        )
        try:
            await asyncio.wait_for(finishing.wait(), timeout=1)
            result = await manager.async_configure(
                second["flow_id"], {"station_id": "123"}
            )
            assert result["type"] is FlowResultType.ABORT
            assert result["reason"] == "already_in_progress"
        finally:
            release.set()
            created = await pending
    assert created["result"].unique_id == "user@example.com_123"
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1
    await hass.async_block_till_done()


@pytest.mark.parametrize(
    "error,reason",
    [
        (HoymilesAuthError("synthetic auth failure"), "invalid_auth"),
        (HoymilesConnectionError("synthetic network failure"), "cannot_connect"),
        (CloudDiagnosticError("account_action_required", "Synthetic"), "account_action_required"),
        (CloudDiagnosticError("home_app_required", "Synthetic"), "home_app_required"),
        (RuntimeError("synthetic unexpected failure"), "unknown"),
    ],
)
async def test_login_errors_allow_successful_retry(hass, client, error, reason):
    client.async_login.side_effect = [error, None]
    first = await login(hass)
    assert first["errors"] == {"base": reason}
    selection = await hass.config_entries.flow.async_configure(
        first["flow_id"], CREDENTIALS
    )
    created = await hass.config_entries.flow.async_configure(
        selection["flow_id"], {"station_id": "123"}
    )
    assert created["result"].unique_id == "user@example.com_123"
    await hass.async_block_till_done()


@pytest.mark.parametrize(
    "error,reason",
    [
        (HoymilesConnectionError("synthetic network failure"), "cannot_connect"),
        (RuntimeError("synthetic unexpected failure"), "unknown"),
    ],
)
async def test_station_validation_errors_allow_successful_retry(
    hass, client, error, reason
):
    client.async_device_tree.side_effect = [error, [{"id": 999, "type": 3}]]
    selection = await login(hass)
    failed = await hass.config_entries.flow.async_configure(
        selection["flow_id"], {"station_id": "123"}
    )
    assert failed["errors"] == {"base": reason}
    created = await hass.config_entries.flow.async_configure(
        failed["flow_id"], {"station_id": "123"}
    )
    assert created["result"].unique_id == "user@example.com_123"
    await hass.async_block_till_done()


@pytest.mark.parametrize("step", ["select_station", "manual_station"])
async def test_station_steps_without_client_return_to_login(step):
    flow = HoymilesHomeConfigFlow()
    assert (await getattr(flow, f"async_step_{step}")())["step_id"] == "user"


async def test_manual_form_can_be_redisplayed_and_rejects_non_id_types(client):
    flow = HoymilesHomeConfigFlow()
    flow._client = client
    form = await flow.async_step_manual_station()
    assert form["step_id"] == "manual_station"
    for raw_id in (True, 123.5, None):
        invalid = await flow.async_step_manual_station({"station_id": raw_id})
        assert invalid["errors"] == {"station_id": "invalid_station_id"}
    client.async_device_tree.assert_not_awaited()


@pytest.mark.parametrize("value", [True, 123.5, "1_23", "９９"])
async def test_manual_flow_does_not_coerce_non_ids_to_a_station(hass, client, value):
    client.async_list_stations.return_value = []
    form = await login(hass)
    invalid = await hass.config_entries.flow.async_configure(
        form["flow_id"], {"station_id": value}
    )
    assert invalid["errors"] == {"station_id": "invalid_station_id"}
    client.async_device_tree.assert_not_awaited()
    created = await hass.config_entries.flow.async_configure(
        form["flow_id"], {"station_id": "9007199254740993"}
    )
    assert created["result"].unique_id == "user@example.com_9007199254740993"
    client.async_device_tree.assert_awaited_once_with(9007199254740993)
    await hass.async_block_till_done()


async def test_authentication_failure_does_not_attempt_discovery(hass, client):
    client.async_login.side_effect = HoymilesAuthError("Rejected")
    result = await login(hass)
    assert result["step_id"] == "user"
    assert result["errors"] == {"base": "invalid_auth"}
    client.async_list_stations.assert_not_awaited()


async def test_auth_expiry_returns_to_login(hass, client):
    result = await login(hass)
    client.async_device_tree.side_effect = HoymilesAuthError("Expired")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"station_id": "123"}
    )
    assert result["step_id"] == "user"
    assert result["errors"] == {"base": "invalid_auth"}


async def test_discovery_auth_failure_requires_new_credentials(hass, client):
    client.async_list_stations.side_effect = HoymilesAuthError("Expired")
    result = await login(hass)
    assert result["step_id"] == "user"
    assert result["errors"] == {"base": "invalid_auth"}


@pytest.mark.parametrize("loaded", [False, True])
@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        ("credentials", "invalid_auth"),
        ("empty_tree", "invalid_station"),
        ("connection", "cannot_connect"),
    ],
)
async def test_reconfigure_validates_access_before_saving(
    hass, client, loaded, failure, reason
):
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="user@example.com_123",
        data={**CREDENTIALS, "station_id": 123},
        options={"history_interval": "5"},
    )
    entry.add_to_hass(hass)
    if loaded:
        entry.async_on_unload(entry.add_update_listener(async_reload_entry))
    if failure == "credentials":
        client.async_login.side_effect = [HoymilesAuthError("Rejected"), None]
    elif failure == "empty_tree":
        client.async_device_tree.side_effect = [[], [{"id": 111}]]
    else:
        client.async_device_tree.side_effect = [
            HoymilesConnectionError("Offline"),
            [{"id": 111}],
        ]

    flow = hass.config_entries.flow
    form = await flow.async_init(
        DOMAIN, context={"source": SOURCE_RECONFIGURE, "entry_id": entry.entry_id}
    )
    assert form["step_id"] == "reconfigure"
    fields = {field.schema: field for field in form["data_schema"].schema}
    assert set(fields) == {"username", "password", "client_profile"}
    assert fields["username"].default() == CREDENTIALS["username"]
    credentials = {
        "username": " new@example.com ",
        "password": "new-password",
        "client_profile": "installer",
    }

    with patch.object(
        hass.config_entries, "async_reload", new_callable=AsyncMock
    ) as reload:
        failed = await flow.async_configure(form["flow_id"], credentials)
        assert failed["errors"] == {"base": reason}
        assert entry.data == {**CREDENTIALS, "station_id": 123}
        reload.assert_not_awaited()

        updated = await flow.async_configure(form["flow_id"], credentials)
        assert updated["type"] is FlowResultType.ABORT
        assert updated["reason"] == "reconfigure_successful"
        await hass.async_block_till_done()
        reload.assert_awaited_once_with(entry.entry_id)

    assert entry.data == {**credentials, "username": "new@example.com", "station_id": 123}
    assert entry.unique_id == "user@example.com_123"
    assert entry.options == {"history_interval": "5"}
    assert hass.config_entries.async_entries(DOMAIN) == [entry]
    assert all(call.args == (123,) for call in client.async_device_tree.await_args_list)
    client.async_list_stations.assert_not_awaited()
