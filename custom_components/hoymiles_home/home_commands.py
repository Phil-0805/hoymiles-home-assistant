"""Home cutoffs, output power and mobile station command status."""

import asyncio

from .cloud_json import decode_json, setting_integer
from .const import (
    BATTERY_SETTINGS_MAX_POLLS,
    BATTERY_SETTINGS_POLL_INTERVAL,
    DATA_BASE_URL,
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


def device_setting_address(target, *, allow_empty_dtu=False):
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


async def async_poll_station_setting_job(request, unwrap, job_id):
    """Poll the existing job within the mobile station status budget."""
    for _attempt in range(BATTERY_SETTINGS_MAX_POLLS):
        await asyncio.sleep(BATTERY_SETTINGS_POLL_INTERVAL)
        status = unwrap(await request(STATION_SETTING_STATUS_URL, {"id": job_id}))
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


async def async_cutoff_command(
    submit, poll_status, target, *, write=False, settings=None, guard=None
):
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
    if isinstance(confirmed, str):
        try:
            confirmed = decode_json(confirmed)
        except HoymilesConnectionError:
            raise HoymilesSettingsError(
                "invalid_json", "Invalid battery cutoff JSON"
            ) from None
    return parse_cutoffs(confirmed)


async def async_read_output_power(submit, poll_status, station_id):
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
    if isinstance(result, str):
        try:
            result = decode_json(result)
        except HoymilesConnectionError:
            raise HoymilesSettingsError(
                "invalid_json", "Invalid output power JSON"
            ) from None
    return parse_output_settings(result, phases)


async def async_write_output_power(
    submit, poll_status, station_id, settings, value, *, guard=None
):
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
    submit, poll_status, payload, label, *, write=False, guard=None
):
    job_id = await submit(
        STATION_SETTING_WRITE_URL if write else STATION_SETTING_READ_URL,
        payload,
        guard=guard,
    )
    if type(job_id) not in (str, int) or not str(job_id) or len(str(job_id)) > 256:
        raise HoymilesSettingsError(
            "invalid_command_id", f"{label} command returned no id"
        )
    result = await poll_status(str(job_id))
    if type(result.get("code")) is not int or result["code"] != 0:
        raise HoymilesSettingsError(
            "command_failed", f"{label} command failed", result
        )
    return result.get("data")
