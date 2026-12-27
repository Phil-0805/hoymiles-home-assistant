"""Shared entity naming and station device information."""

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import HoymilesHomeCoordinator


class HoymilesEntity(CoordinatorEntity[HoymilesHomeCoordinator]):
    """Use device-relative names on every Hoymiles platform."""

    _attr_has_entity_name = True


def station_device_info(station_id: int) -> DeviceInfo:
    """Use one stable device description for a station and its entities."""
    return DeviceInfo(
        identifiers={(DOMAIN, f"station_{station_id}")},
        manufacturer="Hoymiles",
        name=f"S-Miles Home {station_id}",
        model="S-Miles Home station",
    )
