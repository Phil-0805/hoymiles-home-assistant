"""Explicit, read-only S-Miles Enduser response adapters.

Power is in W, energy in Wh. No Home relay codes or default measurements are
invented. ES flow nodes: grid=1, battery=2, solar=4, load=10, charger=50.
"""

from collections.abc import Mapping
from typing import Any

from .cloud_json import setting_integer
from .cloud_logging import CloudDiagnosticError
from .const import (
    CONF_ENDUSER_FLOW_DIRECTION,
    CONF_REVERSE_ENDUSER_BATTERY_FLOW,
    ENDUSER_FLOW_DIRECTIONS,
)
from .telemetry import number

ES_CLASSIFICATIONS = frozenset({4, 5, 100})
SUPPORTED_CLASSIFICATIONS = ES_CLASSIFICATIONS | {1}

type DeviceNode = dict[str, Any]
type Power = float | int


def normalize_tree(tree: object) -> list[DeviceNode]:
    """Canonicalize only app integer fields; retain all identity checks afterward."""
    if not isinstance(tree, list):
        raise CloudDiagnosticError(
            "invalid_enduser_tree", "Invalid Enduser device tree"
        )
    result: list[DeviceNode] = []
    pending: list[tuple[list[object], list[DeviceNode]]] = [(tree, result)]
    visited = 0
    while pending:
        nodes, destination = pending.pop()
        for node in nodes:
            visited += 1
            if visited > 4096 or not isinstance(node, dict):
                raise CloudDiagnosticError(
                    "invalid_enduser_tree", "Invalid Enduser device tree"
                )
            normalized = dict(node)
            for key in ("id", "type", "station_id"):
                if key in node:
                    normalized[key] = setting_integer(node[key], 2**31 - 1)
            children = node.get("children")
            if isinstance(children, list):
                normalized_children: list[DeviceNode] = []
                normalized["children"] = normalized_children
                pending.append((children, normalized_children))
            elif children is not None:
                raise CloudDiagnosticError(
                    "invalid_enduser_tree", "Invalid Enduser device children"
                )
            destination.append(normalized)
    return result


FLOW_DIRECTIONS = {"in": 1, "out": -1}
FLOW_STATES = frozenset(FLOW_DIRECTIONS) | {
    "missing",
    "invalid",
    "unknown_node",
    "no_edge",
    "bidirectional",
}
POWER_SIGNS = frozenset({"positive", "negative", "zero", "missing", "invalid"})


def flow_direction_option(options: Mapping[str, object]) -> str:
    """Keep the saved battery-only correction when upgrading an existing entry."""
    direction = options.get(CONF_ENDUSER_FLOW_DIRECTION)
    if isinstance(direction, str) and direction in ENDUSER_FLOW_DIRECTIONS:
        return direction
    return (
        "reverse_battery"
        if options.get(CONF_REVERSE_ENDUSER_BATTERY_FLOW) is True
        else "standard"
    )


def _flow_state(flows: object, node: int) -> str:
    """Classify direction without retaining any credentials or cloud payload."""
    if flows is None:
        return "missing"
    if not isinstance(flows, list) or len(flows) > 100:
        return "invalid"
    incoming = outgoing = False
    for flow in flows:
        if not isinstance(flow, dict):
            return "invalid"
        source, destination = flow.get("o"), flow.get("i")
        if (
            type(source) is not int
            or type(destination) is not int
            or source == destination
        ):
            return "invalid"
        if source not in {1, 2, 4, 10, 50} or destination not in {1, 2, 4, 10, 50}:
            return "unknown_node"
        incoming |= destination == node
        outgoing |= source == node
    if incoming == outgoing:
        return "bidirectional" if incoming else "no_edge"
    return "in" if incoming else "out"


def _power_sign(raw_value: object, power: Power | None) -> str:
    if power is None:
        return "missing" if raw_value is None else "invalid"
    if power == 0:
        return "zero"
    return "positive" if power > 0 else "negative"


def _directed(value: Power | None, direction: int | None) -> Power | None:
    if value == 0:
        return 0
    if value is None or direction is None:
        return None
    return abs(value) * direction


def _grid_balance_corrections(
    grid: Power | None, pv: Power | None, load: Power | None, battery: Power | None
) -> tuple[bool, bool]:
    """Return whether the grid and battery signs need correcting."""
    if not grid or pv is None or load is None or battery is None or pv < 0 or load < 0:
        return False, False
    tolerance = min(10, abs(grid) * 0.01)
    demand = float(load) - pv
    if (
        abs(demand + battery - grid) <= tolerance
        or abs(demand - battery - grid) <= tolerance
    ):
        return False, False
    if abs(demand + battery + grid) <= tolerance:
        return True, False
    # Issue #90: both reported directions can disagree with import and charging.
    reverse_both = (
        demand > 0
        and grid < 0
        and battery < 0
        and abs(demand - battery + grid) <= tolerance
    )
    return reverse_both, reverse_both


def parse_live(
    payload: object,
    classification: object,
    *,
    reverse_battery_flow: bool = False,
    reverse_grid_flow: bool = False,
) -> dict[str, Any]:
    """Normalize only the evidenced fields for the selected station schema."""
    if (
        type(classification) is not int
        or classification not in SUPPORTED_CLASSIFICATIONS
    ):
        raise CloudDiagnosticError(
            "unsupported_profile_operation",
            "Unsupported Enduser station classification",
        )
    if not isinstance(payload, dict) or number(payload.get("con")) not in (0, 1):
        raise CloudDiagnosticError(
            "invalid_live_data", "Invalid Enduser connection state"
        )
    es = classification in ES_CLASSIFICATIONS
    block = payload.get("es" if es else "power")
    connected = number(payload["con"]) == 1
    if connected and not isinstance(block, dict):
        raise CloudDiagnosticError("invalid_live_data", "Missing Enduser power block")
    block = block if isinstance(block, dict) else {}
    power: dict[str, Power] = {}
    result: dict[str, Any] = {
        "con": int(connected),
        "dly": number(payload.get("dly")),
        "power": power,
        "_enduser_schema": "es" if es else "power",
    }
    pv = number(block.get("pp" if es else "pv"))
    # An explicit offline zero is valid; old nonzero offline values are not.
    if pv is not None and (connected or pv == 0):
        power["pv"] = abs(pv)
    if not connected:
        return result
    load = number(block.get("lp" if es else "load"))
    if load is not None:
        power["load"] = abs(load)
    flows = payload.get("flow")
    grid_flow = _flow_state(flows, 1)
    grid_direction = FLOW_DIRECTIONS.get(grid_flow)
    # Canonical grid power: import positive, export negative.
    raw_grid_value = block.get("gp" if es else "grid")
    raw_grid = number(raw_grid_value)
    if grid_direction is not None and not (es and reverse_grid_flow):
        grid_direction = -grid_direction
    grid = _directed(raw_grid, grid_direction)
    if es:
        battery_flow = _flow_state(flows, 2)
        raw_battery = block.get("bp")
        battery_power = number(raw_battery)
        battery_direction = FLOW_DIRECTIONS.get(battery_flow)
        if reverse_battery_flow and battery_direction is not None:
            battery_direction = -battery_direction
        inferred_from_house_load = inferred_from_pv_and_house_load = False
        if (
            battery_flow == "no_edge"
            and isinstance(flows, list)
            and raw_grid == 0
            and ("sp" not in block or number(block["sp"]) == 0)
            and pv is not None
            and load is not None
            and pv >= 0
            and load >= 0
            and battery_power is not None
            and battery_power != 0
        ):
            magnitude = abs(battery_power)
            balance = pv - load
            # Grid edges can occur at zero measured grid power. The balance
            # uses the measurements and excludes flows involving the charger.
            house_grid_pv_flows = all(
                edge["o"] in {1, 4, 10} and edge["i"] in {1, 4, 10} for edge in flows
            )
            inferred_from_house_load = (
                pv == 0 and house_grid_pv_flows and magnitude == load
            )
            inferred_from_pv_and_house_load = (
                pv > 0
                and house_grid_pv_flows
                and abs(abs(balance) - magnitude) <= min(10, magnitude * 0.01)
            )
            if inferred_from_house_load or inferred_from_pv_and_house_load:
                battery_direction = 1 if balance > 0 else -1
        battery = _directed(battery_power, battery_direction)
        corrected_grid = corrected_battery = False
        if (
            not reverse_grid_flow
            and not reverse_battery_flow
            and ("sp" not in block or number(block["sp"]) == 0)
            and _flow_state(flows, 50) == "no_edge"
        ):
            corrected_grid, corrected_battery = _grid_balance_corrections(
                grid, pv, load, battery
            )
        if corrected_grid and grid is not None:
            grid = -grid
        if corrected_battery and battery is not None:
            battery = -battery
        result["_enduser_battery_direction"] = {
            "flow": battery_flow,
            "reported_power_sign": _power_sign(raw_battery, battery_power),
            "flow_reversed": reverse_battery_flow,
            "inferred_from_house_load": inferred_from_house_load,
            "inferred_from_pv_and_house_load": inferred_from_pv_and_house_load,
            "corrected_from_power_balance": corrected_battery,
        }
        if battery is not None:
            # Canonical battery power: charge positive, discharge negative.
            power["bat"] = battery
            result["_enduser_activity"] = (
                "charging" if battery > 0 else "discharging" if battery < 0 else "idle"
            )
        result["_enduser_grid_direction"] = {
            "flow": grid_flow,
            "reported_power_sign": _power_sign(raw_grid_value, raw_grid),
            "flow_reversed": reverse_grid_flow,
            "corrected_from_power_balance": corrected_grid,
        }
        soc = number(payload.get("soc"))
        if soc is not None and 0 <= soc <= 100:
            result["soc"] = soc
    if grid is not None:
        power["grid"] = grid
    return result


def parse_totals(payload: object) -> dict[str, Power]:
    """Keep explicit standard generation totals; never substitute ES counters."""
    if not isinstance(payload, dict):
        raise CloudDiagnosticError("unexpected_response", "Invalid Enduser totals")
    totals = {}
    for key in ("today_eq", "month_eq", "year_eq", "total_eq"):
        value = number(payload.get(key))
        if value is not None and value >= 0:
            totals[key] = value
    # pv_eq and storage/grid counters refer to other periods/quantities.
    return totals
