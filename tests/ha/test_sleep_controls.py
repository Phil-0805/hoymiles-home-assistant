"""Sleep/wake uses the evidenced command transport and never retries writes."""

import asyncio
from contextlib import asynccontextmanager
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.exceptions import HomeAssistantError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hoymiles_home.api import HoymilesHomeClient
from custom_components.hoymiles_home.button import (
    HoymilesBatterySleepButton,
    async_setup_entry,
)
from custom_components.hoymiles_home.coordinator import HoymilesHomeCoordinator
from custom_components.hoymiles_home.const import (
    DOMAIN,
    STATION_COMMAND_URL,
    STATION_COMMAND_STATUS_URL,
)
from custom_components.hoymiles_home.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.hoymiles_home.errors import (
    HoymilesConnectionError,
    HoymilesAuthError,
    HoymilesRateLimitError,
)
from custom_components.hoymiles_home.sleep_controls import sleep_target

SERIAL = "ABCDEF000001"
TREE = [
    {
        "type": 12,
        "sn": SERIAL,
        "dtu_sn": "ABCDEF000002",
        "children": [{"type": 10, "sn": "ABCDEF000003"}],
    }
]
ENTRY = SimpleNamespace(entry_id="entry", data={"station_id": 123})


@pytest.fixture
async def controls(hass):
    api = AsyncMock()
    api.async_device_tree.return_value = deepcopy(TREE)
    c = HoymilesHomeCoordinator(hass, api, 123, sleep_controls=True)
    c.device_tree = deepcopy(TREE)
    yield c, api
    await c.async_shutdown()


@pytest.mark.parametrize(
    "tree",
    [
        [],
        None,
        {},
        [TREE[0], TREE[0]],
        [{"type": 3, "sn": SERIAL}],
        [{"type": "12", "sn": SERIAL}],
        [{"type": 12, "sn": "000000000000"}],
        [{"type": 12, "sn": "FFFFFFFFFFFF"}],
        [{"type": 12, "sn": "bad/address"}],
        [{"type": 12}],
        [TREE[0], {"type": 12}],
        [TREE[0], {"type": "12", "sn": "ABCDEF000004"}],
        [{**TREE[0], "sid": 456}],
        [{**TREE[0], "sid": True}],
        [{**TREE[0], "children": {}}],
        [{**TREE[0], "station_id": 456}],
        [TREE[0], {"type": "012", "sn": "ABCDEF000004"}],
    ],
)
def test_ambiguous_invalid_or_foreign_targets_are_not_selected(tree):
    assert sleep_target(tree, 123) is None


def test_controller_selected_without_addressing_the_extension_or_using_dtu():
    assert sleep_target(TREE, 123) == SERIAL
    assert sleep_target([{"type": 1, "children": TREE}], 123) == SERIAL
    assert sleep_target([{**TREE[0], "dtu_sn": None}], 123) == SERIAL
    assert sleep_target(TREE, True) is None


def test_null_leaf_children_are_absent_topology_not_another_controller():
    tree = deepcopy(TREE)
    tree[0]["children"][0]["children"] = None
    assert sleep_target(tree, 123) == SERIAL
    assert (
        sleep_target([{**TREE[0], "children": None, "station_id": 123}], 123) == SERIAL
    )


async def test_home_devices_tree_enables_buttons_and_confirms_same_controller(controls):
    c, api = controls
    c.device_tree = [
        {
            "type": 1,
            "devices": [
                {
                    "type": 12,
                    "sn": SERIAL,
                    "devices": [{"type": 10, "sn": "ABCDEF000003"}],
                },
            ],
        }
    ]
    api.async_device_tree.return_value = deepcopy(c.device_tree)
    wake = HoymilesBatterySleepButton(c, ENTRY, sleep=False)
    sleep = HoymilesBatterySleepButton(c, ENTRY, sleep=True)
    assert wake.available and sleep.available
    api.async_device_tree.assert_not_awaited()
    await wake.async_press()
    api.async_device_tree.assert_awaited_once_with(123)
    assert api.async_battery_sleep_command.await_args.args == (SERIAL, False)


@pytest.mark.parametrize(
    ("tree", "reason"),
    [
        ([], "empty_tree"),
        ([{"type": 1, "metadata": TREE}], "no_controller"),
        ([{"type": 1, "children": TREE, "devices": TREE}], "multiple_controllers"),
        (
            [
                {
                    "type": 1,
                    "children": TREE,
                    "devices": [{"type": 12, "sn": "ABCDEF000004"}],
                }
            ],
            "multiple_controllers",
        ),
        ([{"type": 1, "children": TREE, "devices": {"sn": SERIAL}}], "invalid_tree"),
        ([{"type": 1, "devices": [{**TREE[0], "sid": 456}]}], "station_mismatch"),
        ([{"type": 1, "devices": [{**TREE[0], "type": "12"}]}], "invalid_device_type"),
        (
            [{"type": 1, "devices": [{**TREE[0], "sn": "bad/address"}]}],
            "invalid_controller_address",
        ),
    ],
)
async def test_sleep_diagnostics_explain_unavailable_without_addresses(
    controls, hass, tree, reason
):
    c, api = controls
    c.device_tree = tree
    diagnostics = await async_get_config_entry_diagnostics(
        hass, SimpleNamespace(runtime_data=c)
    )
    assert diagnostics["battery_sleep"] == {"status": reason}
    assert SERIAL not in str(diagnostics)
    assert not HoymilesBatterySleepButton(c, ENTRY, sleep=False).available
    with pytest.raises(HoymilesConnectionError):
        await c.battery_sleep.async_command(False)
    api.async_device_tree.assert_not_awaited()
    api.async_battery_sleep_command.assert_not_awaited()


@pytest.mark.parametrize("sleep,action", [(True, 86), (False, 85)])
async def test_exact_app_transport_and_status_confirmation(sleep, action):
    api = HoymilesHomeClient(MagicMock(), "synthetic", "synthetic")
    api.async_ensure_login = AsyncMock()
    api._json = AsyncMock(
        side_effect=[
            {"status": 0, "data": "job"},
            {"status": 0, "data": '{"code":"2"}'},
            {"status": 0, "data": {"code": 0}},
        ]
    )
    guard = MagicMock()
    with patch(
        "custom_components.hoymiles_home.api.asyncio.sleep", new=AsyncMock()
    ) as delay:
        await api.async_battery_sleep_command(SERIAL, sleep, guard=guard)
    calls = api._json.await_args_list
    assert calls[0].args == (
        STATION_COMMAND_URL,
        {"action": action, "dev_sn": SERIAL, "dtu_sn": SERIAL},
    )
    assert all(c.args == (STATION_COMMAND_STATUS_URL, {"id": "job"}) for c in calls[1:])
    assert all(c.kwargs == {"guard": guard} for c in calls)
    assert all(c.args == (1,) for c in delay.await_args_list)
    guard.assert_called()


@pytest.mark.parametrize(
    "status",
    [
        None,
        [],
        {},
        {"code": True},
        {"code": 0.0},
        {"code": 1},
        {"code": 3},
        {"code": 4},
        {"code": 5},
    ],
)
async def test_missing_invalid_or_failed_confirmation_never_resends(status):
    api = HoymilesHomeClient(MagicMock(), "synthetic", "synthetic")
    api.async_ensure_login = AsyncMock()
    api._json = AsyncMock(
        side_effect=[{"status": 0, "data": "job"}, {"status": 0, "data": status}]
    )
    with patch("custom_components.hoymiles_home.api.asyncio.sleep", new=AsyncMock()):
        with pytest.raises(HoymilesConnectionError):
            await api.async_battery_sleep_command(SERIAL, True, guard=lambda: None)
    assert api._json.await_count == 2


@pytest.mark.parametrize(
    "job", [None, True, False, 0, -1, "", " ", "job\n", "jo\nb", "x" * 257, {}, []]
)
async def test_bad_job_ids_stop_without_polling(job):
    api = HoymilesHomeClient(MagicMock(), "synthetic", "synthetic")
    api.async_ensure_login = AsyncMock()
    api._json = AsyncMock(return_value={"status": 0, "data": job})
    with pytest.raises(HoymilesConnectionError):
        await api.async_battery_sleep_command(SERIAL, True, guard=lambda: None)
    assert api._json.await_count == 1


async def test_executing_poll_cap_is_ten_without_another_command():
    api = HoymilesHomeClient(MagicMock(), "synthetic", "synthetic")
    api.async_ensure_login = AsyncMock()
    api._json = AsyncMock(
        side_effect=[{"status": 0, "data": "job"}]
        + [{"status": 0, "data": {"code": 2}}] * 10
    )
    with patch(
        "custom_components.hoymiles_home.api.asyncio.sleep", new=AsyncMock()
    ) as delay:
        with pytest.raises(HoymilesConnectionError, match="timed out"):
            await api.async_battery_sleep_command(SERIAL, True, guard=lambda: None)
    assert api._json.await_count == 11
    assert delay.await_count == 10
    assert sum(c.args[0] == STATION_COMMAND_URL for c in api._json.await_args_list) == 1


@pytest.mark.parametrize("profile", ["installer", "enduser"])
async def test_readonly_profiles_cannot_send_commands(profile):
    api = HoymilesHomeClient(MagicMock(), "synthetic", "synthetic", profile=profile)
    api.async_ensure_login = AsyncMock()
    api._json = AsyncMock()
    with pytest.raises(HoymilesConnectionError):
        await api.async_battery_sleep_command(SERIAL, True, guard=lambda: None)
    api.async_ensure_login.assert_not_awaited()
    api._json.assert_not_awaited()


async def test_fresh_target_read_and_command_only_on_explicit_press(controls):
    c, api = controls
    assert c.battery_sleep.available
    api.async_device_tree.assert_not_awaited()
    c.last_update_success = False
    button = HoymilesBatterySleepButton(c, ENTRY, sleep=False)
    assert button.available  # Missing live does not prevent wake.
    await button.async_press()
    api.async_device_tree.assert_awaited_once_with(123)
    api.async_battery_sleep_command.assert_awaited_once()
    assert api.async_battery_sleep_command.call_args.args == (SERIAL, False)
    assert not c.battery_controls and not c.device_controls


@pytest.mark.parametrize(
    "change",
    [
        "permission",
        "station",
        "tree",
        "unload",
        "fresh_other",
        "fresh_missing",
        "fresh_duplicate",
    ],
)
async def test_changes_during_fresh_read_prevent_any_command(controls, change):
    c, api = controls

    async def read(_):
        if change == "permission":
            c.sleep_controls = False
        elif change == "station":
            c.station_id = 456
        elif change == "tree":
            c.device_tree = []
        elif change == "unload":
            c._stopped = True
        elif change == "fresh_other":
            return [{**TREE[0], "sn": "ABCDEF000004"}]
        elif change == "fresh_missing":
            return []
        elif change == "fresh_duplicate":
            return TREE * 2
        return TREE

    api.async_device_tree.side_effect = read
    with pytest.raises(HoymilesConnectionError):
        await c.battery_sleep.async_command(True)
    api.async_battery_sleep_command.assert_not_awaited()


async def test_guard_rechecks_permission_after_login():
    api = HoymilesHomeClient(MagicMock(), "synthetic", "synthetic")
    allowed = True

    def guard():
        if not allowed:
            raise HoymilesConnectionError("Permission changed")

    async def login():
        nonlocal allowed
        allowed = False

    api.async_ensure_login = login
    api._json = AsyncMock()
    with pytest.raises(HoymilesConnectionError):
        await api.async_battery_sleep_command(SERIAL, True, guard=guard)
    api._json.assert_not_awaited()


async def test_transport_guard_runs_after_account_budget_wait():
    api = HoymilesHomeClient(MagicMock(), "synthetic", "synthetic")
    allowed = True

    @asynccontextmanager
    async def budget():
        nonlocal allowed
        allowed = False
        yield

    def guard():
        if not allowed:
            raise HoymilesConnectionError("Permission changed")

    api.runtime.request = budget
    with pytest.raises(HoymilesConnectionError):
        await api._json(STATION_COMMAND_URL, {}, guard=guard)
    api._session.post.assert_not_called()


async def test_unload_cancels_running_command_and_queued_button(controls):
    c, api = controls
    started = asyncio.Event()

    async def read(_):
        started.set()
        await asyncio.Event().wait()

    api.async_device_tree.side_effect = read
    first = asyncio.create_task(c.battery_sleep.async_command(True))
    await started.wait()
    second = asyncio.create_task(c.battery_sleep.async_command(False))
    await asyncio.sleep(0)
    await c.async_shutdown()
    assert first.cancelled() and second.cancelled()
    api.async_battery_sleep_command.assert_not_awaited()


async def test_queued_command_rechecks_context(controls):
    c, api = controls
    async with c.battery_sleep.lock:
        task = asyncio.create_task(c.battery_sleep.async_command(True))
        await asyncio.sleep(0)
        c.sleep_controls = False
    with pytest.raises(HoymilesConnectionError):
        await task
    api.async_device_tree.assert_not_awaited()
    api.async_battery_sleep_command.assert_not_awaited()


@pytest.mark.parametrize(
    "error",
    [
        HoymilesConnectionError("synthetic"),
        HoymilesAuthError("synthetic"),
        HoymilesRateLimitError("synthetic"),
        TimeoutError(),
    ],
)
async def test_failure_is_not_success_or_an_automatic_retry(controls, error):
    c, api = controls
    api.async_battery_sleep_command.side_effect = error
    with pytest.raises(HomeAssistantError) as caught:
        await HoymilesBatterySleepButton(c, ENTRY, sleep=True).async_press()
    assert caught.value.translation_key == "battery_sleep_command_failed"
    assert api.async_battery_sleep_command.await_count == 1
    assert not c.battery_sleep.tasks


async def test_buttons_only_created_with_dedicated_permission(hass):
    api = AsyncMock()
    c = HoymilesHomeCoordinator(
        hass, api, 123, battery_controls=True, device_controls=True
    )
    c.device_tree = deepcopy(TREE)
    entry = SimpleNamespace(**vars(ENTRY), runtime_data=c)
    entities = []
    await async_setup_entry(hass, entry, entities.extend)
    assert not any(isinstance(e, HoymilesBatterySleepButton) for e in entities)
    c.sleep_controls = True
    entities = []
    await async_setup_entry(hass, entry, entities.extend)
    buttons = [e for e in entities if isinstance(e, HoymilesBatterySleepButton)]
    assert {e.unique_id for e in buttons} == {
        "entry_battery_sleep",
        "entry_battery_wake",
    }
    await c.async_shutdown()


async def test_options_permission_defaults_off_and_is_saved(hass):
    entry = MockConfigEntry(domain=DOMAIN, data={"station_id": 123})
    entry.add_to_hass(hass)
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    schema = flow["data_schema"].schema
    key = next(k for k in schema if k.schema == "sleep_controls")
    assert key.default() is False
    result = await hass.config_entries.options.async_configure(
        flow["flow_id"], user_input={"sleep_controls": True}
    )
    assert result["data"]["sleep_controls"] is True


def test_fixed_command_stages_do_not_include_addresses():
    api = HoymilesHomeClient(MagicMock(), "synthetic", "synthetic")
    assert (
        api._cloud_stage(STATION_COMMAND_URL, {"dev_sn": SERIAL})
        == "battery_sleep_command"
    )
    assert (
        api._cloud_stage(STATION_COMMAND_STATUS_URL, {"id": SERIAL})
        == "station_command_status"
    )


async def test_two_explicit_buttons_are_serialized_with_separate_fresh_reads(controls):
    c, api = controls
    started, release = asyncio.Event(), asyncio.Event()

    async def command(serial, sleep, *, guard):
        guard()
        if sleep:
            started.set()
            await release.wait()
        guard()

    api.async_battery_sleep_command.side_effect = command
    first = asyncio.create_task(c.battery_sleep.async_command(True))
    await started.wait()
    second = asyncio.create_task(c.battery_sleep.async_command(False))
    await asyncio.sleep(0)
    assert api.async_device_tree.await_count == 1
    release.set()
    await asyncio.gather(first, second)
    assert api.async_device_tree.await_count == 2
    assert [
        call.args[1] for call in api.async_battery_sleep_command.await_args_list
    ] == [True, False]


async def test_revoked_permission_during_poll_does_not_poll_or_resend():
    api = HoymilesHomeClient(MagicMock(), "synthetic", "synthetic")
    api.async_ensure_login = AsyncMock()
    api._json = AsyncMock(return_value={"status": 0, "data": "job"})
    allowed = True

    def guard():
        if not allowed:
            raise HoymilesConnectionError("Permission changed")

    async def delay(_):
        nonlocal allowed
        allowed = False

    with patch("custom_components.hoymiles_home.api.asyncio.sleep", new=delay):
        with pytest.raises(HoymilesConnectionError):
            await api.async_battery_sleep_command(SERIAL, True, guard=guard)
    assert api._json.await_count == 1


@pytest.mark.parametrize("sleep", [None, 0, 1, "sleep", 86])
async def test_arbitrary_actions_are_rejected_before_network(sleep):
    api = HoymilesHomeClient(MagicMock(), "synthetic", "synthetic")
    api.async_ensure_login = AsyncMock()
    api._json = AsyncMock()
    with pytest.raises(HoymilesConnectionError):
        await api.async_battery_sleep_command(SERIAL, sleep, guard=lambda: None)
    api.async_ensure_login.assert_not_awaited()
    api._json.assert_not_awaited()


async def test_command_failure_logs_only_fixed_stage_and_summary(caplog):
    import json

    secret = "PRIVATE_SERIAL_TOKEN_JOB_SERVER_MESSAGE"
    api = HoymilesHomeClient(MagicMock(), secret, secret)
    response = MagicMock(status=200)

    async def chunks(*_):
        yield json.dumps({"status": 1, "message": secret, "data": secret}).encode()

    response.content.iter_chunked = chunks
    api._session.post.return_value.__aenter__.return_value = response
    result = await api._json(
        STATION_COMMAND_URL, {"dev_sn": secret}, guard=lambda: None
    )
    assert result["status"] == 1
    assert "stage=battery_sleep_command reason=cloud_rejected" in caplog.text
    assert secret not in caplog.text
    assert api._session.post.call_args.kwargs["allow_redirects"] is False


@pytest.mark.parametrize("profile", ["installer", "enduser"])
async def test_readonly_options_never_offer_command_permission(hass, profile):
    entry = MockConfigEntry(
        domain=DOMAIN, data={"station_id": 123, "client_profile": profile}
    )
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert "sleep_controls" not in {key.schema for key in result["data_schema"].schema}
