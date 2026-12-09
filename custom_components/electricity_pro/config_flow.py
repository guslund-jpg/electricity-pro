"""Config flow for Electricity Pro."""

from __future__ import annotations

import asyncio
from copy import deepcopy
from typing import Any

import probatio as vol
from homeassistant import config_entries
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlowResult,
    OptionsFlow,
    ConfigEntryState,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import selector
from homeassistant.util import dt as dt_util

from .flow_navigation import NavigationFlow

from .const import (
    CONF_ACCUMULATED_COST_TODAY_ENTITY,
    CONF_CURRENT_L1_ENTITY,
    CONF_CURRENT_L2_ENTITY,
    CONF_CURRENT_L3_ENTITY,
    CONF_ENERGY_ENTITY,
    CONF_FORECAST_NORDPOOL_CONFIG_ENTRY,
    CONF_FIXED_SUPPLIER_FEE_MONTHLY,
    CONF_FORECAST_PRICE_AREA,
    CONF_GRID_FEE_WORKDAY_ENTITY,
    CONF_MONTHLY_PEAK_HOUR_CONSUMPTION_ENTITY,
    CONF_MONTHLY_PEAK_HOUR_TIME_ENTITY,
    CONF_POWER_ENTITY,
    CONF_PRICE_ENTITY,
    CONF_PRICE_INCLUDED_COMPONENTS,
    CONF_PRICE_VAT_TREATMENT,
    CONF_PRICE_VAT_RATE,
    CONF_PRICING_STRATEGY,
    CONF_SETUP_METHOD,
    CONF_SUPPLIER_MARKUP_PER_KWH,
    CONF_TIBBER_DEVICE,
    CONF_VOLTAGE_L1_ENTITY,
    CONF_VOLTAGE_L2_ENTITY,
    CONF_VOLTAGE_L3_ENTITY,
    DOMAIN,
)
from .pricing import (
    PriceComponent,
    PricingStrategy,
    VatTreatment,
)
from .grid_config import grid_schema
from .coordinator import ElectricityProCoordinator
from .eltariff import EltariffError
from decimal import Decimal
from .source_adapters import DiscoveredSource, discover_tibber_sources
from .settings import resolve_settings
from .measurement_config import (
    MeasurementFlow,
    measurement_suggestions,
)
from .market_config import (
    MARKET_KEYS,
    MarketPriceFlow,
    market_suggestions,
)
from .supplier_config import SUPPLIER_KEYS, SupplierFlow
from .flow_sources import FLOW_KEYS
from .export_price_config import (
    EXPORT_ENERGY_SOURCE,
    EXPORT_PRICE_PERIODS,
    ExportPricePeriod,
    updated_export_price_periods,
)
from .production_config import ProductionFlow
from .insight_config import InsightFlow
from .hourly_import_config import HourlyImportFlow
from .demand_tariff_config import DemandTariffFlow
from .eltariff_config import EltariffFlow
from .grid_selection import GridSelectionFlow, INITIAL_GRID_TARIFF, initial_terms
from .grid_menu import GridMenuFlow
from .eltariff_prices import ImportedTerms
from .eltariff_imports import EltariffImports
from .hourly_import_storage import HourlyImportCollection
from .review_config import ReviewFlow
from .markup_estimate import CONF_ESTIMATE_MARKUP, MarkupEstimate, async_estimate_markup
from .vat_suggestions import assistance_field


_SETUP_TIBBER = "tibber"
_SETUP_CUSTOM = "custom"

_PRICING_STRATEGY_OPTIONS: list[selector.SelectOptionDict] = [
    {
        "value": PricingStrategy.SUPPLIER_CONTRACTED_PRICE.value,
        "label": "Supplier-contracted price",
    },
    {
        "value": PricingStrategy.MARKET_PRICE_PLUS_TARIFF.value,
        "label": "Market price plus configured tariffs",
    },
    {
        "value": PricingStrategy.EXTERNAL_COMPLETE_PRICE.value,
        "label": "Externally calculated complete price",
    },
]

_PRICE_COMPONENT_OPTIONS: list[selector.SelectOptionDict] = [
    {"value": PriceComponent.MARKET_ENERGY.value, "label": "Market energy"},
    {"value": PriceComponent.SUPPLIER_MARKUP.value, "label": "Supplier markup"},
    {"value": PriceComponent.ENERGY_TAX.value, "label": "Energy tax"},
    {
        "value": PriceComponent.VARIABLE_GRID_FEE.value,
        "label": "Variable grid fee",
    },
]

_VAT_OPTIONS: list[selector.SelectOptionDict] = [
    {"value": VatTreatment.INCLUDED.value, "label": "VAT included"},
    {"value": VatTreatment.EXCLUDED.value, "label": "VAT excluded"},
    {"value": VatTreatment.UNKNOWN.value, "label": "Unknown"},
]


def _own_source_entities(hass: HomeAssistant | None) -> list[str]:
    """Identify our outputs by registry ownership, including renamed entities."""
    if hass is None:
        return []
    return [
        entity.entity_id
        for entity in er.async_get(hass).entities.values()
        if entity.platform == DOMAIN
    ]


def _source_input_errors(
    hass: HomeAssistant, user_input: dict[str, Any]
) -> dict[str, str]:
    """Prevent our outputs from feeding back into source inputs."""
    own_entities = set(_own_source_entities(hass))
    source_fields = (
        CONF_POWER_ENTITY,
        CONF_PRICE_ENTITY,
        CONF_ENERGY_ENTITY,
        CONF_ACCUMULATED_COST_TODAY_ENTITY,
        CONF_MONTHLY_PEAK_HOUR_CONSUMPTION_ENTITY,
        CONF_MONTHLY_PEAK_HOUR_TIME_ENTITY,
        CONF_CURRENT_L1_ENTITY,
        CONF_CURRENT_L2_ENTITY,
        CONF_CURRENT_L3_ENTITY,
        CONF_VOLTAGE_L1_ENTITY,
        CONF_VOLTAGE_L2_ENTITY,
        CONF_VOLTAGE_L3_ENTITY,
        CONF_GRID_FEE_WORKDAY_ENTITY,
        *FLOW_KEYS,
    )
    errors = {
        field: "electricity_pro_source"
        for field in source_fields
        if user_input.get(field) in own_entities
    }
    flows = [user_input.get(key) for key in FLOW_KEYS if user_input.get(key)]
    imports = {user_input.get(CONF_POWER_ENTITY), user_input.get(CONF_ENERGY_ENTITY)}
    if len(flows) != len(set(flows)) or any(source in imports for source in flows):
        errors["base"] = "invalid_flow_source"
    return errors


def _setup_method_schema() -> vol.Schema:
    """Return the first guided setup choice."""
    return vol.Schema(
        {
            vol.Required(CONF_SETUP_METHOD): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        selector.SelectOptionDict(
                            value=_SETUP_TIBBER, label="Tibber fast track"
                        ),
                        selector.SelectOptionDict(
                            value=_SETUP_CUSTOM, label="Custom or mixed sources"
                        ),
                    ],
                    mode=selector.SelectSelectorMode.LIST,
                )
            )
        }
    )


def _supplier_optional_key(name: str, default: Any) -> vol.Marker:
    """Build optional supplier keys, retaining known zero and empty values."""
    return (
        vol.Optional(name) if default is None else vol.Optional(name, default=default)
    )


def _supplier_amount_field(
    name: str, default: float | None, *, step: float
) -> dict[vol.Marker, Any]:
    """Build a nonnegative supplier amount with its original precision."""
    return {
        _supplier_optional_key(name, default): selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=0, step=step, mode=selector.NumberSelectorMode.BOX
            )
        )
    }


def _supplier_adjustment_fields(
    vat_rate_default: float | None, supplier_markup_default: float | None
) -> dict[vol.Marker, Any]:
    """Keep markup before VAT and its opt-in assistance control."""
    return {
        **_supplier_amount_field(
            CONF_SUPPLIER_MARKUP_PER_KWH, supplier_markup_default, step=0.001
        ),
        **_vat_rate_field(vat_rate_default),
    }


def _supplier_price_fields(
    excluded_sources: list[str],
    *,
    price_default: str | None,
    pricing_strategy_default: str | None,
    price_included_components_default: list[str] | None,
    price_vat_treatment_default: str | None,
    vat_rate_default: float | None,
    supplier_markup_default: float | None,
) -> dict[vol.Marker, Any]:
    """Build only the live-price declarations and supplier pricing controls."""
    return {
        _supplier_optional_key(
            CONF_PRICE_ENTITY, price_default
        ): selector.EntitySelector(
            selector.EntitySelectorConfig(
                exclude_entities=excluded_sources, domain="sensor"
            )
        ),
        _supplier_optional_key(
            CONF_PRICING_STRATEGY, pricing_strategy_default
        ): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=_PRICING_STRATEGY_OPTIONS,
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        ),
        _supplier_optional_key(
            CONF_PRICE_INCLUDED_COMPONENTS, price_included_components_default
        ): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=_PRICE_COMPONENT_OPTIONS,
                multiple=True,
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        ),
        _supplier_optional_key(
            CONF_PRICE_VAT_TREATMENT, price_vat_treatment_default
        ): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=_VAT_OPTIONS, mode=selector.SelectSelectorMode.DROPDOWN
            )
        ),
        **_supplier_adjustment_fields(vat_rate_default, supplier_markup_default),
    }


def _supplier_cost_field(
    excluded_sources: list[str], default: str | None
) -> dict[vol.Marker, Any]:
    """Build the optional external daily supplier-cost source."""
    return {
        _supplier_optional_key(
            CONF_ACCUMULATED_COST_TODAY_ENTITY, default
        ): selector.EntitySelector(
            selector.EntitySelectorConfig(
                exclude_entities=excluded_sources,
                domain="sensor",
                device_class="monetary",
            )
        )
    }


def _supplier_schema(
    hass: HomeAssistant | None, values: dict[str, Any], known_tibber: bool
) -> vol.Schema:
    """Compose supplier controls with clearable saved-value suggestions."""
    if known_tibber:
        raw_fields = {
            **(
                _supplier_adjustment_fields(
                    values.get(CONF_PRICE_VAT_RATE),
                    values.get(CONF_SUPPLIER_MARKUP_PER_KWH),
                )
                if values.get(CONF_FORECAST_NORDPOOL_CONFIG_ENTRY)
                else {}
            ),
            **_supplier_amount_field(
                CONF_FIXED_SUPPLIER_FEE_MONTHLY,
                values.get(CONF_FIXED_SUPPLIER_FEE_MONTHLY),
                step=0.01,
            ),
        }
    else:
        excluded_sources = _own_source_entities(hass)
        raw_fields = {
            **_supplier_price_fields(
                excluded_sources,
                price_default=values.get(CONF_PRICE_ENTITY),
                pricing_strategy_default=values.get(CONF_PRICING_STRATEGY),
                price_included_components_default=values.get(
                    CONF_PRICE_INCLUDED_COMPONENTS
                ),
                price_vat_treatment_default=values.get(CONF_PRICE_VAT_TREATMENT),
                vat_rate_default=values.get(CONF_PRICE_VAT_RATE),
                supplier_markup_default=values.get(CONF_SUPPLIER_MARKUP_PER_KWH),
            ),
            **_supplier_cost_field(
                excluded_sources, values.get(CONF_ACCUMULATED_COST_TODAY_ENTITY)
            ),
            **_supplier_amount_field(
                CONF_FIXED_SUPPLIER_FEE_MONTHLY,
                values.get(CONF_FIXED_SUPPLIER_FEE_MONTHLY),
                step=0.01,
            ),
        }
    fields: dict[vol.Marker, Any] = {}
    for key, value in raw_fields.items():
        if key.schema in SUPPLIER_KEYS:
            # Suggestions remain editable/clearable. Schema defaults would
            # restore an old value when the frontend omits a cleared field.
            key = vol.Optional(
                key.schema,
                description={"suggested_value": values.get(key.schema)},
            )
        fields[key] = value
    for key in fields:
        choices = {
            CONF_PRICING_STRATEGY: [item.value for item in PricingStrategy],
            CONF_PRICE_INCLUDED_COMPONENTS: [item.value for item in PriceComponent],
            CONF_PRICE_VAT_TREATMENT: [item.value for item in VatTreatment],
        }.get(key.schema)
        if choices is not None:
            fields[key] = selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=choices,
                    multiple=key.schema == CONF_PRICE_INCLUDED_COMPONENTS,
                    translation_key=key.schema,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            )
    if known_tibber and values.get(CONF_FORECAST_NORDPOOL_CONFIG_ENTRY):
        fields[vol.Optional(CONF_ESTIMATE_MARKUP, default=False)] = (
            selector.BooleanSelector()
        )
    return vol.Schema(fields)


class _MarkupEstimateFlow(NavigationFlow):
    """Shared opt-in estimate and review steps for setup and options."""

    _pending_forecast_settings: dict[str, Any] | None
    _selected_tibber_source: DiscoveredSource | None = None
    _markup_estimate: MarkupEstimate
    _markup_estimate_area: str
    _supplier_values: dict[str, Any] | None

    async def async_step_supplier(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Continue through the concrete setup or options flow."""
        raise NotImplementedError

    async def async_step_tibber_markup_estimate(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if (back := self._navigation_back(user_input)) is not None:
            return back
        pending = self._pending_forecast_settings
        if pending is None:
            return await self.async_step_supplier()
        entry = self.hass.config_entries.async_get_entry(
            pending.get(CONF_FORECAST_NORDPOOL_CONFIG_ENTRY, "")
        )
        areas = entry.data.get("areas", []) if entry else []
        if not isinstance(areas, list):
            areas = []
        selected_area = pending.get(CONF_FORECAST_PRICE_AREA)
        if selected_area in areas:
            # A reviewed markup estimate must use the area already selected for
            # forecasting. Changing it belongs to the shared market screen.
            areas = [selected_area]
        errors = {}
        if user_input is not None:
            if not user_input.get("confirm_matching_area"):
                return await self.async_step_supplier()
            area = user_input.get(CONF_FORECAST_PRICE_AREA)
            try:
                if (
                    entry is None
                    or not isinstance(area, str)
                    or area not in areas
                    or pending.get(CONF_PRICE_VAT_RATE) is None
                ):
                    raise ValueError("An area and explicit VAT rate are required")
                selected = self._selected_tibber_source
                source: dict[str, object]
                if selected is not None:
                    source = selected.data
                elif isinstance(self, OptionsFlow):
                    source = {
                        **self.config_entry.data,
                        **self.config_entry.options,
                    }
                else:
                    raise ValueError("A Tibber source is required")
                price_entity = source.get(CONF_PRICE_ENTITY, "")
                if not isinstance(price_entity, str):
                    raise ValueError("A price entity ID is required")
                async with asyncio.timeout(30):
                    self._markup_estimate = await async_estimate_markup(
                        self.hass,
                        price_entity=price_entity,
                        nordpool_entry_id=entry.entry_id,
                        area=area,
                        vat_rate=pending[CONF_PRICE_VAT_RATE],
                    )
                self._markup_estimate_area = area
                return await self.async_step_tibber_markup_review()
            except ValueError, HomeAssistantError, TimeoutError:
                errors["base"] = "markup_estimate_unavailable"
        return self.async_show_form(
            step_id="tibber_markup_estimate",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_FORECAST_PRICE_AREA,
                        description={
                            "suggested_value": pending.get(CONF_FORECAST_PRICE_AREA)
                            or (areas[0] if len(areas) == 1 else None),
                        },
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(options=areas)
                    ),
                    vol.Optional(
                        "confirm_matching_area", default=False
                    ): selector.BooleanSelector(),
                }
            ),
            errors=errors,
        )

    async def async_step_tibber_markup_review(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if (back := self._navigation_back(user_input)) is not None:
            return back
        pending = self._pending_forecast_settings
        if pending is None:
            return await self.async_step_supplier()
        estimate = self._markup_estimate
        if user_input is not None:
            if user_input.get("use_estimate"):
                return await self.async_step_supplier(
                    {
                        **(self._supplier_values or {}),
                        CONF_PRICE_VAT_RATE: pending[CONF_PRICE_VAT_RATE],
                        CONF_SUPPLIER_MARKUP_PER_KWH: user_input[
                            CONF_SUPPLIER_MARKUP_PER_KWH
                        ],
                    }
                )
            return await self.async_step_supplier()
        return self.async_show_form(
            step_id="tibber_markup_review",
            description_placeholders={
                "count": str(estimate.count),
                "spread": str(estimate.spread),
                "currency": estimate.currency,
                "area": self._markup_estimate_area,
            },
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_SUPPLIER_MARKUP_PER_KWH, default=float(estimate.value)
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=0,
                            step=0.001,
                            mode=selector.NumberSelectorMode.BOX,
                        )
                    ),
                    vol.Optional(
                        "use_estimate", default=False
                    ): selector.BooleanSelector(),
                }
            ),
        )


class ElectricityProConfigFlow(
    MeasurementFlow,
    MarketPriceFlow,
    SupplierFlow,
    GridSelectionFlow,
    ProductionFlow,
    InsightFlow,
    ReviewFlow,
    _MarkupEstimateFlow,
    config_entries.ConfigFlow,
    domain=DOMAIN,
):
    """Handle the Electricity Pro config flow."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the config flow."""
        self._pending_review_values: dict[str, Any] | None = None
        self._pending_forecast_settings: dict[str, Any] | None = None
        self._tibber_sources: dict[str, DiscoveredSource] = {}
        self._selected_tibber_source: DiscoveredSource | None = None

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: ConfigEntry,
    ) -> ElectricityProOptionsFlow:
        """Create the options flow."""
        return ElectricityProOptionsFlow()

    async def async_step_user(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Choose a guided or custom setup path."""
        if (back := self._navigation_back(user_input)) is not None:
            return back
        if user_input is not None:
            if user_input.get(CONF_SETUP_METHOD) == _SETUP_TIBBER:
                return await self.async_step_tibber()
            if user_input.get(CONF_SETUP_METHOD) == _SETUP_CUSTOM:
                return await self.async_step_measurements()

        return self.async_show_form(
            step_id="user",
            data_schema=_setup_method_schema(),
        )

    def _measurement_defaults(self) -> dict[str, Any]:
        if self._selected_tibber_source is not None:
            return dict(self._selected_tibber_source.data)
        return measurement_suggestions(self.hass)

    async def _async_measurements_complete(
        self, values: dict[str, Any]
    ) -> ConfigFlowResult:
        if self._selected_tibber_source is not None:
            self._selected_tibber_source.data.update(values)
        return await self.async_step_market_prices()

    def _market_defaults(self) -> dict[str, Any]:
        return market_suggestions(self.hass)

    async def _async_market_prices_complete(
        self, values: dict[str, Any]
    ) -> ConfigFlowResult:
        if self._selected_tibber_source is not None:
            self._selected_tibber_source.data.update(values)
        return await self.async_step_supplier()

    def _supplier_defaults(self) -> dict[str, Any]:
        return {
            **(
                self._selected_tibber_source.data
                if self._selected_tibber_source
                and self._selected_tibber_source.is_complete_tibber_fast_track
                else {}
            ),
            **(self._measurement_values or {}),
            **(self._market_values or {}),
        }

    def _supplier_form_schema(
        self, values: dict[str, Any], known_tibber: bool
    ) -> vol.Schema:
        return _supplier_schema(self.hass, values, known_tibber)

    async def _async_supplier_estimate(self) -> ConfigFlowResult:
        return await self.async_step_tibber_markup_estimate()

    async def _async_supplier_complete(
        self, values: dict[str, Any]
    ) -> ConfigFlowResult:
        self._setup_tibber = (
            self._selected_tibber_source is not None
            and self._selected_tibber_source.is_complete_tibber_fast_track
        )
        if self._selected_tibber_source is not None:
            self._selected_tibber_source.data.update(values)
        return await self.async_step_grid_choice()

    def _grid_defaults(self) -> dict[str, Any]:
        return (
            dict(self._selected_tibber_source.data)
            if self._selected_tibber_source
            else {}
        )

    def _grid_selection_values(self) -> dict[str, Any]:
        return {**(self._market_values or {}), **(self._supplier_values or {})}

    async def _async_grid_complete(self, values: dict[str, Any]) -> ConfigFlowResult:
        self._grid_values = values
        return await self.async_step_energy_flows()

    def _production_defaults(self) -> dict[str, Any]:
        return {
            **self._supplier_defaults(),
            **(self._supplier_values or {}),
            **(self._grid_values or {}),
        }

    def _production_binding_errors(self, values: dict[str, Any]) -> dict[str, str]:
        errors = _source_input_errors(
            self.hass, {**self._production_reference, **values}
        )
        return {
            key: error
            for key, error in errors.items()
            if key == "base" or key in FLOW_KEYS
        }

    async def _async_production_complete(
        self, values: dict[str, Any]
    ) -> ConfigFlowResult:
        self._production_values = values
        return await self.async_step_insights()

    def _insight_defaults(self) -> dict[str, Any]:
        return {**self._production_defaults(), **(self._production_values or {})}

    async def _async_insights_complete(
        self, values: dict[str, Any]
    ) -> ConfigFlowResult:
        data = {
            **(
                self._selected_tibber_source.data
                if self._setup_tibber and self._selected_tibber_source
                else {}
            ),
            **(self._measurement_values or {}),
            **(self._market_values or {}),
            **(self._supplier_values or {}),
            **(self._grid_values or {}),
            **(self._production_values or {}),
            **{key: value for key, value in values.items() if value is not None},
        }
        # Unset thresholds must not create an unavailable Good Time entity by default.
        # Single-area entries inherit the area without a redundant stored override.
        if (
            len(
                _nordpool_areas(
                    self.hass, data.get(CONF_FORECAST_NORDPOOL_CONFIG_ENTRY)
                )
            )
            <= 1
        ):
            data.pop(CONF_FORECAST_PRICE_AREA, None)
        self._pending_review_values = deepcopy(data)
        if self._grid_initial_terms is not None:
            self._pending_review_values[INITIAL_GRID_TARIFF] = {
                "terms": self._grid_initial_terms.as_dict()
            }
        return await self.async_step_review()

    def _review_defaults(self) -> dict[str, Any] | None:
        return deepcopy(self._pending_review_values)

    async def _async_review_complete(self, values: dict[str, Any]) -> ConfigFlowResult:
        if self._grid_initial_terms is not None:
            try:
                now = dt_util.utcnow()
                self._validate_grid_selection(self._grid_initial_terms)
            except EltariffError as error:
                self._grid_choice_error = f"eltariff_{error}"
                return await self.async_step_grid_choice()
            values = {
                **values,
                INITIAL_GRID_TARIFF: {
                    "terms": self._grid_initial_terms.as_dict(),
                    "confirmed_at": now.isoformat(),
                },
            }
        return self.async_create_entry(title="Electricity Pro", data=values)

    async def async_step_tibber(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Discover and select a Tibber home."""
        if (back := self._navigation_back(user_input)) is not None:
            return back
        registry = er.async_get(self.hass)
        sources = discover_tibber_sources(registry.entities.values())
        self._tibber_sources = {
            source.device_id: source
            for source in sources
            if CONF_POWER_ENTITY in source.data
        }

        if not self._tibber_sources:
            return self.async_show_form(
                step_id="tibber",
                data_schema=vol.Schema({}),
                errors={"base": "tibber_sources_not_found"},
            )

        if len(self._tibber_sources) == 1:
            self._selected_tibber_source = next(iter(self._tibber_sources.values()))
            return await self.async_step_measurements()

        if user_input is not None:
            device_id = user_input[CONF_TIBBER_DEVICE]
            self._selected_tibber_source = self._tibber_sources[device_id]
            return await self.async_step_measurements()

        device_registry = dr.async_get(self.hass)
        options: list[selector.SelectOptionDict] = []
        for device_id in self._tibber_sources:
            device = device_registry.async_get(device_id)
            label = (
                device.name_by_user or device.name or device_id if device else device_id
            )
            options.append({"value": device_id, "label": label})

        return self.async_show_form(
            step_id="tibber",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_TIBBER_DEVICE): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=options,
                            mode=selector.SelectSelectorMode.LIST,
                        )
                    )
                }
            ),
        )


class ElectricityProOptionsFlow(
    MeasurementFlow,
    MarketPriceFlow,
    SupplierFlow,
    GridMenuFlow,
    ProductionFlow,
    InsightFlow,
    HourlyImportFlow,
    DemandTariffFlow,
    EltariffFlow,
    ReviewFlow,
    _MarkupEstimateFlow,
    OptionsFlow,
):
    """Handle Electricity Pro options."""

    _review_step_id = "overview"
    _offer_fixed_export_price = True
    _grid_options = True

    def __init__(self) -> None:
        """Initialize the options flow."""
        self._pending_forecast_settings: dict[str, Any] | None = None
        self._supplier_open = False
        self._grid_manual_from_api = False

    def _measurement_defaults(self) -> dict[str, Any]:
        return resolve_settings(self.config_entry.data, self.config_entry.options)

    async def _async_measurements_complete(
        self, values: dict[str, Any]
    ) -> ConfigFlowResult:
        return self.async_create_entry(
            title="", data={**self.config_entry.options, **values}
        )

    def _market_defaults(self) -> dict[str, Any]:
        return resolve_settings(self.config_entry.data, self.config_entry.options)

    def _settings_defaults(self) -> dict[str, Any]:
        """Resolve saved settings, including the supplier flow's draft market choice."""
        values = resolve_settings(self.config_entry.data, self.config_entry.options)
        if self._supplier_open and self._market_values is not None:
            values.update(self._market_values)
        return values

    async def _async_market_prices_complete(
        self, values: dict[str, Any]
    ) -> ConfigFlowResult:
        if self._supplier_open:
            self._market_values = values
            return await self.async_step_supplier()
        return self.async_create_entry(
            title="", data={**self.config_entry.options, **values}
        )

    def _supplier_defaults(self) -> dict[str, Any]:
        return self._settings_defaults()

    def _supplier_form_schema(
        self, values: dict[str, Any], known_tibber: bool
    ) -> vol.Schema:
        return _supplier_schema(self.hass, values, known_tibber)

    async def _async_supplier_market(
        self, values: dict[str, Any]
    ) -> ConfigFlowResult | None:
        self._supplier_open = True
        market_entry = self._market_entry(values)
        areas = self._market_areas(market_entry)
        if (
            self._market_source_valid(market_entry)
            and len(areas) > 1
            and values.get(CONF_FORECAST_PRICE_AREA) not in areas
        ):
            self._market_values = {key: values.get(key) for key in MARKET_KEYS}
            return await self.async_step_market_area()
        return None

    async def _async_supplier_estimate(self) -> ConfigFlowResult:
        return await self.async_step_tibber_markup_estimate()

    async def _async_supplier_complete(
        self, values: dict[str, Any]
    ) -> ConfigFlowResult:
        return self.async_create_entry(
            title="",
            data={**self.config_entry.options, **(self._market_values or {}), **values},
        )

    def _grid_defaults(self) -> dict[str, Any]:
        return self._settings_defaults()

    def _grid_active_terms(self) -> ImportedTerms | None:
        runtime = self._eltariff_runtime()
        if runtime is not None and runtime.grid_prices.periods:
            return runtime.grid_prices.selected
        try:
            return initial_terms(dict(self.config_entry.data))
        except ValueError, KeyError, TypeError:
            return None

    async def _async_grid_tariff_selected(
        self, terms: ImportedTerms
    ) -> ConfigFlowResult:
        runtime = self._eltariff_runtime()
        if (
            INITIAL_GRID_TARIFF in self.config_entry.data
            and self.config_entry.state
            in (
                ConfigEntryState.NOT_LOADED,
                ConfigEntryState.SETUP_ERROR,
                ConfigEntryState.SETUP_RETRY,
            )
        ):
            if runtime is not None and runtime.grid_prices.periods:
                raise EltariffError("not_loaded")
            self.hass.config_entries.async_update_entry(
                self.config_entry,
                data={
                    **self.config_entry.data,
                    INITIAL_GRID_TARIFF: {
                        "terms": terms.as_dict(),
                        "confirmed_at": dt_util.utcnow().isoformat(),
                    },
                },
            )
            return self.async_create_entry(
                title="", data=dict(self.config_entry.options)
            )
        if runtime is None or self.config_entry.state is not ConfigEntryState.LOADED:
            raise EltariffError("not_loaded")
        await EltariffImports(self.hass, self.config_entry.entry_id).async_confirm(
            terms, dt_util.utcnow()
        )
        await runtime.async_change_grid_prices(terms)
        return await self.async_step_grid_choice()

    async def _async_grid_manual(self) -> ConfigFlowResult:
        if self.config_entry.state in (
            ConfigEntryState.SETUP_IN_PROGRESS,
            ConfigEntryState.UNLOAD_IN_PROGRESS,
        ):
            self._grid_choice_error = "eltariff_not_loaded"
            return await self.async_step_grid_choice()
        if (
            INITIAL_GRID_TARIFF in self.config_entry.data
            and self.config_entry.state is not ConfigEntryState.LOADED
        ):
            return await self.async_step_grid()
        self._grid_manual_from_api = self._grid_active_terms() is not None
        return await self.async_step_grid()

    async def _async_grid_complete(self, values: dict[str, Any]) -> ConfigFlowResult:
        if self.config_entry.state in (
            ConfigEntryState.SETUP_IN_PROGRESS,
            ConfigEntryState.UNLOAD_IN_PROGRESS,
        ):
            self._grid_choice_error = "eltariff_not_loaded"
            return await self.async_step_grid_choice()
        if (
            INITIAL_GRID_TARIFF in self.config_entry.data
            and self.config_entry.state is not ConfigEntryState.LOADED
        ):
            data = dict(self.config_entry.data)
            data.pop(INITIAL_GRID_TARIFF)
            self.hass.config_entries.async_update_entry(self.config_entry, data=data)
        runtime = self._eltariff_runtime()
        if self._grid_manual_from_api or (
            runtime is not None
            and runtime.grid_prices.periods
            and runtime.grid_prices.selected is None
        ):
            raw = values.get("fixed_grid_fee_monthly")
            try:
                if (
                    runtime is None
                    or self.config_entry.state is not ConfigEntryState.LOADED
                ):
                    raise EltariffError("not_loaded")
                await runtime.async_change_grid_prices(
                    None,
                    manual_fixed=Decimal(str(raw)) if raw is not None else None,
                    manual_override=True,
                    manual_settings=values if self._grid_manual_from_api else None,
                )
            except EltariffError as error:
                return self.async_show_form(
                    step_id="grid",
                    data_schema=self.add_suggested_values_to_schema(
                        grid_schema(self._grid_mode), values
                    ),
                    errors={"base": f"eltariff_{error}"},
                )
        return self.async_create_entry(
            title="", data={**self.config_entry.options, **values}
        )

    def _production_defaults(self) -> dict[str, Any]:
        return self._settings_defaults()

    def _production_binding_errors(self, values: dict[str, Any]) -> dict[str, str]:
        errors = _source_input_errors(
            self.hass, {**self._production_reference, **values}
        )
        return {
            key: error
            for key, error in errors.items()
            if key == "base" or key in FLOW_KEYS
        }

    async def _async_production_complete(
        self, values: dict[str, Any]
    ) -> ConfigFlowResult:
        options = {**self.config_entry.options, **values}
        periods: list[ExportPricePeriod] = options.get(EXPORT_PRICE_PERIODS, [])
        if self._export_price_edited or (
            periods and periods[-1]["meter"] != values.get(EXPORT_ENERGY_SOURCE)
        ):
            updated = updated_export_price_periods(
                periods, self._export_price_terms, dt_util.utcnow()
            )
            if updated != periods:
                options[EXPORT_PRICE_PERIODS] = updated
        return self.async_create_entry(title="", data=options)

    def _insight_defaults(self) -> dict[str, Any]:
        return self._settings_defaults()

    async def _async_insights_complete(
        self, values: dict[str, Any]
    ) -> ConfigFlowResult:
        return self.async_create_entry(
            title="", data={**self.config_entry.options, **values}
        )

    def _review_defaults(self) -> dict[str, Any]:
        values = self._settings_defaults()
        selected = self._grid_active_terms()
        if selected is not None:
            values[INITIAL_GRID_TARIFF] = {"terms": selected.as_dict()}
        return values

    def _hourly_import_defaults(self) -> dict[str, Any]:
        return self._settings_defaults()

    def _demand_defaults(self) -> dict[str, Any]:
        return self._settings_defaults()

    def _eltariff_runtime(self) -> ElectricityProCoordinator | None:
        runtime = getattr(self.config_entry, "runtime_data", None)
        return runtime if isinstance(runtime, ElectricityProCoordinator) else None

    def _eltariff_entry_id(self) -> str:
        return self.config_entry.entry_id

    def _eltariff_manual_defaults(self) -> dict[str, Any]:
        return self._settings_defaults()

    def _demand_collection(self) -> HourlyImportCollection | None:
        collection = getattr(
            getattr(self.config_entry, "runtime_data", None), "hourly_import", None
        )
        return collection if isinstance(collection, HourlyImportCollection) else None

    async def _async_demand_complete(self, values: dict[str, Any]) -> ConfigFlowResult:
        return self.async_create_entry(
            title="", data={**self.config_entry.options, **values}
        )

    async def _async_hourly_import_complete(
        self, values: dict[str, Any]
    ) -> ConfigFlowResult:
        return self.async_create_entry(
            title="", data={**self.config_entry.options, **values}
        )

    async def _async_review_complete(self, values: dict[str, Any]) -> ConfigFlowResult:
        return await self.async_step_menu()

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose the configuration section to edit."""
        return await self.async_step_menu()

    async def async_step_grid_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Open the shared assisted selection before advanced settings."""
        return await self.async_step_grid_choice(user_input)

    async def async_step_grid_advanced(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return self.async_show_menu(
            step_id="grid_advanced",
            menu_options=[
                "grid",
                "eltariff",
                "eltariff_saved",
                "eltariff_use",
                "demand_settings",
            ],
        )

    async def async_step_demand_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Keep measurement confirmation before the separate tariff binding."""
        return self.async_show_menu(
            step_id="demand_settings",
            menu_options=["hourly_import", "demand_tariff"],
        )

    async def async_step_menu(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Expose the same shared sections used during setup."""
        return self.async_show_menu(
            step_id="menu",
            menu_options=[
                "measurements",
                "market_prices",
                "supplier",
                "grid_settings",
                "energy_flows",
                "insights",
                "overview",
            ],
        )


def _nordpool_areas(hass: HomeAssistant, entry_id: object) -> list[object]:
    """Read area metadata without changing its values or inferring missing areas."""
    if not isinstance(entry_id, str):
        return []
    entry = hass.config_entries.async_get_entry(entry_id)
    if entry is None:
        return []
    areas: object = entry.data.get("areas", [])
    return areas if isinstance(areas, list) else []


def _vat_rate_field(default: float | None) -> dict[Any, Any]:
    """Offer an explicit percentage for VAT-exclusive live and forecast prices."""
    key = (
        vol.Optional(CONF_PRICE_VAT_RATE)
        if default is None
        else vol.Optional(CONF_PRICE_VAT_RATE, default=default)
    )
    return {
        key: selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=0,
                max=100,
                step=0.01,
                mode=selector.NumberSelectorMode.BOX,
                unit_of_measurement="%",
            )
        ),
        **assistance_field(),
    }
