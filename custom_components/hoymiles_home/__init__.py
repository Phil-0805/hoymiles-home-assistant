"""Hoymiles S-Miles Home integration."""

from __future__ import annotations

from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util

from .api import HoymilesHomeClient
from .cloud_runtime import AccountPool
from .const import (
    CONF_BATTERY_CONTROLS,
    CONF_CLIENT_PROFILE,
    CONF_DEVICE_CONTROLS,
    CONF_ENDUSER_INVERTER_STATUS,
    CONF_INVERTER_DETAILS,
    CONF_SLEEP_CONTROLS,
    CONF_STATION_ID,
    CONF_STATION_TIMEZONE,
    DOMAIN,
    HISTORY_FLUSH_SIGNAL,
    PLATFORMS,
    SETUP_REPAIR_REASONS,
)
from .coordinator import HoymilesConfigEntry, HoymilesHomeCoordinator
from .device_migration import (
    async_can_remove_inverter,
    async_migrate_battery_temperatures,
    async_remove_last_inverter_temperature_sensors,
    async_remove_obsolete_charge_limit_entities,
    async_remove_obsolete_max_power_sensor,
)
from .entity import station_device_info
from .enduser import flow_direction_option
from .telemetry import PV_POWER_SOURCE


def _clear_setup_repairs(
    hass: HomeAssistant, entry: HoymilesConfigEntry, *, keep: str | None = None
) -> None:
    for reason in SETUP_REPAIR_REASONS:
        if reason != keep:
            ir.async_delete_issue(hass, DOMAIN, f"{reason}_{entry.entry_id}")


async def async_setup_entry(hass: HomeAssistant, entry: HoymilesConfigEntry) -> bool:
    """Set up from a config entry."""
    domain_data = hass.data.setdefault(DOMAIN, {})
    pool = domain_data.setdefault("_accounts", AccountPool())
    account_key, runtime = pool.acquire(
        entry.data[CONF_USERNAME], entry.data[CONF_PASSWORD]
    )
    coordinator = None
    try:
        profile = entry.data.get(CONF_CLIENT_PROFILE, "home")
        client_options = {"profile": profile} if profile != "home" else {}
        if profile == "enduser":
            direction = flow_direction_option(entry.options)
            if direction in ("reverse_battery", "reverse_grid_and_battery"):
                client_options["reverse_battery_flow_for"] = entry.data[CONF_STATION_ID]
            if direction == "reverse_grid_and_battery":
                client_options["reverse_grid_flow_for"] = entry.data[CONF_STATION_ID]
        client = HoymilesHomeClient(
            async_get_clientsession(hass, verify_ssl=True),
            entry.data[CONF_USERNAME],
            entry.data[CONF_PASSWORD],
            runtime=runtime,
            **client_options,
        )
        station_timezone = (
            await dt_util.async_get_time_zone(
                entry.options.get(CONF_STATION_TIMEZONE) or hass.config.time_zone
            )
            or dt_util.get_default_time_zone()
        )
        coordinator = HoymilesHomeCoordinator(
            hass,
            client,
            entry.data[CONF_STATION_ID],
            battery_controls=entry.options.get(CONF_BATTERY_CONTROLS, False) is True,
            device_controls=entry.options.get(CONF_DEVICE_CONTROLS, False) is True,
            sleep_controls=entry.options.get(CONF_SLEEP_CONTROLS, False) is True,
            pv_power_source=entry.options.get(PV_POWER_SOURCE, "auto"),
            battery_temperatures=True,
            inverter_details=entry.options.get(CONF_INVERTER_DETAILS, False),
            station_timezone=station_timezone,
            reverse_enduser_battery_flow="reverse_battery_flow_for" in client_options,
            enduser_inverter_status=entry.options.get(CONF_ENDUSER_INVERTER_STATUS) is True,
        )
        entry.runtime_data = coordinator
        await coordinator.async_initialize()
        await coordinator.async_config_entry_first_refresh()
        # Register the station before child platforms resolve its registry ID.
        dr.async_get(hass).async_get_or_create(
            config_entry_id=entry.entry_id,
            **station_device_info(entry.data[CONF_STATION_ID]),
        )
        async_remove_obsolete_charge_limit_entities(hass, entry)
        async_remove_obsolete_max_power_sensor(hass, entry)
        async_remove_last_inverter_temperature_sensors(hass, entry)
        async_migrate_battery_temperatures(hass, entry)
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except BaseException as err:
        pool.release(account_key)
        if coordinator is not None:
            del entry.runtime_data
            await coordinator.async_shutdown()
        if (
            isinstance(err, ConfigEntryError)
            and err.translation_key in SETUP_REPAIR_REASONS
        ):
            _clear_setup_repairs(hass, entry, keep=err.translation_key)
            ir.async_create_issue(
                hass,
                DOMAIN,
                f"{err.translation_key}_{entry.entry_id}",
                is_fixable=False,
                severity=ir.IssueSeverity.ERROR,
                translation_key=err.translation_key,
            )
        raise
    _clear_setup_repairs(hass, entry)
    entry.async_on_unload(lambda: pool.release(account_key))
    entry.async_on_unload(entry.add_update_listener(async_reload_entry))
    return True


async def async_remove_entry(hass: HomeAssistant, entry: HoymilesConfigEntry) -> None:
    """Clear login repairs when their config entry is removed."""
    _clear_setup_repairs(hass, entry)


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: HoymilesConfigEntry, device: dr.DeviceEntry
) -> bool:
    """Allow the registry to remove a confirmed stale inverter on request."""
    return await async_can_remove_inverter(hass, entry, device)


async def async_reload_entry(hass: HomeAssistant, entry: HoymilesConfigEntry) -> None:
    """Apply options through the normal unload/save/reload path."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: HoymilesConfigEntry) -> bool:
    """Unload a config entry."""
    coordinator = entry.runtime_data
    coordinator.unloading = True
    try:
        async_dispatcher_send(hass, HISTORY_FLUSH_SIGNAL.format(entry.entry_id))
        if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
            return False
        await coordinator.async_shutdown()
        await coordinator.async_save_energy()
        return True
    finally:
        coordinator.unloading = False
