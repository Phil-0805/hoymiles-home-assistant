"""Data coordinator for Hoymiles S-Miles Home."""

from __future__ import annotations

import asyncio
from copy import deepcopy
from datetime import UTC, datetime, timedelta, tzinfo
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryError
from homeassistant.util import dt as dt_util
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import HoymilesHomeClient, microinverters
from .errors import (
    HoymilesAuthError,
    HoymilesConnectionError,
    HoymilesDNSError,
    HoymilesRateLimitError,
)
from .battery_telemetry import BatteryTelemetryPoller
from .live_payload import LiveDelay
from .device_settings import DeviceSettings, read_retry_delay
from .enduser_inverter import EnduserInverterStatusPoller
from .sleep_controls import BatterySleepControls
from .output_power import OutputPowerSettings
from .battery import battery_settings_confirmed, writable_modes
from .const import (
    BATTERY_SETTINGS_INTERVAL,
    BATTERY_ENERGY_CALCULATION_VERSION,
    DOMAIN,
    ENERGY_SAVE_INTERVAL,
    LIVE_MIN_INTERVAL,
    MAX_ENERGY_SAMPLE_GAP,
    MODULE_INTERVAL,
    SETUP_REPAIR_REASONS,
    STATION_INTERVAL,
    STORAGE_VERSION,
)
from .energy import integrate_battery_energy, integrate_positive_energy
from .module_polling import ModuleField, ModulePoller, ModuleReadings
from .inverter import (
    home_discovery_topology,
    home_inverter_update,
    pv_only_topology,
    standalone_hms_target,
)
from .telemetry import PV_POWER_SOURCE, live_connected, number
from .cloud_logging import CloudDiagnosticError

_LOGGER = logging.getLogger(__name__)

BATTERY_WRITE_CONFIRM_ATTEMPTS = 8
BATTERY_WRITE_CONFIRM_INTERVAL = 3
ENDUSER_LIVE_RETENTION_LIMIT = timedelta(minutes=5)
DEVICE_TREE_INTERVAL = timedelta(hours=1)

type HoymilesConfigEntry = ConfigEntry[HoymilesHomeCoordinator]
type InverterChange = tuple[int, list[dict[str, Any]], tuple[tuple[int, str], ...], set[int]]


class HoymilesHomeCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Coordinate fast live data and slower chart data."""

    def __init__(
        self,
        hass: HomeAssistant,
        client: HoymilesHomeClient,
        station_id: int,
        pv_power_source: str = "auto",
        inverter_details: bool = False,
        station_timezone: tzinfo | None = None,
        battery_temperatures: bool = False,
        battery_controls: bool = False,
        device_controls: bool = False,
        sleep_controls: bool = False,
        reverse_enduser_battery_flow: bool = False,
        enduser_inverter_status: bool = False,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=LIVE_MIN_INTERVAL,
        )
        self.home_features = (
            getattr(client, "supports_home_features", True) is not False
        )
        self.sleep_controls = sleep_controls is True and self.home_features
        self.battery_sleep = BatterySleepControls(self)
        profile = getattr(client, "profile", "home")
        self.station_only = profile == "enduser"
        self._installer_profile = profile == "installer"
        self._reverse_enduser_battery_flow = reverse_enduser_battery_flow
        self.battery_controls = battery_controls is True and self.home_features
        self.client = client
        self.station_id = station_id
        self.pv_power_source = "pv" if self.station_only else pv_power_source
        self.device_tree: list[dict[str, Any]] = []
        self.inverters: list[dict[str, Any]] = []
        self._device_tree_refresh_at: datetime | None = None
        self._device_tree_task: asyncio.Task[None] | None = None
        self._pending_inverter_change: InverterChange | None = None
        self._retired_inverter_serials: dict[int, str] = {}
        self._model_retry_at: datetime | None = None
        self._model_retry_count = 0
        self._model_retry_limit = 2
        self._model_activity_context: tuple[int, list[dict[str, Any]]] | None = None
        self._model_activity_missing = False
        self._model_activity_returned = False
        self._model_activity_rearmed = False
        self._model_chart_stamps: dict[ModuleField, datetime] = {}
        self._model_recovery_task: asyncio.Task[None] | None = None
        self.station_timezone = station_timezone or dt_util.get_default_time_zone()
        self.inverter_details = inverter_details and self.home_features
        self.battery_telemetry = BatteryTelemetryPoller(
            hass,
            client,
            station_id,
            battery_temperatures and self.home_features,
            self._publish_modules,
        )
        self.module_polling = ModulePoller(
            hass,
            client,
            station_id,
            self.station_timezone,
            self.inverter_details,
            self._publish_modules,
        )
        self.station: dict[str, Any] = {}
        self.battery_settings: dict[str, Any] = {
            "readable": False,
            "error": "not_yet_read",
        }
        self._modules_updated = datetime.min.replace(tzinfo=UTC)
        self._station_updated = datetime.min.replace(tzinfo=UTC)
        self._station_attempted = datetime.min.replace(tzinfo=UTC)
        self._station_access_validated = False
        self._station_access_validated_id: int | None = None
        self._battery_capability_context: tuple[int, list[dict[str, Any]]] | None = None
        self._battery_capability_checked: tuple[int, list[dict[str, Any]]] | None = None
        self._battery_capability_retry_at: datetime | None = None
        self._battery_capability_retries = 0
        self._live_unavailable_reason: str | None = None
        self._live_measurements_unavailable = False
        self._output_live_context: tuple[int, str] | None = None
        self._live_uri_retry_at = datetime.min.replace(tzinfo=UTC)
        self._live_poll_at = datetime.min.replace(tzinfo=UTC)
        self._live_poll_station_id: int | None = None
        self._live_poll_pending = False
        self._enduser_last_live: tuple[int, datetime, dict[str, Any]] | None = None
        self._battery_settings_updated = datetime.min.replace(tzinfo=UTC)
        self._battery_read_retry_at: datetime | None = None
        self._battery_read_retry_count = 0
        self._battery_settings_paused_until = datetime.min.replace(tzinfo=UTC)
        self._energy_store: Store[dict[str, Any]] = Store(
            hass,
            STORAGE_VERSION,
            f"{DOMAIN}.{station_id}.battery_energy",
        )
        self._energy_date = datetime.now(self.station_timezone).date().isoformat()
        self._charge_wh = 0.0
        self._discharge_wh = 0.0
        self._consumption_wh = 0.0
        self._enduser_battery_sampled_today = False
        self._enduser_battery_direction_changed_today = False
        self._last_battery_power: float | None = None
        self._last_battery_relay_status: int | None = None
        self._last_battery_sample: datetime | None = None
        self._last_load_power: float | None = None
        self._last_load_sample: datetime | None = None
        self._next_energy_save = datetime.min.replace(tzinfo=UTC)
        self._battery_settings_lock = asyncio.Lock()
        self._battery_settings_task: asyncio.Task[bool] | None = None
        self._stopped = False
        self.unloading = False
        self.enduser_inverter_status = (
            EnduserInverterStatusPoller(
                hass,
                client,
                station_id,
                self.station_timezone,
                lambda: self.controls_active and self.station_id == station_id,
                self._publish_optional_update,
            )
            if self.station_only and enduser_inverter_status
            else None
        )
        self.device_controls = device_controls is True and self.home_features
        self.device_settings = DeviceSettings(
            hass,
            client,
            station_id,
            self.device_controls,
            lambda: self.device_tree,
            lambda: self.device_controls
            and self.controls_active
            and self.station_id == station_id,
            self._publish_optional_update,
        )
        self.cutoff_settings = DeviceSettings(
            hass,
            client,
            station_id,
            self.battery_controls,
            lambda: self.device_tree,
            lambda: self.battery_controls
            and self.controls_active
            and self.station_id == station_id,
            self._publish_optional_update,
            features=("cutoffs",),
        )
        self.output_settings = OutputPowerSettings(
            hass,
            client,
            station_id,
            self.battery_controls,
            lambda: self.device_tree,
            lambda: self.battery_controls
            and self.controls_active
            and self.station_id == station_id,
            self._publish_optional_update,
            get_inverters=lambda: self.inverters,
            get_live_state=self._output_read_live_state,
            confirmed_pv_only=self._confirmed_pv_only_for_output,
        )

    def _confirmed_pv_only_for_output(self) -> bool:
        return (
            self._battery_capability_context == (self.station_id, self.device_tree)
            and self._station_access_validated
            and self._station_access_validated_id == self.station_id
        )

    def _output_read_live_state(self) -> str | None:
        if (
            self._output_live_context is not None
            and self._output_live_context[0] == self.station_id
        ):
            return self._output_live_context[1]
        return None

    def _publish_optional_update(self) -> None:
        if not self._stopped and self.data is not None:
            self.async_update_listeners()

    async def async_initialize(self) -> None:
        """Restore today's calculated battery energy."""
        stored = await self._energy_store.async_load()
        if (
            not isinstance(stored, dict)
            or stored.get("date") != self._energy_date
            or stored.get("calculation_version") != BATTERY_ENERGY_CALCULATION_VERSION
        ):
            return
        if self.station_only:
            # Older stores have no direction marker. Adopt the configured
            # direction on their first save so subsequent changes are detectable.
            saved_direction = stored.get(
                "reverse_enduser_battery_flow", self._reverse_enduser_battery_flow
            )
            self._enduser_battery_direction_changed_today = (
                saved_direction is not self._reverse_enduser_battery_flow
                or stored.get("enduser_battery_direction_changed") is True
            )
        for key, attribute in (
            ("charge_wh", "_charge_wh"),
            ("discharge_wh", "_discharge_wh"),
            ("consumption_wh", "_consumption_wh"),
        ):
            if (
                self._enduser_battery_direction_changed_today
                and key != "consumption_wh"
            ):
                continue
            value = number(stored.get(key))
            if value is not None:
                setattr(self, attribute, max(float(value), 0.0))
        if (
            self.station_only
            and not self._enduser_battery_direction_changed_today
            and stored.get("enduser_battery_sampled") is True
        ):
            charge = number(stored.get("charge_wh"))
            discharge = number(stored.get("discharge_wh"))
            self._enduser_battery_sampled_today = (
                charge is not None
                and charge >= 0
                and discharge is not None
                and discharge >= 0
            )

    async def async_shutdown(self) -> None:
        """Cancel our background read before the entry is removed or reloaded."""
        self._stopped = True
        await self.battery_sleep.async_shutdown()
        if self.enduser_inverter_status is not None:
            await self.enduser_inverter_status.async_shutdown()
        self._model_retry_at = None
        self._battery_read_retry_at = None
        if self._device_tree_task and not self._device_tree_task.done():
            self._device_tree_task.cancel()
            try:
                await self._device_tree_task
            except asyncio.CancelledError:
                pass
        if self._model_recovery_task and not self._model_recovery_task.done():
            self._model_recovery_task.cancel()
            try:
                await self._model_recovery_task
            except asyncio.CancelledError:
                pass
        await self.device_settings.async_shutdown()
        await self.cutoff_settings.async_shutdown()
        await self.output_settings.async_shutdown()
        await super().async_shutdown()
        await self.module_polling.async_shutdown()
        await self.battery_telemetry.async_shutdown()
        if self._battery_settings_task and not self._battery_settings_task.done():
            self._battery_settings_task.cancel()
            try:
                await self._battery_settings_task
            except asyncio.CancelledError:
                pass

    def _start_battery_settings_refresh(
        self, *, retry: bool = False
    ) -> asyncio.Task[bool] | None:
        if not self.home_features:
            return None
        if not self.battery_reads_applicable:
            self.battery_settings = {"readable": False, "error": "not_applicable"}
            self._battery_read_retry_at = None
            return None
        if self._stopped or datetime.now(UTC) < self._battery_settings_paused_until:
            return None
        if self._battery_settings_task is None or self._battery_settings_task.done():
            self._battery_read_retry_at = None
            if not retry:
                self._battery_read_retry_count = 0
            self._battery_settings_task = self.hass.async_create_background_task(
                self._async_refresh_battery_settings(),
                f"{DOMAIN} battery settings",
            )
        return self._battery_settings_task

    @property
    def battery_reads_applicable(self) -> bool:
        """Read-only capability; never relax model/identity checks for writes."""
        if self._is_standalone_hms():
            return False
        return not (
            self._battery_capability_context == (self.station_id, self.device_tree)
            and pv_only_topology(self.device_tree)
        )

    @property
    def battery_read_applicability_reason(self) -> str:
        if self._is_standalone_hms():
            return "standalone_hms"
        return (
            "station_pv_without_battery"
            if not self.battery_reads_applicable
            else "not_excluded"
        )

    def _is_standalone_hms(self) -> bool:
        return (
            standalone_hms_target(
                self.device_tree, self.inverters, station_id=self.station_id
            )
            is not None
        )

    async def _async_check_battery_capability(
        self, stations: list[dict[str, Any]] | None = None
    ) -> None:
        if (
            not self.home_features
            or self._stopped
            or not self.battery_reads_applicable
            or not pv_only_topology(self.device_tree)
        ):
            return
        context = (self.station_id, deepcopy(self.device_tree))
        if self._battery_capability_checked != context:
            self._battery_capability_checked = context
            self._battery_capability_retries = 0
        elif self._battery_capability_retry_at is None or (
            datetime.now(UTC) < self._battery_capability_retry_at
        ):
            return
        self._battery_capability_retry_at = None
        self._battery_capability_context = None
        try:
            if stations is None:
                async with asyncio.timeout(12):
                    stations = await self.client.async_list_stations()
        except (HoymilesAuthError, HoymilesRateLimitError):
            raise
        except (HoymilesConnectionError, TimeoutError) as err:
            if not self._stopped and context == (self.station_id, self.device_tree):
                delay = read_retry_delay(err, self._battery_capability_retries)
                if delay is not None:
                    self._battery_capability_retries += 1
                    self._battery_capability_retry_at = datetime.now(UTC) + delay
            return
        if self._stopped or context != (self.station_id, self.device_tree):
            return
        matches = (
            [
                s
                for s in stations
                if isinstance(s, dict)
                and type(s.get("sid")) is int
                and s["sid"] == self.station_id
            ]
            if isinstance(stations, list)
            else []
        )
        if (
            len(matches) == 1
            and matches[0].get("battery_capability") == "pv_without_battery"
        ):
            self._battery_capability_context = context
            self._station_access_validated = True
            self._station_access_validated_id = self.station_id
            self.battery_settings = {"readable": False, "error": "not_applicable"}
            self._battery_read_retry_at = None

    async def async_refresh_battery_settings(self) -> bool:
        """Refresh read-only settings, sharing an in-flight read and its result."""
        running = self._battery_settings_task and not self._battery_settings_task.done()
        now = datetime.now(UTC)
        if not running and (
            now - self._battery_settings_updated < timedelta(seconds=30)
            or now < self._battery_settings_paused_until
        ):
            return False
        task = self._start_battery_settings_refresh()
        if task is None:
            return False
        if not await asyncio.shield(task):
            raise HoymilesConnectionError("Could not read battery settings")
        return True

    @property
    def modules(self) -> ModuleReadings:
        return self.module_polling.modules

    @modules.setter
    def modules(self, value: ModuleReadings) -> None:
        self.module_polling.modules = value

    @property
    def module_updated(self) -> dict[tuple[int, int], datetime]:
        return self.module_polling.updated

    def module_is_fresh(self, inverter_id: int, port: int, quota: str | None = None) -> bool:
        return self.module_polling.is_fresh(inverter_id, port, quota)

    @property
    def live_dns_failed(self) -> bool:
        return (
            self._live_unavailable_reason == "dns_error"
            and self.module_polling.station_id == self.station_id
        )

    def station_is_fresh(self, key: str) -> bool:
        """Expire cloud totals without carrying a prior local day/month/year."""
        now = datetime.now(UTC)
        if not timedelta(0) <= now - self._station_updated <= STATION_INTERVAL * 2:
            return False
        current = now.astimezone(self.station_timezone)
        stamp = self._station_updated.astimezone(self.station_timezone)
        if key == "today_energy":
            return current.date() == stamp.date()
        if key == "month_energy":
            return (current.year, current.month) == (stamp.year, stamp.month)
        if key == "year_energy":
            return current.year == stamp.year
        return True

    def _publish_modules(self) -> None:
        if not self._stopped and self.data is not None:
            self._consider_model_activity_recovery()
            self.data.update(
                {
                    "modules": self.modules,
                    "inverter_details": self.module_polling.details,
                }
            )
            self.async_update_listeners()

    def _energy_store_data(self) -> dict[str, Any]:
        return {
            "calculation_version": BATTERY_ENERGY_CALCULATION_VERSION,
            "date": self._energy_date,
            "charge_wh": self._charge_wh,
            "discharge_wh": self._discharge_wh,
            "consumption_wh": self._consumption_wh,
            "enduser_battery_sampled": self._enduser_battery_sampled_today,
            "reverse_enduser_battery_flow": self._reverse_enduser_battery_flow,
            "enduser_battery_direction_changed": (
                self._enduser_battery_direction_changed_today
            ),
        }

    async def async_save_energy(self) -> None:
        """Persist calculated battery energy immediately."""
        await self._energy_store.async_save(self._energy_store_data())

    async def _async_refresh_battery_settings(self) -> bool:
        """Refresh read-only battery settings without delaying live telemetry."""
        try:
            async with self._battery_settings_lock, asyncio.timeout(120):
                self.battery_settings = await self.client.async_battery_settings(
                    self.station_id
                )
        except (HoymilesAuthError, HoymilesConnectionError, TimeoutError) as err:
            self._battery_read_retry_at = None
            delay = read_retry_delay(err, self._battery_read_retry_count)
            if delay is not None and not self._stopped:
                self._battery_read_retry_count += 1
                self._battery_read_retry_at = datetime.now(UTC) + delay
            if isinstance(err, HoymilesRateLimitError):
                self._battery_settings_paused_until = max(
                    self._battery_settings_paused_until,
                    datetime.now(UTC) + timedelta(seconds=err.retry_after),
                )
            self.battery_settings = {
                "readable": False,
                "error": str(err) or "Battery settings read timed out",
            }
            _LOGGER.debug("Could not read battery settings: %s", err)
        else:
            self._battery_read_retry_at = None
            self._battery_read_retry_count = 0
        if not self._stopped:
            self._battery_settings_updated = datetime.now(UTC)
            if self.data is not None:
                self.data["battery_settings"] = self.battery_settings
                # Settings-only updates must not mark a failed live poll healthy.
                self.async_update_listeners()
        return self.battery_settings.get("readable") is True

    def _update_battery_energy(
        self, live: dict[str, Any], now: datetime
    ) -> dict[str, Any]:
        """Update the local daily charge/discharge energy counters."""
        local_date = now.astimezone(self.station_timezone).date().isoformat()
        if local_date != self._energy_date:
            self._energy_date = local_date
            self._charge_wh = 0.0
            self._discharge_wh = 0.0
            self._consumption_wh = 0.0
            self._enduser_battery_sampled_today = False
            self._enduser_battery_direction_changed_today = False
            self._reset_energy_samples()

        power = live.get("power")
        power = power if isinstance(power, dict) and live_connected(live) else {}
        value = (
            None
            if self._enduser_battery_direction_changed_today
            else number(power.get("bat"))
        )
        if value is not None:
            if self.station_only:
                self._enduser_battery_sampled_today = True
            current_power = float(value)
            relay_value = number(live.get("brs"))
            current_relay_status = (
                int(relay_value)
                if relay_value is not None and relay_value in (0, 1, 2)
                else None
            )
            if (
                self._last_battery_power is not None
                and self._last_battery_sample is not None
            ):
                elapsed = (now - self._last_battery_sample).total_seconds()
                if 0 < elapsed <= MAX_ENERGY_SAMPLE_GAP.total_seconds():
                    self._charge_wh, self._discharge_wh = integrate_battery_energy(
                        self._charge_wh,
                        self._discharge_wh,
                        self._last_battery_power,
                        current_power,
                        elapsed,
                        self._last_battery_relay_status,
                        current_relay_status,
                    )
            self._last_battery_power = current_power
            self._last_battery_relay_status = current_relay_status
            self._last_battery_sample = now
        else:
            self._last_battery_power = None
            self._last_battery_sample = None
            self._last_battery_relay_status = None

        load_value = number(power.get("load"))
        if load_value is not None:
            current_load_power = max(float(load_value), 0.0)
            if self._last_load_power is not None and self._last_load_sample is not None:
                elapsed = (now - self._last_load_sample).total_seconds()
                if 0 < elapsed <= MAX_ENERGY_SAMPLE_GAP.total_seconds():
                    self._consumption_wh = integrate_positive_energy(
                        self._consumption_wh,
                        self._last_load_power,
                        current_load_power,
                        elapsed,
                    )
            self._last_load_power = current_load_power
            self._last_load_sample = now
        else:
            self._last_load_power = None
            self._last_load_sample = None

        if now >= self._next_energy_save:
            self._energy_store.async_delay_save(self._energy_store_data, 5)
            self._next_energy_save = now + ENERGY_SAVE_INTERVAL

        return {
            "date": self._energy_date,
            "charge_wh": round(self._charge_wh, 3),
            "discharge_wh": round(self._discharge_wh, 3),
            "consumption_wh": round(self._consumption_wh, 3),
            "enduser_battery_sampled": self._enduser_battery_sampled_today,
        }

    def _check_battery_controls(self) -> None:
        """Also reject direct service calls and writes resumed after unload."""
        if not self.battery_controls or not self.controls_active:
            raise HoymilesConnectionError(
                "Battery controls are disabled; enable them in the integration options"
            )
        if not self.battery_reads_applicable:
            raise HoymilesConnectionError(
                "Battery settings are not applicable to this inverter-only station"
            )

    @property
    def controls_active(self) -> bool:
        return not self._stopped and not self.unloading

    async def _async_apply_battery_settings(
        self,
        mode: int | None,
        *,
        reserve_soc: int | None = None,
    ) -> None:
        """Write battery settings, read them back and notify entities."""
        async with self._battery_settings_lock:
            self._check_battery_controls()
            station_id, tree = self.station_id, deepcopy(self.device_tree)

            def guard() -> None:
                self._check_battery_controls()
                if self.station_id != station_id or self.device_tree != tree:
                    raise HoymilesConnectionError("Battery settings target changed")

            soc_change = reserve_soc is not None
            # Every write uses current cloud settings, including SOC changes.
            # The lock only serializes HA tasks; it cannot protect app edits.
            if not soc_change:
                if type(mode) is not int or mode not in writable_modes(
                    self.battery_settings
                ):
                    raise HoymilesConnectionError(
                        "Battery mode is not supported for writing"
                    )
            method = self.battery_settings.get("request_method")
            fresh = await self.client.async_battery_settings(station_id)
            guard()
            if (
                fresh.get("readable") is not True
                or fresh.get("request_method") != method
            ):
                raise HoymilesConnectionError(
                    "Fresh battery mode settings are unavailable"
                )
            self.battery_settings = fresh
            if self.data is not None:
                self.data["battery_settings"] = fresh
                self.async_update_listeners()
            if not soc_change and fresh.get("mode") == mode:
                return
            # Build the payload after taking the lock, using the latest readback.
            if soc_change:
                mode = self.battery_settings.get("mode")
                settings = self.battery_settings.get("active_settings")
            else:
                if mode not in writable_modes(self.battery_settings):
                    raise HoymilesConnectionError(
                        "Battery mode is not supported for writing"
                    )
                modes = self.battery_settings.get("mode_settings")
                settings = modes.get(mode) if isinstance(modes, dict) else None
            if (
                isinstance(mode, bool)
                or not isinstance(mode, int)
                or not isinstance(settings, dict)
            ):
                raise HoymilesConnectionError("Battery mode settings are unavailable")
            mode_data = deepcopy(settings)
            if reserve_soc is not None:
                mode_data["reserve_soc"] = reserve_soc
                if self.battery_settings.get("request_method") == "station_action_83":
                    mode_data["soc_l"] = reserve_soc
            if self.battery_settings.get("writable") is not True:
                raise HoymilesConnectionError(
                    "Battery settings are not verified against current app data"
                )
            if soc_change and (
                self.battery_settings.get("reserve_soc_verified") is not True
                or (method == "station_action_83" and "soc_h" not in mode_data)
            ):
                raise HoymilesConnectionError(
                    "Reserve SOC is not verified against current app data"
                )
            request_method = self.battery_settings.get("request_method")
            await self.client.async_write_battery_settings(
                station_id,
                mode,
                mode_data,
                request_method=request_method,
                guard=guard,
            )
            for attempt in range(BATTERY_WRITE_CONFIRM_ATTEMPTS):
                guard()
                refreshed = await self.client.async_battery_settings(station_id)
                guard()
                self.battery_settings = refreshed
                if self.data is not None:
                    self.data["battery_settings"] = refreshed
                    self.async_update_listeners()
                if (
                    refreshed.get("readable") is True
                    and refreshed.get("request_method") == request_method
                    and (
                        reserve_soc is None
                        or refreshed.get("reserve_soc_verified") is True
                    )
                    and battery_settings_confirmed(refreshed, mode, mode_data)
                ):
                    return
                if attempt + 1 < BATTERY_WRITE_CONFIRM_ATTEMPTS:
                    await asyncio.sleep(BATTERY_WRITE_CONFIRM_INTERVAL)
            raise HoymilesConnectionError(
                "Battery did not confirm the requested settings in time"
            )

    async def async_set_battery_reserve_soc(self, reserve_soc: int) -> None:
        """Set reserve SOC using a fresh settings snapshot under the write lock."""
        if (
            isinstance(reserve_soc, bool)
            or not isinstance(reserve_soc, int)
            or not 10 <= reserve_soc <= 100
        ):
            raise HoymilesConnectionError(
                "Reserve SOC must be an integer from 10 to 100"
            )
        await self._async_apply_battery_settings(None, reserve_soc=reserve_soc)

    async def async_set_battery_mode(self, mode: int) -> None:
        """Switch mode while preserving the latest complete settings block."""
        await self._async_apply_battery_settings(mode)

    def _consider_model_activity_recovery(self) -> None:
        """Allow one bounded second cycle after measurements return.

        Merely fetching the same old chart again is not a recovery signal.
        Bind the signal to the unchanged station/tree and retryable devices.
        No request is made here; the existing update ticks run scheduled reads.
        """
        if self._stopped or not self.home_features:
            return
        identities = {
            item["id"]
            for item in self.inverters
            if item.get("_model_discovery", {}).get("retryable") is True
        }
        if not identities:
            return
        context = (self.station_id, self.device_tree)
        if self._model_activity_context is None:
            self._model_activity_context = deepcopy(context)
        if context != self._model_activity_context:
            return
        available = self._output_read_live_state() == "available"
        fresh_chart = False
        advanced_chart = False
        for key, stamp in self.module_polling.module_field_updated.items():
            if key[0] not in identities:
                continue
            previous = self._model_chart_stamps.get(key)
            if previous is None or stamp > previous:
                self._model_chart_stamps[key] = stamp
            if self.module_polling.is_fresh(*key):
                fresh_chart = True
                advanced_chart |= previous is not None and stamp > previous
        if not available and not fresh_chart:
            self._model_activity_missing = True
        if self._model_activity_missing and (available or advanced_chart):
            self._model_activity_returned = True
        if (
            self._model_activity_returned
            and (available or fresh_chart)
            and not self._model_activity_rearmed
            and self._model_retry_count == 2
            and self._model_retry_at is None
            and (self._model_recovery_task is None or self._model_recovery_task.done())
        ):
            self._model_activity_rearmed = True
            self._model_retry_limit = 4
            self._model_retry_at = datetime.now(UTC) + MODULE_INTERVAL

    async def _async_enrich_inverter_models(self) -> None:
        """Recover missing metadata with bounded retries on existing ticks.

        These five/fifteen-minute delays are client policy, not cloud limits.
        Never apply a result after unload or a concurrent identity/tree change.
        """
        self._model_retry_at = None
        if self._stopped or not self.home_features:
            return
        if self._model_retry_count > 2 and self._model_activity_context != (
            self.station_id,
            self.device_tree,
        ):
            return
        station_id = self.station_id
        tree = deepcopy(self.device_tree)
        original = deepcopy(self.inverters)
        requested = [
            item
            for item in original
            if self._model_retry_count == 0
            or item.get("_model_discovery", {}).get("retryable") is True
        ]
        if not requested:
            return
        recovered = await self.client.async_enrich_inverters(station_id, requested)
        if (
            self._stopped
            or self.station_id != station_id
            or self.device_tree != tree
            or self.inverters != original
        ):
            return
        replacements = {item["id"]: item for item in recovered}
        enriched = [replacements.get(item["id"], item) for item in original]
        self.inverters = enriched
        if self.data is not None:
            self.data["inverters"] = enriched
            self.async_update_listeners()
        delays = (MODULE_INTERVAL, 3 * MODULE_INTERVAL) * 2
        if self._model_retry_count < self._model_retry_limit and any(
            item.get("_model_discovery", {}).get("retryable") is True
            for item in enriched
        ):
            self._model_retry_at = datetime.now(UTC) + delays[self._model_retry_count]

    def _start_model_recovery(self) -> None:
        """Coalesce optional reads without delaying the fast live update."""
        if (
            self._stopped
            or not self.home_features
            or self._model_retry_at is None
            or self._model_retry_count >= self._model_retry_limit
            or datetime.now(UTC) < self._model_retry_at
            or self._model_recovery_task is not None
            and not self._model_recovery_task.done()
        ):
            return
        self._model_retry_at = None
        self._model_retry_count += 1
        self._model_recovery_task = self.hass.async_create_background_task(
            self._async_enrich_inverter_models(), f"{DOMAIN} model discovery recovery"
        )

    async def _async_validate_station_access(self) -> list[dict[str, Any]] | None:
        """Validate partial startup and retain the station list for Home capability discovery."""
        stations = None
        if self.station_only:
            await self.client.async_validate_station(self.station_id)
        else:
            stations = await self.client.async_list_stations()
            if (
                type(self.station_id) is not int
                or self.station_id <= 0
                or not isinstance(stations, list)
                or not any(
                    isinstance(station, dict)
                    and type(station.get("sid")) is int
                    and station["sid"] == self.station_id
                    for station in stations
                )
            ):
                raise HoymilesConnectionError(
                    "Selected station is not accessible to this account"
                )
        self._station_access_validated = True
        self._station_access_validated_id = self.station_id
        return stations

    @property
    def _home_discovery_allowed(self) -> bool:
        return self.home_features and not self.station_only

    async def _async_refresh_device_tree(self) -> None:
        """Discover devices on the existing read path without delaying Live."""
        station_id, previous = self.station_id, self.device_tree
        permissions = (self.battery_controls, self.device_controls, self.sleep_controls)
        pending_change, self._pending_inverter_change = self._pending_inverter_change, None
        try:
            async with asyncio.timeout(12):
                tree = await self.client.async_device_tree(station_id)
        except (HoymilesAuthError, HoymilesConnectionError, TimeoutError):
            return
        finally:
            self._device_tree_refresh_at = datetime.now(UTC) + DEVICE_TREE_INTERVAL
        if (
            not self.controls_active
            or self.station_id != station_id
            or self.device_tree is not previous
            or not isinstance(tree, list)
            or not tree
            or tree == previous
        ):
            return
        if self._installer_profile:
            inverters = microinverters(tree, children_only=True)
        else:
            if (
                not self._home_discovery_allowed
                or (
                    self._model_recovery_task is not None
                    and not self._model_recovery_task.done()
                )
                or permissions != (
                    self.battery_controls, self.device_controls, self.sleep_controls
                )
            ):
                return
            known = {item["id"] for item in self.inverters}
            update = home_inverter_update(previous, tree, station_id)
            if update is None:
                return
            new, departed = update
            if not (new or departed) or any(item["id"] in known for item in new):
                return
            new_identities = tuple(sorted(
                (item["id"], str(item.get("sn") or "").strip().casefold()) for item in new
            ))
            if any(
                self._retired_inverter_serials.get(identity, serial) != serial
                for identity, serial in new_identities
            ):
                return
            if departed:
                change = (station_id, previous, new_identities, departed)
                if change != pending_change:
                    # A missing inverter can be a transient cloud response.
                    # Confirm the same change on the next scheduled read.
                    self._pending_inverter_change = change
                    return
                self._retired_inverter_serials.update(
                    (item["id"], str(item.get("sn") or "").strip().casefold())
                    for item in self.inverters if item["id"] in departed
                )
            # Keep enriched metadata for devices that survived the update.
            inverters = [item for item in self.inverters if item["id"] not in departed]
            inverters.extend(new)
        self.device_tree = tree
        self.inverters = inverters
        if self.data is not None:
            self.data["device_tree"] = tree
            self.data["inverters"] = inverters
            self.data["retired_inverter_ids"] = self._retired_inverter_serials.keys() - {
                inverter["id"] for inverter in inverters
            }
            self.async_update_listeners()

    def _start_background_reads(self, now: datetime) -> None:
        """Schedule slower reads through their existing intervals and guards."""
        if self.enduser_inverter_status is not None:
            self.enduser_inverter_status.start(now)
        if (
            (self._installer_profile or self._home_discovery_allowed)
            and self._device_tree_refresh_at is not None
            and now >= self._device_tree_refresh_at
            and self.controls_active
            and self._output_read_live_state() == "available"
            and (self._device_tree_task is None or self._device_tree_task.done())
        ):
            self._device_tree_task = self.hass.async_create_background_task(
                self._async_refresh_device_tree(), f"{DOMAIN} device discovery"
            )
        if now >= self._battery_settings_paused_until:
            if now - self._battery_settings_updated >= BATTERY_SETTINGS_INTERVAL:
                self._battery_settings_updated = now
                self._start_battery_settings_refresh()
            elif (
                self._battery_read_retry_at is not None
                and now >= self._battery_read_retry_at
            ):
                self._start_battery_settings_refresh(retry=True)

        if self.battery_reads_applicable:
            self.battery_telemetry.start()
        self.device_settings.start()
        self.cutoff_settings.start()
        self.output_settings.start()
        self._start_module_read(now)

    def _start_module_read(self, now: datetime) -> None:
        if (
            self.home_features
            and not self._stopped
            and self.inverters
            and now - self._modules_updated >= MODULE_INTERVAL
        ):
            self._modules_updated = now
            self.module_polling.start(self.inverters)

    def _schedule_live_poll(
        self, now: datetime, milliseconds: int | float, *, pending: bool
    ) -> None:
        remaining = datetime.max.replace(tzinfo=UTC) - now
        if pending:
            # A validated integer wait can exceed the datetime range.
            milliseconds = min(milliseconds, remaining // timedelta(milliseconds=1))
        try:
            delay = max(LIVE_MIN_INTERVAL, timedelta(milliseconds=milliseconds))
        except OverflowError:
            delay = LIVE_MIN_INTERVAL
        self.update_interval = min(delay, STATION_INTERVAL)
        self._live_poll_pending = pending
        if pending or delay > STATION_INTERVAL:
            self._live_poll_at = now + min(delay, remaining)
            self._live_poll_station_id = self.station_id
        else:
            self._live_poll_station_id = None

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            now = datetime.now(UTC)
            live = {}
            live_available = False
            station_access_rows = None
            waiting_for_live = (
                now < self._live_poll_at and self._live_poll_station_id == self.station_id
            )
            pending_live = waiting_for_live and self._live_poll_pending
            if not waiting_for_live and now >= self._live_uri_retry_at:
                self._live_unavailable_reason = None
                try:
                    result = await self.client.async_live(self.station_id)
                except HoymilesDNSError:
                    self._live_unavailable_reason = "dns_error"
                    # The chart API has its own address. Keep the existing
                    # cadence for an established station even if Live fails.
                    if (
                        self.data is not None
                        and self.device_tree
                        and self.live_dns_failed
                    ):
                        self._start_module_read(datetime.now(UTC))
                    raise
                except CloudDiagnosticError as err:
                    # An absent server address is not usable offline telemetry.
                    # Validate the station independently before accepting partial setup.
                    self._live_unavailable_reason = err.reason
                    if err.reason not in {"missing_uri", "live_no_measurements"}:
                        raise
                    self._live_uri_retry_at = datetime.now(UTC) + STATION_INTERVAL
                else:
                    self._live_uri_retry_at = datetime.min.replace(tzinfo=UTC)
                    if isinstance(result, LiveDelay):
                        pending_live = True
                        self._schedule_live_poll(
                            datetime.now(UTC), result.milliseconds, pending=True
                        )
                    else:
                        live = result
                        live_available = True
                        self._output_live_context = (
                            self.station_id,
                            (
                                "offline"
                                if number(live.get("con")) == 0
                                else "available" if live_connected(live) else "unavailable"
                            ),
                        )
            if not live_available:
                if waiting_for_live or pending_live:
                    self._live_unavailable_reason = "live_poll_delayed"
                if not waiting_for_live or self._output_read_live_state() != "offline":
                    self._output_live_context = (self.station_id, "unavailable")
                self._reset_energy_samples()
                if (not waiting_for_live or pending_live) and (
                    not self._station_access_validated
                    or self._station_access_validated_id != self.station_id
                ):
                    station_access_rows = await self._async_validate_station_access()
            now = datetime.now(UTC)
            battery_energy = self._update_battery_energy(live, now)
            retained_at = None
            if live_available:
                self._schedule_live_poll(
                    now, number(live.get("dly")) or 0, pending=False
                )
                if self.station_only and live_connected(live):
                    self._enduser_last_live = (self.station_id, now, live)
                else:
                    self._enduser_last_live = None
            elif waiting_for_live or pending_live:
                self.update_interval = max(
                    LIVE_MIN_INTERVAL, min(self._live_poll_at - now, STATION_INTERVAL)
                )
                if self._enduser_last_live is not None:
                    sample_station, sample_at, sample = self._enduser_last_live
                    # Long server waits and repeated wait-only replies cannot
                    # keep an old measurement visible indefinitely.
                    remaining = ENDUSER_LIVE_RETENTION_LIMIT - (now - sample_at)
                    if (
                        sample_station == self.station_id
                        and timedelta(0) < remaining <= ENDUSER_LIVE_RETENTION_LIMIT
                    ):
                        live, retained_at = sample, sample_at
                        self.update_interval = min(self.update_interval, remaining)
                    else:
                        self._enduser_last_live = None
            else:
                self.update_interval = STATION_INTERVAL
                self._enduser_last_live = None

            if (
                not self.device_tree
                and not self.station_only
                and self._device_tree_refresh_at is None
            ):
                tree = await self.client.async_device_tree(self.station_id)
                if not isinstance(tree, (list, dict)):
                    raise HoymilesConnectionError("Invalid station device tree")
                self.device_tree = tree
                self.inverters = microinverters(
                    self.device_tree, children_only=not self.home_features
                )
                if self._installer_profile or (
                    self._home_discovery_allowed
                    and home_discovery_topology(tree, station_id=self.station_id)
                ):
                    self._device_tree_refresh_at = (
                        datetime.now(UTC) + DEVICE_TREE_INTERVAL
                    )
                await self._async_enrich_inverter_models()
            elif self._model_retry_at is not None and now >= self._model_retry_at:
                self._start_model_recovery()

            self._consider_model_activity_recovery()

            await self._async_check_battery_capability(station_access_rows)

            if now - self._station_attempted >= STATION_INTERVAL:
                # Failed totals must not turn a once-per-minute request into
                # another request on every fast live poll.
                self._station_attempted = now
                try:
                    self.station = await self.client.async_station_realtime(
                        self.station_id
                    )
                except (HoymilesAuthError, HoymilesRateLimitError):
                    raise
                except HoymilesConnectionError as err:
                    _LOGGER.debug("Could not update station totals: %s", err)
                else:
                    self._station_updated = now

            self._start_background_reads(now)

            # Report a live-only outage when the station still refreshes but
            # there is no usable current or briefly retained reading to show.
            live_unavailable = (
                not live_available and retained_at is None
            ) or not live_connected(live)
            if live_unavailable != self._live_measurements_unavailable:
                self._live_measurements_unavailable = live_unavailable
                if live_unavailable:
                    _LOGGER.info("Hoymiles live measurements became unavailable")
                else:
                    _LOGGER.info("Hoymiles live measurements recovered")

            return {
                PV_POWER_SOURCE: self.pv_power_source,
                "live": live,
                "live_available": live_available,
                "live_last_confirmed_at": retained_at,
                "station": self.station,
                "device_tree": self.device_tree,
                "inverters": self.inverters,
                "retired_inverter_ids": self._retired_inverter_serials.keys() - {
                    inverter["id"] for inverter in self.inverters
                },
                "modules": self.modules,
                "inverter_details": self.module_polling.details,
                "battery_energy": battery_energy,
                "battery_settings": self.battery_settings,
            }
        except HoymilesAuthError as err:
            self._clear_failed_live_refresh()
            raise ConfigEntryAuthFailed(str(err)) from err
        except HoymilesRateLimitError as err:
            self._clear_failed_live_refresh()
            raise UpdateFailed(str(err), retry_after=err.retry_after) from err
        except HoymilesConnectionError as err:
            self._clear_failed_live_refresh()
            if (
                self.data is None
                and (self._installer_profile or self.station_only)
                and isinstance(err, CloudDiagnosticError)
                and err.reason in SETUP_REPAIR_REASONS
            ):
                raise ConfigEntryError(
                    translation_domain=DOMAIN,
                    translation_key=err.reason,
                ) from err
            if (
                self.data is None
                and self.station_only
                and isinstance(err, CloudDiagnosticError)
                and err.reason == "unsupported_profile_operation"
            ):
                raise ConfigEntryError(
                    translation_domain=DOMAIN,
                    translation_key="unsupported_station",
                ) from err
            raise UpdateFailed(str(err)) from err

    def _clear_failed_live_refresh(self) -> None:
        self._enduser_last_live = None
        self._output_live_context = (self.station_id, "unavailable")
        self._reset_energy_samples()

    def _reset_energy_samples(self) -> None:
        """Break energy integration at day boundaries or missing measurements."""
        self._last_battery_power = self._last_battery_sample = None
        self._last_battery_relay_status = None
        self._last_load_power = self._last_load_sample = None
