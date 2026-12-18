"""Home cutoff commands and the mobile station settings status protocol."""

import asyncio

from .cloud_json import decode_json, setting_integer
from .const import (
    BATTERY_SETTINGS_MAX_POLLS,
    BATTERY_SETTINGS_POLL_INTERVAL,
    STATION_SETTING_READ_URL,
    STATION_SETTING_STATUS_URL,
    STATION_SETTING_WRITE_URL,
)
from .device_settings import device_address, parse_cutoffs
from .errors import HoymilesConnectionError, HoymilesSettingsError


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
    job_id = await submit(
        STATION_SETTING_WRITE_URL if write else STATION_SETTING_READ_URL,
        {"action": 1537, **addressing, "data": data},
        guard=guard,
    )
    if type(job_id) not in (str, int) or not str(job_id) or len(str(job_id)) > 256:
        raise HoymilesSettingsError(
            "invalid_command_id", "Battery cutoff command returned no id"
        )
    result = await poll_status(str(job_id))
    if type(result.get("code")) is not int or result["code"] != 0:
        raise HoymilesSettingsError(
            "command_failed", "Battery cutoff command failed", result
        )
    if write:
        return None
    confirmed = result.get("data")
    if isinstance(confirmed, str):
        try:
            confirmed = decode_json(confirmed)
        except HoymilesConnectionError:
            raise HoymilesSettingsError(
                "invalid_json", "Invalid battery cutoff JSON"
            ) from None
    return parse_cutoffs(confirmed)
