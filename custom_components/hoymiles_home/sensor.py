"""Sensor platform for Hoymiles S-Miles Home."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from time import monotonic
from typing import Any, Callable, cast

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    EVENT_HOMEASSISTANT_STOP,
    EntityCategory,
    PERCENTAGE,
    UnitOfElectricCurrent,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfElectricPotential,
    UnitOfTemperature,
    UnitOfFrequency,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.restore_state import RestoreEntity, RestoredExtraData

from .battery import BATTERY_MODE_STATES, battery_settings_attributes
from .entity import HoymilesEntity, station_device_info
from .const import (
    CONF_STATION_ID,
    DOMAIN,
    CONF_HISTORY_INTERVAL,
    HISTORY_INTERVALS,
    HISTORY_FLUSH_SIGNAL,
)
from .coordinator import HoymilesConfigEntry, HoymilesHomeCoordinator
from .enduser_inverter import OPERATING_MODES, EnduserInverterStatusPoller, OperatingMode
from .energy import split_battery_power
from .inverter import inverter_model, inverter_ports
from .telemetry import (
    battery_activity,
    live_connected,
    live_power,
    number as _number,
    pv_power_details,
    status_codes,
)

# The coordinator refreshes measurements once for all entities.
PARALLEL_UPDATES = 0

type Measurement = int | float

LIVE_SENSOR_KEYS = {
    "pv_power",
    "load_power",
    "grid_power",
    "battery_power",
    "battery_charge_power",
    "battery_discharge_power",
    "battery_soc",
    "battery_activity",
    "ems",
    "brs",
    "chs",
    "bhs",
}
ENDUSER_SENSOR_KEYS = {
    "pv_power",
    "grid_power",
    "load_power",
    "battery_power",
    "battery_soc",
    "battery_charge_power",
    "battery_discharge_power",
    "battery_activity",
    "load_energy_today",
    "battery_charge_energy_today",
    "battery_discharge_energy_today",
    "today_energy",
    "month_energy",
    "year_energy",
    "total_energy",
}
BATTERY_ENERGY_KEYS = {
    "battery_charge_energy_today",
    "battery_discharge_energy_today",
}
HISTORY_ENERGY_KEYS = BATTERY_ENERGY_KEYS | {"load_energy_today"}
HISTORY_SENSOR_KEYS = HISTORY_ENERGY_KEYS | {
    "pv_power",
    "load_power",
    "grid_power",
    "battery_power",
    "battery_charge_power",
    "battery_discharge_power",
}


def _live(key: str) -> Callable[[dict[str, Any]], Any]:
    return lambda data: _number(live_power(data).get(key))


def _station(key: str) -> Callable[[dict[str, Any]], Any]:
    return lambda data: _number(data.get("station", {}).get(key))


def _calculated_energy(key: str) -> Callable[[dict[str, Any]], Any]:
    return lambda data: _number(data.get("battery_energy", {}).get(key))


def _raw_status(key: str) -> Callable[[dict[str, Any]], Any]:
    return lambda data: data.get("live", {}).get(key)


def _pv_power(data: dict[str, Any]) -> float | int | None:
    return cast(Measurement | None, pv_power_details(data)["value"])


def _pv_attributes(data: dict[str, Any]) -> dict[str, Any]:
    return {
        key: value for key, value in pv_power_details(data).items() if key != "value"
    }


def _status_attributes(data: dict[str, Any]) -> dict[str, Any]:
    if data.get("live", {}).get("_enduser_schema") == "es":
        return {
            "direction_mapping": "Enduser flow: battery inflow=charging, outflow=discharging"
        }
    return {
        "raw_codes": status_codes(data.get("live", {})),
        "direction_mapping": "brs: 0=idle, 1=charging, 2=discharging",
        "mapping_verified_on": "HMS-2000-4WB, HiBattery 4020-X",
        "other_status_meanings": "unverified",
    }


def _battery_charge_power(data: dict[str, Any]) -> float | int | None:
    """Return charging power as a positive value."""
    value = _live("bat")(data)
    if value is None:
        return None
    relay_status = _number(data.get("live", {}).get("brs"))
    charge, _discharge = split_battery_power(
        float(value),
        int(relay_status) if relay_status is not None and relay_status in (0, 1, 2) else None,
    )
    return charge


def _battery_discharge_power(data: dict[str, Any]) -> float | int | None:
    """Return discharging power as a positive value."""
    value = _live("bat")(data)
    if value is None:
        return None
    relay_status = _number(data.get("live", {}).get("brs"))
    _charge, discharge = split_battery_power(
        float(value),
        int(relay_status) if relay_status is not None and relay_status in (0, 1, 2) else None,
    )
    return discharge


@dataclass(frozen=True, kw_only=True)
class HoymilesDescription(SensorEntityDescription):
    """Describe a station sensor."""

    value_fn: Callable[[dict[str, Any]], Measurement | str | None]
    attributes_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None


def _battery_settings_attributes(data: dict[str, Any]) -> dict[str, Any]:
    return battery_settings_attributes(data.get("battery_settings", {}))


STATION_SENSORS = (
    HoymilesDescription(
        key="pv_power",
        translation_key="pv_power",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_pv_power,
        attributes_fn=_pv_attributes,
    ),
    HoymilesDescription(
        key="load_power",
        translation_key="load_power",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_live("load"),
    ),
    HoymilesDescription(
        key="load_energy_today",
        translation_key="load_energy_today",
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=_calculated_energy("consumption_wh"),
    ),
    HoymilesDescription(
        key="grid_power",
        translation_key="grid_power",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_live("grid"),
    ),
    HoymilesDescription(
        key="battery_power",
        translation_key="battery_power",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_live("bat"),
    ),
    HoymilesDescription(
        key="battery_charge_power",
        translation_key="battery_charge_power",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_battery_charge_power,
    ),
    HoymilesDescription(
        key="battery_discharge_power",
        translation_key="battery_discharge_power",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_battery_discharge_power,
    ),
    HoymilesDescription(
        key="battery_soc",
        translation_key="battery_soc",
        native_unit_of_measurement=PERCENTAGE,
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: _number(data.get("live", {}).get("soc")),
    ),
    HoymilesDescription(
        key="battery_charge_energy_today",
        translation_key="battery_charge_energy_today",
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=_calculated_energy("charge_wh"),
    ),
    HoymilesDescription(
        key="battery_discharge_energy_today",
        translation_key="battery_discharge_energy_today",
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=_calculated_energy("discharge_wh"),
    ),
    HoymilesDescription(
        key="battery_settings_access",
        translation_key="battery_settings_access",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: (
            "readable"
            if data.get("battery_settings", {}).get("readable")
            else "unavailable"
        ),
        attributes_fn=_battery_settings_attributes,
    ),
    HoymilesDescription(
        key="battery_mode",
        translation_key="battery_mode",
        device_class=SensorDeviceClass.ENUM,
        options=list(BATTERY_MODE_STATES.values()),
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: BATTERY_MODE_STATES.get(
            data.get("battery_settings", {}).get("mode")
        ),
        attributes_fn=_battery_settings_attributes,
    ),
    HoymilesDescription(
        key="battery_reserve_soc",
        translation_key="battery_reserve_soc",
        native_unit_of_measurement=PERCENTAGE,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: _number(
            data.get("battery_settings", {})
            .get("active_settings", {})
            .get("reserve_soc")
        ),
    ),
    HoymilesDescription(
        key="battery_activity",
        translation_key="battery_activity",
        device_class=SensorDeviceClass.ENUM,
        options=["idle", "charging", "discharging", "unrecognized"],
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: battery_activity(data.get("live", {})),
        attributes_fn=_status_attributes,
    ),
    *(
        HoymilesDescription(
            key=key,
            translation_key=key,
            entity_category=EntityCategory.DIAGNOSTIC,
            entity_registry_enabled_default=False,
            value_fn=_raw_status(key),
            attributes_fn=_status_attributes,
        )
        for key in ("ems", "brs", "chs", "bhs")
    ),
    HoymilesDescription(
        key="today_energy",
        translation_key="today_energy",
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=_station("today_eq"),
    ),
    HoymilesDescription(
        key="month_energy",
        translation_key="month_energy",
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=_station("month_eq"),
    ),
    HoymilesDescription(
        key="year_energy",
        translation_key="year_energy",
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=_station("year_eq"),
    ),
    HoymilesDescription(
        key="total_energy",
        translation_key="total_energy",
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=_station("total_eq"),
    ),
)


MODULE_SENSORS = (
    ("power", "MODULE_POWER", UnitOfPower.WATT, SensorDeviceClass.POWER),
    ("voltage", "MODULE_V", UnitOfElectricPotential.VOLT, SensorDeviceClass.VOLTAGE),
    (
        "current",
        "MODULE_I",
        UnitOfElectricCurrent.AMPERE,
        SensorDeviceClass.CURRENT,
    ),
)
INVERTER_DETAIL_SENSORS = (
    ("temperature", UnitOfTemperature.CELSIUS, SensorDeviceClass.TEMPERATURE),
    ("frequency", UnitOfFrequency.HERTZ, SensorDeviceClass.FREQUENCY),
    ("voltage", UnitOfElectricPotential.VOLT, SensorDeviceClass.VOLTAGE),
)


def _station_parent_id(
    coordinator: HoymilesHomeCoordinator, entry: HoymilesConfigEntry
) -> str | None:
    registry = dr.async_get(coordinator.hass)
    identifier = (DOMAIN, f"station_{entry.data[CONF_STATION_ID]}")
    if hasattr(registry, "async_get_device_by_identifier"):
        parent = registry.async_get_device_by_identifier(identifier, entry.entry_id)
    else:
        parent = registry.async_get_device(identifiers={identifier})
    return parent.id if parent is not None else None


def _inverter_device_info(
    coordinator: HoymilesHomeCoordinator, entry: HoymilesConfigEntry, inverter: dict[str, Any]
) -> DeviceInfo:
    info = DeviceInfo(
        identifiers={(DOMAIN, f"inverter_{inverter['id']}")},
        manufacturer="Hoymiles",
        name="Hoymiles microinverter",
        model=inverter_model(inverter),
        serial_number=inverter.get("sn"),
    )
    if (parent_id := _station_parent_id(coordinator, entry)) is not None:
        info["via_device_id"] = parent_id
    return info


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HoymilesConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up sensor entities."""
    coordinator = entry.runtime_data
    profile = getattr(coordinator.client, "profile", "home")
    enduser = profile == "enduser"
    station_sensors = [
        HoymilesStationSensor(coordinator, entry, description)
        for description in STATION_SENSORS
        if not enduser or description.key in ENDUSER_SENSOR_KEYS
    ]
    entities: list[SensorEntity] = list(station_sensors)
    history_option = getattr(entry, "options", {}).get(CONF_HISTORY_INTERVAL, "off")
    if isinstance(history_option, str) and history_option in HISTORY_INTERVALS[1:]:
        entities.extend(
            [
                HoymilesHistorySensor(source, entry, int(history_option))
                for source in station_sensors
                if source.entity_description.key in HISTORY_SENSOR_KEYS
            ]
        )
    async_add_entities(entities)
    if enduser and coordinator.enduser_inverter_status is not None:
        async_add_entities(
            [
                HoymilesEnduserOperatingStatusSensor(
                    coordinator, entry, coordinator.enduser_inverter_status
                )
            ]
        )
    if coordinator.home_features and coordinator.battery_controls:
        output = coordinator.output_settings
        read_only_added = False

        @callback
        def add_read_only_output() -> None:
            nonlocal read_only_added
            if (
                not read_only_added
                and output.read_only is True
                and output.display_status() != "unavailable"
            ):
                read_only_added = True
                async_add_entities([HoymilesReadOnlyOutputPowerSensor(coordinator, entry)])

        add_read_only_output()
        if not read_only_added:
            entry.async_on_unload(coordinator.async_add_listener(add_read_only_output))

    if coordinator.home_features or profile == "installer":
        added_ports: set[tuple[int, int]] = set()
        added_details: set[int] = set()
        last_inverters: list[dict[str, Any]] | None = None

        @callback
        def register_inverters() -> None:
            nonlocal last_inverters
            if coordinator.inverters is last_inverters:
                return
            previous = {item["id"] for item in last_inverters or ()}
            last_inverters = coordinator.inverters
            registry = dr.async_get(hass)
            if profile == "installer":
                for inverter in last_inverters:
                    registry.async_get_or_create(
                        config_entry_id=entry.entry_id,
                        **_inverter_device_info(coordinator, entry, inverter),
                    )
                return
            new: list[SensorEntity] = []
            for inverter in last_inverters:
                identity = inverter["id"]
                if identity not in previous and (
                    identity in added_details or any(key[0] == identity for key in added_ports)
                ):
                    identifier = (DOMAIN, f"inverter_{identity}")
                    device = (
                        registry.async_get_device_by_identifier(identifier, entry.entry_id)
                        if hasattr(registry, "async_get_device_by_identifier")
                        else registry.async_get_device(identifiers={identifier})
                    )
                    if device is None:
                        # The user removed the retired device while it was absent.
                        added_ports.difference_update(
                            {key for key in added_ports if key[0] == identity}
                        )
                        added_details.discard(identity)
                for port in inverter_ports(inverter):
                    if (identity, port) in added_ports:
                        continue
                    added_ports.add((identity, port))
                    new.extend(
                        HoymilesModuleSensor(
                            coordinator,
                            entry,
                            inverter,
                            port,
                            key,
                            quota,
                            unit,
                            device_class,
                        )
                        for key, quota, unit, device_class in MODULE_SENSORS
                    )
                if coordinator.inverter_details and identity not in added_details:
                    added_details.add(identity)
                    for key, unit, device_class in INVERTER_DETAIL_SENSORS:
                        new.append(
                            HoymilesInverterDetailSensor(
                                coordinator, entry, inverter, key, unit, device_class
                            )
                        )
            if new:
                async_add_entities(new)

        entry.async_on_unload(coordinator.async_add_listener(register_inverters))
        register_inverters()
    if coordinator.battery_telemetry.enabled:
        known_batteries = set()

        def add_battery_sensors() -> None:
            new: list[SensorEntity] = []
            for serial, record in coordinator.battery_telemetry.values.items():
                if serial not in known_batteries:
                    known_batteries.add(serial)
                    new.append(
                        HoymilesBatteryTemperatureSensor(
                            coordinator, entry, serial, record["parent"]
                        )
                    )
            if new:
                async_add_entities(new)

        entry.async_on_unload(coordinator.async_add_listener(add_battery_sensors))
        add_battery_sensors()


class HoymilesEnduserOperatingStatusSensor(HoymilesEntity, SensorEntity):
    """Report the inverter's operating mode with independent cloud freshness."""

    _attr_translation_key = "enduser_inverter_operating_status"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_options = list(OPERATING_MODES)

    def __init__(
        self,
        coordinator: HoymilesHomeCoordinator,
        entry: HoymilesConfigEntry,
        poller: EnduserInverterStatusPoller,
    ) -> None:
        super().__init__(coordinator)
        self._poller = poller
        self._attr_unique_id = f"{entry.entry_id}_enduser_inverter_operating_status"
        self._attr_device_info = station_device_info(entry.data[CONF_STATION_ID])

    @property
    def available(self) -> bool:
        return super().available and self._poller.sample is not None

    @property
    def native_value(self) -> OperatingMode | None:
        sample = self._poller.sample
        return sample.mode if sample is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, str] | None:
        sample = self._poller.sample
        return {"source_timestamp": sample.timestamp.isoformat()} if sample else None


class HoymilesReadOnlyOutputPowerSensor(HoymilesEntity, SensorEntity):
    """Display the confirmed station setting while the control target is unresolved."""

    _attr_translation_key = "output_power_limit_read_only"
    _attr_device_class = SensorDeviceClass.POWER
    _attr_native_unit_of_measurement = UnitOfPower.WATT
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: HoymilesHomeCoordinator, entry: HoymilesConfigEntry) -> None:
        super().__init__(coordinator)
        self._manager = coordinator.output_settings
        self._attr_unique_id = f"{entry.entry_id}_output_power_limit_read_only"
        self._attr_device_info = station_device_info(entry.data[CONF_STATION_ID])

    @property
    def available(self) -> bool:
        return (
            super().available
            and self._manager.read_only
            and self._manager.display_status() != "unavailable"
        )

    @property
    def native_value(self) -> Measurement | None:
        if self.available and (output := self._manager.output) is not None:
            return cast(int, output["values"]["total"])
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if not self.available:
            return None
        return {
            "value_status": self._manager.display_status(),
            "last_confirmed_at": self._manager.updated["output_power"].isoformat(),
        }


class HoymilesStationSensor(HoymilesEntity, SensorEntity):
    """A station-level sensor."""

    entity_description: HoymilesDescription

    def __init__(
        self, coordinator: HoymilesHomeCoordinator, entry: HoymilesConfigEntry,
        description: HoymilesDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        station_id = entry.data[CONF_STATION_ID]
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self._attr_device_info = station_device_info(station_id)

    @property
    def available(self) -> bool:
        data = self.coordinator.data or {}
        key = self.entity_description.key
        live = data.get("live", {})
        if (
            key in LIVE_SENSOR_KEYS | HISTORY_ENERGY_KEYS
            and data.get("live_available", True) is not True
            and data.get("live_last_confirmed_at") is None
        ):
            return False
        if (
            getattr(getattr(self.coordinator, "client", None), "profile", "home")
            == "enduser"
        ):
            if self.native_value is None:
                return False
            if (
                key == "load_energy_today"
                and _number(live_power(data).get("load")) is None
            ):
                return False
            if key in BATTERY_ENERGY_KEYS:
                # The daily total survives an individual missing power sample.
                # An initialized zero alone is not evidence of battery telemetry.
                energy = data.get("battery_energy", {})
                today = (
                    datetime.now(UTC)
                    .astimezone(self.coordinator.station_timezone)
                    .date()
                    .isoformat()
                )
                if (
                    not live_connected(live)
                    or energy.get("date") != today
                    or energy.get("enduser_battery_sampled") is not True
                ):
                    return False
        if key in {"today_energy", "month_energy", "year_energy", "total_energy"}:
            if not self.coordinator.station_is_fresh(key):
                return False
        return super().available and (
            key not in LIVE_SENSOR_KEYS
            or live_connected(live)
            or (key == "pv_power" and self.native_value == 0)
        )

    @property
    def native_value(self) -> Measurement | str | None:
        return self.entity_description.value_fn(self.coordinator.data or {})

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        data = self.coordinator.data or {}
        attributes_fn = self.entity_description.attributes_fn
        attributes = attributes_fn(data) if attributes_fn is not None else None
        stamp = data.get("live_last_confirmed_at")
        if (
            stamp is not None
            and self.entity_description.key in LIVE_SENSOR_KEYS | HISTORY_ENERGY_KEYS
        ):
            return {**(attributes or {}), "last_confirmed_at": stamp.isoformat()}
        return attributes


class HoymilesHistorySensor(HoymilesEntity, RestoreEntity, SensorEntity):
    """Publish snapshots locally; the original entity and cloud stay responsive."""

    def __init__(
        self, source: HoymilesStationSensor, entry: HoymilesConfigEntry, interval: int
    ) -> None:
        super().__init__(source.coordinator)
        self._source = source
        self._interval = interval
        self._energy = source.entity_description.key in HISTORY_ENERGY_KEYS
        key = source.entity_description.key + "_history"
        self.entity_description = replace(
            source.entity_description,
            key=key,
            translation_key=key,
            state_class=SensorStateClass.TOTAL if self._energy else source.state_class,
        )
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = source.device_info
        self._value: Measurement | None = None
        self._cycle: str | None = None
        self._history_available = False
        self._pending: tuple[Measurement, str | None] | None = None
        self._next_sample = 0.0
        self._minimum: Measurement | None = None
        self._minimum_cycle: str | None = None
        self._flush_signal = HISTORY_FLUSH_SIGNAL.format(entry.entry_id)
        self._cancel_boundary: Callable[[], None] | None = None

    @property
    def available(self) -> bool:
        return self._history_available

    @property
    def native_value(self) -> Measurement | None:
        return self._value

    @property
    def last_reset(self) -> datetime | None:
        if self._energy and self._cycle is not None:
            return (
                datetime.fromisoformat(self._cycle)
                .replace(tzinfo=self.coordinator.station_timezone)
                .astimezone(UTC)
            )
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        return {"sampling_interval_seconds": self._interval}

    async def async_added_to_hass(self) -> None:
        # Restore only a monotonicity guard, never display a restored measurement.
        if (
            self._energy
            and (extra := await self.async_get_last_extra_data()) is not None
        ):
            stored = extra.as_dict()
            today = (
                datetime.now(UTC)
                .astimezone(self.coordinator.station_timezone)
                .date()
                .isoformat()
            )
            value = _number(stored.get("value")) if isinstance(stored, dict) else None
            if value is not None and value >= 0 and stored.get("cycle") == today:
                self._minimum, self._minimum_cycle = value, today
        await super().async_added_to_hass()
        if self._energy:
            self.async_on_remove(
                async_dispatcher_connect(
                    self.hass, self._flush_signal, self._flush_energy
                )
            )
            self.async_on_remove(
                self.hass.bus.async_listen_once(
                    EVENT_HOMEASSISTANT_STOP, self._flush_energy
                )
            )
            self._schedule_boundary()
            self.async_on_remove(self._cancel_boundary_timer)
        self._handle_coordinator_update()

    @callback
    def _cancel_boundary_timer(self) -> None:
        if self._cancel_boundary is not None:
            self._cancel_boundary()
            self._cancel_boundary = None

    @callback
    def _schedule_boundary(self) -> None:
        # Flush an observed tail even if no live event arrives just before midnight.
        # This is a local publication timer, never a cloud refresh.
        now = datetime.now(UTC).astimezone(self.coordinator.station_timezone)
        midnight = datetime.combine(
            now.date() + timedelta(days=1), datetime.min.time(), now.tzinfo
        )
        when = midnight.astimezone(UTC) - timedelta(seconds=self._interval)
        if when <= now.astimezone(UTC):
            midnight = datetime.combine(
                now.date() + timedelta(days=2), datetime.min.time(), now.tzinfo
            )
            when = midnight.astimezone(UTC) - timedelta(seconds=self._interval)
        self._cancel_boundary = async_track_point_in_utc_time(
            self.hass, self._boundary_reached, when
        )

    @callback
    def _boundary_reached(self, _: datetime) -> None:
        self._flush_energy()
        self._schedule_boundary()

    @property
    def extra_restore_state_data(self) -> RestoredExtraData | None:
        return (
            RestoredExtraData({"value": self._minimum, "cycle": self._minimum_cycle})
            if self._energy
            else None
        )

    def _publish(self, value: Measurement, cycle: str | None) -> None:
        self._value, self._cycle = value, cycle
        self._history_available = True
        if self._energy:
            self._minimum, self._minimum_cycle = value, cycle
        self.async_write_ha_state()

    @callback
    def _flush_energy(self, *_: object) -> None:
        # Publish only an actually observed old counter, never extrapolate it.
        # Do not publish an old-day value with a new-day timestamp.
        today = (
            datetime.now(UTC)
            .astimezone(self.coordinator.station_timezone)
            .date()
            .isoformat()
        )
        if (
            self._energy
            and self._pending is not None
            and self._pending[1] == today
            and self._pending != (self._value, self._cycle)
        ):
            self._publish(*self._pending)

    @callback
    def _handle_coordinator_update(self) -> None:
        data = self.coordinator.data or {}
        if not self._energy and data.get("live_last_confirmed_at") is not None:
            return
        value = _number(self._source.native_value)
        available = self._source.available and value is not None
        cycle: str | None = None
        boundary = False
        if self._energy:
            now = datetime.now(UTC).astimezone(self.coordinator.station_timezone)
            cycle = (self.coordinator.data or {}).get("battery_energy", {}).get("date")
            # This also validates the source's cycle without parsing arbitrary text.
            available = available and value is not None and value >= 0 and cycle == now.date().isoformat()
            if self._minimum_cycle == cycle and self._minimum is not None:
                available = available and value is not None and value >= self._minimum
            midnight = datetime.combine(
                now.date() + timedelta(days=1), datetime.min.time(), now.tzinfo
            )
            boundary = (
                midnight.astimezone(UTC) - now.astimezone(UTC)
            ).total_seconds() <= self._interval
        if not available or value is None:
            if self._history_available:
                self._flush_energy()
                self._history_available = False
                self.async_write_ha_state()
            self._pending = None
            return
        self._pending = (value, cycle)
        clock = monotonic()
        if (
            not self._history_available
            or clock >= self._next_sample
            or cycle != self._cycle
            or boundary
        ):
            self._publish(value, cycle)
            self._next_sample = clock + self._interval


class HoymilesModuleSensor(HoymilesEntity, SensorEntity):
    """A PV-input sensor."""

    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self,
        coordinator: HoymilesHomeCoordinator,
        entry: HoymilesConfigEntry,
        inverter: dict[str, Any],
        port: int,
        key: str,
        quota: str,
        unit: str,
        device_class: SensorDeviceClass,
    ) -> None:
        super().__init__(coordinator)
        self._inverter_id = inverter["id"]
        self._port = port
        self._quota = quota
        self._attr_translation_key = f"module_{key}"
        self._attr_translation_placeholders = {"port": str(port)}
        self._attr_native_unit_of_measurement = unit
        self._attr_device_class = device_class
        self._attr_unique_id = f"{entry.entry_id}_{self._inverter_id}_pv{port}_{key}"
        self._attr_device_info = _inverter_device_info(coordinator, entry, inverter)

    @property
    def available(self) -> bool:
        data = self.coordinator.data or {}
        return (
            (super().available or self.coordinator.live_dns_failed)
            and self._inverter_id not in data.get("retired_inverter_ids", ())
            and (
                live_connected(data.get("live", {}))
                or (self._quota == "MODULE_POWER" and _number(self.native_value) == 0)
            )
            and self.coordinator.module_is_fresh(
                self._inverter_id, self._port, self._quota
            )
        )

    @property
    def native_value(self) -> Measurement | None:
        modules = cast(dict[int, dict[int, dict[str, float]]], (self.coordinator.data or {}).get("modules", {}))
        return modules.get(self._inverter_id, {}).get(self._port, {}).get(self._quota)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        stamp = self.coordinator.module_polling.module_field_updated.get(
            (self._inverter_id, self._port, self._quota)
        )
        return {
            "sample_time": stamp.isoformat() if stamp is not None else None,
            "last_valid_value": _number(self.native_value),
            "sample_status": (
                "unavailable"
                if stamp is None
                else (
                    "fresh"
                    if self.coordinator.module_is_fresh(
                        self._inverter_id, self._port, self._quota
                    )
                    else "stale"
                )
            ),
        }


class HoymilesInverterDetailSensor(HoymilesEntity, SensorEntity):
    """Optional read-only inverter telemetry from an explicitly enabled endpoint."""

    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self, coordinator: HoymilesHomeCoordinator, entry: HoymilesConfigEntry,
        inverter: dict[str, Any], key: str, unit: str, device_class: SensorDeviceClass,
    ) -> None:
        super().__init__(coordinator)
        self._inverter_id, self._key = inverter["id"], key
        self._attr_unique_id = f"{entry.entry_id}_{inverter['id']}_inverter_{key}"
        self._attr_translation_key = f"inverter_{key}"
        self._attr_suggested_display_precision = {
            "temperature": 1,
            "frequency": 2,
            "voltage": 1,
        }[key]
        self._attr_native_unit_of_measurement = unit
        self._attr_device_class = device_class
        self._attr_device_info = _inverter_device_info(coordinator, entry, inverter)

    @property
    def available(self) -> bool:
        data = self.coordinator.data or {}
        return (
            (super().available or self.coordinator.live_dns_failed)
            and self._inverter_id not in data.get("retired_inverter_ids", ())
            and live_connected(data.get("live", {}))
            and self.coordinator.module_polling.detail_is_fresh(
                self._inverter_id, self._key
            )
        )

    @property
    def native_value(self) -> Measurement | None:
        return _number(
            (self.coordinator.data or {})
            .get("inverter_details", {})
            .get(self._inverter_id, {})
            .get(self._key)
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        values = (
            (self.coordinator.data or {})
            .get("inverter_details", {})
            .get(self._inverter_id, {})
        )
        stamp = values.get(f"{self._key}_sample_time")
        return {
            "sample_time": stamp,
            "last_valid_value": _number(values.get(self._key)),
            "sample_status": (
                "unavailable"
                if stamp is None
                else (
                    "fresh"
                    if self.coordinator.module_polling.detail_is_fresh(
                        self._inverter_id, self._key
                    )
                    else "stale"
                )
            ),
        }


class HoymilesBatteryTemperatureSensor(HoymilesEntity, SensorEntity):
    """Celsius temperature for one battery or expansion pack, never an inverter."""

    _attr_translation_key = "battery_temperature"
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 1

    def __init__(
        self, coordinator: HoymilesHomeCoordinator, entry: HoymilesConfigEntry,
        serial: str, parent: str | None,
    ) -> None:
        super().__init__(coordinator)
        self._serial = serial
        self._attr_unique_id = f"{entry.entry_id}_battery_{serial}_temperature"
        self._attr_device_info = station_device_info(entry.data[CONF_STATION_ID])

    @property
    def available(self) -> bool:
        return (
            super().available
            and live_connected((self.coordinator.data or {}).get("live", {}))
            and self.coordinator.battery_telemetry.is_fresh(self._serial)
        )

    @property
    def native_value(self) -> Measurement | None:
        record = self.coordinator.battery_telemetry.values.get(self._serial)
        return record["temperature"] if record is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        stamp = self.coordinator.battery_telemetry.updated.get(self._serial)
        return {
            "fetched_at": stamp.isoformat() if stamp else None,
            "source": "battery_device_api",
            "freshness_basis": "cloud_response",
            "battery_serial": self._serial,
        }
