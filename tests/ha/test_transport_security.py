"""No token leaves the trusted TLS transport or follows redirects."""

from datetime import UTC, datetime, timedelta
import ssl
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp import ClientResponseError
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from custom_components.hoymiles_home.api import HoymilesHomeClient
from custom_components.hoymiles_home.errors import (
    HoymilesAuthError,
    HoymilesConnectionError,
    HoymilesRateLimitError,
)


async def test_ha_session_verifies_certificates_and_hostname(hass):
    session = async_get_clientsession(hass, verify_ssl=True)
    context = session.connector._ssl
    assert isinstance(context, ssl.SSLContext)
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname


@pytest.mark.parametrize("method", ["_json", "_async_binary_data"])
@pytest.mark.parametrize(
    "url",
    [
        "http://neapi.hoymiles.com/live",
        "https://evil.example/live",
        "https://neapi.hoymiles.com/\nlive",
    ],
)
async def test_untrusted_requests_never_reach_session(method, url):
    session = MagicMock()
    client = HoymilesHomeClient(session, "test@example.com", "secret")
    client._token = "PRIVATE"
    with pytest.raises(HoymilesConnectionError, match="Untrusted"):
        await getattr(client, method)(url, {})
    session.post.assert_not_called()


@pytest.mark.parametrize("method", ["_json", "_async_binary_data"])
async def test_redirect_response_is_rejected_without_following(method):
    response = MagicMock(status=302)
    response.json = AsyncMock()
    session = MagicMock()
    session.post.return_value.__aenter__ = AsyncMock(return_value=response)
    client = HoymilesHomeClient(session, "test@example.com", "secret")
    with pytest.raises(HoymilesConnectionError, match="redirected"):
        await getattr(client, method)("https://neapi.hoymiles.com/live", {})
    assert session.post.call_args.kwargs["allow_redirects"] is False
    assert session.post.call_count == 1
    response.json.assert_not_awaited()


@pytest.mark.parametrize("status", [401, 429, 503])
async def test_chart_http_rejections_stop_before_reading_response(status):
    response = MagicMock(status=status)
    response.raise_for_status.side_effect = ClientResponseError(
        None,
        (),
        status=status,
        headers={"Retry-After": "120"},
    )
    session = MagicMock()
    session.post.return_value.__aenter__.return_value = response
    client = HoymilesHomeClient(session, "example@example.invalid", "synthetic")
    client._token_expires = datetime.now(UTC) + timedelta(hours=1)
    expected = {
        401: HoymilesAuthError,
        429: HoymilesRateLimitError,
        503: HoymilesConnectionError,
    }[status]
    url = "https://neapi.hoymiles.com/chart"
    with pytest.raises(expected):
        await client._async_binary_data(url, {})
    response.content.iter_chunked.assert_not_called()
    if status == 401:
        assert client._token_expires < datetime.now(UTC)
    elif status == 429:
        with pytest.raises(HoymilesRateLimitError):
            async with client.runtime.request():
                pytest.fail(
                    "A rate-limited account should not enter the request budget"
                )
    assert session.post.call_count == 1


@pytest.mark.parametrize(
    "payload,match",
    [
        (b'{"status":0,"data":[]}', "no chart data"),
        (b"{invalid", "Invalid chart error response"),
        (b"x" * 65, "exceeds size limit"),
    ],
)
async def test_chart_stream_rejects_error_documents_and_oversized_data(
    monkeypatch, payload, match
):
    monkeypatch.setattr("custom_components.hoymiles_home.api.MAX_MODULE_BYTES", 64)
    response = MagicMock(status=200)

    async def chunks(size):
        yield payload[:40]
        yield payload[40:]

    response.content.iter_chunked.side_effect = chunks
    session = MagicMock()
    session.post.return_value.__aenter__.return_value = response
    client = HoymilesHomeClient(session, "example@example.invalid", "synthetic")
    with pytest.raises(HoymilesConnectionError, match=match):
        await client._async_binary_data("https://neapi.hoymiles.com/chart", {})
    assert session.post.call_count == 1


async def test_chart_connection_timeout_is_a_typed_error():
    session = MagicMock()
    session.post.side_effect = TimeoutError
    client = HoymilesHomeClient(session, "example@example.invalid", "synthetic")
    with pytest.raises(HoymilesConnectionError, match="TimeoutError"):
        await client._async_binary_data("https://neapi.hoymiles.com/chart", {})
