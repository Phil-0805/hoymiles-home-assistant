"""Enduser V3.14.0 contracts with synthetic data and no real accounts."""

import asyncio
import json
import logging
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

import pytest
from homeassistant.config_entries import SOURCE_REAUTH, SOURCE_USER
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.entity_component import EntityComponent
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hoymiles_home import async_setup_entry as real_setup_entry
from custom_components.hoymiles_home.api import HoymilesHomeClient
from custom_components.hoymiles_home.cloud_runtime import AccountRuntime
from custom_components.hoymiles_home.cloud_logging import CloudDiagnosticError
from custom_components.hoymiles_home.const import (
    BATTERY_ENERGY_CALCULATION_VERSION,
    DOMAIN,
)
from custom_components.hoymiles_home.coordinator import HoymilesHomeCoordinator
from custom_components.hoymiles_home.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.hoymiles_home.enduser import parse_live, parse_totals
from custom_components.hoymiles_home.errors import (
    HoymilesAuthError,
    HoymilesConnectionError,
    HoymilesRateLimitError,
)
from custom_components.hoymiles_home.sensor import (
    HoymilesStationSensor,
    STATION_SENSORS,
)
from custom_components.hoymiles_home.telemetry import battery_activity
from test_installer_profile import ok, response, BASE, PRE, LOGIN, SECRET, LIVE


def client(*responses, runtime=None, **direction_options):
    api = HoymilesHomeClient(
        MagicMock(), SECRET, "password", runtime, profile="enduser", **direction_options
    )
    api.runtime.request = MagicMock()
    api.runtime.request.return_value.__aenter__ = AsyncMock()
    api.runtime.request.return_value.__aexit__ = AsyncMock(return_value=False)
    api._session.post.return_value.__aenter__.side_effect = responses
    return api


def ready(*responses, **direction_options):
    api = client(*responses, **direction_options)
    api._token = SECRET
    api._token_expires = datetime.now(UTC) + timedelta(hours=1)
    return api


def es(**changes):
    return {
        "con": 1,
        "dly": 5000,
        "soc": "42.5",
        "es": {"pp": "123.5", "gp": "20", "lp": "100", "bp": "43.5", "sp": "0"},
        "flow": [{"o": 4, "i": 2}, {"o": 4, "i": 10}, {"o": 1, "i": 10}],
        **changes,
    }


@pytest.mark.parametrize(
    "version,expected",
    [
        (1, "5f4dcc3b5aa765d61d8327deb882cf99"),
        (
            2,
            "5f4dcc3b5aa765d61d8327deb882cf99.XohImNooBHFR0OVvjcYpJ3NgPQ1qq73WKhHvch0VQtg=",
        ),
        (3, "68617368"),
    ],
)
@pytest.mark.parametrize("dc", [0, 1, "0", "1"])
async def test_enduser_login_has_own_identity_and_no_home_region_request(
    version, expected, dc
):
    api = client(
        ok({"v": version, "dc": dc, "a": "0123456789abcdef", "n": SECRET}),
        ok({"token": SECRET}),
    )
    with patch(
        "custom_components.hoymiles_home.api.asyncio.to_thread",
        new=AsyncMock(return_value=b"hash"),
    ):
        await api.async_login()
    calls = api._session.post.call_args_list
    assert [c.args[0] for c in calls] == [PRE, LOGIN]
    assert calls[0].kwargs["headers"]["User-Agent"] == "smo/ad/3.14.0/159/0"
    assert calls[1].kwargs["headers"]["User-Agent"] == f"smo/ad/3.14.0/159/{dc}"
    assert calls[1].kwargs["json"] == {"u": SECRET, "ch": expected, "n": SECRET}
    assert all(
        "Authorization" not in c.kwargs["headers"] and not c.kwargs["allow_redirects"]
        for c in calls
    )


@pytest.mark.parametrize(
    "challenge",
    [
        {"v": 4, "dc": 0},
        {"v": 1, "dc": 4},
        {"v": 1, "dc": True},
        {"v": 1, "dc": 0, "f": 1},
        {"v": 1, "dc": 0, "f": 2},
        {"v": 3, "dc": 0, "a": "bad", "n": SECRET},
    ],
)
async def test_bad_challenge_stops_before_password_submission(challenge):
    api = client(ok(challenge))
    with pytest.raises((HoymilesConnectionError, HoymilesAuthError)):
        await api.async_login()
    assert api._session.post.call_count == 1


@pytest.mark.parametrize("where", ["pre", "login"])
async def test_enduser_rejection_has_safe_profile_label_and_no_fallback(where, caplog):
    responses = [] if where == "pre" else [ok({"v": 1, "dc": 0})]
    api = client(
        *responses, response(data={"status": 1, "data": SECRET, "message": SECRET})
    )
    with pytest.raises((HoymilesConnectionError, HoymilesAuthError)):
        await api.async_login()
    assert api._session.post.call_count == len(responses) + 1
    assert "client_profile=enduser" in caplog.text and SECRET not in caplog.text


async def test_all_profiles_have_separate_tokens_and_shared_budget():
    runtime = AccountRuntime()
    apis = [
        HoymilesHomeClient(MagicMock(), SECRET, SECRET, runtime, profile=p)
        for p in ("home", "installer", "enduser")
    ]
    for i, api in enumerate(apis):
        api._token = str(i)
        api._auth_state.auth_dc = i
    assert [api._token for api in apis] == ["0", "1", "2"]
    other = HoymilesHomeClient(MagicMock(), SECRET, SECRET, runtime, profile="enduser")
    assert other._token == "2" and other._auth_state is apis[2]._auth_state
    assert all(api._lock is runtime.login_lock for api in apis)
    runtime.pause(60)
    for api in apis:
        with pytest.raises(HoymilesRateLimitError):
            async with api.runtime.request():
                pytest.fail("Shared server pause was bypassed")


async def test_enduser_discovery_follows_app_continuation_without_nested_device_ids(
    caplog,
):
    rows = [
        {"id": i, "name": " Plant ", "devices": [{"id": 999}]} for i in range(1, 11)
    ]
    api = ready(ok({"list": rows, "ntk": SECRET}), ok({"list": [{"id": 11}]}))
    stations = await api.async_list_stations()
    assert [s["sid"] for s in stations] == list(range(1, 12))
    assert stations[0]["name"] == "Plant"
    assert [c.kwargs["json"] for c in api._session.post.call_args_list] == [
        {"classify": 0, "page": 1, "page_size": 10},
        {"classify": 0, "page": 2, "page_size": 10, "ntk": SECRET},
    ]
    assert all(
        c.args[0] == BASE + "/pvm/api/0/station_v3/next_p_a"
        for c in api._session.post.call_args_list
    )
    assert SECRET not in caplog.text


@pytest.mark.parametrize(
    "data",
    [
        None,
        {},
        {"list": None},
        {"list": [{"id": True}]},
        {"list": [{"id": -1}]},
        {"list": [{"sid": 123}]},
        {"list": [{"id": i} for i in range(1, 11)], "ntk": True},
    ],
)
async def test_invalid_enduser_list_is_not_empty_success(data):
    api = ready(ok(data))
    with pytest.raises(HoymilesConnectionError):
        await api.async_list_stations()
    assert api._session.post.call_count == 1


async def test_empty_discovery_and_repeated_continuation_are_bounded():
    assert await ready(ok({"list": []})).async_list_stations() == []
    api = ready(
        *[
            ok({"list": [{"id": i} for i in range(1, 11)], "ntk": SECRET})
            for _ in range(2)
        ]
    )
    with pytest.raises(HoymilesConnectionError):
        await api.async_list_stations()
    assert api._session.post.call_count == 2


async def test_full_page_without_token_still_uses_bounded_page_numbers():
    api = ready(ok({"list": [{"id": i} for i in range(1, 11)]}), ok({"list": []}))
    assert len(await api.async_list_stations()) == 10
    assert api._session.post.call_args.kwargs["json"] == {
        "classify": 0,
        "page": 2,
        "page_size": 10,
    }


async def test_continuous_full_pages_stop_at_limit_without_partial_success():
    api = ready(
        *[
            ok({"list": [{"id": page * 10 + i} for i in range(1, 11)]})
            for page in range(20)
        ]
    )
    with pytest.raises(HoymilesConnectionError):
        await api.async_list_stations()
    assert api._session.post.call_count == 20


async def test_metadata_concurrent_reads_coalesce_and_login_invalidates_cached_classification():
    api = ready()
    api._json = AsyncMock(
        return_value={"status": 0, "data": {"id": 123, "classify": 5}}
    )
    assert await asyncio.gather(
        *[api._async_enduser_classification(123) for _ in range(2)]
    ) == [5, 5]
    assert api._json.await_count == 1
    api._json.side_effect = [
        {"status": 0, "data": {"v": 1, "dc": 0}},
        {"status": 0, "data": {"token": SECRET}},
    ]
    await api.async_login()
    assert api._station_classifications == {}


@pytest.mark.parametrize(
    "metadata",
    [
        {},
        {"id": 999, "classify": 5},
        {"id": 123, "classify": True},
        {"id": 123, "classify": 999},
        {"id": 123, "classify": 2},
    ],
)
async def test_manual_station_requires_matching_supported_classification(metadata):
    api = ready(ok(metadata))
    with pytest.raises(HoymilesConnectionError):
        await api.async_device_tree(123)
    assert api._session.post.call_count == 1


async def test_hybrid_read_sequence_is_exact_and_metadata_is_coalesced():
    tree = [{"id": 7, "type": 6, "station_id": 123, "children": []}]
    api = ready(
        ok({"id": 123, "classify": 5}),
        ok(tree),
        ok({"uri": LIVE}),
        ok(es()),
        ok({"today_eq": "1234", "month_eq": "2000", "pv_eq": 99999}),
    )
    assert await api.async_device_tree(123) == tree
    live = await api.async_live(123)
    assert live["power"] == {"pv": 123.5, "grid": 20, "load": 100, "bat": 43.5}
    assert battery_activity(live) == "charging" and live["soc"] == 42.5
    assert await api.async_station_realtime(123) == {"today_eq": 1234, "month_eq": 2000}
    assert [
        (c.args[0], c.kwargs["json"]) for c in api._session.post.call_args_list
    ] == [
        (BASE + "/pvm/api/0/station/find", {"id": 123}),
        (BASE + "/pvm/api/0/station/select_device_of_tree", {"id": 123}),
        (BASE + "/pvm/api/0/station/get_sd_uri", {"sid": 123}),
        (LIVE, {"m": 0, "t": 1}),
        (
            BASE + "/pvm-data/api/0/station/data/count_station_real_data",
            {"sid": 123, "off_real": 1},
        ),
    ]
    assert await asyncio.gather(
        *[api._async_enduser_classification(123) for _ in range(2)]
    ) == [5, 5]
    assert api._session.post.call_count == 5


async def test_station_change_never_reuses_previous_signed_live_uri():
    other_uri = BASE + "/live?other=" + SECRET
    api = ready(
        ok({"id": 123, "classify": 5}),
        ok({"uri": LIVE}),
        ok(es()),
        ok({"id": 456, "classify": 1}),
        ok({"uri": other_uri}),
        ok({"con": 1, "power": {"pv": "8"}}),
    )
    assert (await api.async_live(123))["power"]["pv"] == 123.5
    assert (await api.async_live(456))["power"]["pv"] == 8
    assert api._session.post.call_args.args[0] == other_uri


@pytest.mark.parametrize("reverse_grid", [False, True])
async def test_flow_direction_override_is_local_to_selected_station(reverse_grid):
    api = ready(
        ok({"id": 123, "classify": 5}),
        ok({"uri": LIVE}),
        ok(es()),
        ok({"id": 456, "classify": 5}),
        ok({"uri": LIVE}),
        ok(es()),
        reverse_battery_flow_for=123,
        reverse_grid_flow_for=123 if reverse_grid else None,
    )
    corrected = await api.async_live(123)
    other = await api.async_live(456)
    assert corrected["power"] == {
        **other["power"],
        "bat": -43.5,
        "grid": -20 if reverse_grid else 20,
    }
    assert other["power"]["grid"] == 20
    assert battery_activity(corrected) == "discharging"
    assert battery_activity(other) == "charging"
    assert corrected["_enduser_battery_direction"] == {
        "flow": "in",
        "reported_power_sign": "positive",
        "flow_reversed": True,
        "inferred_from_house_load": False,
        "inferred_from_pv_and_house_load": False,
        "corrected_from_power_balance": False,
    }
    assert api._session.post.call_count == 6


@pytest.mark.parametrize(
    "flow,expected",
    [
        ([{"o": 10, "i": 1}, {"o": 2, "i": 1}], (12550, 11310)),
        ([{"o": 1, "i": 10}, {"o": 1, "i": 2}], (-12550, -11310)),
        ([{"o": 10, "i": 1}, {"o": 1, "i": 10}], (None, None)),
        ([], (None, None)),
    ],
)
def test_reverse_grid_and_battery_corrects_both_directions(flow, expected):
    payload = es(es={"pp": 0, "gp": 12550, "lp": 1245, "bp": 11310, "sp": 0}, flow=flow)
    live = parse_live(payload, 5, reverse_battery_flow=True, reverse_grid_flow=True)
    assert (live["power"].get("grid"), live["power"].get("bat")) == expected


def test_combined_correction_does_not_change_house_only_inference_or_classification_one():
    house_only = es(es={"pp": 0, "gp": 0, "lp": 735, "bp": 735}, flow=[])
    live = parse_live(house_only, 5, reverse_battery_flow=True, reverse_grid_flow=True)
    assert (live["power"]["grid"], live["power"]["bat"]) == (0, -735)
    pv_only = {"con": 1, "power": {"grid": 100}, "flow": [{"o": 1, "i": 10}]}
    assert parse_live(pv_only, 1, reverse_grid_flow=True) == parse_live(pv_only, 1)


@pytest.mark.parametrize(
    "changes,extra_edges,options,expected_grid,corrected",
    [
        ({}, [], {}, 1791, True),
        ({"gp": -1791}, [], {}, 1791, True),
        ({"gp": 1801}, [], {}, 1801, True),
        ({"gp": 1802}, [], {}, -1802, False),
        ({"gp": 0}, [], {}, 0, False),
        ({"pp": None}, [], {}, -1791, False),
        ({"lp": -5894}, [], {}, -1791, False),
        ({"bp": None}, [], {}, -1791, False),
        ({"sp": 1}, [], {}, -1791, False),
        ({"sp": "invalid"}, [], {}, -1791, False),
        ({}, [{"o": 4, "i": 50}], {}, -1791, False),
        ({}, [{"o": 4, "i": 2}], {}, -1791, False),
        ({}, [{"o": 1, "i": 10}], {}, None, False),
        ({}, [], {"reverse_battery_flow": True}, -1791, False),
        ({}, [], {"reverse_grid_flow": True}, 1791, False),
        ({"pp": 1000, "lp": 1000, "bp": 1791}, [], {}, -1791, False),
    ],
)
def test_enduser_grid_balance_requires_unambiguous_complete_sample(
    changes, extra_edges, options, expected_grid, corrected
):
    payload = es(
        es={"pp": 44, "lp": 5894, "gp": 1791, "bp": 4059, **changes},
        flow=[{"o": 10, "i": 1}, {"o": 2, "i": 10}, *extra_edges],
    )
    live = parse_live(payload, 5, **options)
    assert live["power"].get("grid") == expected_grid
    assert live["_enduser_grid_direction"]["corrected_from_power_balance"] is corrected


@pytest.mark.parametrize(
    "changes,extra_edges,options,expected_grid,expected_battery",
    [
        ({}, [], {}, 2627, 47),
        ({"gp": 2533}, [], {}, 2533, -47),
        ({"gp": 2640}, [], {}, -2640, -47),
        ({"sp": 1}, [], {}, -2627, -47),
        ({}, [{"o": 4, "i": 50}], {}, -2627, -47),
        ({}, [{"o": 4, "i": 2}], {}, -2627, None),
        ({}, [], {"reverse_battery_flow": True}, -2627, 47),
        (
            {},
            [],
            {"reverse_battery_flow": True, "reverse_grid_flow": True},
            2627,
            47,
        ),
    ],
)
def test_enduser_import_and_charging_balance_correction(
    changes, extra_edges, options, expected_grid, expected_battery
):
    payload = es(
        es={"pp": 1273, "lp": 3853, "gp": 2627, "bp": 47, "sp": 0, **changes},
        flow=[{"o": 10, "i": 1}, {"o": 2, "i": 10}, *extra_edges],
    )
    live = parse_live(payload, 5, **options)
    assert live["power"]["grid"] == expected_grid
    assert live["power"].get("bat") == expected_battery
    assert live["_enduser_battery_direction"]["corrected_from_power_balance"] is (
        not changes and not extra_edges and not options
    )


@pytest.mark.parametrize(
    "path",
    [
        "/pvmc/api/0/station_ctl/write_c",
        "/pvm-ctl/api/0/dev/setting/read",
        "/pvm-ctl/api/0/dev/setting/write",
        "/pvmc/api/0/station/select_device_c",
        "/unknown",
    ],
)
async def test_home_and_unverified_commands_never_reach_transport(path):
    api = ready()
    with pytest.raises(HoymilesConnectionError):
        await api._json(BASE + path, {"action": 83})
    api._session.post.assert_not_called()
    with pytest.raises(HoymilesConnectionError):
        await api._async_binary_data(BASE + path, {})
    api._session.post.assert_not_called()


@pytest.mark.parametrize("classification", [4, 5, 100])
def test_es_adapter_uses_classification_and_not_home_codes(classification):
    live = parse_live(es(power={"pv": 999}, brs=2, token=SECRET), classification)
    assert live["power"]["pv"] == 123.5
    assert "brs" not in live and SECRET not in json.dumps(live)
    assert battery_activity(live) == "charging"


@pytest.mark.parametrize(
    "flows,battery,grid",
    [
        ([{"o": 2, "i": 10}, {"o": 4, "i": 1}], -43.5, -20),
        ([{"o": 1, "i": 2}], 43.5, 20),
        ([{"o": 2, "i": 1}], -43.5, -20),
        ([], None, None),
        (None, None, None),
        ([None], None, None),
        ([{"o": 2, "i": 10}, {"o": 4, "i": 2}], None, None),
        ([{"o": True, "i": 2}], None, None),
        ([{"o": 999, "i": 2}], None, None),
    ],
)
def test_directions_are_explicit_and_ambiguous_flow_never_becomes_idle(
    flows, battery, grid
):
    live = parse_live(es(flow=flows), 5)
    assert live["power"].get("bat") == battery
    assert live["power"].get("grid") == grid
    assert live["power"]["pv"] == 123.5
    if battery is None:
        assert battery_activity(live) is None


@pytest.mark.parametrize(
    "flow,raw_power,expected_flow,expected_sign,expected_power",
    [
        ([{"o": 1, "i": 2}], "-6000", "in", "negative", 6000),
        ([{"o": 2, "i": 1}], "6000", "out", "positive", -6000),
        (None, "6000", "missing", "positive", None),
        ([], "6000", "no_edge", "positive", None),
        (
            [{"o": 1, "i": 2}, {"o": 2, "i": 10}],
            "6000",
            "bidirectional",
            "positive",
            None,
        ),
        ([{"o": 999, "i": 2}], "6000", "unknown_node", "positive", None),
        ([{"o": SECRET, "i": 2}], "6000", "invalid", "positive", None),
        ([], SECRET, "no_edge", "invalid", None),
        ([], None, "no_edge", "missing", None),
        ([], 0, "no_edge", "zero", 0),
    ],
)
def test_enduser_battery_direction_diagnostics_preserve_power_behavior(
    flow,
    raw_power,
    expected_flow,
    expected_sign,
    expected_power,
):
    payload = es(flow=flow)
    payload["es"]["bp"] = raw_power
    live = parse_live(payload, 5)
    assert live["power"].get("bat") == expected_power
    assert live["_enduser_battery_direction"] == {
        "flow": expected_flow,
        "reported_power_sign": expected_sign,
        "flow_reversed": False,
        "inferred_from_house_load": False,
        "inferred_from_pv_and_house_load": False,
        "corrected_from_power_balance": False,
    }
    reversed_live = parse_live(payload, 5, reverse_battery_flow=True)
    expected_reversed_power = None if expected_power is None else -expected_power
    assert reversed_live["power"].get("bat") == expected_reversed_power
    assert reversed_live["_enduser_battery_direction"]["flow"] == expected_flow
    assert SECRET not in json.dumps(live)


@pytest.mark.parametrize(
    "power_changes,flow,expected",
    [
        ({}, [], -735),
        ({"bp": "-735"}, [], -735),
        ({"pp": None}, [], None),
        ({"pp": 20}, [], None),
        ({"gp": None}, [], None),
        ({"gp": 1}, [], None),
        ({"lp": None}, [], None),
        ({"lp": 734}, [], None),
        ({"lp": -735}, [], None),
        ({"sp": 1}, [], None),
        ({"sp": "invalid"}, [], None),
        ({}, None, None),
        ({}, [{"o": 4, "i": 10}], -735),
        ({"lp": 734}, [{"o": 10, "i": 1}], None),
        ({}, [{"o": 10, "i": 50}], None),
        ({}, [{"o": 10, "i": 999}], None),
        ({}, [{"o": 10, "i": "1"}], None),
        ({}, [{"o": 4, "i": 2}, {"o": 2, "i": 10}], None),
        ({}, [{"o": 1, "i": 2}], -735),
    ],
)
def test_enduser_house_load_direction_requires_matching_measurements(
    power_changes, flow, expected
):
    power = {"pp": "0", "gp": "0", "lp": "735", "bp": "735", **power_changes}
    live = parse_live(es(es=power, flow=flow), 5, reverse_battery_flow=True)
    assert live["power"].get("bat") == expected
    inferred = expected is not None and all(2 not in edge.values() for edge in flow)
    assert live["_enduser_battery_direction"]["inferred_from_house_load"] is inferred
    if inferred:
        assert parse_live(es(es=power, flow=flow), 5)["power"]["bat"] == expected


@pytest.mark.parametrize(
    "changes,flow,expected,inferred",
    [
        ({}, [], -2005, True),
        ({"pp": 1, "lp": 735, "bp": 735}, [], -735, True),
        ({"pp": "63", "bp": "-2005"}, [{"o": 4, "i": 10}], -2005, True),
        ({"pp": 72}, [{"o": 10, "i": 4}], -2005, True),
        ({"bp": 1995}, [], -1995, True),
        ({"bp": 1994}, [], None, False),
        ({"pp": 70, "lp": 100, "bp": 29}, [], None, False),
        ({"pp": 2100}, [], None, False),
        ({"pp": 4220, "lp": 3840, "bp": 383}, [], 383, True),
        ({"pp": 4220, "lp": 3840, "bp": 384}, [], None, False),
        ({"pp": 4220, "lp": 3840, "bp": 383}, None, None, False),
        (
            {"pp": 4220, "lp": 3840, "bp": 383},
            [{"o": 4, "i": 2}],
            -383,
            False,
        ),
        ({"pp": -70}, [], None, False),
        ({"pp": True}, [], None, False),
        ({"gp": None}, [], None, False),
        ({"gp": 1}, [], None, False),
        ({"sp": 1}, [], None, False),
        ({"sp": "invalid"}, [], None, False),
        ({"bp": None}, [], None, False),
        ({"bp": 0}, [], 0, False),
        ({}, None, None, False),
        ({}, [{"o": 4, "i": 50}], None, False),
        ({}, [{"o": 4, "i": 1}], -2005, True),
        ({"gp": 1}, [{"o": 4, "i": 1}, {"o": 10, "i": 1}], None, False),
        ({"pp": 0, "bp": 2075}, [{"o": 10, "i": 1}], -2075, False),
        ({}, [{"o": 4, "i": 1}, {"o": 10, "i": 1}, {"o": 1, "i": 50}], None, False),
        ({}, [{"o": 4, "i": 1}, {"o": 10, "i": 1}, {"o": 4}], None, False),
        ({}, [{"o": 4, "i": 999}], None, False),
        ({}, [{"o": True, "i": 10}], None, False),
        ({}, [{"o": 4, "i": 2}, {"o": 2, "i": 10}], None, False),
        ({}, [{"o": 2, "i": 10}, {"o": 4, "i": 1}], 2005, False),
    ],
)
def test_enduser_pv_and_house_load_inference_requires_consistent_sample(
    changes, flow, expected, inferred
):
    power = {"pp": 70, "gp": 0, "lp": 2075, "bp": 2005, "sp": 0, **changes}
    live = parse_live(
        es(es=power, flow=flow), 5, reverse_battery_flow=True, reverse_grid_flow=True
    )
    assert live["power"].get("bat") == expected
    assert (
        live["_enduser_battery_direction"]["inferred_from_pv_and_house_load"]
        is inferred
    )


@pytest.mark.parametrize("bad", [None, True, "nan", "inf", {}, []])
def test_bad_field_is_absent_without_discarding_valid_sibling(bad):
    live = parse_live(es(es={"pp": bad, "gp": 0, "lp": "100", "bp": bad}, soc=bad), 5)
    assert (
        "pv" not in live["power"] and "bat" not in live["power"] and "soc" not in live
    )
    assert live["power"]["grid"] == 0 and live["power"]["load"] == 100


def test_valid_zero_is_distinct_from_missing_and_offline_retained_values():
    live = parse_live(es(es={"pp": 0, "gp": 0, "lp": 0, "bp": 0}, flow=[]), 5)
    assert live["power"] == {"pv": 0, "grid": 0, "load": 0, "bat": 0}
    assert battery_activity(live) == "idle"
    assert parse_live(es(con=0), 5)["power"] == {}
    assert parse_live(es(con=0, es={"pp": 0, "bp": 0}), 5)["power"] == {"pv": 0}
    assert parse_live({"con": 0}, 5)["power"] == {}
    for payload in ({"con": True}, {"con": 1}, {"con": 1, "power": {"pv": 10}}):
        with pytest.raises(HoymilesConnectionError):
            parse_live(payload, 5)


def test_no_guessed_generation_totals_or_units():
    assert parse_totals({"pv_eq": 1, "consumption_eq": 2}) == {}
    assert parse_totals(
        {"today_eq": "1234.5", "total_eq": 0, "month_eq": True, "year_eq": -1}
    ) == {"today_eq": 1234.5, "total_eq": 0}


@pytest.mark.parametrize("source", [SOURCE_USER, SOURCE_REAUTH])
async def test_flow_can_select_enduser_and_preserves_station_identity(
    hass, client, source
):
    client.async_device_tree.side_effect = AssertionError(
        "Enduser must validate station access without a tree"
    )
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="synthetic@example.invalid_123",
        data={
            "username": "synthetic@example.invalid",
            "password": SECRET,
            "station_id": 123,
        },
    )
    if source == SOURCE_REAUTH:
        entry.add_to_hass(hass)
    context = {
        "source": source,
        **({"entry_id": entry.entry_id} if source == SOURCE_REAUTH else {}),
    }
    with (
        patch(
            "custom_components.hoymiles_home.config_flow.HoymilesHomeClient",
            return_value=client,
        ) as factory,
        patch.object(
            hass.config_entries, "async_reload", new=AsyncMock(return_value=True)
        ),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context=context,
            data=entry.data if source == SOURCE_REAUTH else None,
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                **(
                    {"username": "synthetic@example.invalid"}
                    if source == SOURCE_USER
                    else {}
                ),
                "password": SECRET,
                "client_profile": "enduser",
            },
        )
        if source == SOURCE_USER:
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"], {"station_id": "123"}
            )
            assert result["type"] is FlowResultType.CREATE_ENTRY
            entry = result["result"]
        await hass.async_block_till_done()
    assert entry.unique_id == "synthetic@example.invalid_123"
    assert entry.data["client_profile"] == "enduser" and entry.data["station_id"] == 123
    assert factory.call_args.kwargs == {"profile": "enduser"}
    client.async_validate_station.assert_awaited_once_with(123)
    client.async_device_tree.assert_not_awaited()


@pytest.mark.parametrize(
    "legacy,default",
    [
        ({}, "standard"),
        ({"reverse_enduser_battery_flow": True}, "reverse_battery"),
    ],
)
async def test_enduser_options_exclude_home_controls_and_unrelated_pv2_selection(
    hass, legacy, default
):
    entry = MockConfigEntry(
        domain=DOMAIN, data={"client_profile": "enduser"}, options=legacy
    )
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert {key.schema for key in result["data_schema"].schema} == {
        "station_timezone",
        "history_interval",
        "enduser_flow_direction",
        "enduser_inverter_status",
    }
    assert (
        result["data_schema"]({"station_timezone": "UTC"})["enduser_flow_direction"]
        == default
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "station_timezone": "UTC",
            "enduser_flow_direction": "reverse_grid_and_battery",
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {
        **legacy,
        "station_timezone": "UTC",
        "history_interval": "off",
        "enduser_flow_direction": "reverse_grid_and_battery",
        "enduser_inverter_status": False,
    }


async def test_saving_flow_direction_reloads_station_and_replaces_legacy_override(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            "username": "test@example.invalid",
            "password": SECRET,
            "station_id": 123,
            "client_profile": "enduser",
        },
        options={"reverse_enduser_battery_flow": True},
    )
    entry.add_to_hass(hass)
    api = ready()
    api.async_validate_station = AsyncMock()
    api.async_live = AsyncMock(return_value=parse_live(es(), 5))
    api.async_station_realtime = AsyncMock(return_value={})
    with (
        patch(
            "custom_components.hoymiles_home.async_setup_entry", new=real_setup_entry
        ),
        patch(
            "custom_components.hoymiles_home.HoymilesHomeClient", return_value=api
        ) as constructor,
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        assert constructor.call_args.kwargs["reverse_battery_flow_for"] == 123
        assert "reverse_grid_flow_for" not in constructor.call_args.kwargs
        for direction, battery_station, grid_station in (
            ("reverse_grid_and_battery", 123, 123),
            ("standard", None, None),
        ):
            form = await hass.config_entries.options.async_init(entry.entry_id)
            result = await hass.config_entries.options.async_configure(
                form["flow_id"],
                {
                    "station_timezone": "UTC",
                    "enduser_flow_direction": direction,
                },
            )
            assert result["type"] is FlowResultType.CREATE_ENTRY
            await hass.async_block_till_done()
            assert (
                constructor.call_args.kwargs.get("reverse_battery_flow_for")
                == battery_station
            )
            assert (
                constructor.call_args.kwargs.get("reverse_grid_flow_for")
                == grid_station
            )
        assert constructor.call_count == 3
        assert await hass.config_entries.async_unload(entry.entry_id)
    api._session.post.assert_not_called()


async def test_unsupported_classification_has_specific_setup_error(hass, client):
    client.async_validate_station.side_effect = CloudDiagnosticError(
        "unsupported_profile_operation", "Unsupported Enduser station classification"
    )
    with patch(
        "custom_components.hoymiles_home.config_flow.HoymilesHomeClient",
        return_value=client,
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                "username": "synthetic@example.invalid",
                "password": SECRET,
                "client_profile": "enduser",
            },
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"station_id": "123"}
        )
        assert result["errors"] == {"base": "unsupported_station"}


async def test_sensor_setup_omits_home_controls_and_unimplemented_module_entities(hass):
    from custom_components.hoymiles_home.sensor import async_setup_entry

    api = ready()
    coordinator = HoymilesHomeCoordinator(
        hass,
        api,
        123,
        battery_controls=True,
        device_controls=True,
        inverter_details=True,
    )
    coordinator.inverters = [{"id": 7, "type": 3, "model_no": "HMS-2000-4WB"}]
    added = MagicMock()
    try:
        await async_setup_entry(
            hass,
            SimpleNamespace(
                entry_id="synthetic", data={"station_id": 123}, runtime_data=coordinator
            ),
            added,
        )
        entities = added.call_args.args[0]
        assert all(isinstance(entity, HoymilesStationSensor) for entity in entities)
        assert all(
            entity.entity_description.key
            not in {"ems", "brs", "battery_mode", "battery_settings_access"}
            for entity in entities
        )
        coordinator.async_set_updated_data(
            {
                "live": parse_live(es(flow=[]), 5),
                "live_available": True,
                "battery_energy": {"charge_wh": 0, "discharge_wh": 0},
            }
        )
        charge = next(
            entity
            for entity in entities
            if entity.entity_description.key == "battery_charge_energy_today"
        )
        assert not charge.available
    finally:
        await coordinator.async_shutdown()


async def test_coordinator_publishes_es_sensors_and_never_starts_home_readers(hass):
    api = ready()
    api.async_live = AsyncMock(return_value=parse_live(es(), 5))
    api.async_device_tree = AsyncMock(return_value=[{"id": 7, "type": 6}])
    api.async_station_realtime = AsyncMock(return_value={"today_eq": 1234})
    coordinator = HoymilesHomeCoordinator(
        hass,
        api,
        123,
        pv_power_source="pv2",
        battery_controls=True,
        device_controls=True,
        battery_temperatures=True,
        inverter_details=True,
    )
    coordinator.update_interval = None
    coordinator.module_polling.start = MagicMock()
    entities = [
        HoymilesStationSensor(
            coordinator,
            SimpleNamespace(
                entry_id="synthetic", data={"station_id": 123}, runtime_data=coordinator
            ),
            d,
        )
        for d in STATION_SENSORS
        if d.key in {"pv_power", "grid_power", "battery_power", "battery_soc"}
    ]
    for entity in entities:
        entity.entity_id = "sensor.synthetic_" + entity.entity_description.key
        entity._attr_name = entity.entity_id
        entity._attr_device_info = None
    component = EntityComponent(logging.getLogger(__name__), "sensor", hass)
    try:
        coordinator.async_set_updated_data(await coordinator._async_update_data())
        await component.async_add_entities(entities)
        assert hass.states.get("sensor.synthetic_pv_power").state == "123.5"
        assert hass.states.get("sensor.synthetic_battery_power").state == "43.5"
        assert not coordinator.battery_controls and not coordinator.device_controls
        assert not coordinator.battery_telemetry.enabled and not coordinator.inverters
        coordinator.module_polling.start.assert_not_called()
        api._session.post.assert_not_called()
        api.async_live.return_value = parse_live(es(flow=[]), 5)
        coordinator.async_set_updated_data(await coordinator._async_update_data())
        assert hass.states.get("sensor.synthetic_grid_power").state == "unavailable"
        assert hass.states.get("sensor.synthetic_battery_power").state == "unavailable"
        api.async_live.return_value = parse_live({"con": 0}, 5)
        coordinator.async_set_updated_data(await coordinator._async_update_data())
        assert hass.states.get("sensor.synthetic_pv_power").state == "unavailable"
        api.async_live.return_value = parse_live(es(), 5)
        coordinator.async_set_updated_data(await coordinator._async_update_data())
        assert hass.states.get("sensor.synthetic_pv_power").state == "123.5"
        diagnostic = await async_get_config_entry_diagnostics(
            hass, SimpleNamespace(runtime_data=coordinator)
        )
        assert (
            diagnostic["client_profile"] == "enduser"
            and diagnostic["live_schema"] == "es"
        )
        assert diagnostic["battery"]["enduser_direction"] == {
            "flow": "in",
            "reported_power_sign": "positive",
            "flow_reversed": False,
            "inferred_from_house_load": False,
            "inferred_from_pv_and_house_load": False,
            "corrected_from_power_balance": False,
        }
        assert diagnostic["battery_sleep"] == {"status": "unsupported_profile"}
        assert SECRET not in json.dumps(diagnostic)
    finally:
        for entity in entities:
            if entity.hass is not None:
                await entity.async_remove()
        await coordinator.async_shutdown()


@pytest.fixture
async def enduser_energy_station(hass, freezer):
    freezer.move_to("2026-12-09 22:58:00+00:00")
    api = ready()
    api.async_live = AsyncMock()
    api.async_station_realtime = AsyncMock(return_value={})
    coordinator = HoymilesHomeCoordinator(
        hass, api, 123, station_timezone=ZoneInfo("Europe/Warsaw")
    )
    entry = SimpleNamespace(entry_id="synthetic", data={"station_id": 123})
    entities = {
        description.key: HoymilesStationSensor(coordinator, entry, description)
        for description in STATION_SENSORS
        if description.key
        in {
            "battery_charge_energy_today",
            "battery_discharge_energy_today",
            "battery_charge_power",
            "battery_discharge_power",
            "battery_power",
            "grid_power",
        }
    }

    async def publish(payload, **direction_options):
        api.async_live.return_value = parse_live(payload, 5, **direction_options)
        coordinator.async_set_updated_data(await coordinator._async_update_data())

    try:
        yield coordinator, publish, entities
    finally:
        await coordinator.async_shutdown()
    api._session.post.assert_not_called()


async def test_reversed_battery_direction_drives_both_energy_counters(
    enduser_energy_station, freezer
):
    _, publish, entities = enduser_energy_station
    charge = entities["battery_charge_energy_today"]
    discharge = entities["battery_discharge_energy_today"]
    battery_power = entities["battery_power"]

    for flow, expected_power, expected_totals in (
        ([{"o": 2, "i": 10}], 600, (5, 0)),
        ([{"o": 4, "i": 2}], -600, (5, 5)),
    ):
        await publish(es(es={"bp": 600}, flow=[]), reverse_battery_flow=True)
        assert not battery_power.available
        payload = es(es={"bp": 600}, flow=flow)
        await publish(payload, reverse_battery_flow=True)
        freezer.tick(30)
        await publish(payload, reverse_battery_flow=True)
        assert battery_power.native_value == expected_power
        assert (charge.native_value, discharge.native_value) == expected_totals


async def test_issue_76_grid_charge_reaches_grid_and_daily_charge_sensors(
    enduser_energy_station, freezer
):
    _, publish, entities = enduser_energy_station
    payload = es(
        es={"pp": 0, "gp": 12550, "lp": 1245, "bp": 11310, "sp": 0},
        flow=[{"o": 10, "i": 1}, {"o": 2, "i": 1}],
    )
    await publish(payload, reverse_battery_flow=True, reverse_grid_flow=True)
    freezer.tick(10)
    await publish(payload, reverse_battery_flow=True, reverse_grid_flow=True)
    assert entities["grid_power"].native_value == 12550
    assert entities["battery_power"].native_value == 11310
    assert entities["battery_charge_energy_today"].native_value == 31.417
    assert entities["battery_discharge_energy_today"].native_value == 0


async def test_issue_90_import_and_export_reach_grid_sensor(
    enduser_energy_station, hass
):
    coordinator, publish, entities = enduser_energy_station
    await publish(
        es(
            es={"pp": 44, "lp": 5894, "gp": "-1791", "bp": 4059, "sp": 0},
            flow=[{"o": 10, "i": 1}, {"o": 2, "i": 10}],
        )
    )
    assert entities["grid_power"].native_value == 1791
    assert entities["battery_power"].native_value == -4059
    diagnostic = await async_get_config_entry_diagnostics(
        hass, SimpleNamespace(runtime_data=coordinator)
    )
    assert diagnostic["enduser_grid_direction"] == {
        "flow": "in",
        "reported_power_sign": "negative",
        "flow_reversed": False,
        "corrected_from_power_balance": True,
    }

    await publish(
        es(
            es={"pp": 8813, "lp": 3491, "gp": 2538, "bp": 2784, "sp": 0},
            flow=[{"o": 4, "i": 1}, {"o": 4, "i": 2}, {"o": 4, "i": 10}],
        )
    )
    assert entities["grid_power"].native_value == -2538
    assert entities["battery_power"].native_value == 2784

    await publish(
        es(
            es={"pp": 1273, "lp": 3853, "gp": 2627, "bp": 47, "sp": 0},
            flow=[{"o": 10, "i": 1}, {"o": 2, "i": 10}],
        )
    )
    assert entities["grid_power"].native_value == 2627
    assert entities["battery_power"].native_value == 47
    assert entities["battery_charge_power"].native_value == 47
    assert entities["battery_discharge_power"].native_value == 0
    diagnostic = await async_get_config_entry_diagnostics(
        hass, SimpleNamespace(runtime_data=coordinator)
    )
    assert diagnostic["enduser_grid_direction"]["corrected_from_power_balance"] is True
    assert diagnostic["battery"]["activity"] == "charging"
    assert diagnostic["battery"]["activity_source"] == "enduser_power_balance"
    assert diagnostic["battery"]["enduser_direction"]["flow"] == "out"
    assert (
        diagnostic["battery"]["enduser_direction"]["corrected_from_power_balance"]
        is True
    )


@pytest.mark.parametrize(
    "flow,magnitude,reverse_battery_flow,energy",
    [
        ([], 735, True, 6.125),
        ([{"o": 4, "i": 1}, {"o": 10, "i": 1}], 579, False, 4.825),
    ],
)
async def test_house_load_discharge_counts_towards_daily_energy(
    enduser_energy_station, freezer, hass, flow, magnitude, reverse_battery_flow, energy
):
    coordinator, publish, entities = enduser_energy_station
    payload = es(
        es={"pp": 0, "gp": 0, "lp": magnitude, "bp": magnitude, "sp": 0}, flow=flow
    )
    await publish(payload, reverse_battery_flow=reverse_battery_flow)
    freezer.tick(30)
    await publish(payload, reverse_battery_flow=reverse_battery_flow)
    assert entities["battery_power"].native_value == -magnitude
    assert entities["battery_charge_energy_today"].native_value == 0
    assert entities["battery_discharge_energy_today"].native_value == pytest.approx(
        energy
    )
    diagnostic = await async_get_config_entry_diagnostics(
        hass, SimpleNamespace(runtime_data=coordinator)
    )
    assert diagnostic["battery"]["activity_source"] == "enduser_house_load"
    assert (
        diagnostic["battery"]["enduser_direction"]["inferred_from_house_load"] is True
    )


@pytest.mark.parametrize(
    "flow,pv,load,magnitude,energy",
    [
        ([], 70, 2075, 2005, 5.569),
        ([{"o": 4, "i": 1}, {"o": 10, "i": 1}], 31, 2086, 2055, 5.708),
    ],
)
async def test_issue_79_pv_and_house_load_discharge_counts_towards_daily_energy(
    enduser_energy_station,
    freezer,
    hass,
    flow,
    pv,
    load,
    magnitude,
    energy,
):
    coordinator, publish, entities = enduser_energy_station
    payload = es(es={"pp": pv, "gp": 0, "lp": load, "bp": magnitude}, flow=flow)
    await publish(payload, reverse_battery_flow=True, reverse_grid_flow=True)
    freezer.tick(10)
    await publish(payload, reverse_battery_flow=True, reverse_grid_flow=True)
    assert entities["battery_power"].native_value == -magnitude
    assert entities["battery_charge_energy_today"].native_value == 0
    assert entities["battery_discharge_energy_today"].native_value == pytest.approx(
        energy
    )
    diagnostic = await async_get_config_entry_diagnostics(
        hass, SimpleNamespace(runtime_data=coordinator)
    )
    assert diagnostic["battery"]["activity_source"] == "enduser_pv_and_house_load"
    assert (
        diagnostic["battery"]["enduser_direction"]["inferred_from_pv_and_house_load"]
        is True
    )


async def test_issue_79_zero_grid_solar_surplus_counts_towards_daily_charge(
    enduser_energy_station, freezer
):
    _, publish, entities = enduser_energy_station
    payload = es(
        es={"pp": 4220, "gp": 0, "lp": 3840, "bp": 383},
        soc=57,
        flow=[{"o": 4, "i": 1}, {"o": 10, "i": 1}],
    )
    await publish(payload)
    freezer.tick(10)
    await publish(payload)

    assert entities["battery_power"].native_value == 383
    assert entities["battery_charge_energy_today"].native_value == pytest.approx(1.064)
    assert entities["battery_discharge_energy_today"].native_value == 0


async def test_connected_enduser_keeps_recorded_battery_totals_during_direction_gap(
    enduser_energy_station, freezer
):
    coordinator, publish, entities = enduser_energy_station
    charge = entities["battery_charge_energy_today"]
    discharge = entities["battery_discharge_energy_today"]
    battery_power = entities["battery_power"]
    charging = es(es={"bp": 600}, flow=[{"o": 1, "i": 2}])
    gap = es(es={"bp": 600}, flow=[])

    await publish(gap)
    assert not charge.available and not discharge.available
    await publish(charging)
    freezer.tick(30)
    await publish(charging)
    assert charge.available and charge.native_value == 5
    assert discharge.available and discharge.native_value == 0

    freezer.tick(10)
    await publish(gap)
    assert not battery_power.available
    assert charge.available and charge.native_value == 5
    assert discharge.available and discharge.native_value == 0
    assert coordinator._energy_store_data()["enduser_battery_sampled"] is True

    freezer.tick(10)
    await publish(charging)
    assert battery_power.available and charge.native_value == 5
    freezer.tick(30)
    await publish(charging)
    assert charge.native_value == 10


async def test_enduser_battery_totals_require_same_local_day_and_connected_live(
    enduser_energy_station, freezer
):
    coordinator, publish, entities = enduser_energy_station
    charge = entities["battery_charge_energy_today"]
    idle = es(es={"bp": 0}, flow=[])
    gap = es(es={"bp": 600}, flow=[])
    await publish(idle)
    assert charge.available and charge.native_value == 0
    await publish(gap)
    assert charge.available
    await publish({"con": 0})
    assert not charge.available
    await publish(gap)
    assert charge.available

    coordinator.async_set_updated_data({**coordinator.data, "live_available": False})
    assert not charge.available
    await publish(gap)
    assert charge.available
    freezer.move_to("2026-12-09 23:00:00+00:00")
    assert not charge.available  # The old sample belongs to yesterday at the station.
    await publish(gap)
    assert not charge.available
    assert coordinator._energy_store_data()["enduser_battery_sampled"] is False
    await publish(idle)
    assert charge.available and charge.native_value == 0


@pytest.mark.parametrize(
    "stored_fields,available",
    [
        ({"enduser_battery_sampled": True}, True),
        ({}, False),  # A release before the marker was added.
        ({"enduser_battery_sampled": True, "discharge_wh": -1}, False),
        ({"enduser_battery_sampled": True, "date": "2026-12-08"}, False),
    ],
)
async def test_enduser_battery_totals_after_restart_need_a_valid_observation_marker(
    enduser_energy_station,
    stored_fields,
    available,
):
    coordinator, publish, entities = enduser_energy_station
    store = {
        "date": "2026-12-09",
        "calculation_version": BATTERY_ENERGY_CALCULATION_VERSION,
        "charge_wh": 5,
        "discharge_wh": 2,
        **stored_fields,
    }
    coordinator._energy_store.async_load = AsyncMock(return_value=store)
    await coordinator.async_initialize()
    await publish(es(es={"bp": 600}, flow=[]))
    charge = entities["battery_charge_energy_today"]
    assert charge.available is available
    assert charge.native_value == (0 if "date" in stored_fields else 5)
    await publish(es(es={"bp": 0}, flow=[]))
    assert charge.available
    assert charge.native_value == (0 if "date" in stored_fields else 5)
