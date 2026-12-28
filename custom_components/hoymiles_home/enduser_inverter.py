"""Optional Enduser inverter operating status from the cloud detail view."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, tzinfo
import re
from typing import Any, Literal, Protocol

from homeassistant.core import HomeAssistant

from .cloud_json import decode_json, setting_integer
from .const import STATION_INTERVAL
from .errors import HoymilesError

type OperatingMode = Literal["on_grid", "off_grid", "bypass"]

OPERATING_MODES: tuple[OperatingMode, ...] = ("on_grid", "off_grid", "bypass")
_LABELS: dict[str, OperatingMode] = {
    "on-grid mode": "on_grid",
    "netzgebundener modus": "on_grid",
    "off-grid mode": "off_grid",
    "bypass mode": "bypass",
}
_TREE_INTERVAL = timedelta(hours=1)
_MAX_AGE = 3 * STATION_INTERVAL


@dataclass(frozen=True)
class InverterTarget:
    """Address of the one identified storage inverter on this plant."""

    identity: int
    serial: str


class _InverterStatusClient(Protocol):
    async def async_device_tree(self, station_id: int) -> list[dict[str, Any]]: ...

    async def async_enduser_inverter_status(
        self, station_id: int, target: InverterTarget
    ) -> object: ...


@dataclass(frozen=True)
class InverterStatus:
    """Allowlisted operating mode at the cloud's measurement time."""

    mode: OperatingMode
    timestamp: datetime

    def is_fresh(self, now: datetime) -> bool:
        return -timedelta(seconds=30) <= now - self.timestamp <= _MAX_AGE


def inverter_target(tree: list[dict[str, object]], station_id: int) -> InverterTarget | None:
    """Select one type-6 inverter from the already validated Enduser tree."""
    pending = list(tree)
    candidates = []
    while pending:
        node = pending.pop()
        if "sid" in node and setting_integer(node["sid"], 2**31 - 1) != station_id:
            return None
        if node["type"] in {6, 12}:
            candidates.append(node)
        if isinstance(children := node.get("children"), list):
            pending.extend(children)
    if len(candidates) != 1 or candidates[0]["type"] != 6:
        return None
    node = candidates[0]
    extension = node.get("extend_data")
    extension = extension if isinstance(extension, dict) else {}
    identity = setting_integer(extension.get("id") or node["id"], 2**31 - 1)
    serial = extension.get("sn") or node.get("sn")
    if not identity or not isinstance(serial, str) or not re.fullmatch(
        r"[0-9A-Fa-f]{12,24}", serial
    ):
        return None
    return InverterTarget(identity, serial.upper())


def parse_inverter_status(data: object, timezone: tzinfo) -> InverterStatus | None:
    """Normalize the displayed state without guessing numeric codes or power."""
    if isinstance(data, str):
        data = decode_json(data)
    if not isinstance(data, dict):
        return None
    if "invalid" in data and setting_integer(data["invalid"], 1) != 0:
        return None
    rows = data.get("list")
    timestamp = data.get("last_data_time")
    if (
        not isinstance(rows, list)
        or len(rows) > 256
        or not isinstance(timestamp, str)
        or not 19 <= len(timestamp) <= 35
        or timestamp[10] not in "T "
    ):
        return None
    records = [row for row in rows if isinstance(row, dict) and row.get("key") == "inv_state"]
    if len(records) != 1:
        return None
    label = records[0].get("fmt_val") or records[0].get("val")
    mode = _LABELS.get(label.strip().casefold()) if isinstance(label, str) else None
    if mode is None:
        return None
    try:
        stamp = datetime.fromisoformat(timestamp)
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone)
            if stamp.utcoffset() != stamp.replace(fold=1).utcoffset():
                return None
        return InverterStatus(mode, stamp.astimezone(UTC))
    except (ValueError, OverflowError):
        return None


class EnduserInverterStatusPoller:
    """Coalesce optional reads and preserve the rest of the station's updates."""

    def __init__(
        self,
        hass: HomeAssistant,
        client: _InverterStatusClient,
        station_id: int,
        timezone: tzinfo,
        active: Callable[[], bool],
        notify: Callable[[], None],
    ) -> None:
        self._hass = hass
        self._client = client
        self._station_id = station_id
        self._timezone = timezone
        self._active = active
        self._notify = notify
        self._target: InverterTarget | None = None
        self._sample: InverterStatus | None = None
        self._outcome = "not_requested"
        self._task: asyncio.Task[None] | None = None
        self._next_read = self._next_tree = datetime.min.replace(tzinfo=UTC)

    @property
    def sample(self) -> InverterStatus | None:
        if self._sample is not None and self._sample.is_fresh(datetime.now(UTC)):
            return self._sample
        return None

    @property
    def outcome(self) -> str:
        if self._sample is not None:
            return "available" if self.sample is not None else "stale"
        return self._outcome

    def start(self, now: datetime) -> None:
        if (
            self._active()
            and now >= self._next_read
            and (self._target is not None or now >= self._next_tree)
            and (self._task is None or self._task.done())
        ):
            self._task = self._hass.async_create_background_task(
                self._async_poll(now), "Hoymiles Enduser inverter status"
            )

    async def async_shutdown(self) -> None:
        if self._task is not None and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def _async_poll(self, now: datetime) -> None:
        sample = None
        outcome = "no_unique_inverter"
        try:
            if now >= self._next_tree:
                self._target = None
                try:
                    async with asyncio.timeout(12):
                        tree = await self._client.async_device_tree(self._station_id)
                    self._target = inverter_target(tree, self._station_id)
                finally:
                    self._next_tree = datetime.now(UTC) + _TREE_INTERVAL
            if self._target is not None and self._active():
                async with asyncio.timeout(12):
                    raw = await self._client.async_enduser_inverter_status(
                        self._station_id, self._target
                    )
                sample = parse_inverter_status(raw, self._timezone)
                outcome = "unrecognized"
        except (HoymilesError, TimeoutError):
            outcome = "request_failed"
        finally:
            self._next_read = datetime.now(UTC) + STATION_INTERVAL
        if self._active():
            self._sample = sample
            self._outcome = outcome
            self._notify()
