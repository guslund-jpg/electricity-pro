"""Electricity Pro integration."""

from __future__ import annotations

from typing import cast

import probatio as vol

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import ConfigEntryError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.typing import ConfigType

from .const import (
    ATTR_CONFIG_ENTRY_ID,
    CONF_PRICE_ENTITY,
    DOMAIN,
    PLATFORMS,
    SERVICE_GET_MARKET_PRICE_FORECAST,
    SERVICE_PLAN_FLEXIBLE_LOAD,
)
from .coordinator import ElectricityProCoordinator
from .exceptions import ActionValidationError
from .flow_sources import CHANNELS
from .load_planning import MAX_LOAD_PERIODS
from .pricing_config import resolve_pricing_metadata
from .settings import resolve_settings
from .total_publication import total_publication_signal

type ElectricityProConfigEntry = ConfigEntry[ElectricityProCoordinator]

_GET_MARKET_PRICE_FORECAST_SCHEMA = vol.Schema(
    {vol.Required(ATTR_CONFIG_ENTRY_ID): cv.string}
)
_PLAN_FLEXIBLE_LOAD_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_CONFIG_ENTRY_ID): cv.string,
        vol.Required("duration"): cv.positive_time_period,
        vol.Required("deadline"): cv.datetime,
        vol.Optional("earliest_start"): cv.datetime,
        vol.Optional("max_periods", default=1): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=MAX_LOAD_PERIODS)
        ),
    }
)


def _action_coordinator(
    hass: HomeAssistant,
    entry_id: str,
    *,
    combined_error: bool = False,
) -> ElectricityProCoordinator:
    """Read one loaded owned coordinator, preserving each action's error wording."""
    entry = hass.config_entries.async_get_entry(entry_id)
    if entry is None or entry.domain != DOMAIN:
        raise ServiceValidationError(
            "Electricity Pro configuration must be loaded"
            if combined_error
            else "Electricity Pro config entry not found",
            translation_domain=DOMAIN,
            translation_key="config_entry_must_be_loaded"
            if combined_error
            else "config_entry_not_found",
        )
    if entry.state is not ConfigEntryState.LOADED:
        raise ServiceValidationError(
            "Electricity Pro configuration must be loaded"
            if combined_error
            else "Electricity Pro config entry is not loaded",
            translation_domain=DOMAIN,
            translation_key="config_entry_must_be_loaded"
            if combined_error
            else "config_entry_not_loaded",
        )
    # async_setup_entry owns runtime_data for loaded entries in our domain.
    return cast(ElectricityProCoordinator, entry.runtime_data)


def _action_validation_error(error: ValueError) -> ServiceValidationError:
    """Translate identified domain failures and retain other ValueErrors unchanged."""
    if isinstance(error, ActionValidationError):
        return ServiceValidationError(
            str(error), translation_domain=DOMAIN, translation_key=error.translation_key
        )
    return ServiceValidationError(str(error))


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up Electricity Pro integration-level actions."""

    async def async_get_market_price_forecast(
        call: ServiceCall,
    ) -> ServiceResponse:
        """Return a normalized forecast for one explicit config entry."""
        coordinator = _action_coordinator(hass, call.data[ATTR_CONFIG_ENTRY_ID])
        try:
            # The serializer's TypedDict contains only JSON-safe fields. Its
            # nested typed lists are invariant against HA's generic JSON type.
            return cast(ServiceResponse, coordinator.market_price_forecast_response)
        except ValueError as err:
            raise _action_validation_error(err) from err

    hass.services.async_register(
        DOMAIN,
        SERVICE_GET_MARKET_PRICE_FORECAST,
        async_get_market_price_forecast,
        schema=_GET_MARKET_PRICE_FORECAST_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )

    async def async_plan_flexible_load(call: ServiceCall) -> ServiceResponse:
        """Return the cheapest running time before a deadline for one config entry."""
        coordinator = _action_coordinator(hass, call.data[ATTR_CONFIG_ENTRY_ID])
        try:
            return cast(
                ServiceResponse,
                coordinator.flexible_load_plan_response(
                    duration=call.data["duration"],
                    deadline=call.data["deadline"],
                    earliest_start=call.data.get("earliest_start"),
                    max_periods=call.data["max_periods"],
                ),
            )
        except ValueError as err:
            raise _action_validation_error(err) from err

    hass.services.async_register(
        DOMAIN,
        SERVICE_PLAN_FLEXIBLE_LOAD,
        async_plan_flexible_load,
        schema=_PLAN_FLEXIBLE_LOAD_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )

    async def async_reset_monthly_energy(call: ServiceCall) -> None:
        """Reset monthly energy only for an explicitly selected loaded entry."""
        coordinator = _action_coordinator(hass, call.data[ATTR_CONFIG_ENTRY_ID])
        try:
            await coordinator.async_reset_monthly_energy()
        except ValueError as err:
            raise _action_validation_error(err) from err

    hass.services.async_register(
        DOMAIN,
        "reset_monthly_energy",
        async_reset_monthly_energy,
        schema=vol.Schema(
            {
                vol.Required(ATTR_CONFIG_ENTRY_ID): cv.string,
                vol.Required("confirm_reset"): vol.All(bool, vol.In([True])),
            }
        ),
    )

    async def async_confirm_meter_reset(call: ServiceCall) -> None:
        """Accept a genuine meter replacement only with explicit confirmation."""
        coordinator = _action_coordinator(hass, call.data[ATTR_CONFIG_ENTRY_ID])
        try:
            await coordinator.async_confirm_meter_reset()
        except ValueError as err:
            raise _action_validation_error(err) from err

    hass.services.async_register(
        DOMAIN,
        "confirm_meter_reset",
        async_confirm_meter_reset,
        schema=vol.Schema(
            {
                vol.Required(ATTR_CONFIG_ENTRY_ID): cv.string,
                vol.Required("confirm_reset"): vol.All(bool, vol.In([True])),
            }
        ),
    )

    async def async_confirm_flow_meter_reset(call: ServiceCall) -> None:
        """Rebaseline only an explicitly confirmed directional source."""
        coordinator = _action_coordinator(
            hass, call.data[ATTR_CONFIG_ENTRY_ID], combined_error=True
        )
        try:
            await coordinator.async_confirm_flow_meter_reset(
                call.data["channel"],
                call.data["source_entity"],
            )
        except ValueError as err:
            raise _action_validation_error(err) from err

    hass.services.async_register(
        DOMAIN,
        "confirm_flow_meter_reset",
        async_confirm_flow_meter_reset,
        schema=vol.Schema(
            {
                vol.Required(ATTR_CONFIG_ENTRY_ID): cv.string,
                vol.Required("channel"): vol.In(CHANNELS),
                vol.Required("source_entity"): cv.entity_id,
                vol.Required("confirm_reset"): vol.All(bool, vol.In([True])),
            }
        ),
    )
    return True


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ElectricityProConfigEntry,
) -> bool:
    """Set up Electricity Pro from a config entry."""
    settings = resolve_settings(entry.data, entry.options)
    if (
        settings.get(CONF_PRICE_ENTITY)
        and resolve_pricing_metadata(entry.data, entry.options) is None
    ):
        raise ConfigEntryError(
            "Configured price source requires explicit pricing metadata; "
            "open Electricity Pro options and confirm the price source"
        )

    coordinator = ElectricityProCoordinator(hass, entry)
    entry.runtime_data = coordinator

    await coordinator.async_start()
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    await hass.config_entries.async_forward_entry_setups(
        entry,
        PLATFORMS,
    )

    return True


async def async_unload_entry(
    hass: HomeAssistant,
    entry: ElectricityProConfigEntry,
) -> bool:
    """Unload an Electricity Pro config entry."""
    async_dispatcher_send(hass, total_publication_signal(entry.entry_id))
    return await hass.config_entries.async_unload_platforms(
        entry,
        PLATFORMS,
    )


async def _async_update_listener(
    hass: HomeAssistant,
    entry: ElectricityProConfigEntry,
) -> None:
    """Reload the config entry after options change."""
    await hass.config_entries.async_reload(entry.entry_id)
