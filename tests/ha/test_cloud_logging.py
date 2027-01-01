"""Setup diagnostics must identify stages without logging account/cloud content."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock
import logging

import pytest
from aiohttp import ClientConnectionError, ClientConnectorDNSError, ClientResponseError

from custom_components.hoymiles_home.api import HoymilesHomeClient
from custom_components.hoymiles_home.cloud_logging import log_failure, response_summary
from custom_components.hoymiles_home.errors import (
    HoymilesAuthError,
    HoymilesConnectionError,
    HoymilesDNSError,
    HoymilesRateLimitError,
)

SECRET = "PRIVATE_ACCOUNT_TOKEN_SERIAL_PASSWORD_URL"
MOBILE = "https://neapi.hoymiles.com/pvmc/api/0/station/get_sd_uri_c"
WEB = "https://neapi.hoymiles.com/pvm/api/0/station/get_sd_uri"
LIVE = "https://neapi.hoymiles.com/live?signature=" + SECRET
MODULE = "https://neapi.hoymiles.com/pvmc/api/0/module_data/count_by_day_c"


@pytest.fixture(autouse=True)
def capture_cloud_diagnostics(caplog):
    caplog.set_level(
        logging.DEBUG, logger="custom_components.hoymiles_home.cloud_logging"
    )


def client(*responses):
    api = HoymilesHomeClient(MagicMock(), SECRET, SECRET)
    api._token = SECRET
    api._token_expires = datetime.now(UTC) + timedelta(hours=1)
    api._json = AsyncMock(side_effect=responses)
    return api


def ok(data):
    return {"status": "0", "data": data, "message": SECRET}


@pytest.mark.parametrize("data", [None, {}, {"uri": None}, {"uri": ""}])
async def test_missing_mobile_uri_recovers_with_verified_web_route(data, caplog):
    api = client(ok(data), ok({"uri": LIVE}), ok({"con": 1, "power": {"pv": 42}}))
    assert (await api.async_live(123))["power"]["pv"] == 42
    assert api._json.call_args_list[0].args == (MOBILE, {"sid": 123})
    assert api._json.call_args_list[1].args == (WEB, {"sid": 123})
    assert api._json.call_args_list[2].args == (LIVE, {"sid": 123, "m": 0})
    assert "stage=live_uri_mobile reason=missing_uri" in caplog.text
    assert "recovered" in caplog.text
    assert SECRET not in caplog.text


async def test_mobile_success_never_probes_web():
    api = client(ok({"uri": LIVE}))
    assert await api._get_live_uri(123) == LIVE
    assert api._json.await_count == 1


@pytest.mark.parametrize(
    "data,reason",
    [
        ({"uri": False}, "invalid_uri_type"),
        ({"uri": "https://evil.example/" + SECRET}, "untrusted_uri"),
        ({"uri": "http://neapi.hoymiles.com/" + SECRET}, "untrusted_uri"),
    ],
)
async def test_invalid_uri_never_uses_fallback_or_exposes_value(data, reason, caplog):
    api = client(ok(data))
    with pytest.raises(HoymilesConnectionError):
        await api._get_live_uri(123)
    assert api._json.await_count == 1
    assert f"reason={reason}" in caplog.text
    assert SECRET not in caplog.text


@pytest.mark.parametrize(
    "failure",
    [
        HoymilesAuthError(SECRET),
        HoymilesRateLimitError(SECRET),
        HoymilesConnectionError(SECRET),
    ],
)
async def test_mobile_transport_auth_or_rate_failure_never_probes_web(failure):
    api = client(failure)
    with pytest.raises(type(failure)):
        await api._get_live_uri(123)
    assert api._json.await_count == 1


async def test_both_routes_missing_remain_bounded_and_diagnostics_deduplicated(caplog):
    api = client(*[ok(None)] * 4)
    with pytest.raises(HoymilesConnectionError, match="mobile and web"):
        await api.async_live(123)
    assert api._json.await_count == 4
    assert caplog.text.count("stage=live_uri_mobile") == 1
    assert caplog.text.count("stage=live_uri_web") == 1
    assert SECRET not in caplog.text


@pytest.mark.parametrize("code", [SECRET, True, {}, "9" * 100, -1])
def test_summary_never_exposes_arbitrary_server_fields_or_status(code):
    summary = response_summary(
        {"status": code, "data": {"uri": LIVE, SECRET: SECRET}, "message": SECRET}
    )
    assert SECRET not in summary
    assert "cloud_status=unavailable" in summary
    assert "data_type=object uri=string" in summary


@pytest.mark.parametrize(
    "error,reason",
    [
        (HoymilesAuthError(SECRET), "authentication"),
        (HoymilesConnectionError(SECRET), "connection"),
        (RuntimeError(SECRET), "unexpected_error"),
    ],
)
def test_setup_error_never_logs_exception_text_or_traceback(error, reason, caplog):
    log_failure("login", error)
    assert f"stage=login reason={reason}" in caplog.text
    assert SECRET not in caplog.text
    assert all(record.exc_info is None for record in caplog.records)


@pytest.mark.parametrize(
    "failure,reason",
    [
        (ClientConnectionError(SECRET), "transport_error"),
        (TimeoutError(SECRET), "timeout"),
    ],
)
async def test_real_http_wrapper_logs_fixed_transport_reason(failure, reason, caplog):
    api = HoymilesHomeClient(MagicMock(), SECRET, SECRET)
    api._session.post.return_value.__aenter__.side_effect = failure
    with pytest.raises(HoymilesConnectionError):
        await api._json(MOBILE, {"sid": 123})
    assert f"stage=live_uri_mobile reason={reason}" in caplog.text
    assert SECRET not in caplog.text


@pytest.mark.parametrize(
    "method,url,stage",
    [("_json", MOBILE, "live_uri_mobile"), ("_async_binary_data", MODULE, "module_chart")],
)
async def test_dns_errors_are_classified_without_logging_host_or_resolver_text(
    method, url, stage, caplog
):
    api = HoymilesHomeClient(MagicMock(), SECRET, SECRET)
    key = MagicMock(host=SECRET)
    api._session.post.return_value.__aenter__.side_effect = ClientConnectorDNSError(
        key, OSError(8, SECRET)
    )
    with pytest.raises(HoymilesDNSError) as exc_info:
        await getattr(api, method)(url, {"sid": 123})
    assert f"stage={stage} reason=dns_error" in caplog.text
    assert SECRET not in caplog.text
    assert SECRET not in str(exc_info.value)


async def test_real_http_wrapper_logs_numeric_http_status_only(caplog):
    api = HoymilesHomeClient(MagicMock(), SECRET, SECRET)
    failure = ClientResponseError(
        MagicMock(), (), status=403, message=SECRET, headers={SECRET: SECRET}
    )
    api._session.post.return_value.__aenter__.side_effect = failure
    with pytest.raises(HoymilesConnectionError):
        await api._json(MOBILE, {"sid": 123})
    assert "stage=live_uri_mobile reason=http_error http_status=403" in caplog.text
    assert SECRET not in caplog.text


@pytest.mark.parametrize(
    "data", [[], "PRIVATE_ACCOUNT_TOKEN_SERIAL_PASSWORD_URL", 123, True]
)
async def test_wrong_uri_response_shape_does_not_trigger_web_fallback(data, caplog):
    api = client(ok(data))
    with pytest.raises(HoymilesConnectionError, match="Unexpected live URI"):
        await api._get_live_uri(123)
    assert api._json.await_count == 1
    assert "reason=unexpected_response" in caplog.text
    assert SECRET not in caplog.text


async def test_actual_cloud_rejection_logs_numeric_code_and_shape_not_message(caplog):
    import json

    api = HoymilesHomeClient(MagicMock(), SECRET, SECRET)
    response = MagicMock(status=200)

    async def chunks(*args):
        yield json.dumps(
            {"status": 1234, "message": SECRET, "data": {SECRET: SECRET}}
        ).encode()

    response.content.iter_chunked = chunks
    api._session.post.return_value.__aenter__.return_value = response
    raw = await api._json(MOBILE, {"sid": 123})
    with pytest.raises((HoymilesConnectionError, HoymilesAuthError)):
        api._unwrap(raw)
    assert (
        "stage=live_uri_mobile reason=cloud_rejected cloud_status=1234" in caplog.text
    )
    assert SECRET not in caplog.text


async def test_login_challenge_invalid_is_identified_without_values(caplog):
    api = client(ok({"v": 3, "dc": 1, "a": SECRET, "n": SECRET}))
    with pytest.raises(HoymilesAuthError):
        await api.async_login()
    assert "stage=login_challenge reason=invalid_challenge" in caplog.text
    assert SECRET not in caplog.text


async def test_login_missing_token_is_identified_without_values(caplog):
    api = client(
        ok({"v": 3, "dc": 1, "a": "0123456789abcdef", "n": SECRET}),
        ok({SECRET: SECRET}),
    )
    with pytest.raises(HoymilesAuthError):
        await api.async_login()
    assert "stage=login reason=missing_token" in caplog.text
    assert SECRET not in caplog.text


async def test_config_flow_logs_failure_even_if_no_entry_exists(hass, client, caplog):
    from homeassistant.config_entries import SOURCE_USER
    from custom_components.hoymiles_home.const import DOMAIN

    client.async_login.side_effect = HoymilesConnectionError(SECRET)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"username": SECRET, "password": SECRET}
    )
    assert result["errors"] == {"base": "cannot_connect"}
    assert "stage=login reason=connection" in caplog.text
    assert SECRET not in caplog.text


@pytest.mark.parametrize(
    "body,reason",
    [
        (b"PRIVATE_ACCOUNT_TOKEN_SERIAL_PASSWORD_URL", "invalid_json"),
        (b"[]", "unexpected_response"),
    ],
)
async def test_invalid_json_and_wrong_root_are_distinguished(body, reason, caplog):
    api = HoymilesHomeClient(MagicMock(), SECRET, SECRET)
    response = MagicMock(status=200)

    async def chunks(*args):
        yield body

    response.content.iter_chunked = chunks
    api._session.post.return_value.__aenter__.return_value = response
    with pytest.raises(HoymilesConnectionError):
        await api._json(MOBILE, {"sid": 123})
    assert f"stage=live_uri_mobile reason={reason}" in caplog.text
    assert SECRET not in caplog.text


@pytest.mark.parametrize(
    "payload,expected",
    [
        (
            {"power": {SECRET: SECRET}, SECRET: SECRET},
            "data_type=object flow_type=missing con_type=missing con_state=missing power_type=object",
        ),
        (
            {"flow": SECRET, "con": SECRET},
            "data_type=object flow_type=string con_type=string con_state=invalid power_type=missing",
        ),
        (
            {"con": True},
            "data_type=object flow_type=missing con_type=boolean con_state=invalid power_type=missing",
        ),
        (
            {"con": None, "flow": None},
            "data_type=object flow_type=null con_type=null con_state=invalid power_type=missing",
        ),
        (
            [SECRET],
            "data_type=array flow_type=missing con_type=missing con_state=missing power_type=missing",
        ),
    ],
)
def test_invalid_live_summary_reports_only_relevant_types(payload, expected, caplog):
    api = client()
    api._cloud_report("live_data", "invalid_live_data", {"data": payload})
    assert expected in caplog.text
    assert "cloud_status" not in caplog.text
    assert "uri=" not in caplog.text
    assert SECRET not in caplog.text


async def test_recovery_after_retry_is_visible_once_at_debug_level(caplog):
    api = client(
        ok({"power": {SECRET: SECRET}}),
        ok({"uri": LIVE}),
        ok({"con": 1, "power": {"pv": 10}}),
        ok({"con": 1, "power": {"pv": 10}}),
    )
    api._live_uri = LIVE
    assert await api.async_live(123) == {"con": 1, "power": {"pv": 10}}
    assert await api.async_live(123) == {"con": 1, "power": {"pv": 10}}
    assert "flow_type=missing con_type=missing" in caplog.text
    assert caplog.text.count("Cloud request recovered: stage=live_data") == 1
    assert "recovery_scope=same_refresh" in caplog.text
    assert "recovery_scope=later_refresh" not in caplog.text
    assert all(
        record.levelno == logging.DEBUG
        for record in caplog.records
        if record.name.endswith(".cloud_logging")
    )
    assert "uri=missing" not in caplog.text
    assert SECRET not in caplog.text


async def test_persistent_live_failure_has_no_false_recovery_and_new_episode_is_logged(
    caplog,
):
    api = client(
        ok({}),
        ok({"uri": LIVE}),
        ok({}),
        ok({"uri": LIVE}),
        ok({"con": 0}),
        ok({}),
        ok({"uri": LIVE}),
        ok({"flow": [], "power": {"pv": 10}}),
    )
    api._live_uri = LIVE
    with pytest.raises(HoymilesConnectionError):
        await api.async_live(123)
    assert caplog.text.count("reason=invalid_live_data") == 1
    assert "Cloud request recovered" not in caplog.text
    # A valid offline response is accepted by the existing contract too.
    assert await api.async_live(123) == {"con": 0}
    assert caplog.text.count("Cloud request recovered") == 1
    assert caplog.text.count("recovery_scope=later_refresh") == 1
    assert await api.async_live(123) == {"flow": [], "power": {"pv": 10}}
    assert (
        caplog.text.count(
            "Cloud request failed: stage=live_data reason=invalid_live_data"
        )
        == 2
    )
    assert caplog.text.count("Cloud request recovered") == 2
    assert caplog.text.count("recovery_scope=same_refresh") == 1
    assert SECRET not in caplog.text


async def test_healthy_live_samples_do_not_log_recovery(caplog):
    api = client(ok({"con": 1, "power": {"pv": 10}}))
    api._live_uri = LIVE
    await api.async_live(123)
    assert "Cloud request recovered" not in caplog.text


@pytest.mark.parametrize(
    "payload,shape,delay_type,delay_state",
    [
        ({}, "empty", "missing", "missing"),
        ({SECRET: SECRET}, "nonempty", "missing", "missing"),
        ({"dly": 3000}, "nonempty", "integer", "nonnegative"),
        ({"dly": "3000"}, "nonempty", "string", "nonnegative"),
        ({"dly": 0}, "nonempty", "integer", "nonnegative"),
        ({"dly": -1}, "nonempty", "integer", "negative"),
        ({"dly": True}, "nonempty", "boolean", "invalid"),
        ({"dly": float("inf")}, "nonempty", "number", "invalid"),
        ({"dly": float("nan")}, "nonempty", "number", "invalid"),
        ({"dly": SECRET}, "nonempty", "string", "invalid"),
        ({"dly": {SECRET: SECRET}}, "nonempty", "object", "invalid"),
        ([], "not_object", "missing", "missing"),
        (None, "not_object", "missing", "missing"),
    ],
)
def test_live_summary_distinguishes_empty_and_delay_shapes_without_values(
    payload,
    shape,
    delay_type,
    delay_state,
    caplog,
):
    api = client()
    api._cloud_report("live_data", "invalid_live_data", {"data": payload})
    assert (
        f"object_state={shape} dly_type={delay_type} dly_state={delay_state}"
        in caplog.text
    )
    assert SECRET not in caplog.text
    assert "3000" not in caplog.text
    assert "uri=" not in caplog.text and "cloud_status=" not in caplog.text


async def test_delay_only_payload_still_never_becomes_telemetry_or_guessed_uri_expiry(
    caplog,
):
    api = client(ok({"dly": 3000}), ok({"uri": LIVE}), ok({"dly": 3000}))
    api._live_uri = LIVE
    with pytest.raises(
        HoymilesConnectionError, match="measurements are not currently available"
    ):
        await api.async_live(123)
    assert api._json.await_count == 3
    assert api._json.call_args_list[0].args == (LIVE, {"sid": 123, "m": 0})
    assert api._json.call_args_list[1].args == (MOBILE, {"sid": 123})
    assert api._json.call_args_list[2].args == (LIVE, {"sid": 123, "m": 0})
    assert api._live_uri is None
    assert "dly_type=integer dly_state=nonnegative" in caplog.text
    assert caplog.text.count("reason=invalid_live_data") == 1
    assert "Cloud request recovered" not in caplog.text
    assert SECRET not in caplog.text


async def test_next_refresh_recovery_stays_later_when_it_also_needs_retry(caplog):
    api = client(
        ok({}),
        ok({"uri": LIVE}),
        ok({}),
        ok({"uri": LIVE}),
        ok({}),
        ok({"uri": LIVE}),
        ok({"con": 1, "power": {"pv": 10}}),
    )
    api._live_uri = LIVE
    with pytest.raises(HoymilesConnectionError):
        await api.async_live(123)
    assert await api.async_live(123) == {"con": 1, "power": {"pv": 10}}
    assert caplog.text.count("recovery_scope=later_refresh") == 1
    assert "recovery_scope=same_refresh" not in caplog.text
