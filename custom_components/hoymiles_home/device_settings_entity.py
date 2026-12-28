"""Shared entity presentation for opt-in device settings."""

from collections.abc import Awaitable
from typing import cast

from homeassistant.const import EntityCategory
from homeassistant.exceptions import HomeAssistantError

from .coordinator import HoymilesConfigEntry, HoymilesHomeCoordinator
from .device_settings import DeviceSettings
from .entity import HoymilesEntity, station_device_info
from .const import CONF_STATION_ID, DOMAIN
from .errors import HoymilesError


class DeviceSettingsEntity(HoymilesEntity):
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self, coordinator: HoymilesHomeCoordinator, entry: HoymilesConfigEntry,
        key: str, feature: str = "lighting",
    ) -> None:
        super().__init__(coordinator)
        self.feature = feature
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_device_setting_{key}"
        self._attr_device_info = station_device_info(entry.data[CONF_STATION_ID])

    @property
    def manager(self) -> DeviceSettings:
        return self.coordinator.device_settings

    @property
    def controls_enabled(self) -> bool:
        if self.feature in {"cutoffs", "output_power"}:
            return self.coordinator.battery_controls
        return self.coordinator.device_controls

    @property
    def available(self) -> bool:
        return (
            super().available
            and self.controls_enabled
            and self.manager.available(self.feature)
        )

    @property
    def values(self) -> dict[str, int]:
        # The lighting parser validates all exposed fields as integers.
        return cast(dict[str, int], (self.manager.lighting or {}).get("values", {}))

    async def _async_change(self, operation: Awaitable[None]) -> None:
        try:
            await operation
        except HoymilesError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="device_setting_write_failed",
                translation_placeholders={"error": str(err)},
            ) from err
