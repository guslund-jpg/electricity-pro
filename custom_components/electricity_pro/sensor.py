"""Sensor platform for Electricity Pro."""

from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    EntityCategory,
    EVENT_HOMEASSISTANT_STOP,
    PERCENTAGE,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfPower,
)
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import ElectricityProConfigEntry
from .base_load import AveragePowerResult, BaseLoadEstimateResult
from .const import (
    CONF_ACCUMULATED_COST_TODAY_ENTITY,
    CONF_CURRENT_L1_ENTITY,
    CONF_CURRENT_L2_ENTITY,
    CONF_CURRENT_L3_ENTITY,
    CONF_ENERGY_ENTITY,
    CONF_FORECAST_NORDPOOL_CONFIG_ENTRY,
    CONF_FIXED_SUPPLIER_FEE_MONTHLY,
    CONF_FIXED_GRID_FEE_MONTHLY,
    CONF_GOOD_PRICE_THRESHOLD,
    CONF_PRICE_ENTITY,
    CONF_VOLTAGE_L1_ENTITY,
    CONF_VOLTAGE_L2_ENTITY,
    CONF_VOLTAGE_L3_ENTITY,
    CONF_MONTHLY_PEAK_HOUR_CONSUMPTION_ENTITY,
    CONF_MONTHLY_PEAK_HOUR_TIME_ENTITY,
    DOMAIN,
)
from .coordinator import ElectricityProCoordinator
from .cost_display import CURRENCY_QUANTUM, cost_display
from .device import device_info_for_entry
from .forecast import DailyAverageMarketPriceResult, ForecastInterval
from .forecast_insights import ForecastWindowInsight
from .monthly_cost_archive import MonthlyVariableCost, monthly_cost_chart_rows
from .pricing import PricingMetadata, VariableCostComponent
from .data import ElectricityProData
from .demand_tariff import DEMAND_ENABLED, DEMAND_STATUSES
from .flow_sources import CHANNELS
from .settings import resolve_settings
from .statistics import remaining_cost_today
from .timing_score import TimingScoreResult
from .total_publication import (
    BUFFERED_TOTAL_KEYS,
    TotalSnapshot,
    total_publication_signal,
)

_AVERAGE_POWER_UPDATE_INTERVAL = timedelta(minutes=5)
_SCHEDULED_SENSOR_UPDATE_INTERVALS = {
    "total_cost_today": timedelta(minutes=1),
    "total_cost_this_month": timedelta(minutes=1),
    "remaining_cost_today": timedelta(minutes=1),
    "consumption_weighted_average_price_today": timedelta(minutes=5),
}
_NEXT_INEXPENSIVE_1H_WINDOW_KEY = "next_inexpensive_1h_window_start"
_VARIABLE_COST_SENSOR_NAMES = {
    VariableCostComponent.MARKET_ENERGY: "Spot energy cost this month",
    VariableCostComponent.SUPPLIER_MARKUP: "Supplier markup cost this month",
    VariableCostComponent.ENERGY_TAX: "Energy tax cost this month",
    VariableCostComponent.VARIABLE_GRID_FEE: "Variable grid cost this month",
    VariableCostComponent.SUPPLIER_PRICE: "Combined supplier cost this month",
    VariableCostComponent.BUNDLED_PRICE: "Combined variable cost this month",
}


@dataclass(frozen=True, kw_only=True)
class ElectricityProSensorEntityDescription(
    SensorEntityDescription,
):
    """Describe an Electricity Pro sensor."""

    value_fn: Callable[[ElectricityProData], Decimal | datetime | None]
    available_fn: Callable[[ElectricityProData], bool]
    unit_fn: Callable[[ElectricityProData], str | None] | None = None
    attributes_fn: Callable[[ElectricityProData], dict[str, object] | None] | None = (
        None
    )
    required_config_key: str | None = None
    required_config_keys: tuple[str, ...] = ()


def cost_rate_unit(data: ElectricityProData) -> str | None:
    """Return the currency-per-hour unit for the cost-rate sensor."""
    price_unit = data.readings.current_price_unit

    if price_unit is None:
        return None

    for suffix in ("/kWh", "/kwh"):
        if price_unit.endswith(suffix):
            currency = price_unit[: -len(suffix)]
            return f"{currency}/h"

    return None


def cost_unit(data: ElectricityProData) -> str | None:
    """Return the currency unit for calculated cost sensors."""
    price_unit = data.readings.current_price_unit

    if price_unit is None:
        return None

    for suffix in ("/kWh", "/kwh"):
        if price_unit.endswith(suffix):
            return price_unit[: -len(suffix)]

    return None


def current_cost_rate(data: ElectricityProData) -> Decimal | None:
    """Read the current cost per hour from the published result snapshot."""
    return data.results.current_cost_rate


def effective_price(data: ElectricityProData) -> Decimal | None:
    """Read the current Effective Price from the published result snapshot."""
    return data.results.current_effective_price


def supplier_price(data: ElectricityProData) -> Decimal | None:
    """Read the identifiable supplier-only price from the published results."""
    return data.results.current_supplier_price


def _forecast_price_attributes(metadata: PricingMetadata) -> dict[str, object]:
    """Return transparent component metadata for a forecast-derived price."""
    return {
        "price_components": sorted(
            component.value for component in metadata.scope.included
        ),
        "vat_treatment": metadata.scope.vat.value,
        "price_completeness": metadata.completeness.value,
    }


def _decimal_string(value: Decimal | None) -> str | None:
    """Return a storage- and attribute-safe decimal representation."""
    return None if value is None else str(value)


def _supplier_price_attributes(data: ElectricityProData) -> dict[str, object]:
    """Describe the identifiable supplier-only price, including missing values."""
    if supplier_price(data) is None:
        return {"price_completeness": "unknown"}
    return {
        "price_components": ["market_energy", "supplier_markup"],
        "vat_treatment": "included",
        "price_completeness": "partial",
    }


def _effective_price_attributes(data: ElectricityProData) -> dict[str, object] | None:
    """Describe source VAT and the existing Effective Price configuration hints."""
    metadata = data.context.pricing_metadata
    if metadata is None:
        return None
    vat = metadata.scope.vat.value
    return {
        "source_vat_treatment": vat,
        "vat_rate_percent": _decimal_string(metadata.vat_rate),
        "vat_treatment": "included" if effective_price(data) is not None else "unknown",
        "vat_configuration_required": (
            vat == "unknown" or (vat == "excluded" and metadata.vat_rate is None)
        ),
    }


def _household_cost_attributes(
    data: ElectricityProData, *, monthly: bool
) -> dict[str, object]:
    """Describe the existing partial household estimate for the selected period."""
    attributes: dict[str, object] = {
        "source": "local_household_estimate",
        "coverage": "partial",
        "variable_cost": _decimal_string(
            data.results.household_variable_month
            if monthly
            else data.results.household_variable_today
        ),
        "accrued_fixed_fees": _decimal_string(
            data.results.household_fixed_month
            if monthly
            else data.results.household_fixed_today
        ),
        "priced_energy_kwh": _decimal_string(
            data.results.household_priced_energy_month
            if monthly
            else data.results.household_priced_energy_today
        ),
        "missing_components": list(data.results.household_missing_fees),
        "excluded_charges": ["demand_charges", "other_unconfigured_charges"],
        "fixed_fee_method": "calendar_day_share_accrued_to_now",
        "fixed_fee_coverage": "calendar_month_to_now"
        if monthly
        else "local_midnight_to_now",
    }
    if monthly:
        results = data.results
        attributes["accrued_fixed_fee_breakdown"] = {
            "supplier": _decimal_string(results.household_fixed_supplier_month),
            "grid": _decimal_string(results.household_fixed_grid_month),
        }
        attributes["variable_cost_breakdown"] = _monthly_variable_cost_attributes(data)
        total = results.household_cost_this_month
        variable = results.household_variable_month
        fixed = results.household_fixed_month
        fees = {
            key: amount
            for key, amount in (
                ("supplier", results.household_fixed_supplier_month),
                ("grid", results.household_fixed_grid_month),
            )
            if amount is not None
        }
        if (
            total is not None
            and variable is not None
            and fixed is not None
            # Use the combined accrual used by the total; separately prorated
            # fees can differ at Decimal precision without changing a cent.
            and total == variable + fixed
        ):
            attributes["monthly_cost_display"] = cost_display(
                total, {"variable": variable, **fees}
            )
    return attributes


def _monthly_variable_cost_attributes(
    data: ElectricityProData,
) -> dict[str, object] | None:
    """Keep raw amounts and calculate the rounded lines for the monthly card."""
    results = data.results
    total = results.household_variable_month
    summary = results.household_variable_breakdown_month
    if summary is None or total is None:
        return None

    components = {key.value: amount for key, amount in summary.components}
    unallocated = None
    if (
        results.household_priced_energy_month is not None
        and results.household_priced_energy_month > summary.priced_kwh
    ):
        unallocated = total - summary.covered_cost
    lines = components.copy()
    if unallocated is not None:
        lines["unallocated_cost"] = unallocated

    attributes: dict[str, object] = {
        "components": {key: str(amount) for key, amount in components.items()},
        "unallocated_cost": _decimal_string(unallocated),
        "covered_cost": str(summary.covered_cost),
        "priced_energy_kwh": str(summary.priced_kwh),
        "started_at": summary.started_at.isoformat(),
        "display": cost_display(total, lines),
    }
    if summary.itemized_vat:
        vat_lines = lines.copy()
        vat_lines["vat"] = sum(
            (amount.vat for _, amount in summary.itemized_vat), Decimal(0)
        )
        for component, amount in summary.itemized_vat:
            key = component.value
            remaining = vat_lines.pop(key) - amount.gross
            if remaining:
                vat_lines[key] = remaining
            vat_lines[f"{key}_excluding_vat"] = amount.gross - amount.vat
        attributes["vat_display"] = cost_display(total, vat_lines)
    return attributes


def _local_cost_attributes(
    data: ElectricityProData, *, priced_energy: Decimal | None
) -> dict[str, object] | None:
    """Return the existing local-estimate coverage for locally calculated costs."""
    if not data.results.local_cost_estimate:
        return None
    return {
        "source": "local_estimate",
        "coverage": "partial",
        "method": "meter_delta_uniform_allocation_over_observed_prices",
        "priced_energy_kwh": _decimal_string(priced_energy),
    }


def _energy_today_attributes(data: ElectricityProData) -> dict[str, object]:
    """Describe the existing daily import source and period completeness."""
    return {
        "source_type": data.readings.energy_source_type,
        "period_complete": data.results.energy_today_period_complete,
    }


def consumption_weighted_average_price(
    data: ElectricityProData,
) -> Decimal | None:
    """Read today's achieved average effective price from the published results."""
    return data.results.consumption_weighted_average_price_today


def consumption_weighted_average_price_unit(
    data: ElectricityProData,
) -> str | None:
    """Return the currency-per-kWh unit for today's achieved average."""
    if (
        data.results.accumulated_cost_today_unit is None
        or data.results.current_energy_unit
        not in {
            UnitOfEnergy.WATT_HOUR,
            UnitOfEnergy.KILO_WATT_HOUR,
        }
    ):
        return None

    return f"{data.results.accumulated_cost_today_unit}/kWh"


def projected_remaining_cost(data: ElectricityProData) -> Decimal | None:
    """Return the projected electricity cost until local midnight."""
    projected_cost = remaining_cost_today(
        current_cost_rate(data),
        dt_util.now(),
    )
    return None if projected_cost is None else projected_cost.quantize(CURRENCY_QUANTUM)


PHASES: tuple[str, ...] = ("l1", "l2", "l3")


def _phase_available(
    reader: Callable[[ElectricityProData], Decimal | None],
) -> Callable[[ElectricityProData], bool]:
    """Bind availability to the same explicitly typed phase reader."""
    return lambda data: reader(data) is not None


def _phase_current_descriptions() -> tuple[ElectricityProSensorEntityDescription, ...]:
    """Return current sensor descriptions for all three phases."""
    conf_keys = (
        CONF_CURRENT_L1_ENTITY,
        CONF_CURRENT_L2_ENTITY,
        CONF_CURRENT_L3_ENTITY,
    )
    readers: tuple[Callable[[ElectricityProData], Decimal | None], ...] = (
        lambda data: data.readings.current_l1,
        lambda data: data.readings.current_l2,
        lambda data: data.readings.current_l3,
    )
    return tuple(
        ElectricityProSensorEntityDescription(
            key=f"current_{phase}",
            name=f"Current {phase.upper()}",
            translation_key=f"current_{phase}",
            icon="mdi:current-ac",
            device_class=SensorDeviceClass.CURRENT,
            state_class=SensorStateClass.MEASUREMENT,
            native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
            suggested_display_precision=2,
            value_fn=reader,
            available_fn=_phase_available(reader),
            required_config_key=conf_key,
        )
        for phase, conf_key, reader in zip(PHASES, conf_keys, readers, strict=True)
    )


def _phase_voltage_descriptions() -> tuple[ElectricityProSensorEntityDescription, ...]:
    """Return voltage sensor descriptions for all three phases."""
    conf_keys = (
        CONF_VOLTAGE_L1_ENTITY,
        CONF_VOLTAGE_L2_ENTITY,
        CONF_VOLTAGE_L3_ENTITY,
    )
    readers: tuple[Callable[[ElectricityProData], Decimal | None], ...] = (
        lambda data: data.readings.voltage_l1,
        lambda data: data.readings.voltage_l2,
        lambda data: data.readings.voltage_l3,
    )
    return tuple(
        ElectricityProSensorEntityDescription(
            key=f"voltage_{phase}",
            name=f"Voltage {phase.upper()}",
            translation_key=f"voltage_{phase}",
            icon="mdi:sine-wave",
            device_class=SensorDeviceClass.VOLTAGE,
            state_class=SensorStateClass.MEASUREMENT,
            native_unit_of_measurement=UnitOfElectricPotential.VOLT,
            suggested_display_precision=1,
            value_fn=reader,
            available_fn=_phase_available(reader),
            required_config_key=conf_key,
        )
        for phase, conf_key, reader in zip(PHASES, conf_keys, readers, strict=True)
    )


SENSOR_DESCRIPTIONS: tuple[
    ElectricityProSensorEntityDescription,
    ...,
] = (
    ElectricityProSensorEntityDescription(
        key="current_power",
        name="Current power",
        translation_key="current_power",
        icon="mdi:flash",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=0,
        value_fn=lambda data: data.readings.current_power,
        available_fn=lambda data: data.readings.current_power is not None,
    ),
    ElectricityProSensorEntityDescription(
        key="current_price",
        name="Current price",
        translation_key="current_price",
        icon="mdi:currency-usd",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value_fn=lambda data: data.readings.current_price,
        unit_fn=lambda data: data.readings.current_price_unit,
        available_fn=lambda data: (
            data.readings.current_price is not None
            and data.readings.current_price_unit is not None
        ),
        required_config_key=CONF_PRICE_ENTITY,
    ),
    ElectricityProSensorEntityDescription(
        key="current_supplier_price",
        name="Current supplier price",
        translation_key="current_supplier_price",
        icon="mdi:currency-usd",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value_fn=supplier_price,
        attributes_fn=_supplier_price_attributes,
        unit_fn=lambda data: data.readings.current_price_unit,
        available_fn=lambda data: (
            supplier_price(data) is not None
            and data.readings.current_price_unit is not None
        ),
        required_config_key=CONF_PRICE_ENTITY,
    ),
    ElectricityProSensorEntityDescription(
        key="current_cost_rate",
        name="Current cost rate",
        translation_key="current_cost_rate",
        icon="mdi:cash-clock",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value_fn=current_cost_rate,
        unit_fn=cost_rate_unit,
        available_fn=lambda data: (
            current_cost_rate(data) is not None and cost_rate_unit(data) is not None
        ),
        required_config_key=CONF_PRICE_ENTITY,
    ),
    ElectricityProSensorEntityDescription(
        key="effective_price",
        name="Effective price",
        translation_key="effective_price",
        icon="mdi:cash-plus",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value_fn=effective_price,
        attributes_fn=_effective_price_attributes,
        unit_fn=lambda data: data.readings.current_price_unit,
        available_fn=lambda data: (
            effective_price(data) is not None
            and data.readings.current_price_unit is not None
        ),
        required_config_key=CONF_PRICE_ENTITY,
    ),
    ElectricityProSensorEntityDescription(
        key="consumption_weighted_average_price_today",
        name="Consumption-weighted average price today",
        translation_key="consumption_weighted_average_price_today",
        icon="mdi:chart-line",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value_fn=consumption_weighted_average_price,
        attributes_fn=lambda data: _local_cost_attributes(
            data, priced_energy=data.results.local_priced_energy_today
        ),
        unit_fn=consumption_weighted_average_price_unit,
        available_fn=lambda data: (
            consumption_weighted_average_price(data) is not None
            and consumption_weighted_average_price_unit(data) is not None
        ),
        required_config_keys=(
            CONF_ACCUMULATED_COST_TODAY_ENTITY,
            CONF_ENERGY_ENTITY,
        ),
    ),
    ElectricityProSensorEntityDescription(
        key="remaining_cost_today",
        name="Remaining cost today",
        translation_key="remaining_cost_today",
        icon="mdi:progress-clock",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value_fn=projected_remaining_cost,
        unit_fn=cost_unit,
        available_fn=lambda data: (
            current_cost_rate(data) is not None and cost_unit(data) is not None
        ),
        required_config_key=CONF_PRICE_ENTITY,
    ),
    ElectricityProSensorEntityDescription(
        key="monthly_peak_hour_consumption",
        name="Monthly peak-hour consumption",
        translation_key="monthly_peak_hour_consumption",
        icon="mdi:chart-bell-curve",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=2,
        value_fn=lambda data: data.readings.monthly_peak_hour_consumption,
        unit_fn=lambda data: data.readings.monthly_peak_hour_consumption_unit,
        available_fn=lambda data: (
            data.readings.monthly_peak_hour_consumption is not None
            and data.readings.monthly_peak_hour_consumption_unit is not None
        ),
        required_config_key=CONF_MONTHLY_PEAK_HOUR_CONSUMPTION_ENTITY,
    ),
    ElectricityProSensorEntityDescription(
        key="monthly_peak_hour_time",
        name="Monthly peak-hour time",
        translation_key="monthly_peak_hour_time",
        icon="mdi:clock-outline",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda data: data.readings.monthly_peak_hour_time,
        available_fn=lambda data: data.readings.monthly_peak_hour_time is not None,
        required_config_key=CONF_MONTHLY_PEAK_HOUR_TIME_ENTITY,
    ),
    ElectricityProSensorEntityDescription(
        key="total_cost_today",
        name="Total cost estimate today",
        translation_key="total_cost_today",
        icon="mdi:cash-multiple",
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=2,
        value_fn=lambda data: data.results.household_cost_today,
        attributes_fn=lambda data: _household_cost_attributes(data, monthly=False),
        unit_fn=lambda data: data.results.household_cost_unit,
        available_fn=lambda data: (
            data.results.household_cost_today is not None
            and data.results.household_cost_unit is not None
        ),
        required_config_keys=(CONF_ENERGY_ENTITY, CONF_PRICE_ENTITY),
    ),
    ElectricityProSensorEntityDescription(
        key="total_cost_this_month",
        name="Total cost estimate this month",
        translation_key="total_cost_this_month",
        icon="mdi:cash-multiple",
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=2,
        value_fn=lambda data: data.results.household_cost_this_month,
        attributes_fn=lambda data: _household_cost_attributes(data, monthly=True),
        unit_fn=lambda data: data.results.household_cost_unit,
        available_fn=lambda data: (
            data.results.household_cost_this_month is not None
            and data.results.household_cost_unit is not None
        ),
        required_config_keys=(CONF_ENERGY_ENTITY, CONF_PRICE_ENTITY),
    ),
    ElectricityProSensorEntityDescription(
        key="cost_today",
        name="Cost today",
        translation_key="cost_today",
        icon="mdi:cash",
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=2,
        value_fn=lambda data: data.results.accumulated_cost_today,
        attributes_fn=lambda data: _local_cost_attributes(
            data, priced_energy=data.results.local_supplier_energy_today
        ),
        unit_fn=lambda data: data.results.accumulated_cost_today_unit,
        available_fn=lambda data: (
            data.results.accumulated_cost_today is not None
            and data.results.accumulated_cost_today_unit is not None
        ),
        required_config_key=CONF_ACCUMULATED_COST_TODAY_ENTITY,
    ),
    ElectricityProSensorEntityDescription(
        key="cost_this_month",
        name="Cost this month",
        translation_key="cost_this_month",
        icon="mdi:calendar-month-outline",
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=2,
        value_fn=lambda data: data.results.cost_this_month,
        attributes_fn=lambda data: _local_cost_attributes(
            data, priced_energy=data.results.local_supplier_energy_month
        ),
        unit_fn=lambda data: data.results.cost_this_month_unit,
        available_fn=lambda data: (
            data.results.cost_this_month is not None
            and data.results.cost_this_month_unit is not None
        ),
        required_config_key=CONF_ACCUMULATED_COST_TODAY_ENTITY,
    ),
    ElectricityProSensorEntityDescription(
        key="fixed_supplier_fee_this_month",
        name="Fixed supplier fee this month",
        translation_key="fixed_supplier_fee_this_month",
        icon="mdi:receipt-text-outline",
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=2,
        value_fn=lambda data: data.context.fixed_supplier_fee_this_month,
        unit_fn=lambda data: data.results.fixed_supplier_fee_this_month_unit,
        available_fn=lambda data: (
            data.context.fixed_supplier_fee_this_month is not None
            and data.results.fixed_supplier_fee_this_month_unit is not None
        ),
        required_config_key=CONF_FIXED_SUPPLIER_FEE_MONTHLY,
    ),
    ElectricityProSensorEntityDescription(
        key="fixed_grid_fee_this_month",
        name="Fixed grid fee this month",
        translation_key="fixed_grid_fee_this_month",
        icon="mdi:transmission-tower",
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=2,
        value_fn=lambda data: data.context.fixed_grid_fee_this_month,
        unit_fn=lambda data: data.results.fixed_grid_fee_this_month_unit,
        available_fn=lambda data: (
            data.context.fixed_grid_fee_this_month is not None
            and data.results.fixed_grid_fee_this_month_unit is not None
        ),
        required_config_key=CONF_FIXED_GRID_FEE_MONTHLY,
    ),
    ElectricityProSensorEntityDescription(
        key="total_supplier_cost_this_month",
        name="Total supplier cost this month",
        translation_key="total_supplier_cost_this_month",
        icon="mdi:cash-multiple",
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=2,
        value_fn=lambda data: data.results.total_supplier_cost_this_month,
        attributes_fn=lambda data: _local_cost_attributes(
            data, priced_energy=data.results.local_supplier_energy_month
        ),
        unit_fn=lambda data: data.results.total_supplier_cost_this_month_unit,
        available_fn=lambda data: (
            data.results.total_supplier_cost_this_month is not None
            and data.results.total_supplier_cost_this_month_unit is not None
        ),
        required_config_keys=(
            CONF_ACCUMULATED_COST_TODAY_ENTITY,
            CONF_FIXED_SUPPLIER_FEE_MONTHLY,
        ),
    ),
    ElectricityProSensorEntityDescription(
        key="peak_power_today",
        name="Peak power today",
        translation_key="peak_power_today",
        icon="mdi:flash-outline",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=0,
        value_fn=lambda data: data.results.peak_power_today,
        available_fn=lambda data: data.results.peak_power_today is not None,
    ),
    ElectricityProSensorEntityDescription(
        key="peak_power_time_today",
        name="Peak power time today",
        translation_key="peak_power_time_today",
        icon="mdi:clock-outline",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda data: data.results.peak_power_time_today,
        available_fn=lambda data: data.results.peak_power_time_today is not None,
    ),
    ElectricityProSensorEntityDescription(
        key="current_energy",
        name="Energy today",
        translation_key="current_energy",
        icon="mdi:lightning-bolt",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=2,
        value_fn=lambda data: data.results.current_energy,
        attributes_fn=_energy_today_attributes,
        unit_fn=lambda data: data.results.current_energy_unit,
        available_fn=lambda data: (
            data.results.current_energy is not None
            and data.results.current_energy_unit is not None
        ),
        required_config_key=CONF_ENERGY_ENTITY,
    ),
    ElectricityProSensorEntityDescription(
        key="energy_this_month",
        name="Energy this month",
        translation_key="energy_this_month",
        icon="mdi:calendar-month",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=2,
        value_fn=lambda data: data.results.energy_this_month,
        unit_fn=lambda data: data.results.energy_this_month_unit,
        available_fn=lambda data: (
            data.results.energy_this_month is not None
            and data.results.energy_this_month_unit is not None
        ),
        required_config_key=CONF_ENERGY_ENTITY,
    ),
    *_phase_current_descriptions(),
    *_phase_voltage_descriptions(),
)


def _static_forecast_sensors(
    entry: ElectricityProConfigEntry,
) -> tuple[SensorEntity, ...]:
    """Build the nine initial forecast sensors, leaving exposure rules to setup."""
    return (
        ElectricityProCurrentMarketPriceSensor(
            coordinator=entry.runtime_data,
            entry=entry,
        ),
        ElectricityProAverageMarketPriceTodaySensor(
            coordinator=entry.runtime_data,
            entry=entry,
        ),
        ElectricityProCheapestWindowSensor(
            coordinator=entry.runtime_data,
            entry=entry,
            key="cheapest_1h_window_start",
            name="Cheapest 1h window start",
            duration_minutes=60,
        ),
        ElectricityProCheapestWindowSensor(
            coordinator=entry.runtime_data,
            entry=entry,
            key="cheapest_2h_window_start",
            name="Cheapest 2h window start",
            duration_minutes=120,
        ),
        ElectricityProCheapestWindowSensor(
            coordinator=entry.runtime_data,
            entry=entry,
            key="cheapest_3h_window_start",
            name="Cheapest 3h window start",
            duration_minutes=180,
        ),
        ElectricityProCheapestWindowAverageEffectivePriceSensor(
            coordinator=entry.runtime_data,
            entry=entry,
            duration_minutes=60,
        ),
        ElectricityProCheapestWindowAverageEffectivePriceSensor(
            coordinator=entry.runtime_data,
            entry=entry,
            duration_minutes=120,
        ),
        ElectricityProCheapestWindowAverageEffectivePriceSensor(
            coordinator=entry.runtime_data,
            entry=entry,
            duration_minutes=180,
        ),
        ElectricityProPriceDirectionSensor(
            coordinator=entry.runtime_data,
            entry=entry,
        ),
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ElectricityProConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Electricity Pro sensors."""
    settings = resolve_settings(entry.data, entry.options)
    local_cost_configured = (
        not settings.get(CONF_ACCUMULATED_COST_TODAY_ENTITY)
        and bool(settings.get(CONF_ENERGY_ENTITY))
        and bool(settings.get(CONF_PRICE_ENTITY))
    )
    local_cost_keys = {
        "cost_today",
        "cost_this_month",
        "consumption_weighted_average_price_today",
        "total_supplier_cost_this_month",
    }
    entities: list[SensorEntity] = [
        (
            ElectricityProBufferedTotalSensor
            if description.key in BUFFERED_TOTAL_KEYS
            else ElectricityProSensor
        )(
            coordinator=entry.runtime_data,
            entry=entry,
            description=description,
        )
        for description in SENSOR_DESCRIPTIONS
        if (local_cost_configured and description.key in local_cost_keys)
        or (
            (
                description.required_config_key is None
                or description.required_config_key in settings
            )
            and all(key in settings for key in description.required_config_keys)
        )
    ]

    if settings.get(CONF_ENERGY_ENTITY) and settings.get(CONF_PRICE_ENTITY):
        entities.append(ElectricityProMonthlyCostHistorySensor(entry))
        if entry.runtime_data.variable_cost_statistics_enabled:
            entities.extend(
                ElectricityProVariableCostSensor(entry, component)
                for component in _VARIABLE_COST_SENSOR_NAMES
            )

    forecast_configured = CONF_FORECAST_NORDPOOL_CONFIG_ENTRY in settings
    if forecast_configured:
        entities.extend(_static_forecast_sensors(entry))

    if CONF_PRICE_ENTITY in settings:
        entities.append(
            ElectricityProConsumptionTimingScoreSensor(
                coordinator=entry.runtime_data,
                entry=entry,
            )
        )

    entities.append(
        ElectricityProEstimatedBaseLoadSensor(
            coordinator=entry.runtime_data,
            entry=entry,
        )
    )
    entities.append(
        ElectricityProAveragePowerTodaySensor(
            coordinator=entry.runtime_data,
            entry=entry,
        )
    )

    for channel in CHANNELS:
        for period in ("power", "today", "this_month"):
            quantity = "power" if period == "power" else "energy"
            if entry.runtime_data.is_flow_source_configured(channel, quantity):
                entities.append(
                    ElectricityProFlowSensor(entry.runtime_data, entry, channel, period)
                )
    if entry.runtime_data.is_flow_source_configured("grid_export", "energy"):
        entities.extend(
            ElectricityProExportCompensationSensor(entry, period)
            for period in ("today", "this_month")
        )
    if entry.runtime_data.flow_compatibility_enabled:
        entities.append(
            ElectricityProFlowCompatibilitySensor(entry.runtime_data, entry)
        )
    if DEMAND_ENABLED in settings:
        entities.extend(
            ElectricityProDemandEstimateSensor(entry, status=status)
            for status in (False, True)
        )
    existing_window = er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_{_NEXT_INEXPENSIVE_1H_WINDOW_KEY}"
    )
    if existing_window is not None or (
        entry.runtime_data.forecast_configured
        and settings.get(CONF_GOOD_PRICE_THRESHOLD) is not None
    ):
        entities.append(
            ElectricityProNextInexpensive1hWindowSensor(entry.runtime_data, entry)
        )
    async_add_entities(entities)


class ElectricityProNamedSensor(
    CoordinatorEntity[ElectricityProCoordinator],
    SensorEntity,
):
    """Localize the display name while preserving the original ID base."""

    _attr_has_entity_name = True

    @property
    def suggested_object_id(self) -> str | None:
        """Use the original English name when Home Assistant generates an ID."""
        name = self.entity_description.name
        return name if isinstance(name, str) else super().suggested_object_id


class ElectricityProDemandEstimateSensor(ElectricityProNamedSensor):
    """Expose the existing read-only estimate without summing it into costs."""

    def __init__(self, entry: ElectricityProConfigEntry, *, status: bool) -> None:
        super().__init__(entry.runtime_data)
        self._status = status
        key = "demand_charge_status" if status else "demand_charge_estimate_this_month"
        self.entity_description = SensorEntityDescription(
            key=key,
            name="Demand charge status"
            if status
            else "Demand charge estimate this month",
            translation_key=key,
        )
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = device_info_for_entry(entry.entry_id)
        self.internal_integration_suggested_object_id = f"{DOMAIN}_{key}"
        self._attr_device_class = (
            SensorDeviceClass.ENUM if status else SensorDeviceClass.MONETARY
        )
        if status:
            self._attr_options = list(DEMAND_STATUSES)
        else:
            self._attr_native_unit_of_measurement = "SEK"
            self._attr_suggested_display_precision = 2

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                self.coordinator.demand_estimate.signal,
                self.async_write_ha_state,
            )
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        """The dedicated publication owns demand updates, not power observations."""

    @property
    def native_value(self) -> Decimal | str | None:
        result = self.coordinator.demand_estimate.result
        if self._status:
            return result.status
        value = result.displayed_amount
        return None if value is None else Decimal(value)

    @property
    def available(self) -> bool:
        return self._status or self.native_value is not None

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        return self.coordinator.demand_estimate.attributes


class ElectricityProMonthlyCostHistorySensor(ElectricityProNamedSensor):
    """Expose the archive independently of the current month's estimate."""

    entity_description = SensorEntityDescription(
        key="monthly_variable_cost_history",
        name="Monthly variable cost history",
        translation_key="monthly_variable_cost_history",
    )
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_suggested_display_precision = 2
    _unrecorded_attributes = frozenset({"months"})

    def __init__(self, entry: ElectricityProConfigEntry) -> None:
        super().__init__(entry.runtime_data)
        self._attr_unique_id = f"{entry.entry_id}_{self.entity_description.key}"
        self._attr_device_info = device_info_for_entry(entry.entry_id)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_track_time_interval(
                self.hass, self._handle_time_update, timedelta(minutes=1)
            )
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        """Refresh the chart on the minute schedule."""

    @callback
    def _handle_time_update(self, now: datetime) -> None:
        self.async_write_ha_state()

    @property
    def _months(self) -> tuple[MonthlyVariableCost, ...]:
        months = self.coordinator.monthly_variable_cost_history
        if not months:
            return ()
        currency = (
            self.coordinator.data.results.household_cost_unit or months[-1].currency
        )
        return tuple(month for month in months if month.currency == currency)

    @property
    def native_value(self) -> Decimal | None:
        months = self._months
        return months[-1].total if months else None

    @property
    def native_unit_of_measurement(self) -> str | None:
        months = self._months
        return months[-1].currency if months else None

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        return {"months": monthly_cost_chart_rows(self._months, dt_util.now().date())}


class ElectricityProVariableCostSensor(ElectricityProNamedSensor):
    """Publish a checkpointed, signed monthly amount to Recorder."""

    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_state_class = SensorStateClass.TOTAL
    _attr_suggested_display_precision = 2

    def __init__(
        self, entry: ElectricityProConfigEntry, component: VariableCostComponent
    ) -> None:
        super().__init__(entry.runtime_data)
        self._component = component
        key = f"variable_cost_{component.value}_this_month"
        self.entity_description = SensorEntityDescription(
            key=key, name=_VARIABLE_COST_SENSOR_NAMES[component], translation_key=key
        )
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = device_info_for_entry(entry.entry_id)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                self.coordinator.variable_cost_statistics_signal,
                self.async_write_ha_state,
            )
        )

    @property
    def native_value(self) -> Decimal | None:
        if (saved := self.coordinator.recorded_variable_costs) is not None:
            return dict(saved.amounts).get(self._component)
        return None

    @property
    def native_unit_of_measurement(self) -> str | None:
        saved = self.coordinator.recorded_variable_costs
        return saved.currency if saved is not None else None

    @property
    def last_reset(self) -> datetime | None:
        saved = self.coordinator.recorded_variable_costs
        return saved.last_reset if saved is not None else None

    @property
    def available(self) -> bool:
        return (
            super().available
            and self.native_value is not None
            and self.coordinator.data.results.household_cost_unit
            in (None, self.native_unit_of_measurement)
        )


class ElectricityProExportCompensationSensor(ElectricityProNamedSensor):
    """Publish saved, partially covered export compensation in its own currency."""

    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_state_class = SensorStateClass.TOTAL
    _attr_suggested_display_precision = 2

    def __init__(self, entry: ElectricityProConfigEntry, period: str) -> None:
        super().__init__(entry.runtime_data)
        self._period = period
        key = f"export_compensation_{period}"
        self.entity_description = SensorEntityDescription(
            key=key,
            name=f"Export compensation estimate {'today' if period == 'today' else 'this month'}",
            translation_key=key,
        )
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = device_info_for_entry(entry.entry_id)

        self.internal_integration_suggested_object_id = f"{DOMAIN}_{key}"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                self.coordinator.export_statistics_signal,
                self.async_write_ha_state,
            )
        )

    @property
    def native_value(self) -> Decimal | None:
        saved = self.coordinator.recorded_export_statistics.get(self._period)
        return saved.amount if saved is not None else None

    @property
    def native_unit_of_measurement(self) -> str | None:
        saved = self.coordinator.recorded_export_statistics.get(self._period)
        return saved.currency if saved is not None else None

    @property
    def last_reset(self) -> datetime | None:
        saved = self.coordinator.recorded_export_statistics.get(self._period)
        return saved.last_reset if saved is not None else None

    @property
    def available(self) -> bool:
        return (
            super().available
            and not self.coordinator.export_statistics_paused
            and self.native_value is not None
        )

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        saved = self.coordinator.recorded_export_statistics.get(self._period)
        attrs: dict[str, object] = (
            saved.attributes()
            if saved is not None
            else {"coverage": "partial", "reason": "waiting_for_priced_interval"}
        )
        if self.coordinator.export_statistics_paused:
            attrs["reason"] = "publication_paused"
        reading = self.coordinator.flow_values.get("grid_export_today")
        attrs["source_status"] = (
            reading[1].get("reason") if reading else "waiting_for_baseline"
        )
        attrs["fixed_export_price_enabled"] = (
            self.coordinator.fixed_export_price_enabled
        )
        return attrs


class ElectricityProFlowCompatibilitySensor(ElectricityProNamedSensor):
    """Opt-in input diagnostic, explicitly not a site-balance readiness flag."""

    entity_description = SensorEntityDescription(
        key="flow_power_compatibility",
        name="Flow power compatibility",
        translation_key="flow_power_compatibility",
    )
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:check-network-outline"

    def __init__(
        self,
        coordinator: ElectricityProCoordinator,
        entry: ElectricityProConfigEntry,
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_flow_power_compatibility"
        self._attr_device_info = device_info_for_entry(entry.entry_id)

    @property
    def native_value(self) -> str:
        return self.coordinator.flow_compatibility["status"]

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        return {
            key: value
            for key, value in self.coordinator.flow_compatibility.items()
            if key != "status"
        }


class ElectricityProFlowSensor(ElectricityProNamedSensor):
    """Expose an explicitly configured independent directional flow."""

    def __init__(
        self,
        coordinator: ElectricityProCoordinator,
        entry: ElectricityProConfigEntry,
        channel: str,
        period: str,
    ) -> None:
        super().__init__(coordinator)
        self._key = f"{channel}_{period}"
        label = "Production" if channel == "production" else "Grid export"
        name = f"{label} {period.replace('_', ' ')}"
        if channel == "household":
            name = (
                "Household demand power"
                if period == "power"
                else f"Household energy {period.replace('_', ' ')}"
            )
        self.entity_description = SensorEntityDescription(
            key=self._key, name=name, translation_key=self._key
        )
        self._attr_unique_id = f"{entry.entry_id}_{self._key}"
        self._attr_device_info = device_info_for_entry(entry.entry_id)
        self._attr_device_class = (
            SensorDeviceClass.POWER if period == "power" else SensorDeviceClass.ENERGY
        )
        self._attr_state_class = (
            SensorStateClass.MEASUREMENT
            if period == "power"
            else SensorStateClass.TOTAL_INCREASING
        )
        self._attr_native_unit_of_measurement = (
            UnitOfPower.WATT if period == "power" else UnitOfEnergy.KILO_WATT_HOUR
        )
        self._attr_suggested_display_precision = 0 if period == "power" else 3

    @property
    def native_value(self) -> Decimal | None:
        return self.coordinator.flow_values.get(self._key, (None, {}))[0]

    @property
    def available(self) -> bool:
        return super().available and self.native_value is not None

    @property
    def extra_state_attributes(self) -> dict[str, str | int | None]:
        return self.coordinator.flow_values.get(self._key, (None, {}))[1]


class ElectricityProSensor(ElectricityProNamedSensor):
    """Represent an Electricity Pro sensor."""

    entity_description: ElectricityProSensorEntityDescription

    def __init__(
        self,
        coordinator: ElectricityProCoordinator,
        entry: ElectricityProConfigEntry,
        description: ElectricityProSensorEntityDescription,
    ) -> None:
        """Initialize an Electricity Pro sensor."""
        super().__init__(coordinator)

        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self._attr_device_info = device_info_for_entry(entry.entry_id)

    async def async_added_to_hass(self) -> None:
        """Register entity update listeners."""
        await super().async_added_to_hass()

        update_interval = _SCHEDULED_SENSOR_UPDATE_INTERVALS.get(
            self.entity_description.key
        )
        if update_interval is None:
            return

        self.async_on_remove(
            async_track_time_interval(
                self.hass,
                self._handle_time_update,
                update_interval,
            )
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        """Publish selected calculations only on schedule."""
        if self.entity_description.key in _SCHEDULED_SENSOR_UPDATE_INTERVALS:
            return
        super()._handle_coordinator_update()

    @callback
    def _handle_time_update(self, now: datetime) -> None:
        """Refresh a time-dependent sensor value."""
        self.async_write_ha_state()

    @property
    def native_value(self) -> Decimal | datetime | None:
        """Return the sensor's native value."""
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def native_unit_of_measurement(self) -> str | None:
        """Return the sensor's native unit."""
        if self.entity_description.unit_fn is not None:
            return self.entity_description.unit_fn(self.coordinator.data)

        return self.entity_description.native_unit_of_measurement

    @property
    def last_reset(self) -> datetime | None:
        """Pair a value with its own calendar cycle, retaining signed amounts."""
        results = self.coordinator.data.results
        period_start = None
        match self.entity_description.key:
            case "energy_this_month":
                period_start = results.energy_month_start
            case "cost_today" | "total_cost_today":
                period_start = results.cost_day_start
            case (
                "cost_this_month"
                | "total_cost_this_month"
                | "total_supplier_cost_this_month"
            ):
                period_start = results.cost_month_start
        return self.coordinator.recorder_period_baseline.reset_at(period_start)

    @property
    def available(self) -> bool:
        """Return whether the sensor is available."""
        return super().available and self.entity_description.available_fn(
            self.coordinator.data
        )

    @property
    def extra_state_attributes(self) -> dict[str, object] | None:
        """Expose source coverage and VAT requirements."""
        if self.entity_description.attributes_fn is not None:
            return self.entity_description.attributes_fn(self.coordinator.data)
        if self.entity_description.key == "energy_this_month":
            return self.coordinator.monthly_energy_attributes
        return None


class ElectricityProBufferedTotalSensor(ElectricityProSensor):
    """Coalesce routine totals while publishing lifecycle transitions promptly."""

    _published: TotalSnapshot | None = None
    _pending: TotalSnapshot | None = None

    def __init__(
        self,
        coordinator: ElectricityProCoordinator,
        entry: ElectricityProConfigEntry,
        description: ElectricityProSensorEntityDescription,
    ) -> None:
        super().__init__(coordinator, entry, description)
        self._flush_signal = total_publication_signal(entry.entry_id)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._pending = self._published = self._capture_total()
        self.async_on_remove(
            async_track_time_interval(
                self.hass, self._publish_pending_total, timedelta(minutes=1)
            )
        )
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                self._flush_signal,
                self._flush_total,
            )
        )
        self.async_on_remove(
            self.hass.bus.async_listen_once(
                EVENT_HOMEASSISTANT_STOP, self._handle_total_stop
            )
        )

    def _capture_total(self) -> TotalSnapshot:
        results = self.coordinator.data.results
        key = self.entity_description.key
        period = results.cost_month_start
        if key in {"current_energy", "cost_today"}:
            period = results.cost_day_start
        elif key == "energy_this_month":
            period = results.energy_month_start
        return TotalSnapshot(
            super().native_value,
            super().native_unit_of_measurement,
            super().available,
            super().last_reset,
            period,
            deepcopy(super().extra_state_attributes),
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        current = self._capture_total()
        if self._pending is None or current.needs_transition(
            self._pending, self.entity_description.key
        ):
            self._flush_total()
            self._write_total(current)
        self._pending = current

    @callback
    def _publish_pending_total(self, now: datetime) -> None:
        self._flush_total()

    @callback
    def _handle_total_stop(self, event: Event) -> None:
        self._flush_total()

    @callback
    def _flush_total(self) -> None:
        if self._pending is not None:
            self._write_total(self._pending)

    @callback
    def _write_total(self, snapshot: TotalSnapshot) -> None:
        if snapshot != self._published:
            self._published = snapshot
            self.async_write_ha_state()

    @property
    def native_value(self) -> Decimal | datetime | None:
        return self._published.value if self._published else super().native_value

    @property
    def native_unit_of_measurement(self) -> str | None:
        return (
            self._published.unit
            if self._published
            else super().native_unit_of_measurement
        )

    @property
    def available(self) -> bool:
        return self._published.available if self._published else super().available

    @property
    def last_reset(self) -> datetime | None:
        return self._published.last_reset if self._published else super().last_reset

    @property
    def extra_state_attributes(self) -> dict[str, object] | None:
        return (
            deepcopy(self._published.attributes)
            if self._published
            else super().extra_state_attributes
        )


class ElectricityProForecastInsightSensor(ElectricityProNamedSensor):
    """Base entity for coordinator-backed forecast insight sensors."""

    def __init__(
        self,
        coordinator: ElectricityProCoordinator,
        entry: ElectricityProConfigEntry,
        *,
        key: str,
        name: str,
    ) -> None:
        """Initialize a forecast insight sensor."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self.entity_description = SensorEntityDescription(
            key=key, name=name, translation_key=key
        )
        self._attr_device_info = device_info_for_entry(entry.entry_id)


class ElectricityProCurrentMarketPriceSensor(
    ElectricityProForecastInsightSensor,
):
    """Represent the normalized market price covering the current instant."""

    _attr_icon = "mdi:chart-line"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 2
    _unrecorded_attributes = frozenset({"forecast"})

    def __init__(
        self,
        coordinator: ElectricityProCoordinator,
        entry: ElectricityProConfigEntry,
    ) -> None:
        """Initialize the Current Market Price sensor."""
        super().__init__(
            coordinator,
            entry,
            key="current_market_price",
            name="Current market price",
        )

    async def async_added_to_hass(self) -> None:
        """Refresh the active interval as time advances between source updates."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_track_time_interval(
                self.hass,
                self._handle_time_update,
                timedelta(minutes=1),
            )
        )

    @callback
    def _handle_time_update(self, now: datetime) -> None:
        """Publish a new state when the active delivery interval changes."""
        self.async_write_ha_state()

    @property
    def _interval(self) -> ForecastInterval | None:
        """Return the current normalized market-price interval."""
        return self.coordinator.current_market_price_interval

    @property
    def native_value(self) -> Decimal | None:
        """Return the unadjusted exchange price covering now."""
        interval = self._interval
        return None if interval is None else interval.market_price

    @property
    def native_unit_of_measurement(self) -> str | None:
        """Return the normalized market-price unit."""
        interval = self._interval
        return None if interval is None else f"{interval.currency}/kWh"

    @property
    def available(self) -> bool:
        """Require one valid interval covering the current instant."""
        return super().available and self._interval is not None

    @property
    def extra_state_attributes(self) -> dict[str, object] | None:
        """Return transparent interval and component metadata."""
        interval = self._interval
        try:
            forecast = self.coordinator.market_price_forecast_response
        except ValueError:
            return None
        attributes: dict[str, object] = {
            "currency": forecast["currency"],
            "price_area": forecast["area"],
            "published_at": forecast["published_at"],
            "price_components": forecast["price_components"],
            "vat_treatment": forecast["vat_treatment"],
            "price_completeness": forecast["price_completeness"],
            "forecast": forecast["intervals"],
        }
        if interval is not None:
            attributes.update(
                {
                    "interval_start": interval.start.isoformat(),
                    "interval_end": interval.end.isoformat(),
                    "resolution_minutes": interval.resolution_minutes,
                }
            )
        return attributes


class ElectricityProAverageMarketPriceTodaySensor(
    ElectricityProForecastInsightSensor,
):
    """Represent the retrospective time-weighted market average for today."""

    _attr_icon = "mdi:chart-bell-curve"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 3

    def __init__(
        self,
        coordinator: ElectricityProCoordinator,
        entry: ElectricityProConfigEntry,
    ) -> None:
        """Initialize the Average Market Price Today sensor."""
        super().__init__(
            coordinator,
            entry,
            key="average_market_price_today",
            name="Average market price today",
        )

    @property
    def _result(self) -> DailyAverageMarketPriceResult | None:
        """Return the complete local-day market-price result."""
        return self.coordinator.average_market_price_today

    @property
    def native_value(self) -> Decimal | None:
        """Return the duration-weighted market average."""
        result = self._result
        return None if result is None else result.average_market_price

    @property
    def native_unit_of_measurement(self) -> str | None:
        """Return the normalized market-price unit."""
        result = self._result
        return None if result is None else f"{result.currency}/kWh"

    @property
    def available(self) -> bool:
        """Require continuous normalized intervals for the complete local day."""
        return super().available and self._result is not None

    @property
    def extra_state_attributes(self) -> dict[str, object] | None:
        """Explain the completed period and strictly retrospective purpose."""
        result = self._result
        if result is None:
            return None
        return {
            "period_start": result.period_start.isoformat(),
            "period_end": result.period_end.isoformat(),
            "interval_count": result.interval_count,
            "coverage_percent": "100",
            "currency": result.currency,
            "price_area": result.area,
            "method": "duration_weighted_mean",
            "statistic_scope": "retrospective_market_price",
            "used_for_recommendations": False,
            **_forecast_price_attributes(result.pricing_metadata),
        }


class ElectricityProConsumptionTimingScoreSensor(ElectricityProNamedSensor):
    """Represent the retrospective Consumption Timing Score."""

    entity_description = SensorEntityDescription(
        key="consumption_timing_score_yesterday",
        name="Consumption timing score yesterday",
        translation_key="consumption_timing_score_yesterday",
    )
    _attr_icon = "mdi:meter-electric-outline"
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 0

    def __init__(
        self,
        coordinator: ElectricityProCoordinator,
        entry: ElectricityProConfigEntry,
    ) -> None:
        """Initialize the timing-score sensor."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_consumption_timing_score_yesterday"
        self._attr_device_info = device_info_for_entry(entry.entry_id)

    @property
    def _result(self) -> tuple[date, TimingScoreResult] | None:
        """Return the last completed timing result."""
        return self.coordinator.timing_score_yesterday

    @property
    def native_value(self) -> Decimal | None:
        """Return the score for the last completed local day."""
        result = self._result
        return None if result is None else result[1].score

    @property
    def available(self) -> bool:
        """Return whether a quality-approved score is available."""
        return super().available and self.native_value is not None

    @property
    def extra_state_attributes(self) -> dict[str, object] | None:
        """Return compact metadata explaining the result and availability."""
        stored = self._result
        if stored is None:
            return None
        period_start, result = stored
        return {
            "period_start": period_start.isoformat(),
            "coverage_percent": str(result.coverage_percent),
            "energy_kwh": str(result.energy_kwh),
            "consumption_weighted_price": _decimal_string(
                result.consumption_weighted_price
            ),
            "time_weighted_price": _decimal_string(result.time_weighted_price),
            "price_variation_percent": _decimal_string(result.price_variation_percent),
            "rating": result.rating.value if result.rating is not None else None,
        }


class ElectricityProEstimatedBaseLoadSensor(ElectricityProNamedSensor):
    """Represent the provider-independent Estimated Base Load."""

    entity_description = SensorEntityDescription(
        key="estimated_base_load",
        name="Estimated base load",
        translation_key="estimated_base_load",
    )
    _attr_icon = "mdi:home-lightning-bolt-outline"
    _attr_device_class = SensorDeviceClass.POWER
    _attr_native_unit_of_measurement = UnitOfPower.WATT
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 0

    def __init__(
        self,
        coordinator: ElectricityProCoordinator,
        entry: ElectricityProConfigEntry,
    ) -> None:
        """Initialize the estimated base-load sensor."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_estimated_base_load"
        self._attr_device_info = device_info_for_entry(entry.entry_id)

    @property
    def _result(self) -> BaseLoadEstimateResult | None:
        """Return the latest rolling base-load result."""
        return self.coordinator.estimated_base_load

    @property
    def native_value(self) -> Decimal | None:
        """Return the estimated continuous background demand in watts."""
        return None if self._result is None else self._result.estimate_w

    @property
    def available(self) -> bool:
        """Remain unavailable until five eligible recent days exist."""
        return super().available and self.native_value is not None

    @property
    def extra_state_attributes(self) -> dict[str, object] | None:
        """Return bounded metadata explaining the rolling estimate."""
        result = self._result
        if result is None:
            return None
        return {
            "window_start": result.window_start.isoformat(),
            "window_end": result.window_end.isoformat(),
            "eligible_days": result.eligible_days,
            "required_days": result.required_days,
            "daily_estimates_w": {
                stored_date.isoformat(): str(value)
                for stored_date, value in result.daily_estimates
            },
            "method": "median_of_daily_p10",
        }


class ElectricityProAveragePowerTodaySensor(ElectricityProNamedSensor):
    """Represent duration-weighted Average Power Today."""

    entity_description = SensorEntityDescription(
        key="average_power_today",
        name="Average power today",
        translation_key="average_power_today",
    )
    _attr_icon = "mdi:chart-bell-curve-cumulative"
    _attr_device_class = SensorDeviceClass.POWER
    _attr_native_unit_of_measurement = UnitOfPower.WATT
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 0

    def __init__(
        self,
        coordinator: ElectricityProCoordinator,
        entry: ElectricityProConfigEntry,
    ) -> None:
        """Initialize the average-power sensor."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_average_power_today"
        self._attr_device_info = device_info_for_entry(entry.entry_id)

    async def async_added_to_hass(self) -> None:
        """Publish the daily average on a bounded schedule."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_track_time_interval(
                self.hass,
                self._handle_time_update,
                _AVERAGE_POWER_UPDATE_INTERVAL,
            )
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        """Keep collecting source data without publishing every source event."""

    @callback
    def _handle_time_update(self, now: datetime) -> None:
        """Publish the latest duration-weighted daily average."""
        self.async_write_ha_state()

    @property
    def _result(self) -> tuple[date, AveragePowerResult] | None:
        """Return the current local-day result."""
        return self.coordinator.average_power_today

    @property
    def native_value(self) -> Decimal | None:
        """Return the duration-weighted mean in watts."""
        result = self._result
        return None if result is None else result[1].average_power_w

    @property
    def available(self) -> bool:
        """Require sufficient elapsed-day power coverage."""
        return super().available and self.native_value is not None

    @property
    def extra_state_attributes(self) -> dict[str, object] | None:
        """Return coverage metadata for the current estimate."""
        stored = self._result
        if stored is None:
            return None
        period_start, result = stored
        return {
            "period_start": period_start.isoformat(),
            "coverage_percent": str(result.coverage_percent),
            "covered_duration_minutes": str(
                Decimal(str(result.covered_duration.total_seconds())) / Decimal(60)
            ),
            "method": "duration_weighted_mean",
        }


class ElectricityProCheapestWindowSensor(ElectricityProForecastInsightSensor):
    """Represent a cheapest upcoming forecast window sensor."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(
        self,
        coordinator: ElectricityProCoordinator,
        entry: ElectricityProConfigEntry,
        *,
        key: str,
        name: str,
        duration_minutes: int,
    ) -> None:
        """Initialize a cheapest-window sensor."""
        super().__init__(coordinator, entry, key=key, name=name)
        self._duration_minutes = duration_minutes

    @property
    def native_value(self) -> datetime | None:
        """Return the cheapest window start time."""
        insight = self._insight
        return None if insight is None else insight.start

    @property
    def available(self) -> bool:
        """Return whether the cheapest window is available."""
        return super().available and self._insight is not None

    @property
    def extra_state_attributes(self) -> dict[str, object] | None:
        """Return explanatory attributes for the selected window."""
        insight = self._insight
        if insight is None:
            return None

        return {
            "window_end": insight.end.isoformat(),
            "window_duration_minutes": insight.duration_minutes,
            "interval_count": insight.interval_count,
            "average_market_price": str(insight.average_market_price),
            "average_scheduling_price": str(insight.average_scheduling_price),
            "currency": insight.currency,
            "price_area": insight.area,
            "published_at": (
                insight.published_at.isoformat()
                if insight.published_at is not None
                else None
            ),
            **_forecast_price_attributes(insight.pricing_metadata),
        }

    @property
    def _insight(self) -> ForecastWindowInsight | None:
        """Return the cached window insight for this duration."""
        if self._duration_minutes == 60:
            return self.coordinator.cheapest_1h_window
        if self._duration_minutes == 120:
            return self.coordinator.cheapest_2h_window
        return self.coordinator.cheapest_3h_window


class ElectricityProCheapestWindowAverageEffectivePriceSensor(
    ElectricityProForecastInsightSensor
):
    """Represent the average scheduling price for a cheapest upcoming window."""

    _attr_suggested_display_precision = 2

    def __init__(
        self,
        coordinator: ElectricityProCoordinator,
        entry: ElectricityProConfigEntry,
        *,
        duration_minutes: int,
    ) -> None:
        """Initialize a cheapest-window average scheduling-price sensor."""
        hours = duration_minutes // 60
        super().__init__(
            coordinator,
            entry,
            key=f"cheapest_{hours}h_window_average_effective_price",
            name=f"Cheapest {hours}h window average scheduling price",
        )
        self.internal_integration_suggested_object_id = (
            f"{DOMAIN}_cheapest_{hours}h_window_average_effective_price"
        )
        self._duration_minutes = duration_minutes

    @property
    def _insight(self) -> ForecastWindowInsight | None:
        """Return the cached window insight for this duration."""
        if self._duration_minutes == 60:
            return self.coordinator.cheapest_1h_window
        if self._duration_minutes == 120:
            return self.coordinator.cheapest_2h_window
        return self.coordinator.cheapest_3h_window

    @property
    def native_value(self) -> Decimal | None:
        """Return the average scheduling price of the cheapest upcoming window."""
        insight = self._insight
        return None if insight is None else insight.average_scheduling_price

    @property
    def native_unit_of_measurement(self) -> str | None:
        """Return the price unit for the cheapest upcoming window."""
        insight = self._insight
        return None if insight is None else f"{insight.currency}/kWh"

    @property
    def available(self) -> bool:
        """Return whether the window average scheduling price is available."""
        return super().available and self._insight is not None

    @property
    def extra_state_attributes(self) -> dict[str, object] | None:
        """Return explanatory attributes for the cheapest upcoming window."""
        insight = self._insight
        if insight is None:
            return None

        return {
            "window_start": insight.start.isoformat(),
            "window_end": insight.end.isoformat(),
            "window_duration_minutes": insight.duration_minutes,
            "interval_count": insight.interval_count,
            "average_market_price": str(insight.average_market_price),
            "currency": insight.currency,
            "price_area": insight.area,
            "published_at": (
                insight.published_at.isoformat()
                if insight.published_at is not None
                else None
            ),
            **_forecast_price_attributes(insight.pricing_metadata),
        }


class ElectricityProNextInexpensive1hWindowSensor(ElectricityProForecastInsightSensor):
    """Represent the next inexpensive 1-hour forecast window sensor."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(
        self,
        coordinator: ElectricityProCoordinator,
        entry: ElectricityProConfigEntry,
    ) -> None:
        """Initialize a next inexpensive 1h window sensor."""
        super().__init__(
            coordinator,
            entry,
            key=_NEXT_INEXPENSIVE_1H_WINDOW_KEY,
            name="Next inexpensive 1h window start",
        )

    @property
    def native_value(self) -> datetime | None:
        """Return the next inexpensive window start time."""
        insight = self.coordinator.next_inexpensive_1h_window
        return None if insight is None else insight.start

    @property
    def available(self) -> bool:
        """Return whether the next inexpensive window is available."""
        return (
            super().available
            and self.coordinator.next_inexpensive_1h_window is not None
        )

    @property
    def extra_state_attributes(self) -> dict[str, object] | None:
        """Return explanatory attributes for the next inexpensive 1h window."""
        insight = self.coordinator.next_inexpensive_1h_window
        if insight is None:
            return None

        return {
            "window_end": insight.end.isoformat(),
            "window_duration_minutes": insight.duration_minutes,
            "interval_count": insight.interval_count,
            "average_market_price": str(insight.average_market_price),
            "average_scheduling_price": str(insight.average_scheduling_price),
            "threshold": str(insight.threshold),
            "currency": insight.currency,
            "price_area": insight.area,
            **_forecast_price_attributes(insight.pricing_metadata),
        }


class ElectricityProPriceDirectionSensor(ElectricityProForecastInsightSensor):
    """Expose the two-hour trend under the existing price_direction identity."""

    _attr_device_class = SensorDeviceClass.ENUM

    def __init__(
        self,
        coordinator: ElectricityProCoordinator,
        entry: ElectricityProConfigEntry,
    ) -> None:
        """Initialize a price-direction sensor."""
        self._attr_options = ["rising", "falling", "stable"]
        super().__init__(
            coordinator,
            entry,
            key="price_direction",
            name="Price direction",
        )

    @property
    def native_value(self) -> str | None:
        """Return the direction state."""
        insight = self.coordinator.price_direction
        return None if insight is None else insight.direction

    @property
    def available(self) -> bool:
        """Return whether the price direction is available."""
        return super().available and self.coordinator.price_direction is not None

    @property
    def extra_state_attributes(self) -> dict[str, object] | None:
        """Return explanatory attributes for price direction."""
        insight = self.coordinator.price_direction
        if insight is None:
            return None

        return {
            "first_hour_start": insight.current_start.isoformat(),
            "first_hour_end": insight.current_end.isoformat(),
            "second_hour_start": insight.next_start.isoformat(),
            "second_hour_end": insight.next_end.isoformat(),
            "first_hour_average_scheduling_price": str(
                insight.current_scheduling_price
            ),
            "second_hour_average_scheduling_price": str(insight.next_scheduling_price),
            "trend_duration_minutes": 120,
            "stable_tolerance_percent": 2,
            "stable_tolerance": str(insight.stable_tolerance),
            "delta": str(insight.delta),
            "currency": insight.currency,
            "price_area": insight.area,
            "published_at": (
                insight.published_at.isoformat()
                if insight.published_at is not None
                else None
            ),
            **_forecast_price_attributes(insight.pricing_metadata),
        }
