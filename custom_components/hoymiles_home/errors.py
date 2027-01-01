"""Shared API errors without transport or Home Assistant dependencies."""

from typing import TypedDict


class HoymilesError(Exception):
    """Base API error."""


class HoymilesAuthError(HoymilesError):
    """Authentication error."""


class HoymilesConnectionError(HoymilesError):
    """Connection or response error."""


class HoymilesDNSError(HoymilesConnectionError):
    """The HTTP client could not resolve a hostname."""

    def __init__(self) -> None:
        super().__init__("Hoymiles hostname resolution failed")


SETTINGS_ERROR_REASONS = frozenset(
    {
        "invalid_cutoffs",
        "invalid_heating",
        "invalid_lighting",
        "incomplete_display",
        "invalid_json",
        "invalid_station",
        "invalid_command_id",
        "command_failed",
        "invalid_settings",
        "authentication",
        "rate_limited",
        "timeout",
        "connection",
        "no_unique_target",
        "invalid_output_phases",
        "invalid_output_settings",
    }
)

SETTINGS_DIAGNOSTIC_FIELDS = frozenset(
    {
        "sl",
        "sh",
        "enable",
        "r",
        "g",
        "b",
        "slb",
        "slot",
        "ldb",
        "sot",
        "sid",
        "code",
        "power",
        "max_power",
        "out_power_total",
        "out_power_a",
        "out_power_b",
        "out_power_c",
        "power_a",
        "power_b",
        "power_c",
    }
)


class SettingResponseShape(TypedDict):
    type: str
    field_types: dict[str, str]


def setting_response_shape(data: object) -> SettingResponseShape:
    """Describe only known field types; never retain values or arbitrary keys."""

    def kind(value: object) -> str:
        return {
            dict: "object",
            list: "array",
            str: "string",
            int: "integer",
            float: "number",
            bool: "boolean",
            type(None): "null",
        }.get(type(value), "other")

    fields = SETTINGS_DIAGNOSTIC_FIELDS
    return {
        "type": kind(data),
        "field_types": {
            key: kind(data[key])
            for key in sorted(fields)
            if isinstance(data, dict) and key in data
        },
    }


class HoymilesSettingsError(HoymilesConnectionError):
    """Fixed diagnostic reason and structural metadata without cloud contents."""

    def __init__(self, reason: str, message: str, data: object = None) -> None:
        super().__init__(message)
        self.reason = reason if reason in SETTINGS_ERROR_REASONS else "invalid_settings"
        self.response_shape = setting_response_shape(data)


class HoymilesRateLimitError(HoymilesConnectionError):
    """Temporary server limit, with a bounded retry delay."""

    def __init__(self, message: str, retry_after: float = 60) -> None:
        super().__init__(message)
        # Limit scheduler wake-up delays, never the account's HTTP pause.
        # The runtime keeps the full server deadline, including multi-day waits.
        self.retry_after = min(86400, max(1, retry_after))


TELEMETRY_READ_REASONS = frozenset(
    {
        "not_requested",
        "pending",
        "success",
        "connection",
        "authentication",
        "rate_limited",
        "timeout",
        "dns_error",
        "invalid_protobuf",
        "empty_axis",
        "oversized_axis",
        "unsupported_axis_format",
        "unordered_axis",
        "misaligned_series",
        "duplicate_series",
        "invalid_cutoff",
        "station_date_mismatch",
    }
)


class HoymilesTelemetryError(HoymilesConnectionError):
    """Carry only a fixed decoder reason across the API/poller boundary."""

    def __init__(self, reason: object) -> None:
        super().__init__("Invalid telemetry response")
        self.reason = (
            reason
            if type(reason) is str and reason in TELEMETRY_READ_REASONS
            else "invalid_protobuf"
        )
