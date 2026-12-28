"""Number platform for Hoymiles S-Miles Home."""

from __future__ import annotations

from typing import Any, cast

from homeassistant.components.number import NumberDeviceClass, NumberEntity
from homeassistant.const import EntityCategory, PERCENTAGE, UnitOfPower, UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import HoymilesEntity, station_device_info
from .const import CONF_STATION_ID, DOMAIN, HIFLOW_OUTPUT_POWER_ACTION
from .coordinator import HoymilesConfigEntry, HoymilesHomeCoordinator
from .device_settings import OFF_DELAY_FIELDS, OFF_DELAY_NEVER, DeviceSettings
from .device_settings_entity import DeviceSettingsEntity
from .errors import HoymilesError
from .output_power import OutputPowerSettings

# Settings managers serialize writes and share the account request budget.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HoymilesConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up battery setting numbers."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            HoymilesBatteryReserveSocNumber(coordinator, entry),
        ]
    )
    if coordinator.battery_controls:
        async_add_entities(
            [
                HoymilesBatteryCutoffNumber(coordinator, entry, "sl"),
                HoymilesBatteryCutoffNumber(coordinator, entry, "sh"),
                HoymilesOutputPowerNumber(coordinator, entry),
            ]
        )
        hiflow_added = False

        @callback
        def add_hiflow_output() -> None:
            nonlocal hiflow_added
            if not hiflow_added and coordinator.output_settings.uses_percentage is True:
                hiflow_added = True
                async_add_entities([HoymilesHiFlowOutputPowerNumber(coordinator, entry)])

        add_hiflow_output()
        if not hiflow_added:
            entry.async_on_unload(coordinator.async_add_listener(add_hiflow_output))
    if coordinator.device_controls:
        async_add_entities(
            [
                HoymilesDeviceSettingNumber(
                    coordinator, entry, "display_brightness", "ldb", 100, PERCENTAGE
                ),
                HoymilesDeviceSettingNumber(
                    coordinator,
                    entry,
                    "display_off_delay",
                    "sot",
                    3600,
                    UnitOfTime.SECONDS,
                ),
                HoymilesDeviceSettingNumber(
                    coordinator,
                    entry,
                    "strip_off_delay",
                    "slot",
                    3600,
                    UnitOfTime.SECONDS,
                ),
            ]
        )


class HoymilesBatteryReserveSocNumber(HoymilesEntity, NumberEntity):
    """Writable reserve SOC for the active battery mode."""

    _setting_key = "reserve_soc"
    _attr_translation_key = "battery_reserve_soc"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_device_class = NumberDeviceClass.BATTERY
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_native_min_value = 10
    _attr_native_max_value = 100
    _attr_native_step = 1

    def __init__(self, coordinator: HoymilesHomeCoordinator, entry: HoymilesConfigEntry) -> None:
        super().__init__(coordinator)
        station_id = entry.data[CONF_STATION_ID]
        self._attr_unique_id = f"{entry.entry_id}_battery_{self._setting_key}_control"
        self._attr_device_info = station_device_info(station_id)

    @property
    def available(self) -> bool:
        settings = self.coordinator.battery_settings
        active = settings.get("active_settings")
        return (
            super().available
            and self.coordinator.battery_controls
            and settings.get("readable") is True
            and settings.get("writable") is True
            and settings.get("reserve_soc_verified") is True
            and (
                settings.get("request_method") != "station_action_83"
                or settings.get("work_mode_upper_soc_explicit") is True
            )
            and isinstance(active, dict)
            and isinstance(active.get("reserve_soc"), (int, float))
        )

    @property
    def native_value(self) -> float | None:
        value = self.coordinator.battery_settings.get("active_settings", {}).get(
            "reserve_soc"
        )
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
        return None

    async def async_set_native_value(self, value: float) -> None:
        if (
            type(value) not in (int, float)
            or not 10 <= value <= 100
            or int(value) != value
        ):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="invalid_reserve_soc"
            )
        try:
            await self.coordinator.async_set_battery_reserve_soc(int(value))
        except HoymilesError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="battery_setting_write_failed",
                translation_placeholders={"error": str(err)},
            ) from err


class HoymilesDeviceSettingNumber(DeviceSettingsEntity, NumberEntity):
    _attr_native_min_value = 0
    _attr_native_step = 1

    def __init__(
        self, coordinator: HoymilesHomeCoordinator, entry: HoymilesConfigEntry,
        key: str, field: str, maximum: int, unit: str,
    ) -> None:
        super().__init__(coordinator, entry, key)
        self.field = field
        self._attr_native_max_value = maximum
        self._attr_native_unit_of_measurement = unit
        if field in OFF_DELAY_FIELDS:
            self._attr_device_class = NumberDeviceClass.DURATION

    @property
    def available(self) -> bool:
        return (
            super().available
            and self.field in self.values
            and not (
                self.field in OFF_DELAY_FIELDS
                and self.values[self.field] == OFF_DELAY_NEVER
            )
        )

    @property
    def native_value(self) -> int | None:
        value = self.values.get(self.field)
        if value is None or (
            self.field in OFF_DELAY_FIELDS and value == OFF_DELAY_NEVER
        ):
            return None
        return round(value * 100 / 255) if self.field == "ldb" else value

    async def async_set_native_value(self, value: float) -> None:
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not 0 <= value <= self.native_max_value
            or int(value) != value
        ):
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="invalid_device_setting_value",
            )
        raw = round(value * 255 / 100) if self.field == "ldb" else int(value)
        await self._async_change(self.manager.async_set_lighting({self.field: raw}))


class HoymilesBatteryCutoffNumber(DeviceSettingsEntity, NumberEntity):
    """Separate app cutoffs from Android DisChargeActivity, action 1537."""

    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_device_class = NumberDeviceClass.BATTERY
    _attr_native_step = 1

    def __init__(
        self, coordinator: HoymilesHomeCoordinator, entry: HoymilesConfigEntry, field: str
    ) -> None:
        self.field = field
        key = "battery_discharge_cutoff" if field == "sl" else "battery_charge_cutoff"
        super().__init__(coordinator, entry, key, "cutoffs")

    @property
    def manager(self) -> DeviceSettings:
        return self.coordinator.cutoff_settings

    @property
    def native_value(self) -> int | None:
        return cast(int | None, (self.manager.cutoffs or {}).get(self.field))

    @property
    def native_min_value(self) -> int:
        lower = cast(int, (self.manager.cutoffs or {}).get("sl", 10))
        return 10 if self.field == "sl" else max(50, lower + 10)

    @property
    def native_max_value(self) -> int:
        upper = cast(int, (self.manager.cutoffs or {}).get("sh", 100))
        return min(70, upper - 10) if self.field == "sl" else 100

    async def async_set_native_value(self, value: float) -> None:
        if (
            type(value) not in (int, float)
            or not 10 <= value <= 100
            or int(value) != value
        ):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="invalid_battery_cutoff"
            )
        await self._async_change(self.manager.async_set_cutoff(self.field, int(value)))


class HoymilesOutputPowerNumber(DeviceSettingsEntity, NumberEntity):
    _attr_device_class: NumberDeviceClass | None = NumberDeviceClass.POWER
    _attr_native_unit_of_measurement: str = UnitOfPower.WATT
    _attr_native_step = 1
    _attr_native_min_value = 100
    _percentage = False

    def __init__(
        self, coordinator: HoymilesHomeCoordinator, entry: HoymilesConfigEntry,
        key: str = "output_power_limit",
    ) -> None:
        super().__init__(coordinator, entry, key, "output_power")

    def _output_for_unit(self) -> dict[str, Any]:
        output = self.manager.output or {}
        if (output.get("action") == HIFLOW_OUTPUT_POWER_ACTION) == self._percentage:
            return output
        return {}

    @property
    def manager(self) -> OutputPowerSettings:
        return self.coordinator.output_settings

    @property
    def available(self) -> bool:
        return (
            self.coordinator.last_update_success
            and self.controls_enabled
            and not self.manager.read_only
            and self.manager.display_status() != "unavailable"
            and bool(self._output_for_unit())
        )

    @property
    def extra_state_attributes(self) -> dict[str, str | None]:
        stamp = self.manager.updated.get("output_power")
        return {
            "value_status": self.manager.display_status(),
            "last_confirmed_at": stamp.isoformat() if stamp is not None else None,
        }

    @property
    def native_value(self) -> int | None:
        return cast(int | None, self._output_for_unit().get("values", {}).get("total"))

    @property
    def native_max_value(self) -> int:
        # HA requires a numeric bound even before the initial read. This
        # placeholder never enables a control or supplies a cloud capability.
        return cast(int, self._output_for_unit().get("limits", {}).get("total", 100))

    async def async_set_native_value(self, value: float) -> None:
        minimum = self._attr_native_min_value
        maximum = 100 if self._percentage else 2**31 - 1
        if (
            type(value) not in (int, float)
            or not minimum <= value <= maximum
            or int(value) != value
        ):
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key=(
                    "invalid_output_percentage" if self._percentage else "invalid_output_power"
                ),
            )
        if self._percentage:
            await self._async_change(self.manager.async_set_power(int(value), percentage=True))
        else:
            await self._async_change(self.manager.async_set_power(int(value)))


class HoymilesHiFlowOutputPowerNumber(HoymilesOutputPowerNumber):
    _attr_device_class = None
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_native_min_value = 2
    _percentage = True

    def __init__(self, coordinator: HoymilesHomeCoordinator, entry: HoymilesConfigEntry) -> None:
        super().__init__(coordinator, entry, "output_power_limit_percent")
