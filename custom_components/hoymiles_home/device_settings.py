"""Opt-in device settings and app battery cutoffs with complete readback."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from copy import deepcopy
from datetime import UTC, datetime, timedelta
import json
import logging
import re
from typing import TYPE_CHECKING, Any, TypeGuard, cast

from homeassistant.core import HomeAssistant

from .cloud_json import setting_integer
from .errors import (
    HoymilesAuthError,
    HoymilesConnectionError,
    HoymilesRateLimitError,
    HoymilesSettingsError,
)

if TYPE_CHECKING:
    from .api import HoymilesHomeClient

_LOGGER = logging.getLogger(__name__)

SETTINGS_INTERVAL = timedelta(minutes=30)
MANUAL_COOLDOWN = timedelta(seconds=30)
# Conservative HA recovery policy, not a manufacturer account quota. Retry only
# failed reads twice, then return to the normal thirty-minute schedule.
READ_RETRY_DELAYS = (timedelta(minutes=1), timedelta(minutes=3))
READBACK_ATTEMPTS = 3
READBACK_DELAY = 3
DISPLAY_FIELDS = {"ldb": 255, "sot": 3600}
STRIP_FIELDS = {"r": 255, "g": 255, "b": 255, "slb": 255, "slot": 3600}
LIGHT_FIELDS = {**DISPLAY_FIELDS, **STRIP_FIELDS}
OFF_DELAY_NEVER = 65535
OFF_DELAY_FIELDS = frozenset({"slot", "sot"})


def read_retry_delay(error: object, attempts: int) -> timedelta | None:
    """Never accelerate auth, rate, structural or rejected-redirect failures."""
    if (
        isinstance(
            error, (HoymilesAuthError, HoymilesRateLimitError, HoymilesSettingsError)
        )
        or not isinstance(error, (HoymilesConnectionError, TimeoutError))
        or getattr(error, "reason", None) not in (None, "cloud_rejected")
        or attempts >= len(READ_RETRY_DELAYS)
    ):
        return None
    return READ_RETRY_DELAYS[attempts]


def lighting_integer(key: str, value: object) -> int | None:
    """Android LedTimeType.NONE uses a sentinel, not a duration in seconds."""
    if (
        key in OFF_DELAY_FIELDS
        and setting_integer(value, OFF_DELAY_NEVER) == OFF_DELAY_NEVER
    ):
        return OFF_DELAY_NEVER
    return setting_integer(value, LIGHT_FIELDS[key])


def parse_cutoffs(data: object) -> dict[str, int]:
    """Android action 1537: explicit discharge/charge limits, never mode SOC."""
    lower = setting_integer(data.get("sl"), 70) if isinstance(data, dict) else None
    upper = setting_integer(data.get("sh"), 100) if isinstance(data, dict) else None
    if lower is None or upper is None or lower < 10 or upper < 50 or upper - lower < 10:
        raise HoymilesSettingsError(
            "invalid_cutoffs", "Invalid battery charge/discharge cutoffs", data
        )
    return {"sl": lower, "sh": upper}


def device_address(value: object) -> TypeGuard[str]:
    """Validate a hexadecimal controller or DTU address."""
    return (
        isinstance(value, str)
        and re.fullmatch(r"[0-9A-Fa-f]{12,24}", value) is not None
        and value.lower().strip("0") != ""
        and value.lower().strip("f") != ""
    )


def light_target(
    tree: object, station_id: int, *, mobile_addressing: bool = False
) -> dict[str, str] | None:
    """Select one explicit AC battery controller, never guess among devices."""
    if type(station_id) is not int or station_id <= 0:
        return None
    pending = list(tree) if isinstance(tree, list) else [tree]
    target = None
    visited = 0
    while pending:
        node = pending.pop()
        visited += 1
        if visited > 4096 or not isinstance(node, dict):
            return None
        if any(
            key in node and (type(node[key]) is not int or node[key] != station_id)
            for key in ("sid", "station_id")
        ) or ("type" in node and type(node["type"]) is not int):
            return None
        if node.get("type") == 12:
            sn, dtu = node.get("sn"), node.get("dtu_sn")
            # The mobile app uses an empty DTU address, the web app uses the SN.
            if dtu is None or dtu == "":
                dtu = "" if mobile_addressing else sn
            if (
                target is not None
                or not device_address(sn)
                or not (mobile_addressing and dtu == "" or device_address(dtu))
            ):
                return None
            target = {"dev_sn": sn, "dtu_sn": dtu}
        for key in ("children", "devices"):
            children = node.get(key)
            if children is None:
                continue
            if not isinstance(children, list):
                return None
            pending.extend(children)
    return target


def parse_heating(data: object) -> dict[str, int]:
    """This is permission to heat, not proof that the heater is active."""
    value = setting_integer(data.get("enable"), 1) if isinstance(data, dict) else None
    if value is None:
        raise HoymilesSettingsError(
            "invalid_heating", "Invalid battery heating settings", data
        )
    return {"enable": value}


def parse_lighting(data: object, target: dict[str, Any]) -> dict[str, Any]:
    """Keep the full private snapshot; expose only validated known fields."""
    if not isinstance(data, dict) or len(data) > 64:
        raise HoymilesSettingsError(
            "invalid_lighting", "Invalid light/display settings", data
        )
    try:
        if len(json.dumps(data, allow_nan=False)) > 16384:
            raise ValueError("oversized settings")
    except (ValueError, TypeError, RecursionError):
        raise HoymilesSettingsError(
            "invalid_lighting", "Invalid light/display settings", data
        ) from None
    values = {}
    for key in LIGHT_FIELDS:
        value = lighting_integer(key, data.get(key))
        if key in data and value is None:
            raise HoymilesSettingsError(
                "invalid_lighting", "Invalid light/display value", data
            )
        if value is not None:
            values[key] = value
    if not DISPLAY_FIELDS.keys() <= values.keys():
        raise HoymilesSettingsError(
            "incomplete_display", "Display settings are incomplete", data
        )
    # The vendor web UI suppresses strip controls for these series. This is a
    # restriction on controls, not a model identification from the serial.
    if (
        target["dev_sn"].startswith(("2805", "2806"))
        or not STRIP_FIELDS.keys() <= values.keys()
    ):
        values = {key: value for key, value in values.items() if key in DISPLAY_FIELDS}
    snapshot = deepcopy(data)
    # Canonicalize known numeric fields for full readback comparison. Unknown
    # fields retain both their values and their original types.
    for key in LIGHT_FIELDS:
        if key in data:
            snapshot[key] = lighting_integer(key, data[key])
    return {"values": values, "snapshot": snapshot}


def light_update(settings: dict[str, Any], updates: object) -> dict[str, Any]:
    if (
        not isinstance(updates, dict)
        or not updates
        or not updates.keys() <= settings["values"].keys()
        or not updates.keys() <= LIGHT_FIELDS.keys()
    ):
        raise HoymilesConnectionError("Unsupported light/display change")
    for key, value in updates.items():
        if type(value) is not int or lighting_integer(key, value) is None:
            raise HoymilesConnectionError(
                "Light/display value is outside its supported range"
            )
    snapshot = deepcopy(cast(dict[str, Any], settings["snapshot"]))
    snapshot.update(updates)
    return snapshot


def settings_equal(actual: Any, expected: Any) -> bool:
    """Check complete settings, preserving numeric/boolean distinctions."""
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return actual.keys() == expected.keys() and all(
            settings_equal(actual[k], v) for k, v in expected.items()
        )
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(
            settings_equal(a, b) for a, b in zip(actual, expected)
        )
    return bool(actual == expected)


class DeviceSettings:
    """Optional settings reads, serialized writes and no optimistic state."""

    def __init__(
        self,
        hass: HomeAssistant,
        client: HoymilesHomeClient,
        station_id: int,
        enabled: bool,
        get_tree: Callable[[], object],
        may_write: Callable[[], bool],
        on_update: Callable[[], None],
        *,
        features: tuple[str, ...] = ("heating", "lighting"),
    ) -> None:
        self.hass, self.client, self.station_id = hass, client, station_id
        self.enabled, self.get_tree, self.may_write, self.on_update = (
            enabled,
            get_tree,
            may_write,
            on_update,
        )
        self.heating: dict[str, Any] | None = None
        self.lighting: dict[str, Any] | None = None
        self.target: dict[str, Any] | None = None
        self.cutoffs: dict[str, Any] | None = None
        self.features = features
        self.status = {
            feature: "pending" if enabled else "disabled" for feature in features
        }
        self.updated: dict[str, datetime] = {}
        self.last_error: dict[str, dict[str, object]] = {}
        self.lock = asyncio.Lock()
        self.task: asyncio.Task[bool] | None = None
        self.stopped = False
        self.last_attempt = self.next_allowed = datetime.min.replace(tzinfo=UTC)
        self.read_retry_at: dict[str, datetime] = {}
        self.read_retry_count: dict[str, int] = {}

    def available(self, feature: str) -> bool:
        stamp = self.updated.get(feature)
        return (
            self.enabled
            and not self.stopped
            and self.may_write()
            and self.status[feature] == "readable"
            and stamp is not None
            and timedelta(0) <= datetime.now(UTC) - stamp <= SETTINGS_INTERVAL * 2
            and (feature == "heating" or self._target(feature) == self.target)
        )

    def _check_controls(self) -> None:
        if not self.enabled or self.stopped or not self.may_write():
            raise HoymilesConnectionError("Device controls are disabled")

    def start(self) -> asyncio.Task[bool] | None:
        now = datetime.now(UTC)
        if (
            not self.enabled
            or self.stopped
            or not self.may_write()
            or now < getattr(self, "paused_until", datetime.min.replace(tzinfo=UTC))
        ):
            return None
        if now >= self.next_allowed:
            return self._start()
        due = tuple(
            feature
            for feature in self.features
            if feature in self.read_retry_at and now >= self.read_retry_at[feature]
        )
        return self._start(due) if due else None

    def _start(self, features: tuple[str, ...] | None = None) -> asyncio.Task[bool]:
        if self.task is None or self.task.done():
            self.last_attempt = datetime.now(UTC)
            if features is None:
                self.next_allowed = max(
                    self.next_allowed, self.last_attempt + SETTINGS_INTERVAL
                )
                self.read_retry_at.clear()
                self.read_retry_count.clear()
            else:
                for feature in features:
                    self.read_retry_at.pop(feature, None)
            self.task = self.hass.async_create_background_task(
                self._async_refresh(features), "hoymiles_home device settings"
            )
        return self.task

    async def async_refresh(self) -> bool:
        if not self.enabled or self.stopped or not self.may_write():
            return False
        running = self.task is not None and not self.task.done()
        if not running and (
            datetime.now(UTC) - self.last_attempt < MANUAL_COOLDOWN
            or datetime.now(UTC)
            < getattr(self, "paused_until", datetime.min.replace(tzinfo=UTC))
        ):
            return False
        if not await asyncio.shield(self._start()):
            raise HoymilesConnectionError("Could not refresh the requested settings")
        return True

    def _store(self, feature: str, value: dict[str, Any]) -> None:
        if feature == "heating":
            self.heating = value
        elif feature == "cutoffs":
            self.cutoffs = value
        else:
            self.lighting = value
        self._mark_readable(feature)

    def _mark_readable(self, feature: str) -> None:
        """Record one successful read and cancel its pending recovery attempt."""
        self.updated[feature] = datetime.now(UTC)
        self.status[feature] = "readable"
        self.last_error.pop(feature, None)
        self._clear_read_retry(feature)

    def _clear_read_retry(self, feature: str) -> None:
        self.read_retry_at.pop(feature, None)
        self.read_retry_count.pop(feature, None)

    def _schedule_read_retry(self, feature: str, error: Exception) -> None:
        self.read_retry_at.pop(feature, None)
        count = self.read_retry_count.get(feature, 0)
        delay = read_retry_delay(error, count)
        if delay is not None and not self.stopped:
            self.read_retry_count[feature] = count + 1
            self.read_retry_at[feature] = datetime.now(UTC) + delay

    def _failure(self, feature: str, error: Exception) -> None:
        self.status[feature] = "unavailable"
        reason = (
            "rate_limited"
            if isinstance(error, HoymilesRateLimitError)
            else (
                "authentication"
                if isinstance(error, HoymilesAuthError)
                else (
                    "timeout"
                    if isinstance(error, TimeoutError)
                    else (
                        error.reason
                        if isinstance(error, HoymilesSettingsError)
                        else "connection"
                    )
                )
            )
        )
        previous = self.last_error.get(feature, {}).get("reason")
        self.last_error[feature] = {"reason": reason}
        if isinstance(error, HoymilesSettingsError):
            self.last_error[feature]["response_shape"] = error.response_shape
        if previous != reason:
            _LOGGER.debug("Device settings operation failed: %s (%s)", feature, reason)
        if isinstance(error, HoymilesRateLimitError):
            self.paused_until = datetime.now(UTC) + timedelta(seconds=error.retry_after)
            self.next_allowed = max(self.next_allowed, self.paused_until)

    async def _read(
        self, feature: str, target: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        if feature == "heating":
            return parse_heating(
                await self.client.async_heating_settings(self.station_id)
            )
        if feature == "cutoffs":
            return parse_cutoffs(await self.client.async_cutoff_settings(target))
        lighting = await self.client.async_light_display_settings(self.station_id, target)
        # The client validates the address before returning lighting settings.
        assert target is not None
        return parse_lighting(lighting, target)

    def _target(self, feature: str) -> dict[str, Any] | None:
        return light_target(
            self.get_tree(), self.station_id, mobile_addressing=feature == "cutoffs"
        )

    def _check_write_context(
        self, feature: str, station_id: int, target: dict[str, Any] | None
    ) -> None:
        self._check_controls()
        if self.station_id != station_id or (
            feature != "heating" and self._target(feature) != target
        ):
            raise HoymilesConnectionError("Device control target changed")

    def _defer_read(self, feature: str) -> bool:
        """Optional read-only gate, checked again after acquiring the lock."""
        return False

    async def _async_refresh(self, features: tuple[str, ...] | None = None) -> bool:
        selected = self.features if features is None else features
        pending = set(selected)
        confirmed = set()
        try:
            async with self.lock, asyncio.timeout(120):
                if self.stopped or not self.enabled or not self.may_write():
                    return False
                station_id = self.station_id
                for feature in selected:
                    if self.stopped or not self.may_write():
                        return False
                    if self._defer_read(feature):
                        pending.discard(feature)
                        continue
                    target = self._target(feature) if feature != "heating" else None
                    if feature != "heating":
                        if self.target != target:
                            self.target = None
                        if target is None:
                            self.status[feature] = "no_unique_target"
                            self.last_error[feature] = {"reason": "no_unique_target"}
                            self._clear_read_retry(feature)
                            pending.discard(feature)
                            continue
                    try:
                        value = await self._read(feature, target)
                        if self.stopped or not self.may_write():
                            return False
                        if self.station_id != station_id or (
                            feature != "heating" and self._target(feature) != target
                        ):
                            raise HoymilesConnectionError(
                                "Device settings target changed"
                            )
                        if feature != "heating":
                            self.target = target
                        self._store(feature, value)
                        confirmed.add(feature)
                    except (
                        HoymilesAuthError,
                        HoymilesConnectionError,
                        TimeoutError,
                    ) as err:
                        self._failure(feature, err)
                        if isinstance(err, (HoymilesAuthError, HoymilesRateLimitError)):
                            self.read_retry_at.clear()
                            return False
                        self._schedule_read_retry(feature, err)
                    pending.discard(feature)
        except TimeoutError as err:
            for feature in pending:
                self._failure(feature, err)
                self._schedule_read_retry(feature, err)
        finally:
            if not self.stopped:
                self.on_update()
        return bool(confirmed) and confirmed == set(selected)

    async def async_set_heating(self, enabled: bool) -> None:
        if type(enabled) is not bool:
            raise HoymilesConnectionError("Invalid heating permission")
        await self._async_write("heating", {"enable": int(enabled)})

    async def async_set_cutoff(self, field: str, value: int) -> None:
        if (
            field not in {"sl", "sh"}
            or type(value) is not int
            or not (10 <= value <= 70 if field == "sl" else 50 <= value <= 100)
        ):
            raise HoymilesConnectionError("Unsupported battery cutoff value")
        if "cutoffs" not in self.features or self.cutoffs is None:
            raise HoymilesConnectionError("Battery cutoffs are unavailable")
        await self._async_write("cutoffs", {field: value})

    async def async_set_lighting(
        self, updates: dict[str, object], *, turn_on: bool = False
    ) -> None:
        # Validate service values before any cloud request; recheck capability
        # against the fresh snapshot under the lock as well.
        if self.lighting is None:
            raise HoymilesConnectionError("Light/display settings are unavailable")
        updates = deepcopy(updates)
        if updates or not turn_on:
            light_update(self.lighting, updates)
        elif not isinstance(updates, dict):
            raise HoymilesConnectionError("Unsupported light/display change")
        if turn_on and not STRIP_FIELDS.keys() <= self.lighting["values"].keys():
            raise HoymilesConnectionError("Indicator strip is unavailable")
        await self._async_write("lighting", updates, turn_on=turn_on)

    async def _async_write(
        self, feature: str, updates: dict[str, Any], *, turn_on: bool = False
    ) -> None:
        if feature not in self.features:
            raise HoymilesConnectionError("Device setting control is disabled")
        try:
            async with self.lock, asyncio.timeout(120):
                self._check_controls()
                station_id = self.station_id
                target = None
                if feature != "heating":
                    target = self._target(feature)
                    if target is None or target != self.target:
                        raise HoymilesConnectionError(
                            "Battery controller changed or is ambiguous"
                        )
                def guard() -> None:
                    self._check_write_context(feature, station_id, target)

                fresh = await self._read(feature, target)
                guard()
                self._store(feature, fresh)
                if turn_on and "slb" not in updates:
                    updates = {**updates, "slb": fresh["values"].get("slb") or 255}
                if feature == "cutoffs":
                    expected = parse_cutoffs({**fresh, **updates})
                else:
                    expected = (
                        updates
                        if feature == "heating"
                        else light_update(fresh, updates)
                    )
                if feature == "cutoffs" and settings_equal(fresh, expected):
                    return
                if feature == "heating" and fresh == expected:
                    return
                if feature == "lighting" and settings_equal(
                    fresh["snapshot"], expected
                ):
                    return
                if feature == "heating":
                    await self.client.async_write_heating_settings(
                        station_id, expected["enable"], guard=guard
                    )
                elif feature == "cutoffs":
                    await self.client.async_write_cutoff_settings(
                        target, expected, guard=guard
                    )
                else:
                    await self.client.async_write_light_display_settings(
                        station_id, target, expected, guard=guard
                    )
                def matches(actual: dict[str, Any]) -> bool:
                    snapshot = actual["snapshot"] if feature == "lighting" else actual
                    return settings_equal(snapshot, expected)

                if not await self._async_readback_matches(
                    feature, target, guard, matches
                ):
                    raise HoymilesConnectionError(
                        "Device did not confirm the requested settings"
                    )
        except (HoymilesConnectionError, HoymilesAuthError, TimeoutError) as err:
            self._failure(feature, err)
            if isinstance(err, TimeoutError):
                raise HoymilesConnectionError(
                    "Device settings operation timed out"
                ) from None
            raise
        finally:
            if not self.stopped:
                self.on_update()

    async def _async_readback_matches(
        self, feature: str, target: dict[str, Any] | None,
        guard: Callable[[], None], matches: Callable[[dict[str, Any]], bool],
    ) -> bool:
        """Check each confirmation read against the original write context."""
        for attempt in range(READBACK_ATTEMPTS):
            guard()
            actual = await self._read(feature, target)
            guard()
            self._store(feature, actual)
            if matches(actual):
                return True
            if attempt + 1 < READBACK_ATTEMPTS:
                await asyncio.sleep(READBACK_DELAY)
        return False

    async def async_shutdown(self) -> None:
        self.stopped = True
        self.read_retry_at.clear()
        if self.task and not self.task.done():
            self.task.cancel()
            try:
                await self.task
            except asyncio.CancelledError:
                pass
