"""Config flow for Hoymiles S-Miles Home."""

from __future__ import annotations

from collections.abc import Mapping
from functools import lru_cache
from typing import TYPE_CHECKING, Any, cast
from zoneinfo import available_timezones

if TYPE_CHECKING:
    # Current Home Assistant exposes Probatio types and aliases voluptuous at
    # runtime. Keep the compatible import for older Home Assistant versions.
    import probatio as vol
else:
    import voluptuous as vol

from homeassistant import config_entries
from homeassistant.config_entries import ConfigFlowResult
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    SelectSelector,
    SelectOptionDict,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import HoymilesHomeClient
from .cloud_logging import log_failure
from .const import (
    CLIENT_PROFILES,
    CONF_BATTERY_CONTROLS,
    CONF_BATTERY_TEMPERATURES,
    CONF_CLIENT_PROFILE,
    CONF_DEVICE_CONTROLS,
    CONF_ENDUSER_FLOW_DIRECTION,
    CONF_ENDUSER_INVERTER_STATUS,
    CONF_HISTORY_INTERVAL,
    CONF_INVERTER_DETAILS,
    CONF_SLEEP_CONTROLS,
    CONF_STATION_ID,
    CONF_STATION_TIMEZONE,
    DOMAIN,
    ENDUSER_FLOW_DIRECTIONS,
    HISTORY_INTERVALS,
    SETUP_REPAIR_REASONS,
)
from .enduser import flow_direction_option
from .errors import HoymilesAuthError, HoymilesConnectionError
from .telemetry import PV_POWER_SOURCE, PV_POWER_SOURCES

if TYPE_CHECKING:
    from .coordinator import HoymilesConfigEntry


def _profile_selector(default: str = "home") -> dict[vol.Marker, object]:
    return {
        vol.Optional(CONF_CLIENT_PROFILE, default=default): SelectSelector(
            SelectSelectorConfig(
                options=list(CLIENT_PROFILES),
                translation_key=CONF_CLIENT_PROFILE,
                mode=SelectSelectorMode.DROPDOWN,
            )
        )
    }


def _history_selector(options: Mapping[str, object]) -> dict[vol.Marker, object]:
    """Keep sampling opt-in and use the same choices for every account profile."""
    value = options.get(CONF_HISTORY_INTERVAL, "off")
    default = value if isinstance(value, str) and value in HISTORY_INTERVALS else "off"
    return {
        vol.Optional(CONF_HISTORY_INTERVAL, default=default): SelectSelector(
            SelectSelectorConfig(
                options=list(HISTORY_INTERVALS),
                translation_key=CONF_HISTORY_INTERVAL,
                mode=SelectSelectorMode.DROPDOWN,
            )
        )
    }


@lru_cache(maxsize=1)
def _time_zone_options() -> list[str]:
    """Enumerate the timezone database once, only from the executor."""
    return sorted(available_timezones())


async def _async_has_station_access(
    client: HoymilesHomeClient,
    profile: str,
    station_id: int,
) -> bool:
    """Use the same station validation for setup and reauthentication."""
    if profile == "enduser":
        await client.async_validate_station(station_id)
        return True
    tree = await client.async_device_tree(station_id)
    return isinstance(tree, (list, dict)) and bool(tree)


def _station_error(error: HoymilesConnectionError) -> str:
    reason = getattr(error, "reason", None)
    if isinstance(reason, str) and reason in SETUP_REPAIR_REASONS:
        return reason
    if reason == "unsupported_profile_operation":
        return "unsupported_station"
    if reason in {
        "invalid_enduser_metadata",
        "invalid_enduser_station_id",
        "invalid_enduser_classification",
        "invalid_enduser_tree",
    }:
        return "invalid_station_response"
    return "cannot_connect"


class HoymilesHomeConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Authenticate, then select one station or enter its ID manually."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: HoymilesConfigEntry) -> HoymilesHomeOptionsFlow:
        return HoymilesHomeOptionsFlow()

    def __init__(self) -> None:
        self._client: HoymilesHomeClient | None = None
        self._credentials: dict[str, str] = {}
        self._stations: list[dict[str, Any]] = []

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        """Renew credentials on the existing entry, retaining all identities."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self._async_update_account(
            self._get_reauth_entry(), "reauth_confirm", user_input
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the account used to access the configured plant."""
        return await self._async_update_account(
            self._get_reconfigure_entry(), "reconfigure", user_input
        )

    async def _async_update_account(
        self,
        entry: config_entries.ConfigEntry,
        step_id: str,
        user_input: dict[str, Any] | None,
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        reconfigure = step_id == "reconfigure"
        if user_input is not None:
            profile = user_input.get(
                CONF_CLIENT_PROFILE, entry.data.get(CONF_CLIENT_PROFILE, "home")
            )
            username = (
                user_input[CONF_USERNAME].strip()
                if reconfigure
                else entry.data[CONF_USERNAME]
            )
            client = HoymilesHomeClient(
                async_get_clientsession(self.hass, verify_ssl=True),
                username,
                user_input[CONF_PASSWORD],
                **({"profile": profile} if profile != "home" else {}),
            )
            try:
                await client.async_login()
                if not await _async_has_station_access(
                    client, profile, entry.data[CONF_STATION_ID]
                ):
                    errors["base"] = "invalid_station"
            except HoymilesAuthError as err:
                log_failure("reauthentication", err)
                errors["base"] = "invalid_auth"
            except HoymilesConnectionError as err:
                log_failure("reauthentication", err)
                errors["base"] = _station_error(err)
            if not errors:
                updates = {CONF_PASSWORD: user_input[CONF_PASSWORD]}
                if reconfigure:
                    updates[CONF_USERNAME] = username
                if profile != "home" or CONF_CLIENT_PROFILE in entry.data:
                    updates[CONF_CLIENT_PROFILE] = profile
                changed = any(
                    entry.data.get(key) != value for key, value in updates.items()
                )
                result = self.async_update_and_abort(entry, data_updates=updates)
                # Loaded entries already reload via the update listener. Reauth
                # can also recover a setup-error entry or reuse unchanged data.
                if not entry.update_listeners or (not reconfigure and not changed):
                    self.hass.config_entries.async_schedule_reload(entry.entry_id)
                return result
        schema: dict[vol.Marker, object] = {}
        if reconfigure:
            schema[vol.Required(CONF_USERNAME, default=entry.data[CONF_USERNAME])] = str
        schema.update(
            {
                vol.Required(CONF_PASSWORD): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
                **_profile_selector(entry.data.get(CONF_CLIENT_PROFILE, "home")),
            }
        )
        return self.async_show_form(
            step_id=step_id,
            data_schema=vol.Schema(schema),
            errors=errors,
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            self._credentials = {
                CONF_USERNAME: user_input[CONF_USERNAME].strip(),
                CONF_PASSWORD: user_input[CONF_PASSWORD],
            }
            profile = user_input.get(CONF_CLIENT_PROFILE, "home")
            if profile != "home":
                self._credentials[CONF_CLIENT_PROFILE] = profile
            self._client = HoymilesHomeClient(
                async_get_clientsession(self.hass, verify_ssl=True),
                self._credentials[CONF_USERNAME],
                self._credentials[CONF_PASSWORD],
                **({"profile": profile} if profile != "home" else {}),
            )
            self._stations = []
            try:
                await self._client.async_login()
            except HoymilesAuthError as err:
                log_failure("login", err)
                errors["base"] = "invalid_auth"
            except HoymilesConnectionError as err:
                log_failure("login", err)
                errors["base"] = _station_error(err)
            except Exception as err:  # noqa: BLE001
                log_failure("login", err)
                errors["base"] = "unknown"
            if not errors:
                try:
                    self._stations = await self._client.async_list_stations()
                except HoymilesAuthError as err:
                    log_failure("station_discovery", err)
                    errors["base"] = "invalid_auth"
                except Exception as err:  # noqa: BLE001
                    log_failure("station_discovery", err)
                    # Discovery is optional: keep the established sid setup path.
                    return self._manual_form({"base": "discovery_failed"})
                else:
                    if self._stations:
                        return await self.async_step_select_station()
                    return self._manual_form({"base": "no_stations"})

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_USERNAME): str,
                    vol.Required(CONF_PASSWORD): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
                    **_profile_selector(),
                }
            ),
            errors=errors,
        )

    async def async_step_select_station(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if self._client is None:
            return await self.async_step_user()
        errors: dict[str, str] = {}
        if user_input is not None:
            return await self._async_finish(user_input, "select_station")
        return self._station_form(errors)

    async def async_step_manual_station(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if self._client is None:
            return await self.async_step_user()
        if user_input is not None:
            return await self._async_finish(user_input, "manual_station")
        return self._manual_form({})

    def _station_form(self, errors: dict[str, str]) -> ConfigFlowResult:
        options: list[SelectOptionDict] = [
            {
                "value": str(station["sid"]),
                "label": (
                    f"{station['name']} ({station['sid']})"
                    if station["name"]
                    else str(station["sid"])
                ),
            }
            for station in self._stations
        ]
        return self.async_show_form(
            step_id="select_station",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_STATION_ID): SelectSelector(
                        SelectSelectorConfig(
                            options=options,
                            mode=SelectSelectorMode.DROPDOWN,
                            custom_value=True,
                        )
                    ),
                }
            ),
            errors=errors,
        )

    def _manual_form(self, errors: dict[str, str]) -> ConfigFlowResult:
        return self.async_show_form(
            step_id="manual_station",
            data_schema=vol.Schema(
                # Keep the submitted digits intact for the same strict check used
                # by the dropdown, including stations above JS's safe integer range.
                {vol.Required(CONF_STATION_ID): vol.Coerce(str)}
            ),
            errors=errors,
        )

    async def _async_finish(
        self, user_input: dict[str, Any], step_id: str
    ) -> ConfigFlowResult:
        client = self._client
        assert client is not None
        errors: dict[str, str] = {}
        raw_id = user_input[CONF_STATION_ID]
        try:
            if isinstance(raw_id, bool) or not isinstance(raw_id, (str, int)):
                raise ValueError
            if isinstance(raw_id, str):
                raw_id = raw_id.strip()
                if not raw_id.isascii() or not raw_id.isdecimal():
                    raise ValueError
            station_id = int(raw_id)
            if station_id <= 0:
                raise ValueError
        except (TypeError, ValueError):
            errors[CONF_STATION_ID] = "invalid_station_id"
        else:
            try:
                if not await _async_has_station_access(
                    client,
                    self._credentials.get(CONF_CLIENT_PROFILE, "home"),
                    station_id,
                ):
                    errors["base"] = "invalid_station"
            except HoymilesAuthError as err:
                log_failure("station_validation", err)
                return await self._async_login_form_with_error()
            except HoymilesConnectionError as err:
                log_failure("station_validation", err)
                errors["base"] = _station_error(err)
            except Exception as err:  # noqa: BLE001
                log_failure("station_validation", err)
                errors["base"] = "unknown"
            if not errors:
                # Keep the existing identity and persisted schema for upgrades.
                await self.async_set_unique_id(
                    f"{self._credentials[CONF_USERNAME].lower()}_{station_id}"
                )
                self._abort_if_unique_id_configured()
                if any(
                    type(entry.data.get(CONF_STATION_ID)) is int
                    and entry.data[CONF_STATION_ID] == station_id
                    for entry in self._async_current_entries(include_ignore=False)
                ):
                    return self.async_abort(reason="already_configured")
                # The config entry keeps its existing ID scheme. Reserve the
                # verified station across accounts until this flow is finished.
                if self._async_in_progress(match_context={CONF_STATION_ID: station_id}):
                    return self.async_abort(reason="already_in_progress")
                cast(dict[str, Any], self.context)[CONF_STATION_ID] = station_id
                return self.async_create_entry(
                    title=f"Hoymiles Home {station_id}",
                    data={**self._credentials, CONF_STATION_ID: station_id},
                )
        if step_id == "select_station":
            return self._station_form(errors)
        return self._manual_form(errors)

    async def _async_login_form_with_error(self) -> ConfigFlowResult:
        """Return to credentials if the session expires during station selection."""
        self._client = None
        self._credentials = {}
        self._stations = []
        result = await self.async_step_user()
        result["errors"] = {"base": "invalid_auth"}
        return result


class HoymilesHomeOptionsFlow(config_entries.OptionsFlow):
    """Allow comparison of PV fields without recreating the station."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        profile = self.config_entry.data.get(CONF_CLIENT_PROFILE, "home")
        if profile == "enduser":
            return await self.async_step_enduser(user_input)
        if user_input is not None:
            options = {**self.config_entry.options, **user_input}
            options.pop(CONF_BATTERY_TEMPERATURES, None)
            return self.async_create_entry(title="", data=options)
        timezones = await self.hass.async_add_executor_job(_time_zone_options)
        schema: dict[vol.Marker, object] = {
            **_history_selector(self.config_entry.options),
            vol.Required(
                PV_POWER_SOURCE,
                default=self.config_entry.options.get(PV_POWER_SOURCE, "auto"),
            ): SelectSelector(
                SelectSelectorConfig(
                    options=list(PV_POWER_SOURCES),
                    translation_key=PV_POWER_SOURCE,
                    mode=SelectSelectorMode.DROPDOWN,
                )
            ),
        }
        if profile != "installer":
            schema.update(
                {
                    vol.Optional(
                        option, default=self.config_entry.options.get(option, False)
                    ): BooleanSelector()
                    for option in (
                        CONF_BATTERY_CONTROLS,
                        CONF_DEVICE_CONTROLS,
                        CONF_INVERTER_DETAILS,
                        CONF_SLEEP_CONTROLS,
                    )
                }
            )
        schema[
            vol.Optional(
                CONF_STATION_TIMEZONE,
                default=self.config_entry.options.get(
                    CONF_STATION_TIMEZONE, self.hass.config.time_zone
                ),
            )
        ] = SelectSelector(
            SelectSelectorConfig(options=timezones, mode=SelectSelectorMode.DROPDOWN)
        )
        return self.async_show_form(step_id="init", data_schema=vol.Schema(schema))

    async def async_step_enduser(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Expose the options supported by the Enduser monitoring profile."""
        if user_input is not None:
            return self.async_create_entry(
                title="", data={**self.config_entry.options, **user_input}
            )
        timezones = await self.hass.async_add_executor_job(_time_zone_options)
        return self.async_show_form(
            step_id="enduser",
            data_schema=vol.Schema(
                {
                    **_history_selector(self.config_entry.options),
                    vol.Optional(
                        CONF_ENDUSER_INVERTER_STATUS,
                        default=self.config_entry.options.get(CONF_ENDUSER_INVERTER_STATUS)
                        is True,
                    ): BooleanSelector(),
                    vol.Optional(
                        CONF_ENDUSER_FLOW_DIRECTION,
                        default=flow_direction_option(self.config_entry.options),
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=list(ENDUSER_FLOW_DIRECTIONS),
                            translation_key=CONF_ENDUSER_FLOW_DIRECTION,
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    ),
                    vol.Required(
                        CONF_STATION_TIMEZONE,
                        default=self.config_entry.options.get(
                            CONF_STATION_TIMEZONE, self.hass.config.time_zone
                        ),
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=timezones, mode=SelectSelectorMode.DROPDOWN
                        )
                    ),
                }
            ),
        )
