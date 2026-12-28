"""Binary sensors for Hoymiles S-Miles Home."""

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.components.binary_sensor.const import BinarySensorDeviceClass
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import HoymilesEntity, station_device_info
from .const import CONF_STATION_ID
from .coordinator import HoymilesConfigEntry, HoymilesHomeCoordinator
from .cloud_json import setting_integer
from .telemetry import number

# The coordinator refreshes connectivity for the whole entry.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HoymilesConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities([HoymilesConnectedSensor(coordinator, entry)])
    if coordinator.home_features:
        heating = HoymilesBatteryHeatingSensor(coordinator, entry)
        added = False

        @callback
        def add_heating_sensor() -> None:
            nonlocal added
            if not added and heating.available:
                added = True
                async_add_entities([heating])

        add_heating_sensor()
        if not added:
            entry.async_on_unload(coordinator.async_add_listener(add_heating_sensor))


class HoymilesConnectedSensor(HoymilesEntity, BinarySensorEntity):
    """Whether the station live API reports connected."""

    _attr_translation_key = "connected"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, coordinator: HoymilesHomeCoordinator, entry: HoymilesConfigEntry) -> None:
        super().__init__(coordinator)
        station_id = entry.data[CONF_STATION_ID]
        self._attr_unique_id = f"{entry.entry_id}_connected"
        self._attr_device_info = station_device_info(station_id)

    @property
    def available(self) -> bool:
        data = self.coordinator.data or {}
        return super().available and (
            data.get("live_available", True) is True
            or data.get("live_last_confirmed_at") is not None
        )

    @property
    def is_on(self) -> bool | None:
        if not self.available:
            return None
        status: object = (self.coordinator.data or {}).get("live", {}).get("con")
        return status == 1

    @property
    def extra_state_attributes(self) -> dict[str, str] | None:
        stamp = (self.coordinator.data or {}).get("live_last_confirmed_at")
        return {"last_confirmed_at": stamp.isoformat()} if stamp is not None else None


class HoymilesBatteryHeatingSensor(HoymilesEntity, BinarySensorEntity):
    """Whether the connected Home station reports active battery heating."""

    _attr_translation_key = "battery_heating"
    _attr_device_class = BinarySensorDeviceClass.HEAT

    def __init__(self, coordinator: HoymilesHomeCoordinator, entry: HoymilesConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_battery_heating"
        self._attr_device_info = station_device_info(entry.data[CONF_STATION_ID])

    @property
    def available(self) -> bool:
        return super().available and self.is_on is not None

    @property
    def is_on(self) -> bool | None:
        data = self.coordinator.data or {}
        live = data.get("live", {})
        if data.get("live_available") is not True or number(live.get("con")) != 1:
            return None
        state = setting_integer(live.get("bhs"), 1)
        return None if state is None else state == 1
