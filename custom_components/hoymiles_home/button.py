"""Refresh actions and explicitly enabled battery sleep/wake commands."""

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_STATION_ID, DOMAIN
from .device_settings_entity import DeviceSettingsEntity
from .errors import HoymilesError


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([
        HoymilesRefreshBatterySettingsButton(coordinator, entry)
    ])
    if coordinator.device_controls:
        async_add_entities([HoymilesRefreshDeviceSettingsButton(coordinator, entry)])
    if coordinator.sleep_controls:
        async_add_entities([
            HoymilesBatterySleepButton(coordinator, entry, sleep=False),
            HoymilesBatterySleepButton(coordinator, entry, sleep=True),
        ])
    if coordinator.battery_controls:
        async_add_entities([
            HoymilesRefreshCutoffSettingsButton(coordinator, entry),
            HoymilesRefreshOutputPowerButton(coordinator, entry),
        ])


class HoymilesBatterySleepButton(CoordinatorEntity, ButtonEntity):
    """Command completion is not a continuously observed physical sleep state."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator, entry, *, sleep):
        super().__init__(coordinator)
        self.sleep = sleep
        key = "battery_sleep" if sleep else "battery_wake"
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_icon = "mdi:power-sleep" if sleep else "mdi:power-on"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"station_{entry.data[CONF_STATION_ID]}")},
            manufacturer="Hoymiles", name=f"S-Miles Home {entry.data[CONF_STATION_ID]}",
        )

    @property
    def available(self):
        # Wake must remain usable when live measurements are unavailable.
        return self.coordinator.battery_sleep.available

    async def async_press(self):
        try:
            await self.coordinator.battery_sleep.async_command(self.sleep)
        except HoymilesError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="battery_sleep_command_failed",
            ) from err


class HoymilesRefreshBatterySettingsButton(CoordinatorEntity, ButtonEntity):
    """Read battery settings again without waiting for the scheduled interval."""

    _attr_has_entity_name = True
    _attr_translation_key = "refresh_battery_settings"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:refresh"

    def __init__(self, coordinator, entry) -> None:
        super().__init__(coordinator)
        station_id = entry.data[CONF_STATION_ID]
        self._attr_unique_id = f"{entry.entry_id}_refresh_battery_settings"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"station_{station_id}")},
            manufacturer="Hoymiles", name=f"S-Miles Home {station_id}",
        )

    async def async_press(self) -> None:
        if not await self.coordinator.async_refresh_battery_settings():
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="settings_refresh_wait",
            )


class HoymilesRefreshDeviceSettingsButton(DeviceSettingsEntity, ButtonEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:refresh"

    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry, "refresh_device_settings")

    @property
    def available(self):
        return (self.coordinator.last_update_success and self.controls_enabled
                and self.manager.enabled and not self.manager.stopped)

    async def async_press(self):
        if not await self.manager.async_refresh():
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="settings_refresh_wait")


class HoymilesRefreshCutoffSettingsButton(HoymilesRefreshDeviceSettingsButton):
    def __init__(self, coordinator, entry):
        DeviceSettingsEntity.__init__(self, coordinator, entry, "refresh_battery_cutoffs", "cutoffs")

    @property
    def manager(self):
        return self.coordinator.cutoff_settings


class HoymilesRefreshOutputPowerButton(HoymilesRefreshCutoffSettingsButton):
    def __init__(self, coordinator, entry):
        DeviceSettingsEntity.__init__(self, coordinator, entry, "refresh_output_power", "output_power")

    @property
    def manager(self):
        return self.coordinator.output_settings

    @property
    def available(self):
        return super().available and not self.manager.polling_paused
