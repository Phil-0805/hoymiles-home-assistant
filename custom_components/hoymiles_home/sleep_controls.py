"""Explicit, command-only AC battery sleep/wake controls; no periodic reads."""

import asyncio
from copy import deepcopy
import re

from .errors import HoymilesConnectionError, HoymilesSettingsError


def assess_sleep_target(tree, station_id):
    """Return one valid type-12 controller and a fixed diagnostic reason."""
    if type(station_id) is not int or station_id <= 0:
        return None, "invalid_station"
    if not isinstance(tree, list):
        return None, "invalid_tree"
    if not tree:
        return None, "empty_tree"
    target = None
    ambiguous = False
    pending = list(tree)
    visited = 0
    while pending:
        visited += 1
        if visited > 4096:
            return None, "tree_too_large"
        node = pending.pop()
        if not isinstance(node, dict):
            return None, "invalid_tree"
        if any(
            key in node and (type(node[key]) is not int or node[key] != station_id)
            for key in ("sid", "station_id")
        ):
            return None, "station_mismatch"
        if "type" in node and type(node["type"]) is not int:
            return None, "invalid_device_type"
        if node.get("type") == 12:
            serial = node.get("sn")
            if (
                not isinstance(serial, str)
                or not re.fullmatch(r"[0-9A-Fa-f]{12,24}", serial)
                or len(set(serial.lower())) == 1
                and serial[0].lower() in "0f"
            ):
                return None, "invalid_controller_address"
            ambiguous |= target is not None
            target = serial
        # Home DevicesDTO uses devices; other station trees use children.
        for key in ("children", "devices"):
            children = node.get(key)
            if children is None:
                continue
            if not isinstance(children, list):
                return None, "invalid_tree"
            pending.extend(children)
    if ambiguous:
        return None, "multiple_controllers"
    if target is None:
        return None, "no_controller"
    return target, "ready"


def sleep_target(tree, station_id):
    """Return only the confirmed local controller address."""
    return assess_sleep_target(tree, station_id)[0]


class BatterySleepControls:
    """Serialize explicit commands and revalidate local context at every await."""

    def __init__(self, coordinator):
        self.coordinator = coordinator
        self.lock = asyncio.Lock()
        self.tasks = set()

    @property
    def available(self):
        return self.availability_status() == "ready"

    def availability_status(self):
        """Explain button availability without exposing controller addresses."""
        c = self.coordinator
        if not c.home_features:
            return "unsupported_profile"
        if not c.sleep_controls:
            return "disabled"
        if not c.controls_active:
            return "stopped"
        return assess_sleep_target(c.device_tree, c.station_id)[1]

    async def async_command(self, sleep):
        c = self.coordinator
        if type(sleep) is not bool or not self.available:
            raise HoymilesSettingsError(
                "no_unique_target",
                "Battery sleep/wake is not enabled for one controller",
            )
        station_id, tree = c.station_id, deepcopy(c.device_tree)
        serial = sleep_target(tree, station_id)

        def guard():
            if (
                not self.available
                or c.station_id != station_id
                or c.device_tree != tree
                or sleep_target(c.device_tree, c.station_id) != serial
            ):
                raise HoymilesSettingsError(
                    "no_unique_target", "Battery command permission or target changed"
                )

        task = asyncio.current_task()
        self.tasks.add(task)
        try:
            async with self.lock, asyncio.timeout(90):
                guard()
                # Fresh authenticated read of the same station under the lock.
                # No settings snapshot is invented for these one-shot commands.
                fresh_tree = await c.client.async_device_tree(station_id)
                guard()
                if sleep_target(fresh_tree, station_id) != serial:
                    raise HoymilesSettingsError(
                        "no_unique_target",
                        "Fresh battery controller identity was not confirmed",
                    )
                await c.client.async_battery_sleep_command(serial, sleep, guard=guard)
                guard()
        except TimeoutError:
            raise HoymilesConnectionError(
                "Battery command confirmation timed out; check the app before trying again"
            ) from None
        finally:
            self.tasks.discard(task)

    async def async_shutdown(self):
        tasks = tuple(self.tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
