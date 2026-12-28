"""Home cutoffs, output power and mobile station command status."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

from .cloud_json import decode_json, setting_integer
from .const import (
    BATTERY_SETTINGS_MAX_POLLS,
    BATTERY_SETTINGS_POLL_INTERVAL,
    DATA_BASE_URL,
    HIFLOW_OUTPUT_POWER_ACTION,
    STATION_COMMAND_STATUS_URL,
    STATION_COMMAND_URL,
    STATION_FEATURES_URL,
    STATION_FIND_URL,
    STATION_SETTING_READ_URL,
    STATION_SETTING_STATUS_URL,
    STATION_SETTING_WRITE_URL,
)
from .device_settings import device_address, parse_cutoffs
from .errors import HoymilesConnectionError, HoymilesSettingsError
from .output_power import (
    output_phases,
    output_write_data,
    parse_output_settings,
    validate_output_settings,
)


type Guard = Callable[[], None]
type Request = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]
type Unwrap = Callable[[dict[str, Any]], object]
type PollStatus = Callable[[str], Awaitable[dict[str, Any]]]


class _Submit(Protocol):
    def __call__(
        self, url: str, payload: dict[str, Any], /, *, guard: Guard | None = None
    ) -> Awaitable[object]: ...


def settings_job_id(value: object) -> str | None:
    """Canonicalize IDs returned by the settings endpoints."""
    if type(value) not in (str, int):
        return None
    job = str(value)
    return job if 0 < len(job) <= 256 else None


def put_command_job_id(value: object) -> str | None:
    """Apply the stricter ID check shared by the station PUT commands."""
    if type(value) is int and value <= 0:
        return None
    job = settings_job_id(value)
    if job is None or job != job.strip() or any(
        ord(char) < 32 or ord(char) == 127 for char in job
    ):
        return None
    return job


def device_setting_address(
    target: object, *, allow_empty_dtu: bool = False
) -> dict[str, str]:
    """Validate controller/DTU fields for light/display or mobile cutoffs."""
    if (
        not isinstance(target, dict)
        or set(target) != {"dev_sn", "dtu_sn"}
        or not all(
            (allow_empty_dtu and key == "dtu_sn" and value == "")
            or device_address(value)
            for key, value in target.items()
        )
    ):
        raise HoymilesConnectionError("Invalid light/display target")
    return dict(target)


async def async_poll_station_setting_job(
    request: Request, unwrap: Unwrap, job_id: str, *,
    status_url: str = STATION_SETTING_STATUS_URL,
) -> dict[str, Any]:
    """Poll the existing job within the mobile station status budget."""
    for _attempt in range(BATTERY_SETTINGS_MAX_POLLS):
        await asyncio.sleep(BATTERY_SETTINGS_POLL_INTERVAL)
        status = unwrap(await request(status_url, {"id": job_id}))
        if isinstance(status, str):
            status = decode_json(status)
        if not isinstance(status, dict):
            raise HoymilesConnectionError("Work mode returned an invalid status")
        code = setting_integer(status.get("code"), 2**31 - 1)
        if code is None:
            raise HoymilesSettingsError(
                "invalid_settings", "Invalid station command status", status
            )
        if code != 2:
            return {**status, "code": code}
    raise HoymilesConnectionError("Work mode request timed out")


def _station_settings_object(data: object, station_id: int) -> dict[str, Any]:
    if isinstance(data, str):
        data = decode_json(data)
    if not isinstance(data, dict) or any(
        key in data and setting_integer(data[key], 2**31 - 1) != station_id
        for key in ("sid", "station_id", "id")
    ):
        raise HoymilesSettingsError("invalid_output_settings", "Invalid station settings")
    return data


async def async_read_hiflow_output(submit: _Submit, station_id: int) -> dict[str, Any]:
    capabilities = _station_settings_object(
        await submit(STATION_FEATURES_URL, {"sid": station_id, "ver": 1}),
        station_id,
    ).get("fm")
    if (
        not isinstance(capabilities, dict)
        or setting_integer(capabilities.get("pcl"), 2) != 1
    ):
        raise HoymilesSettingsError(
            "invalid_output_settings", "Percentage power control is unavailable"
        )
    config = _station_settings_object(
        await submit(STATION_FIND_URL, {"sid": station_id}), station_id
    ).get("config")
    if isinstance(config, str):
        config = decode_json(config)
    limit = (
        setting_integer(config.get("power_limit"), 100)
        if isinstance(config, dict)
        else None
    )
    if limit is None:
        raise HoymilesSettingsError(
            "invalid_output_settings", "Invalid percentage output limit", config
        )
    return {
        "action": HIFLOW_OUTPUT_POWER_ACTION,
        "phases": [],
        "values": {"total": limit},
        "limits": {"total": 100},
    }


async def async_write_hiflow_output(
    submit: _Submit, request: Request, unwrap: Unwrap,
    station_id: int, value: int, guard: Guard,
) -> None:
    if type(value) is not int or not 2 <= value <= 100:
        raise HoymilesConnectionError("Percentage output power must be within 2–100%")
    job = await submit(
        STATION_COMMAND_URL,
        {
            "action": HIFLOW_OUTPUT_POWER_ACTION,
            "data": {"sid": station_id, "power_limit": str(value), "enable": 1},
        },
        guard=guard,
    )
    job = put_command_job_id(job)
    if job is None:
        raise HoymilesSettingsError("invalid_command_id", "Output power command returned no id")
    result = await async_poll_station_setting_job(
        request, unwrap, job, status_url=STATION_COMMAND_STATUS_URL
    )
    if result["code"] != 0:
        raise HoymilesSettingsError("command_failed", "Output power command failed")


async def async_cutoff_command(
    submit: _Submit, poll_status: PollStatus, target: object, *,
    write: bool = False, settings: object = None, guard: Guard | None = None,
) -> dict[str, int] | None:
    """Read or write the app's paired charge/discharge cutoffs (action 1537)."""
    data = parse_cutoffs(settings) if write else {}
    addressing = device_setting_address(target, allow_empty_dtu=True)
    confirmed = await _async_station_command(
        submit,
        poll_status,
        {"action": 1537, **addressing, "data": data},
        "Battery cutoff",
        write=write,
        guard=guard,
    )
    if write:
        return None
    return parse_cutoffs(_decode_settings_data(confirmed, "battery cutoff"))


async def async_read_output_power(
    submit: _Submit, poll_status: PollStatus, station_id: int
) -> dict[str, Any]:
    """Select the output action only from an explicit phase response."""
    phases = output_phases(
        await submit(
            f"{DATA_BASE_URL}/pvmc/api/0/station/phase/type_s_c", {"sid": station_id}
        )
    )
    # The action-1532 read takes only sid. The type field belongs to writes.
    result = await _async_station_command(
        submit,
        poll_status,
        {"action": 1532 if phases else 84, "data": {"sid": station_id}},
        "Output power",
    )
    return parse_output_settings(_decode_settings_data(result, "output power"), phases)


def _decode_settings_data(data: object, label: str) -> object:
    if not isinstance(data, str):
        return data
    try:
        return decode_json(data)
    except HoymilesConnectionError:
        raise HoymilesSettingsError(
            "invalid_json", f"Invalid {label} JSON"
        ) from None


async def async_write_output_power(
    submit: _Submit, poll_status: PollStatus, station_id: int,
    settings: object, value: int, *, guard: Guard | None = None,
) -> None:
    settings = validate_output_settings(settings)
    data = output_write_data(settings, value)
    await _async_station_command(
        submit,
        poll_status,
        {"action": settings["action"], "data": {**data, "sid": station_id}},
        "Output power",
        write=True,
        guard=guard,
    )


async def _async_station_command(
    submit: _Submit, poll_status: PollStatus, payload: dict[str, Any], label: str,
    *, write: bool = False, guard: Guard | None = None,
) -> object:
    job_id = await submit(
        STATION_SETTING_WRITE_URL if write else STATION_SETTING_READ_URL,
        payload,
        guard=guard,
    )
    job_id = settings_job_id(job_id)
    if job_id is None:
        raise HoymilesSettingsError(
            "invalid_command_id", f"{label} command returned no id"
        )
    result = await poll_status(job_id)
    if type(result.get("code")) is not int or result["code"] != 0:
        raise HoymilesSettingsError(
            "command_failed", f"{label} command failed", result
        )
    return result.get("data")
