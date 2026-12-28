"""RGB and brightness settings for the battery's indicator strip."""

from homeassistant.components.light import LightEntity
from homeassistant.components.light.const import ATTR_BRIGHTNESS, ATTR_RGB_COLOR, ColorMode
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .coordinator import HoymilesConfigEntry, HoymilesHomeCoordinator
from .device_settings import STRIP_FIELDS
from .device_settings_entity import DeviceSettingsEntity

# The settings manager serializes writes to the indicator.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HoymilesConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    if coordinator.device_controls:
        async_add_entities([HoymilesIndicatorLight(coordinator, entry)])


class HoymilesIndicatorLight(DeviceSettingsEntity, LightEntity):
    _attr_supported_color_modes = {ColorMode.RGB}
    _attr_color_mode = ColorMode.RGB

    def __init__(self, coordinator: HoymilesHomeCoordinator, entry: HoymilesConfigEntry) -> None:
        super().__init__(coordinator, entry, "battery_indicator")

    @property
    def available(self) -> bool:
        return super().available and STRIP_FIELDS.keys() <= self.values.keys()

    @property
    def brightness(self) -> int | None:
        return self.values.get("slb")

    @property
    def rgb_color(self) -> tuple[int, int, int] | None:
        return (
            (self.values["r"], self.values["g"], self.values["b"])
            if all(key in self.values for key in ("r", "g", "b"))
            else None
        )

    @property
    def is_on(self) -> bool | None:
        brightness = self.brightness
        return brightness > 0 if brightness is not None else None

    async def async_turn_on(self, **kwargs: object) -> None:
        if not kwargs.keys() <= {ATTR_BRIGHTNESS, ATTR_RGB_COLOR}:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="invalid_indicator_option"
            )
        updates = {"slb": kwargs[ATTR_BRIGHTNESS]} if ATTR_BRIGHTNESS in kwargs else {}
        if ATTR_RGB_COLOR in kwargs:
            color = kwargs[ATTR_RGB_COLOR]
            if not isinstance(color, (tuple, list)) or len(color) != 3:
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="invalid_indicator_color"
                )
            updates.update(zip(("r", "g", "b"), color))
        await self._async_change(self.manager.async_set_lighting(updates, turn_on=True))

    async def async_turn_off(self, **kwargs: object) -> None:
        if kwargs:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="invalid_indicator_option"
            )
        await self._async_change(self.manager.async_set_lighting({"slb": 0}))
