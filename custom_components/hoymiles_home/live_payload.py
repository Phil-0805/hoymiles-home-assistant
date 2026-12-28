"""Interpret a single cloud Live payload for the selected station profile."""

from dataclasses import dataclass
from typing import Any

from .cloud_json import setting_integer
from .enduser import ES_CLASSIFICATIONS, parse_live as parse_enduser_live
from .telemetry import has_live_measurements, number

_MAX_DELAY = 2**63 - 1


@dataclass(frozen=True)
class LiveDelay:
    """The endpoint supplied a wait interval without a measurement."""

    milliseconds: int


@dataclass(frozen=True)
class UnusableLivePayload:
    """Carry the payload for redacted diagnostics and classify recovery signals."""

    payload: object
    sampleless: bool = False
    delay_hint: bool = False


def assess_live_payload(
    payload: object,
    profile: str,
    classification: int | None,
    *,
    reverse_battery_flow: bool = False,
    reverse_grid_flow: bool = False,
) -> dict[str, Any] | LiveDelay | UnusableLivePayload:
    """Normalize and assess a payload independently of retries and scheduling."""
    if not isinstance(payload, dict):
        return UnusableLivePayload(payload)

    enduser = profile == "enduser"
    connection = number(payload.get("con"))
    legacy = (
        not enduser and "con" not in payload and isinstance(payload.get("flow"), list)
    )
    sampleless = False
    delay = payload.get("dly")
    enduser_delay = setting_integer(delay, _MAX_DELAY) if enduser else None
    if connection in (0, 1) or legacy:
        power_key = "es" if classification in ES_CLASSIFICATIONS else "power"
        power = payload.get(power_key)
        if enduser and not (connection == 1 and power is None):
            payload = parse_enduser_live(
                payload,
                classification,
                reverse_battery_flow=reverse_battery_flow,
                reverse_grid_flow=reverse_grid_flow,
            )
        if connection == 0 or (
            has_live_measurements(payload) and not (enduser and power is None)
        ):
            return payload
        sampleless = connection == 1 and (power is None or isinstance(power, dict))

    delay_only = set(payload) == {"dly"}
    if enduser_delay is not None and (sampleless or delay_only):
        # Enduser repeats the request on the same URI after the hinted delay.
        return LiveDelay(enduser_delay)
    hint = payload.get("dly")
    has_delay_hint = (
        not any(key in payload for key in ("flow", "con", "power"))
        and type(hint) is int
        and 0 <= hint <= _MAX_DELAY
    )
    if profile == "home" and (not payload or (delay_only and has_delay_hint)):
        sampleless = True
    return UnusableLivePayload(payload, sampleless=sampleless, delay_hint=has_delay_hint)
