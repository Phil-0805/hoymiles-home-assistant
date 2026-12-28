"""Permission to use the battery heater, not actual heater activity."""

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import HoymilesConfigEntry
from .device_settings_entity import DeviceSettingsEntity

# The settings manager serializes writes to the heating permission.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HoymilesConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    if coordinator.device_controls:
        async_add_entities([HoymilesHeatingPermissionSwitch(coordinator, entry)])


class HoymilesHeatingPermissionSwitch(DeviceSettingsEntity, SwitchEntity):

    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry, "battery_heating", "heating")

    @property
    def is_on(self):
        state = self.manager.heating
        return state["enable"] == 1 if state is not None else None

    async def async_turn_on(self, **kwargs):
        await self._async_change(self.manager.async_set_heating(True))

    async def async_turn_off(self, **kwargs):
        await self._async_change(self.manager.async_set_heating(False))
