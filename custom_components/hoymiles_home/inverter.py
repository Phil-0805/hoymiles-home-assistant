"""Conservative microinverter metadata from the cloud device tree."""

from __future__ import annotations

import re
from typing import Any, NotRequired, TypedDict

from .const import DEFAULT_PORT_COUNT

# Only an explicit model number is evidence of a model/physical input count.
# Serial numbers, numeric model IDs and installed PV modules are not equivalent.
_HMS_MODEL = re.compile(r"\bHMS-\d+(?:DW|W)?-([124])(?:WB|T)\b", re.IGNORECASE)
HIFLOW_800_MODEL = "HF-800-WB"
_HIFLOW_800 = re.compile(r"\bHF-?800-?WB\b", re.IGNORECASE)
# HMT-1800/2250-6T: six physical PV inputs (three MPPTs, two inputs each).
# Model/port recognition does not extend the HMS-only control target below.
_HMT_MODEL = re.compile(r"\bHMT-(?:1800|2250)-(6)T\b", re.IGNORECASE)

MODEL_DISCOVERY_REASONS = frozenset(
    {
        "empty_data",
        "unexpected_data_type",
        "candidate_missing",
        "ambiguous_candidate",
        "invalid_identity_type",
        "identity_mismatch",
        "serial_mismatch",
        "model_missing",
        "invalid_model_type",
        "unsupported_model",
        "authentication",
        "rate_limited",
        "connection",
        "timeout",
        "transport_error",
        "http_error",
        "cloud_rejected",
        "redirect_rejected",
        "invalid_json",
        "unexpected_response",
        "session_expired",
        "client_update_required",
        "home_app_required",
        "unexpected_error",
    }
)


def model_metadata_reason(candidate: Any, original: dict[str, Any]) -> str | None:
    """Explain rejected metadata without returning private values or field names."""
    if candidate is None or candidate == {}:
        return "empty_data"
    if not isinstance(candidate, dict):
        return "unexpected_data_type"
    if "id" in candidate:
        if type(candidate["id"]) is not int:
            return "invalid_identity_type"
        if candidate["id"] != original["id"]:
            return "identity_mismatch"
    if original.get("sn") and candidate.get("sn") and original["sn"] != candidate["sn"]:
        return "serial_mismatch"
    if inverter_model(candidate) != "Hoymiles microinverter":
        return None
    fields = [
        candidate[key]
        for key in ("model_no", "model", "model_name", "name")
        if key in candidate and candidate[key] not in (None, "")
    ]
    if not fields:
        return "model_missing"
    return (
        "unsupported_model"
        if any(isinstance(value, str) for value in fields)
        else "invalid_model_type"
    )


def inverter_model(inverter: dict[str, Any]) -> str:
    """Use an explicit supported model, otherwise avoid a specific device claim."""
    for key in ("model_no", "model", "model_name", "name"):
        value = inverter.get(key)
        if isinstance(value, str):
            model = value.strip()
            if key != "name" and (
                _HIFLOW_800.fullmatch(model) or model.casefold() == "hiflow 800"
            ):
                return HIFLOW_800_MODEL
            for pattern in (_HMS_MODEL, _HMT_MODEL):
                if match := pattern.search(value):
                    return match.group(0).upper()
    return "Hoymiles microinverter"


def inverter_ports(inverter: dict[str, Any]) -> range:
    """Derive physical inputs from a known model; retain legacy probes if unknown."""
    model = inverter_model(inverter)
    match = _HMS_MODEL.fullmatch(model) or _HMT_MODEL.fullmatch(model)
    count = int(match.group(1)) if match else DEFAULT_PORT_COUNT
    return range(1, count + 1)


class StandaloneInverter(TypedDict):
    id: int
    model: NotRequired[str]


class StandaloneTarget(TypedDict):
    inverter: StandaloneInverter
    devices: tuple[tuple[int, int], ...]


def standalone_hms_target(
    tree: object, enriched: object = None, *, station_id: int | None = None
) -> StandaloneTarget | None:
    """Return a verified target; diagnostics use exactly the same assessment."""
    return standalone_hms_assessment(tree, enriched, station_id=station_id)[0]


def _has_storage(value: object) -> bool:
    """Treat storage anywhere in the tree as a veto, including conflicting metadata."""
    if isinstance(value, dict):
        return value.get("type") == 12 or any(_has_storage(v) for v in value.values())
    return isinstance(value, list) and any(_has_storage(v) for v in value)


def pv_only_topology(tree: object, *, station_id: int | None = None) -> bool:
    """Check topology only, never infer a model or authorize a control target."""
    identities = set()
    inverters = 0

    def visit(nodes: object) -> bool:
        nonlocal inverters
        if not isinstance(nodes, list) or not nodes:
            return False
        for node in nodes:
            if not isinstance(node, dict):
                return False
            kind, identity = node.get("type"), node.get("id")
            if (
                type(kind) is not int
                or kind not in (1, 2, 3)
                or type(identity) is not int
                or identity <= 0
                or (kind, identity) in identities
                or (
                    station_id is not None
                    and any(
                        key in node
                        and (type(node[key]) is not int or node[key] != station_id)
                        for key in ("sid", "station_id")
                    )
                )
            ):
                return False
            identities.add((kind, identity))
            inverters += kind == 3
            for key in ("devices", "children"):
                children = node.get(key)
                if children is not None and children != [] and not visit(children):
                    return False
        return True

    return not _has_storage(tree) and visit(tree) and inverters > 0


def added_pv_inverters(
    previous: Any, current: Any, station_id: int
) -> list[dict[str, Any]]:
    """Find additions in two validated PV trees with stable existing inverter IDs."""
    if not (
        pv_only_topology(previous, station_id=station_id)
        and pv_only_topology(current, station_id=station_id)
    ):
        return []

    def index(tree: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
        pending = list(tree)
        result = {}
        while pending:
            node = pending.pop()
            if node["type"] == 3:
                result[node["id"]] = node
            pending.extend(node.get("devices") or [])
            pending.extend(node.get("children") or [])
        return result

    old, new = index(previous), index(current)
    if any(
        identity not in new or node.get("sn") != new[identity].get("sn")
        for identity, node in old.items()
    ):
        return []
    additions = [node for identity, node in new.items() if identity not in old]
    if any(
        node.get("sn") is not None and not isinstance(node["sn"], str)
        for node in additions
    ):
        return []
    return additions


def standalone_hms_assessment(
    tree: object, enriched: object = None, *, station_id: int | None = None
) -> tuple[StandaloneTarget | None, str]:
    """Recognize one explicit HMS with optional DTU/repeater nodes."""
    return _standalone_assessment(tree, enriched, station_id=station_id)


def standalone_output_target(
    tree: object, enriched: object, *, station_id: int
) -> StandaloneTarget | None:
    """Recognize a standalone inverter with a known output protocol."""
    target, _ = _standalone_assessment(
        tree, enriched, station_id=station_id, allow_hiflow=True
    )
    return target


def standalone_pv_read_target(
    tree: object, *, station_id: int
) -> StandaloneTarget | None:
    """Validate a single inverter for a station read without assuming its model."""
    target, _ = _standalone_assessment(
        tree, None, station_id=station_id, topology_only=True
    )
    return target


def _standalone_assessment(
    tree: object,
    enriched: object,
    *,
    station_id: int | None,
    allow_hiflow: bool = False,
    topology_only: bool = False,
) -> tuple[StandaloneTarget | None, str]:
    inverters: list[StandaloneInverter] = []
    identities: set[tuple[int, int]] = set()
    reason = "no_inverter"

    def supported(model: str) -> bool:
        return bool(_HMS_MODEL.fullmatch(model)) or (
            allow_hiflow and model == HIFLOW_800_MODEL
        )

    def model_for(node: dict[str, Any]) -> str | None:
        nonlocal reason
        model = inverter_model(node)
        if supported(model):
            return model
        # Supplemental metadata may supply a model, never a device identity or
        # topology. It must still describe this exact original Home-tree node.
        if not isinstance(enriched, list):
            reason = "missing_model_metadata"
            return None
        candidates = [
            item
            for item in enriched
            if isinstance(item, dict)
            and type(item.get("id")) is int
            and item["id"] == node["id"]
        ]
        if len(candidates) != 1:
            reason = (
                "missing_model_metadata"
                if not candidates
                else "ambiguous_model_metadata"
            )
            return None
        candidate = candidates[0]
        discovery = candidate.get("_model_discovery")
        if (
            type(candidate.get("type")) is not int
            or candidate["type"] != 3
            or candidate.get("sn") != node.get("sn")
            or not isinstance(discovery, dict)
            or discovery.get("result") != "identified"
            or discovery.get("source") not in {"web_tree", "micro_detail"}
        ):
            reason = "unverified_model_metadata"
            return None
        model = inverter_model(candidate)
        reason = "unsupported_model"
        return model if supported(model) else None

    def visit(nodes: object) -> bool:
        nonlocal reason
        if not isinstance(nodes, list) or not nodes:
            reason = "invalid_children"
            return False
        for node in nodes:
            if not isinstance(node, dict):
                reason = "invalid_node"
                return False
            if station_id is not None and any(
                key in node and (type(node[key]) is not int or node[key] != station_id)
                for key in ("sid", "station_id")
            ):
                reason = "station_mismatch"
                return False
            kind, identity = node.get("type"), node.get("id")
            if type(kind) is not int or kind not in (1, 2, 3):
                reason = "unsupported_device_type"
                return False
            if type(identity) is not int or identity <= 0:
                reason = "invalid_device_id"
                return False
            if (kind, identity) in identities:
                reason = "duplicate_device"
                return False
            identities.add((kind, identity))
            if kind == 3:
                inverter: StandaloneInverter = {"id": identity}
                if not topology_only:
                    model = model_for(node)
                    if model is None:
                        return False
                    inverter["model"] = model
                inverters.append(inverter)
            # Home DevicesDTO nests physical nodes in `devices`; the web
            # tree uses `children`. Both must be checked, including conflicts.
            for key in ("children", "devices"):
                children = node.get(key)
                if children is not None and children != [] and not visit(children):
                    return False
        return True

    if _has_storage(tree):
        return None, "storage_present"
    if not isinstance(tree, list):
        return None, "unsupported_tree_shape"
    if not tree:
        return None, "empty_tree"
    if not visit(tree):
        return None, reason
    if len(inverters) != 1:
        return None, "no_inverter" if not inverters else "multiple_inverters"
    return {
        "inverter": inverters[0],
        "devices": tuple(sorted(identities)),
    }, "recognized"
