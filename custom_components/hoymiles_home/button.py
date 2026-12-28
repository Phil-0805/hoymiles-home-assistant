"""Refresh actions and explicitly enabled battery sleep/wake commands."""

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import HoymilesConfigEntry, HoymilesHomeCoordinator
from .entity import HoymilesEntity, station_device_info
from .const import CONF_STATION_ID, DOMAIN
from .device_settings import DeviceSettings
from .output_power import OutputPowerSettings
from .device_settings_entity import DeviceSettingsEntity
from .errors import HoymilesError

# Refreshes coalesce and command managers serialize device writes.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HoymilesConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities([HoymilesRefreshBatterySettingsButton(coordinator, entry)])
    if coordinator.device_controls:
        async_add_entities([HoymilesRefreshDeviceSettingsButton(coordinator, entry)])
    if coordinator.sleep_controls:
        async_add_entities(
            [
                HoymilesBatterySleepButton(coordinator, entry, sleep=False),
                HoymilesBatterySleepButton(coordinator, entry, sleep=True),
            ]
        )
    if coordinator.battery_controls:
        async_add_entities(
            [
                HoymilesRefreshCutoffSettingsButton(coordinator, entry),
                HoymilesRefreshOutputPowerButton(coordinator, entry),
            ]
        )


class HoymilesBatterySleepButton(HoymilesEntity, ButtonEntity):
    """Command completion is not a continuously observed physical sleep state."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self, coordinator: HoymilesHomeCoordinator, entry: HoymilesConfigEntry, *, sleep: bool
    ) -> None:
        super().__init__(coordinator)
        self.sleep = sleep
        key = "battery_sleep" if sleep else "battery_wake"
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = station_device_info(entry.data[CONF_STATION_ID])

    @property
    def available(self) -> bool:
        # Wake must remain usable when live measurements are unavailable.
        return self.coordinator.battery_sleep.available

    async def async_press(self) -> None:
        try:
            await self.coordinator.battery_sleep.async_command(self.sleep)
        except HoymilesError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="battery_sleep_command_failed",
            ) from err


class HoymilesRefreshBatterySettingsButton(HoymilesEntity, ButtonEntity):
    """Read battery settings again without waiting for the scheduled interval."""

    _attr_translation_key = "refresh_battery_settings"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: HoymilesHomeCoordinator, entry: HoymilesConfigEntry) -> None:
        super().__init__(coordinator)
        station_id = entry.data[CONF_STATION_ID]
        self._attr_unique_id = f"{entry.entry_id}_refresh_battery_settings"
        self._attr_device_info = station_device_info(station_id)

    async def async_press(self) -> None:
        try:
            refreshed = await self.coordinator.async_refresh_battery_settings()
        except HoymilesError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="battery_settings_refresh_failed",
            ) from err
        if not refreshed:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="settings_refresh_wait"
            )

    @property
    def available(self) -> bool:
        return (
            super().available
            and self.coordinator.home_features
            and self.coordinator.battery_reads_applicable
        )


class HoymilesRefreshDeviceSettingsButton(DeviceSettingsEntity, ButtonEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: HoymilesHomeCoordinator, entry: HoymilesConfigEntry) -> None:
        super().__init__(coordinator, entry, "refresh_device_settings")

    @property
    def available(self) -> bool:
        return (
            self.coordinator.last_update_success
            and self.controls_enabled
            and bool(self.manager.enabled)
            and not self.manager.stopped
        )

    async def async_press(self) -> None:
        try:
            refreshed = await self.manager.async_refresh()
        except HoymilesError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="device_settings_refresh_failed",
            ) from err
        if not refreshed:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="settings_refresh_wait"
            )


class HoymilesRefreshCutoffSettingsButton(HoymilesRefreshDeviceSettingsButton):
    def __init__(self, coordinator: HoymilesHomeCoordinator, entry: HoymilesConfigEntry) -> None:
        DeviceSettingsEntity.__init__(
            self, coordinator, entry, "refresh_battery_cutoffs", "cutoffs"
        )

    @property
    def manager(self) -> DeviceSettings:
        return self.coordinator.cutoff_settings


class HoymilesRefreshOutputPowerButton(HoymilesRefreshCutoffSettingsButton):
    def __init__(self, coordinator: HoymilesHomeCoordinator, entry: HoymilesConfigEntry) -> None:
        DeviceSettingsEntity.__init__(
            self, coordinator, entry, "refresh_output_power", "output_power"
        )

    @property
    def manager(self) -> OutputPowerSettings:
        return self.coordinator.output_settings

    @property
    def available(self) -> bool:
        return super().available and not self.manager.polling_paused
