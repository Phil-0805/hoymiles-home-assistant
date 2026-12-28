"""App output-power setting, distinct from configuration 515's upper limit."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from copy import deepcopy
from datetime import UTC, datetime
import json
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant

from .cloud_json import setting_integer
from .device_settings import DeviceSettings, settings_equal
from .errors import HoymilesAuthError, HoymilesConnectionError, HoymilesSettingsError
from .inverter import (
    HIFLOW_800_MODEL,
    standalone_output_target,
    standalone_pv_read_target,
)


if TYPE_CHECKING:
    from .api import HoymilesHomeClient


def output_phases(data: object) -> list[str]:
    if isinstance(data, str):
        # Some app responses encode this tiny flat array as JSON text. Keep its
        # decoder bounded without relaxing the HTTP client's object-root rule.
        if len(data) > 128:
            raise HoymilesSettingsError(
                "invalid_output_phases", "Output phase information is oversized"
            )
        try:
            data = json.loads(data)
        except (ValueError, RecursionError):
            raise HoymilesSettingsError(
                "invalid_output_phases", "Invalid output phase information"
            ) from None
    if (
        not isinstance(data, list)
        or len(data) > 3
        or any(type(phase) is not str or phase not in {"A", "B", "C"} for phase in data)
        or len(set(data)) != len(data)
    ):
        raise HoymilesSettingsError(
            "invalid_output_phases", "Output phase information is unavailable", data
        )
    return sorted(data)


def validate_output_settings(settings: object) -> dict[str, Any]:
    if not isinstance(settings, dict):
        raise HoymilesConnectionError("Output power settings are unavailable")
    phases = output_phases(settings.get("phases"))
    action = 1532 if phases else 84
    if type(settings.get("action")) is not int or settings["action"] != action:
        raise HoymilesConnectionError(
            "Output power action does not match the phase layout"
        )
    keys = {"total", *phases}
    values, limits = settings.get("values"), settings.get("limits")
    if (
        not isinstance(values, dict)
        or not isinstance(limits, dict)
        or set(values) != keys
        or set(limits) != keys
    ):
        raise HoymilesConnectionError("Output power values or limits are incomplete")
    for key in keys:
        # The inspected Android code reads Java Integer values. This bound only
        # validates that representation; the actual maximum must come from data.
        if (
            type(limits[key]) is not int
            or not 100 <= limits[key] <= 2**31 - 1
            or type(values[key]) is not int
            or not 0 <= values[key] <= 2**31 - 1
        ):
            raise HoymilesConnectionError("Output power values or limits are invalid")
    return {
        "action": action,
        "phases": phases,
        "values": dict(values),
        "limits": dict(limits),
    }


def parse_output_settings(data: object, phase_data: object) -> dict[str, Any]:
    phases = output_phases(phase_data)
    if not isinstance(data, dict):
        raise HoymilesSettingsError(
            "invalid_output_settings", "Output power settings are unavailable", data
        )
    values = {
        "total": setting_integer(
            data.get("out_power_total" if phases else "power"), 2**31 - 1
        )
    }
    limits = {"total": setting_integer(data.get("max_power"), 2**31 - 1)}
    for phase in phases:
        values[phase] = setting_integer(
            data.get(f"out_power_{phase.lower()}"), 2**31 - 1
        )
        limits[phase] = setting_integer(data.get(f"power_{phase.lower()}"), 2**31 - 1)
    try:
        return validate_output_settings(
            {
                "action": 1532 if phases else 84,
                "phases": phases,
                "values": values,
                "limits": limits,
            }
        )
    except HoymilesConnectionError:
        raise HoymilesSettingsError(
            "invalid_output_settings", "Output power values or limits are invalid", data
        ) from None


def output_write_data(raw_settings: object, value: int) -> dict[str, int]:
    settings = validate_output_settings(raw_settings)
    if type(value) is not int or not 100 <= value <= settings["limits"]["total"]:
        raise HoymilesConnectionError(
            "Output power must be within the freshly reported range"
        )
    if settings["action"] == 84:
        return {"power": value}
    if any(
        settings["values"][phase] > settings["limits"][phase]
        for phase in settings["phases"]
    ):
        raise HoymilesConnectionError(
            "A preserved phase setting exceeds its freshly reported limit"
        )
    return {
        "type": 0,
        "power_total": value,
        **{
            f"power_{phase.lower()}": settings["values"][phase]
            for phase in settings["phases"]
        },
    }


class OutputPowerSettings(DeviceSettings):
    """Reuse scheduled reads and cooldowns; preserve current phase settings."""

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
        get_inverters: Callable[[], list[dict[str, Any]]] | None = None,
        get_live_state: Callable[[], str | None] | None = None,
        confirmed_pv_only: Callable[[], bool] | None = None,
    ) -> None:
        super().__init__(
            hass, client, station_id, enabled, get_tree, may_write, on_update,
            features=("output_power",),
        )
        self.output: dict[str, Any] | None = None
        self.confirmed_target: dict[str, Any] | None = None
        self.get_inverters = get_inverters or list
        self.get_live_state = get_live_state or (lambda: None)
        self.confirmed_pv_only = confirmed_pv_only or (lambda: False)
        self._rejected_read_target: dict[str, Any] | None = None

    @property
    def polling_paused(self) -> bool:
        # No clock/zero-power heuristic, and never extend this gate to storage.
        target = self._target("output_power")
        state = self.get_live_state()
        return target is not None and "inverter" in target and (
            state == "offline"
            or state == "unavailable"
            and self._rejected_read_target == target
        )

    def available(self, feature: str) -> bool:
        return not self.polling_paused and super().available(feature)

    def _defer_read(self, feature: str) -> bool:
        if self.polling_paused:
            self.status[feature] = "waiting_for_live"
            self._clear_read_retry(feature)
            return True
        return False

    def start(self) -> asyncio.Task[bool] | None:
        if not self.enabled or self.stopped or not self.may_write():
            return None
        previous = self.status.get("output_power")
        if self._defer_read("output_power"):
            if previous != "waiting_for_live":
                self.on_update()
            return None
        if previous == "waiting_for_live":
            self.status["output_power"] = "pending"
            if not self.stopped:
                self.on_update()
        # Keep the previous deadline: recovery must not accelerate polling.
        return super().start()

    async def async_refresh(self) -> bool:
        if (
            self.enabled
            and not self.stopped
            and self.may_write()
            and self._defer_read("output_power")
        ):
            self.on_update()
            return False
        return await super().async_refresh()

    def _control_target(self, feature: str) -> dict[str, Any] | None:
        tree = self.get_tree()
        standalone = standalone_output_target(
            tree, self.get_inverters(), station_id=self.station_id
        )
        if standalone is not None:
            return {"station_id": self.station_id, **standalone}
        return super()._target(feature)

    def _target(self, feature: str) -> dict[str, Any] | None:
        target = self._control_target(feature)
        if target is not None or not self.confirmed_pv_only():
            return target
        tree = self.get_tree()
        standalone = standalone_pv_read_target(tree, station_id=self.station_id)
        if standalone is None:
            return None
        return {
            "station_id": self.station_id,
            **standalone,
            "read_only": True,
            "tree": deepcopy(tree),
        }

    @property
    def read_only(self) -> bool:
        return (self._target("output_power") or {}).get("read_only") is True

    @staticmethod
    def _is_hiflow_target(target: dict[str, Any] | None) -> bool:
        return (
            target is not None
            and target.get("inverter", {}).get("model") == HIFLOW_800_MODEL
        )

    @property
    def uses_percentage(self) -> bool:
        return self._is_hiflow_target(self._control_target("output_power"))

    async def _read(
        self, feature: str, target: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        read_target = deepcopy(target if target is not None else self._target(feature))
        try:
            if self._is_hiflow_target(read_target):
                return await self.client.async_hiflow_output_settings(self.station_id)
            return validate_output_settings(
                await self.client.async_output_power_settings(self.station_id)
            )
        except HoymilesConnectionError as error:
            # Missing Live alone does not prove settings are unreadable. Bind
            # an actual READ rejection to the unchanged target, never a write
            # error or a different device selected while this read was running.
            if (
                getattr(error, "reason", None) == "cloud_rejected"
                and read_target is not None
                and "inverter" in read_target
                and read_target == self._target(feature)
            ):
                self._rejected_read_target = read_target
            raise

    def _store(self, feature: str, value: dict[str, Any]) -> None:
        self._rejected_read_target = None
        self.output = deepcopy(value)
        self.confirmed_target = deepcopy(self.target)
        self._mark_readable(feature)

    def display_status(self) -> str:
        """A confirmed setting can outlive a failed read, bound to its target.

        This is presentation only. Every change still runs the existing locked
        fresh-read preflight and full readback; a retained range grants no write.
        """
        if (
            not self.enabled
            or self.stopped
            or not self.may_write()
            or self.output is None
            or self.confirmed_target is None
            or "output_power" not in self.updated
            or self.target != self.confirmed_target
            or self._target("output_power") != self.confirmed_target
        ):
            return "unavailable"
        return "current" if self.available("output_power") else "last_confirmed"

    def confirmed_age_seconds(self) -> int | None:
        stamp = self.updated.get("output_power")
        if stamp is None:
            return None
        return max(0, min(2**31 - 1, int((datetime.now(UTC) - stamp).total_seconds())))

    async def async_set_power(self, value: int, *, percentage: bool = False) -> None:
        minimum, maximum = (2, 100) if percentage else (100, 2**31 - 1)
        if type(value) is not int or not minimum <= value <= maximum:
            raise HoymilesConnectionError("Output power is outside the allowed range")
        if self.read_only:
            raise HoymilesConnectionError(
                "Output power control requires a verified inverter model"
            )
        feature = "output_power"
        try:
            async with self.lock, asyncio.timeout(120):
                self._check_controls()
                station_id, tree = self.station_id, deepcopy(self.get_tree())
                if self.output is None:
                    raise HoymilesConnectionError(
                        "Output power settings are unavailable"
                    )
                target = self._control_target(feature)
                if (
                    target is None
                    or target != self.target
                    or self._is_hiflow_target(target) != percentage
                ):
                    raise HoymilesConnectionError(
                        "Output control target changed or is ambiguous"
                    )

                def guard() -> None:
                    self._check_controls()
                    if (
                        self.station_id != station_id
                        or self._control_target(feature) != target
                    ):
                        raise HoymilesConnectionError("Device control target changed")
                    if self.get_tree() != tree:
                        raise HoymilesConnectionError("Output control device tree changed")

                cached = self.output
                fresh = await self._read(feature, target)
                guard()
                self._store(feature, fresh)
                if (fresh["action"], fresh["phases"]) != (
                    cached["action"],
                    cached["phases"],
                ):
                    raise HoymilesConnectionError(
                        "Output phase layout changed during preflight"
                    )
                expected = deepcopy(fresh)
                expected["values"]["total"] = value
                if not percentage:
                    output_write_data(fresh, value)
                if settings_equal(fresh, expected):
                    return
                if percentage:
                    await self.client.async_write_hiflow_output_settings(
                        station_id, value, guard=guard
                    )
                else:
                    await self.client.async_write_output_power_settings(
                        station_id, fresh, value, guard=guard
                    )
                if not await self._async_readback_matches(
                    feature,
                    target,
                    guard,
                    lambda actual: settings_equal(actual, expected),
                ):
                    raise HoymilesConnectionError(
                        "Device did not confirm the requested output power"
                    )
        except (HoymilesConnectionError, HoymilesAuthError, TimeoutError) as err:
            self._failure(feature, err)
            if isinstance(err, TimeoutError):
                raise HoymilesConnectionError(
                    "Output power operation timed out"
                ) from None
            raise
        finally:
            if not self.stopped:
                self.on_update()
