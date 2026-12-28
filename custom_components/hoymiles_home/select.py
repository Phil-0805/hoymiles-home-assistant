"""Select platform for Hoymiles S-Miles Home."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .battery import BATTERY_MODE_NAMES, writable_modes
from .entity import HoymilesEntity, station_device_info
from .const import CONF_STATION_ID, DOMAIN
from .coordinator import HoymilesConfigEntry, HoymilesHomeCoordinator
from .device_settings import OFF_DELAY_NEVER
from .device_settings_entity import DeviceSettingsEntity
from .errors import HoymilesError

# Settings managers serialize writes and share the account request budget.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HoymilesConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up battery setting selects."""
    coordinator = entry.runtime_data
    async_add_entities([HoymilesBatteryModeSelect(coordinator, entry)])
    if coordinator.device_controls:
        async_add_entities(
            [
                HoymilesOffDelaySelect(
                    coordinator, entry, "display_off_delay_preset", "sot"
                ),
                HoymilesOffDelaySelect(
                    coordinator, entry, "strip_off_delay_preset", "slot"
                ),
            ]
        )


class HoymilesBatteryModeSelect(HoymilesEntity, SelectEntity):
    """Writable battery operating mode."""

    _attr_translation_key = "battery_mode"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: HoymilesHomeCoordinator, entry: HoymilesConfigEntry) -> None:
        super().__init__(coordinator)
        station_id = entry.data[CONF_STATION_ID]
        self._attr_unique_id = f"{entry.entry_id}_battery_mode_control"
        self._attr_device_info = station_device_info(station_id)

    def _mode_options(self) -> dict[str, int]:
        settings = self.coordinator.battery_settings
        options = {
            BATTERY_MODE_NAMES.get(mode, f"Unknown ({mode})"): mode
            for mode in writable_modes(settings)
        }
        # Show the reported current mode even if its plan cannot be resent.
        # Command validation continues to use only writable_modes().
        mode = settings.get("mode")
        if (
            settings.get("request_method") == "station_action_83"
            and settings.get("readable") is True
            and type(mode) is int
            and mode in (1, 8)
        ):
            options[BATTERY_MODE_NAMES[mode]] = mode
        return options

    @property
    def available(self) -> bool:
        return (
            super().available
            and self.coordinator.battery_controls
            and self.coordinator.battery_settings.get("readable") is True
            and self.coordinator.battery_settings.get("writable") is True
            and self.coordinator.battery_settings.get("mode")
            in self._mode_options().values()
            and bool(writable_modes(self.coordinator.battery_settings))
        )

    @property
    def options(self) -> list[str]:
        return list(self._mode_options())

    @property
    def current_option(self) -> str | None:
        mode = self.coordinator.battery_settings.get("mode")
        if isinstance(mode, int):
            return BATTERY_MODE_NAMES.get(mode, f"Unknown ({mode})")
        return None

    @property
    def extra_state_attributes(self) -> dict[str, bool]:
        return {
            "mode_change_available": self.available
            and any(
                mode != self.coordinator.battery_settings.get("mode")
                for mode in writable_modes(self.coordinator.battery_settings)
            )
        }

    async def async_select_option(self, option: str) -> None:
        mode = self._mode_options().get(option)
        if mode is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="battery_mode_unavailable",
                translation_placeholders={"mode": option},
            )
        if mode == self.coordinator.battery_settings.get("mode"):
            return  # Selecting the displayed mode never sends a redundant write.
        try:
            await self.coordinator.async_set_battery_mode(mode)
        except HoymilesError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="battery_setting_write_failed",
                translation_placeholders={"error": str(err)},
            ) from err


OFF_DELAY_OPTIONS = {
    "one_minute": 60,
    "five_minutes": 300,
    "fifteen_minutes": 900,
    "one_hour": 3600,
    "never": OFF_DELAY_NEVER,
}


class HoymilesOffDelaySelect(DeviceSettingsEntity, SelectEntity):
    """Expose the app presets, preserving existing numeric entity identities."""

    def __init__(
        self, coordinator: HoymilesHomeCoordinator, entry: HoymilesConfigEntry,
        key: str, field: str,
    ) -> None:
        super().__init__(coordinator, entry, key)
        self.field = field

    @property
    def available(self) -> bool:
        return super().available and self.field in self.values

    @property
    def options(self) -> list[str]:
        options = list(OFF_DELAY_OPTIONS)
        if (
            self.field in self.values
            and self.values[self.field] not in OFF_DELAY_OPTIONS.values()
        ):
            options.append("custom")
        return options

    @property
    def current_option(self) -> str | None:
        value = self.values.get(self.field)
        if value is None:
            return None
        return next(
            (key for key, raw in OFF_DELAY_OPTIONS.items() if raw == value), "custom"
        )

    @property
    def extra_state_attributes(self) -> dict[str, int | bool | None]:
        value = self.values.get(self.field)
        return {
            "delay_seconds": None if value == OFF_DELAY_NEVER else value,
            "automatic_off": None if value is None else value != OFF_DELAY_NEVER,
        }

    async def async_select_option(self, option: str) -> None:
        if option == "custom" and self.current_option == "custom":
            return  # Retain a duration set through the existing seconds number.
        if option not in OFF_DELAY_OPTIONS:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="invalid_off_delay_preset"
            )
        await self._async_change(
            self.manager.async_set_lighting({self.field: OFF_DELAY_OPTIONS[option]})
        )
