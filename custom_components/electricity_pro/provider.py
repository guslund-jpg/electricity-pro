"""Data providers for Electricity Pro."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfEnergy,
    UnitOfPower,
)
from homeassistant.core import HomeAssistant, State, callback
from homeassistant.util import dt as dt_util

from .const import (
    CONF_ACCUMULATED_COST_TODAY_ENTITY,
    CONF_CURRENT_L1_ENTITY,
    CONF_CURRENT_L2_ENTITY,
    CONF_CURRENT_L3_ENTITY,
    CONF_ENERGY_ENTITY,
    CONF_ENERGY_SOURCE_TYPE,
    CONF_ENERGY_TAX_PER_KWH,
    CONF_GRID_FEE_PER_KWH,
    CONF_GRID_FEE_HIGH_END,
    CONF_GRID_FEE_HIGH_PER_KWH,
    CONF_GRID_FEE_HIGH_SEASON_END,
    CONF_GRID_FEE_HIGH_SEASON_START,
    CONF_GRID_FEE_HIGH_START,
    CONF_FIXED_SUPPLIER_FEE_MONTHLY,
    CONF_FIXED_GRID_FEE_MONTHLY,
    CONF_GOOD_PRICE_THRESHOLD,
    CONF_MONTHLY_PEAK_HOUR_CONSUMPTION_ENTITY,
    CONF_MONTHLY_PEAK_HOUR_TIME_ENTITY,
    CONF_POWER_ENTITY,
    CONF_PRICE_ENTITY,
    CONF_SUPPLIER_MARKUP_PER_KWH,
    CONF_VOLTAGE_L1_ENTITY,
    CONF_VOLTAGE_L2_ENTITY,
    CONF_VOLTAGE_L3_ENTITY,
    ENERGY_SOURCE_DAILY,
    ENERGY_SOURCE_LIFETIME,
)
from .data import (
    CalculationContext,
    ProviderSnapshot,
    SourceReadings,
)
from .grid_tariff import HighLowGridTariff
from .flow_sources import FlowSources
from .pricing_config import resolve_pricing_metadata
from .settings import resolve_settings
from .grid_prices import GridPrices
from .pricing import PriceComponent


class ElectricityProEntityProvider:
    """Provide normalized data from Home Assistant entities."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        grid_fee_at: Callable[[datetime], Decimal | None] | None = None,
        *,
        grid_settings: Mapping[str, Any] | None = None,
    ) -> None:
        """Initialize the entity provider."""
        self._hass = hass
        settings = {
            **resolve_settings(entry.data, entry.options),
            **(grid_settings or {}),
        }
        self.flow_sources = FlowSources(hass, settings)
        self._local_timezone = dt_util.get_default_time_zone()
        self._grid_fee_at = grid_fee_at
        self.grid_prices = GridPrices(str(self._local_timezone))
        self._pricing_metadata = resolve_pricing_metadata(entry.data, entry.options)

        # Preserve the required setup-data key contract, even with an override.
        self._power_entity_id: str = settings.get(
            CONF_POWER_ENTITY,
            entry.data[CONF_POWER_ENTITY],
        )

        self._price_entity_id: str | None = settings.get(CONF_PRICE_ENTITY)

        self._energy_entity_id: str | None = settings.get(CONF_ENERGY_ENTITY)
        configured_energy_source_type = settings.get(
            CONF_ENERGY_SOURCE_TYPE, ENERGY_SOURCE_DAILY
        )
        self._energy_source_type = (
            configured_energy_source_type
            if configured_energy_source_type
            in {ENERGY_SOURCE_DAILY, ENERGY_SOURCE_LIFETIME}
            else ENERGY_SOURCE_DAILY
        )

        self._accumulated_cost_today_entity_id: str | None = settings.get(
            CONF_ACCUMULATED_COST_TODAY_ENTITY
        )
        self._current_l1_entity_id: str | None = settings.get(CONF_CURRENT_L1_ENTITY)
        self._current_l2_entity_id: str | None = settings.get(CONF_CURRENT_L2_ENTITY)
        self._current_l3_entity_id: str | None = settings.get(CONF_CURRENT_L3_ENTITY)
        self._voltage_l1_entity_id: str | None = settings.get(CONF_VOLTAGE_L1_ENTITY)
        self._voltage_l2_entity_id: str | None = settings.get(CONF_VOLTAGE_L2_ENTITY)
        self._voltage_l3_entity_id: str | None = settings.get(CONF_VOLTAGE_L3_ENTITY)
        self._monthly_peak_hour_consumption_entity_id: str | None = settings.get(
            CONF_MONTHLY_PEAK_HOUR_CONSUMPTION_ENTITY
        )
        self._monthly_peak_hour_time_entity_id: str | None = settings.get(
            CONF_MONTHLY_PEAK_HOUR_TIME_ENTITY
        )
        self._grid_fee_per_kwh = self._normalize_adjustment(
            settings.get(CONF_GRID_FEE_PER_KWH)
        )
        self._supplier_markup_per_kwh = self._normalize_adjustment(
            settings.get(CONF_SUPPLIER_MARKUP_PER_KWH)
        )
        self._energy_tax_per_kwh = self._normalize_adjustment(
            settings.get(CONF_ENERGY_TAX_PER_KWH)
        )
        self._scheduled_grid_tariff = _scheduled_grid_tariff(entry, grid_settings)
        self._good_price_threshold = self._normalize_adjustment(
            settings.get(CONF_GOOD_PRICE_THRESHOLD)
        )
        self._fixed_supplier_fee_monthly = self._normalize_adjustment(
            settings.get(CONF_FIXED_SUPPLIER_FEE_MONTHLY)
        )
        self._fixed_grid_fee_monthly = self._normalize_adjustment(
            settings.get(CONF_FIXED_GRID_FEE_MONTHLY)
        )

    @property
    def power_entity_id(self) -> str:
        """Return the normalized current-power source entity ID."""
        return self._power_entity_id

    @property
    def energy_source_is_lifetime_total(self) -> bool:
        """Return whether the configured energy source is a lifetime register."""
        return self._energy_source_type == ENERGY_SOURCE_LIFETIME

    @property
    def energy_entity_id(self) -> str | None:
        """Return the configured energy source entity ID."""
        return self._energy_entity_id

    @property
    def source_entity_ids(self) -> tuple[str, ...]:
        """Return all configured source entity IDs."""
        entity_ids = [self._power_entity_id]

        if self._price_entity_id is not None:
            entity_ids.append(self._price_entity_id)

        if self._energy_entity_id is not None:
            entity_ids.append(self._energy_entity_id)

        if self._accumulated_cost_today_entity_id is not None:
            entity_ids.append(self._accumulated_cost_today_entity_id)

        if self._current_l1_entity_id is not None:
            entity_ids.append(self._current_l1_entity_id)

        if self._current_l2_entity_id is not None:
            entity_ids.append(self._current_l2_entity_id)

        if self._current_l3_entity_id is not None:
            entity_ids.append(self._current_l3_entity_id)

        if self._voltage_l1_entity_id is not None:
            entity_ids.append(self._voltage_l1_entity_id)

        if self._voltage_l2_entity_id is not None:
            entity_ids.append(self._voltage_l2_entity_id)

        if self._voltage_l3_entity_id is not None:
            entity_ids.append(self._voltage_l3_entity_id)

        if self._monthly_peak_hour_consumption_entity_id is not None:
            entity_ids.append(self._monthly_peak_hour_consumption_entity_id)

        if self._monthly_peak_hour_time_entity_id is not None:
            entity_ids.append(self._monthly_peak_hour_time_entity_id)

        return tuple(dict.fromkeys([*entity_ids, *self.flow_sources.entity_ids]))

    def grid_fee_at(self, at: datetime) -> Decimal | None:
        """Return the configured grid fee at a timestamp."""
        period = self.grid_prices.period_at(at)
        if period is not None and period.terms is not None:
            return self.grid_prices.amount_at("transfer", at, None)
        if self._grid_fee_at is not None:
            return self._grid_fee_at(at)
        if self._scheduled_grid_tariff is not None:
            return self._scheduled_grid_tariff.fee_at(
                at.astimezone(self._local_timezone)
            )
        return self._grid_fee_per_kwh

    @property
    def manual_fixed_grid_fee(self) -> Decimal | None:
        return self._fixed_grid_fee_monthly

    def energy_tax_at(self, at: datetime) -> Decimal | None:
        return self.grid_prices.amount_at("tax", at, self._energy_tax_per_kwh)

    def fixed_grid_fee_at(self, at: datetime) -> Decimal | None:
        period = self.grid_prices.period_at(at)
        manual = period.manual_fixed if period else self._fixed_grid_fee_monthly
        return self.grid_prices.amount_at("fixed", at, manual)

    def _selected_grid_price_unavailable(
        self, context: CalculationContext, unit: str | None
    ) -> bool:
        if self.grid_prices.selected is None:
            return False
        if unit not in (None, "SEK/kWh"):
            return True
        metadata = context.pricing_metadata
        return metadata is not None and any(
            amount is None and not metadata.scope.includes(component)
            for component, amount in (
                (PriceComponent.VARIABLE_GRID_FEE, context.grid_fee_per_kwh),
                (PriceComponent.ENERGY_TAX, context.energy_tax_per_kwh),
            )
        )

    def set_grid_tariff_excluded_dates(self, excluded_dates: frozenset[date]) -> None:
        """Replace the calendar exclusions used by the scheduled grid tariff."""
        if self._scheduled_grid_tariff is not None:
            self._scheduled_grid_tariff = replace(
                self._scheduled_grid_tariff,
                excluded_dates=excluded_dates,
            )

    def grid_fee_change_times(
        self, start: datetime, end: datetime
    ) -> tuple[datetime, ...]:
        """Expose scheduled tariff boundaries for duration-weighted insights."""
        imported = self.grid_prices.boundaries(start, end)
        if (
            self.grid_prices.selected is not None
            or self._scheduled_grid_tariff is None
            or self._grid_fee_at is not None
        ):
            return imported
        return tuple(
            sorted(
                set(
                    imported
                    + self._scheduled_grid_tariff.change_boundaries(
                        start,
                        end,
                        self._local_timezone,
                    )
                )
            )
        )

    @callback
    def read(self) -> ProviderSnapshot:
        """Read and normalize configured sources with their resolved context."""
        current_energy, current_energy_unit = self._normalize_energy(
            self._hass.states.get(self._energy_entity_id)
            if self._energy_entity_id is not None
            else None
        )

        current_price, current_price_unit = self._normalize_price(
            self._hass.states.get(self._price_entity_id)
            if self._price_entity_id is not None
            else None
        )

        accumulated_cost_today, accumulated_cost_today_unit = self._normalize_cost(
            self._hass.states.get(self._accumulated_cost_today_entity_id)
            if self._accumulated_cost_today_entity_id is not None
            else None
        )
        current_l1 = self._normalize_current(
            self._hass.states.get(self._current_l1_entity_id)
            if self._current_l1_entity_id is not None
            else None
        )

        current_l2 = self._normalize_current(
            self._hass.states.get(self._current_l2_entity_id)
            if self._current_l2_entity_id is not None
            else None
        )

        current_l3 = self._normalize_current(
            self._hass.states.get(self._current_l3_entity_id)
            if self._current_l3_entity_id is not None
            else None
        )
        voltage_l1 = self._normalize_voltage(
            self._hass.states.get(self._voltage_l1_entity_id)
            if self._voltage_l1_entity_id is not None
            else None
        )
        voltage_l2 = self._normalize_voltage(
            self._hass.states.get(self._voltage_l2_entity_id)
            if self._voltage_l2_entity_id is not None
            else None
        )
        voltage_l3 = self._normalize_voltage(
            self._hass.states.get(self._voltage_l3_entity_id)
            if self._voltage_l3_entity_id is not None
            else None
        )
        (
            monthly_peak_hour_consumption,
            monthly_peak_hour_consumption_unit,
        ) = self._normalize_energy(
            self._hass.states.get(self._monthly_peak_hour_consumption_entity_id)
            if self._monthly_peak_hour_consumption_entity_id is not None
            else None
        )
        monthly_peak_hour_time = self._normalize_timestamp(
            self._hass.states.get(self._monthly_peak_hour_time_entity_id)
            if self._monthly_peak_hour_time_entity_id is not None
            else None
        )

        readings = SourceReadings(
            current_power=self._normalize_power(
                self._hass.states.get(self._power_entity_id)
            ),
            current_power_bidirectional=self._is_negative_power(
                self._hass.states.get(self._power_entity_id)
            ),
            current_price=current_price,
            current_price_unit=current_price_unit,
            import_energy_value=current_energy,
            import_energy_unit=current_energy_unit,
            energy_source_type=self._energy_source_type,
            external_cost_today=accumulated_cost_today,
            external_cost_today_unit=accumulated_cost_today_unit,
            current_l1=current_l1,
            current_l2=current_l2,
            current_l3=current_l3,
            voltage_l1=voltage_l1,
            voltage_l2=voltage_l2,
            voltage_l3=voltage_l3,
            monthly_peak_hour_consumption=monthly_peak_hour_consumption,
            monthly_peak_hour_consumption_unit=(monthly_peak_hour_consumption_unit),
            monthly_peak_hour_time=monthly_peak_hour_time,
        )
        at = dt_util.now()
        context = CalculationContext(
            pricing_metadata=self._pricing_metadata,
            fixed_supplier_fee_this_month=self._fixed_supplier_fee_monthly,
            fixed_grid_fee_this_month=self.fixed_grid_fee_at(at),
            grid_fee_per_kwh=self.grid_fee_at(at),
            supplier_markup_per_kwh=self._supplier_markup_per_kwh,
            energy_tax_per_kwh=self.energy_tax_at(at),
            good_price_threshold=self._good_price_threshold,
        )
        if self._selected_grid_price_unavailable(context, current_price_unit):
            # Do not publish a lower apparent price when required imported rates
            # expire, or add SEK fees to a base price in another currency.
            context = replace(
                context,
                pricing_metadata=None,
                grid_fee_per_kwh=None,
                energy_tax_per_kwh=None,
            )
        return ProviderSnapshot(readings=readings, context=context)

    @staticmethod
    def _parse_state(source_state: State | None) -> Decimal | None:
        """Parse a HA state into a Decimal, or return None if unavailable/invalid."""
        if source_state is None or source_state.state in {
            STATE_UNKNOWN,
            STATE_UNAVAILABLE,
            "",
        }:
            return None
        try:
            return Decimal(source_state.state)
        except InvalidOperation, ValueError:
            return None

    @staticmethod
    def _normalize_timestamp(source_state: State | None) -> datetime | None:
        """Normalize a timestamp source to a timezone-aware datetime."""
        if source_state is None or source_state.state in {
            STATE_UNKNOWN,
            STATE_UNAVAILABLE,
            "",
        }:
            return None

        timestamp = dt_util.parse_datetime(source_state.state)
        if timestamp is None or timestamp.tzinfo is None:
            return None

        return timestamp

    @staticmethod
    def _normalize_adjustment(value: object) -> Decimal | None:
        """Normalize an optional configured per-kWh adjustment."""
        if value is None:
            return None
        try:
            adjustment = Decimal(str(value))
        except InvalidOperation, ValueError:
            return None
        if not adjustment.is_finite() or adjustment < 0:
            return None
        return adjustment

    @staticmethod
    def _normalize_power(
        source_state: State | None,
    ) -> Decimal | None:
        """Normalize a source power state to watts."""
        source_value = ElectricityProEntityProvider._parse_state(source_state)
        if source_state is None or source_value is None:
            return None

        source_unit: object = source_state.attributes.get("unit_of_measurement")

        if source_unit == UnitOfPower.WATT:
            watts = source_value
        elif source_unit == UnitOfPower.KILO_WATT:
            watts = source_value * Decimal(1000)
        else:
            return None

        if not watts.is_finite():
            return None

        return watts

    @staticmethod
    def _is_negative_power(source_state: State | None) -> bool:
        """Identify a supported signed power measurement as net export."""
        source_value = ElectricityProEntityProvider._parse_state(source_state)
        if source_state is None or source_value is None or not source_value.is_finite():
            return False
        source_unit: object = source_state.attributes.get("unit_of_measurement")
        return (
            isinstance(source_unit, str)
            and source_unit in {UnitOfPower.WATT, UnitOfPower.KILO_WATT}
            and source_value < 0
        )

    @staticmethod
    def _normalize_price(
        source_state: State | None,
    ) -> tuple[Decimal | None, str | None]:
        """Normalize a source electricity price."""
        source_value = ElectricityProEntityProvider._parse_state(source_state)
        if source_state is None or source_value is None:
            return None, None

        source_unit: object = source_state.attributes.get("unit_of_measurement")

        if (
            not source_value.is_finite()
            or not isinstance(source_unit, str)
            or not source_unit.strip()
        ):
            return None, None

        return source_value, source_unit

    @staticmethod
    def _normalize_energy(
        source_state: State | None,
    ) -> tuple[Decimal | None, str | None]:
        """Normalize a source electricity energy value."""
        source_value = ElectricityProEntityProvider._parse_state(source_state)
        if source_state is None or source_value is None:
            return None, None

        source_unit: object = source_state.attributes.get("unit_of_measurement")

        if not isinstance(source_unit, str) or source_unit not in {
            UnitOfEnergy.WATT_HOUR,
            UnitOfEnergy.KILO_WATT_HOUR,
        }:
            return None, None

        if not source_value.is_finite() or source_value < 0:
            return None, None

        return source_value, source_unit

    @staticmethod
    def _normalize_cost(
        source_state: State | None,
    ) -> tuple[Decimal | None, str | None]:
        """Normalize an accumulated electricity cost."""
        source_value = ElectricityProEntityProvider._parse_state(source_state)
        if source_state is None or source_value is None:
            return None, None

        source_unit: object = source_state.attributes.get("unit_of_measurement")

        if (
            not source_value.is_finite()
            or source_value < 0
            or not isinstance(source_unit, str)
            or not source_unit.strip()
        ):
            return None, None

        return source_value, source_unit

    @staticmethod
    def _normalize_current(
        source_state: State | None,
    ) -> Decimal | None:
        """Normalize a source electrical current to amperes."""
        source_value = ElectricityProEntityProvider._parse_state(source_state)
        if source_state is None or source_value is None:
            return None

        source_unit: object = source_state.attributes.get("unit_of_measurement")

        if source_unit == "A":
            amperes = source_value
        elif source_unit == "mA":
            amperes = source_value / Decimal(1000)
        else:
            return None

        if not amperes.is_finite() or amperes < 0:
            return None

        return amperes

    @staticmethod
    def _normalize_voltage(
        source_state: State | None,
    ) -> Decimal | None:
        """Normalize a source electrical voltage to volts."""
        source_value = ElectricityProEntityProvider._parse_state(source_state)
        if source_state is None or source_value is None:
            return None

        source_unit: object = source_state.attributes.get("unit_of_measurement")

        if source_unit == "V":
            volts = source_value
        elif source_unit == "mV":
            volts = source_value / Decimal(1000)
        else:
            return None

        if not volts.is_finite() or volts < 0:
            return None

        return volts


def _scheduled_grid_tariff(
    entry: ConfigEntry, grid_settings: Mapping[str, Any] | None = None
) -> HighLowGridTariff | None:
    """Build an optional high/low grid tariff from entry settings."""
    values = {**resolve_settings(entry.data, entry.options), **(grid_settings or {})}
    low_fee = ElectricityProEntityProvider._normalize_adjustment(
        values.get(CONF_GRID_FEE_PER_KWH)
    )
    high_fee = ElectricityProEntityProvider._normalize_adjustment(
        values.get(CONF_GRID_FEE_HIGH_PER_KWH)
    )
    if low_fee is None or high_fee is None:
        return None

    try:
        return HighLowGridTariff(
            low_fee_per_kwh=low_fee,
            high_fee_per_kwh=high_fee,
            high_start_time=time.fromisoformat(
                str(values.get(CONF_GRID_FEE_HIGH_START, "06:00"))
            ),
            high_end_time=time.fromisoformat(
                str(values.get(CONF_GRID_FEE_HIGH_END, "22:00"))
            ),
            high_season_start=_parse_month_day(
                values.get(CONF_GRID_FEE_HIGH_SEASON_START, "11-01")
            ),
            high_season_end=_parse_month_day(
                values.get(CONF_GRID_FEE_HIGH_SEASON_END, "03-31")
            ),
        )
    except TypeError, ValueError:
        return None


def _parse_month_day(value: object) -> tuple[int, int]:
    """Parse an MM-DD recurring date."""
    month, day = str(value).split("-", maxsplit=1)
    return int(month), int(day)
