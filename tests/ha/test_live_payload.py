"""Contract between cloud Live payload interpretation and refresh scheduling."""

import pytest

from custom_components.hoymiles_home.cloud_logging import CloudDiagnosticError
from custom_components.hoymiles_home.live_payload import (
    LiveDelay,
    UnusableLivePayload,
    assess_live_payload,
)


@pytest.mark.parametrize(
    ("profile", "payload", "outcome"),
    [
        ("home", {"con": 1, "power": {"pv": 0}}, {"con": 1, "power": {"pv": 0}}),
        ("installer", {"con": 0}, {"con": 0}),
        ("home", {"dly": 5000}, UnusableLivePayload({"dly": 5000}, True, True)),
        ("installer", {"dly": 5000}, UnusableLivePayload({"dly": 5000}, False, True)),
        ("enduser", {"dly": "5000"}, LiveDelay(5000)),
        ("enduser", {"dly": True}, UnusableLivePayload({"dly": True}, False, False)),
        ("home", [], UnusableLivePayload([], False, False)),
    ],
)
def test_distinguishes_samples_waits_and_unusable_payloads(profile, payload, outcome):
    classification = 5 if profile == "enduser" else None
    assert assess_live_payload(payload, profile, classification) == outcome


def test_enduser_diagnostics_retain_the_interpreted_payload():
    response = {"con": 1, "es": {}, "dly": -1}

    outcome = assess_live_payload(response, "enduser", 5)

    assert isinstance(outcome, UnusableLivePayload)
    assert outcome.sampleless
    assert not outcome.delay_hint
    assert outcome.payload["power"] == {}
    assert outcome.payload["_enduser_schema"] == "es"
    assert response == {"con": 1, "es": {}, "dly": -1}


def test_invalid_enduser_power_block_remains_a_protocol_error():
    with pytest.raises(CloudDiagnosticError) as error:
        assess_live_payload({"con": 1, "es": [], "dly": 1000}, "enduser", 5)
    assert error.value.reason == "invalid_live_data"
