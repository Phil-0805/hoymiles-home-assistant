"""Allowlisted telemetry diagnostics without account or device identifiers."""

from typing import Any

from homeassistant.core import HomeAssistant

from .const import HIFLOW_OUTPUT_POWER_ACTION
from .coordinator import HoymilesConfigEntry
from .device_settings import DeviceSettings
from .output_power import OutputPowerSettings
from .inverter import (
    MODEL_DISCOVERY_REASONS,
    inverter_model,
    inverter_ports,
    standalone_hms_assessment,
)
from .battery import work_mode_upper_soc, writable_modes
from .enduser import FLOW_STATES, POWER_SIGNS
from .telemetry import (
    battery_activity,
    live_power,
    number,
    pv_power_details,
    status_codes,
)
from .errors import SETTINGS_ERROR_REASONS, SETTINGS_DIAGNOSTIC_FIELDS


def _enduser_grid_diagnostics(direction: object) -> dict[str, object] | None:
    if not isinstance(direction, dict):
        return None
    flow = direction.get("flow")
    sign = direction.get("reported_power_sign")
    return {
        "flow": flow if type(flow) is str and flow in FLOW_STATES else None,
        "reported_power_sign": (
            sign if type(sign) is str and sign in POWER_SIGNS else None
        ),
        "flow_reversed": direction.get("flow_reversed") is True,
        "corrected_from_power_balance": (
            direction.get("corrected_from_power_balance") is True
        ),
    }


def _settings_error_diagnostics(
    manager: object, feature: str
) -> dict[str, object] | None:
    errors = getattr(manager, "last_error", {})
    error = errors.get(feature) if isinstance(errors, dict) else None
    if not isinstance(error, dict):
        return None
    reason = error.get("reason")
    result: dict[str, object] = {
        "reason": (
            reason
            if type(reason) is str and reason in SETTINGS_ERROR_REASONS
            else "connection"
        )
    }
    shape = error.get("response_shape")
    kinds = {
        "object",
        "array",
        "string",
        "integer",
        "number",
        "boolean",
        "null",
        "other",
    }
    fields = SETTINGS_DIAGNOSTIC_FIELDS
    if isinstance(shape, dict):
        kind = shape.get("type")
        field_types = shape.get("field_types", {})
        result["response_shape"] = {
            "type": kind if type(kind) is str and kind in kinds else "other",
            "field_types": (
                {
                    key: value
                    for key, value in field_types.items()
                    if key in fields and type(value) is str and value in kinds
                }
                if isinstance(field_types, dict)
                else {}
            ),
        }
    return result


def _cutoff_diagnostics(manager: DeviceSettings | None) -> dict[str, object]:
    """Only fixed status and cutoff percentages, never controller addresses."""
    statuses = {"pending", "disabled", "readable", "unavailable", "no_unique_target"}
    status = getattr(manager, "status", {}).get("cutoffs", "disabled")
    values = getattr(manager, "cutoffs", None) or {}
    return {
        "enabled": getattr(manager, "enabled", False) is True,
        "status": status if status in statuses else "unavailable",
        "source": "android_action_1537",
        "last_error": _settings_error_diagnostics(manager, "cutoffs"),
        "target_selected": (
            manager is not None
            and manager.enabled
            and manager._target("cutoffs") is not None
        ),
        "discharge_cutoff_soc": number(values.get("sl")),
        "charge_cutoff_soc": number(values.get("sh")),
    }


def _output_power_diagnostics(manager: OutputPowerSettings | None) -> dict[str, object]:
    statuses = {
        "pending",
        "disabled",
        "readable",
        "unavailable",
        "no_unique_target",
        "waiting_for_live",
    }
    status = getattr(manager, "status", {}).get("output_power", "disabled")
    data = getattr(manager, "output", None) or {}
    phases = data.get("phases", [])
    action = data.get("action")
    percentage = action == HIFLOW_OUTPUT_POWER_ACTION
    power = number(data.get("values", {}).get("total"))
    return {
        "enabled": getattr(manager, "enabled", False) is True,
        "status": status if status in statuses else "unavailable",
        "read_only": getattr(manager, "read_only", False) is True,
        "last_error": _settings_error_diagnostics(manager, "output_power"),
        "action": (
            action
            if type(action) is int and action in {HIFLOW_OUTPUT_POWER_ACTION, 84, 1532}
            else None
        ),
        "phases": [
            phase for phase in phases if type(phase) is str and phase in {"A", "B", "C"}
        ],
        "power_w": None if percentage else power,
        "maximum_w": None if percentage else number(data.get("limits", {}).get("total")),
        "power_percent": power if percentage else None,
        "value_status": (
            manager.display_status() if manager is not None else "unavailable"
        ),
        "polling_paused": getattr(manager, "polling_paused", False) is True,
        "last_confirmed_age_seconds": (
            manager.confirmed_age_seconds() if manager is not None else None
        ),
    }


def _device_settings_diagnostics(manager: DeviceSettings | None) -> dict[str, object]:
    statuses = {"pending", "disabled", "readable", "unavailable", "no_unique_target"}
    status = getattr(manager, "status", {})
    return {
        "enabled": getattr(manager, "enabled", False) is True,
        "target_selected": (
            manager is not None
            and manager.enabled
            and manager._target("lighting") is not None
        ),
        **{
            feature: {
                "status": (
                    status.get(feature)
                    if status.get(feature) in statuses
                    else "unavailable"
                ),
                "last_error": _settings_error_diagnostics(manager, feature),
            }
            for feature in ("heating", "lighting")
        },
    }


def _battery_diagnostics(settings: dict[str, Any]) -> dict[str, object]:
    """Export availability and selected numbers, never error text or payloads."""
    method = settings.get("request_method")
    active = settings.get("active_settings", {})
    if not isinstance(active, dict):
        active = {}
    modes = settings.get("available_modes")
    modes = modes if isinstance(modes, list) else []
    modes = [
        mode for mode in modes if type(mode) is int and mode in {1, 2, 3, 4, 5, 6, 7, 8}
    ]
    return {
        "readable": settings.get("readable") is True,
        "writable": settings.get("writable") is True,
        "request_method": (
            method if method in {"station_action_83", "station", "device"} else None
        ),
        "used_work_mode_fallback": bool(settings.get("work_mode_request_error")),
        "has_error": bool(settings.get("error")),
        "mode": number(settings.get("mode")),
        "reserve_soc": number(active.get("reserve_soc")),
        "work_mode_upper_soc": work_mode_upper_soc(settings),
        "max_power": number(active.get("max_power")),
        "available_modes": modes,
        "mode_control": (
            "multiple_modes"
            if len(writable_modes(settings)) > 1
            else "single_or_no_mode"
        ),
        "max_power_unit_verified": False,
        "active_numeric_fields": {
            key: number(active[key])
            for key in ("reserve_soc", "soc_l", "soc_h", "max_power", "pc", "pd")
            if key in active
        },
    }


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: HoymilesConfigEntry
) -> dict[str, object]:
    """Expose selected numeric values; never export raw payloads or config data."""
    coordinator = entry.runtime_data
    profile = getattr(getattr(coordinator, "client", None), "profile", "home")
    statuses = {
        "identified",
        "unresolved",
        "none",
        "home_tree",
        "web_tree",
        "micro_detail",
        "unavailable",
        "no_model",
    }
    inverters = []
    for inverter in coordinator.inverters:
        discovery = inverter.get("_model_discovery", {})
        safe_discovery: dict[str, str | bool] = {
            key: value
            for key, value in discovery.items()
            if key in {"result", "source", "web_tree", "detail"}
            and isinstance(value, str)
            and value in statuses
        }
        for key in ("web_tree_reason", "detail_reason"):
            value = discovery.get(key)
            if isinstance(value, str) and value in MODEL_DISCOVERY_REASONS:
                safe_discovery[key] = value
        if discovery.get("timeout") is True:
            safe_discovery["timeout"] = True
        poller = getattr(coordinator, "module_polling", None)
        telemetry = (
            {"telemetry": poller.diagnostics(inverter["id"], inverter_ports(inverter))}
            if profile == "home" and poller is not None
            else {}
        )
        inverters.append(
            {
                **telemetry,
                "model": inverter_model(inverter),
                "queried_pv_ports": (
                    list(inverter_ports(inverter)) if profile == "home" else []
                ),
                "discovery": safe_discovery,
            }
        )
    data = getattr(coordinator, "data", None) or {}
    live = data.get("live", {})
    target, standalone_reason = standalone_hms_assessment(
        getattr(coordinator, "device_tree", []),
        coordinator.inverters,
        station_id=getattr(coordinator, "station_id", None),
    )
    standalone = target is not None
    sleep_controls = getattr(coordinator, "battery_sleep", None)
    status_poller = getattr(coordinator, "enduser_inverter_status", None)
    inverter_status = status_poller.sample if status_poller is not None else None
    direction = live.get("_enduser_battery_direction")
    direction = direction if isinstance(direction, dict) else {}
    flow = direction.get("flow")
    power_sign = direction.get("reported_power_sign")
    inferred_from_house_load = direction.get("inferred_from_house_load") is True
    inferred_from_pv_and_house_load = (
        direction.get("inferred_from_pv_and_house_load") is True
    )
    corrected_from_power_balance = direction.get("corrected_from_power_balance") is True
    enduser_activity_source = "enduser_flow"
    if inferred_from_house_load:
        enduser_activity_source = "enduser_house_load"
    elif inferred_from_pv_and_house_load:
        enduser_activity_source = "enduser_pv_and_house_load"
    elif corrected_from_power_balance:
        enduser_activity_source = "enduser_power_balance"
    return {
        "client_profile": (
            profile if profile in {"home", "installer", "enduser"} else "unknown"
        ),
        "device_tree_required": profile != "enduser",
        "enduser_inverter_status": {
            "enabled": status_poller is not None,
            "status": status_poller.outcome if status_poller is not None else "disabled",
            "operating_mode": inverter_status.mode if inverter_status is not None else None,
        },
        "live_schema": (
            live.get("_enduser_schema")
            if live.get("_enduser_schema") in {"es", "power"}
            else "home_or_installer"
        ),
        "inverters": inverters,
        "polling": {
            "standalone_hms_recognized": standalone,
            "standalone_hms_reason": standalone_reason,
            "model_discovery_recovery_pending": getattr(
                coordinator, "_model_retry_at", None
            )
            is not None,
            "model_discovery_recovery_attempts": min(
                2, max(0, getattr(coordinator, "_model_retry_count", 0))
            ),
            "model_discovery_activity_rearmed": getattr(
                coordinator, "_model_activity_rearmed", False
            )
            is True,
            "model_discovery_activity_attempts": min(
                2, max(0, getattr(coordinator, "_model_retry_count", 0) - 2)
            ),
            "live_available": (
                data.get("live_available", bool(live)) is True
                and getattr(coordinator, "_live_unavailable_reason", None) != "dns_error"
            ),
            "live_showing_last_confirmed": data.get("live_last_confirmed_at") is not None,
            "live_unavailable_reason": (
                getattr(coordinator, "_live_unavailable_reason", None)
                if getattr(coordinator, "_live_unavailable_reason", None)
                in {
                    "missing_uri",
                    "live_no_measurements",
                    "invalid_live_data",
                    "live_poll_delayed",
                    "dns_error",
                }
                else None
            ),
            "battery_reads_applicable": getattr(
                coordinator, "battery_reads_applicable", not standalone
            )
            is True,
            "battery_read_applicability_reason": (
                getattr(coordinator, "battery_read_applicability_reason", None)
                if getattr(coordinator, "battery_read_applicability_reason", None)
                in {"standalone_hms", "station_pv_without_battery", "not_excluded"}
                else None
            ),
            "station_timezone": str(
                getattr(coordinator, "station_timezone", "unknown")
            ),
            "details_enabled": getattr(coordinator, "inverter_details", False) is True,
            "details_status": getattr(
                getattr(coordinator, "module_polling", None),
                "details_status",
                "disabled",
            ),
            "minimum_http_start_interval_seconds": 1,
            "maximum_concurrent_http_requests": 2,
        },
        "battery_telemetry": {
            "applicable": getattr(coordinator, "home_features", True) is True
            and getattr(coordinator, "battery_reads_applicable", not standalone)
            is True,
            "enabled": getattr(
                getattr(coordinator, "battery_telemetry", None), "enabled", False
            ),
            "status": getattr(
                getattr(coordinator, "battery_telemetry", None), "status", "disabled"
            ),
            "device_count": len(
                getattr(getattr(coordinator, "battery_telemetry", None), "values", {})
            ),
        },
        "pv_power": pv_power_details(data),
        "enduser_grid_direction": (
            _enduser_grid_diagnostics(live.get("_enduser_grid_direction"))
            if profile == "enduser"
            else None
        ),
        "battery_cutoffs": _cutoff_diagnostics(
            getattr(coordinator, "cutoff_settings", None)
        ),
        "battery_sleep": {
            "status": (
                sleep_controls.availability_status()
                if sleep_controls is not None
                else "unavailable"
            ),
        },
        "device_settings": _device_settings_diagnostics(
            getattr(coordinator, "device_settings", None)
        ),
        "output_power_settings": _output_power_diagnostics(
            getattr(coordinator, "output_settings", None)
        ),
        "battery": {
            "power": number(live_power(data).get("bat")),
            "soc": number(live.get("soc")),
            "raw_status_codes": status_codes(live),
            "activity_from_brs": (
                battery_activity(live) if profile != "enduser" else None
            ),
            "activity": battery_activity(live),
            "activity_source": (
                enduser_activity_source if profile == "enduser" else "brs"
            ),
            "enduser_daily_energy_paused": (
                getattr(coordinator, "_enduser_battery_direction_changed_today", False)
                is True
                if profile == "enduser"
                else None
            ),
            "enduser_direction": (
                {
                    "flow": flow if type(flow) is str and flow in FLOW_STATES else None,
                    "reported_power_sign": (
                        power_sign
                        if type(power_sign) is str and power_sign in POWER_SIGNS
                        else None
                    ),
                    "flow_reversed": direction.get("flow_reversed") is True,
                    "inferred_from_house_load": inferred_from_house_load,
                    "inferred_from_pv_and_house_load": inferred_from_pv_and_house_load,
                    "corrected_from_power_balance": corrected_from_power_balance,
                }
                if profile == "enduser"
                else None
            ),
            "direction_mapping_verified_on": (
                "Enduser Android flow mapping; device comparison pending"
                if profile == "enduser"
                else "HMS-2000-4WB, HiBattery 4020-X"
            ),
            "other_status_meanings": "unverified",
            "settings": _battery_diagnostics(
                getattr(coordinator, "battery_settings", {})
            ),
        },
    }
