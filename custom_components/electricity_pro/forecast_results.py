"""Pure composition and immutable ownership of derived forecast results."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from .adaptive_price import AdaptiveForecastPrice, AdaptivePriceScope
from .calculations import calculate_declared_effective_price, effective_price_metadata
from .data import CalculationContext
from .forecast import ForecastInterval
from .forecast_insights import (
    ForecastDirectionInsight,
    ForecastWindowInsight,
    GridFeeAt,
    NextInexpensive1hWindowInsight,
    find_cheapest_continuous_window,
    find_next_inexpensive_1h_window,
    find_price_direction,
)


@dataclass(frozen=True, slots=True)
class ForecastResults:
    """Keep selected windows, trend and adaptive prices from one recalculation."""

    cheapest_1h_window: ForecastWindowInsight | None = None
    cheapest_2h_window: ForecastWindowInsight | None = None
    cheapest_3h_window: ForecastWindowInsight | None = None
    next_inexpensive_1h_window: NextInexpensive1hWindowInsight | None = None
    prices_are_comparable: bool = False
    adaptive_prices: tuple[AdaptiveForecastPrice, ...] = ()
    price_direction: ForecastDirectionInsight | None = None


def calculate_forecast_results(
    intervals: list[ForecastInterval],
    *,
    now: datetime,
    context: CalculationContext,
    live_scope: AdaptivePriceScope | None,
    tariff_signature: str,
    grid_fee_at: GridFeeAt,
    grid_fee_change_times: Callable[[datetime, datetime], tuple[datetime, ...]],
    energy_tax_at: GridFeeAt | None = None,
) -> ForecastResults:
    """Compose existing calculations without reading HA, clocks or stored data."""

    def window(duration_minutes: int) -> ForecastWindowInsight | None:
        return find_cheapest_continuous_window(
            intervals,
            now=now,
            duration_minutes=duration_minutes,
            grid_fee_per_kwh=context.grid_fee_per_kwh,
            grid_fee_at=grid_fee_at,
            energy_tax_per_kwh=context.energy_tax_per_kwh,
            energy_tax_at=energy_tax_at,
            supplier_markup_per_kwh=context.supplier_markup_per_kwh,
        )

    cheapest_1h = window(60)
    cheapest_2h = window(120)
    cheapest_3h = window(180)
    threshold = context.good_price_threshold
    forecast_metadata = intervals[0].pricing_metadata if intervals else None
    forecast_grid_fee = (
        grid_fee_at(intervals[0].start) if intervals else context.grid_fee_per_kwh
    )
    effective_forecast_metadata = (
        effective_price_metadata(
            forecast_metadata,
            forecast_grid_fee,
            energy_tax_at(intervals[0].start)
            if energy_tax_at and intervals
            else context.energy_tax_per_kwh,
            context.supplier_markup_per_kwh,
        )
        if forecast_metadata is not None
        else None
    )
    forecast_scope = (
        AdaptivePriceScope.from_metadata(
            currency=intervals[0].currency,
            unit=f"{intervals[0].currency}/kWh",
            metadata=effective_forecast_metadata,
            tariff_signature=tariff_signature,
        )
        if effective_forecast_metadata is not None and intervals
        else None
    )
    comparable = bool(
        forecast_scope is not None
        and forecast_scope.is_comparable
        and live_scope is not None
        and forecast_scope == live_scope
    )
    adaptive_prices = (
        tuple(
            AdaptiveForecastPrice(
                start=interval.start,
                end=interval.end,
                effective_price=price,
                scope=forecast_scope,
            )
            for interval in intervals
            if (
                price := calculate_declared_effective_price(
                    interval.market_price,
                    interval.pricing_metadata,
                    grid_fee_at(interval.start),
                    energy_tax_at(interval.start)
                    if energy_tax_at
                    else context.energy_tax_per_kwh,
                    context.supplier_markup_per_kwh,
                )
            )
            is not None
        )
        if comparable and forecast_scope is not None
        else ()
    )
    next_inexpensive = (
        find_next_inexpensive_1h_window(
            intervals,
            now=now,
            threshold=threshold,
            grid_fee_per_kwh=context.grid_fee_per_kwh,
            grid_fee_at=grid_fee_at,
            energy_tax_per_kwh=context.energy_tax_per_kwh,
            energy_tax_at=energy_tax_at,
            supplier_markup_per_kwh=context.supplier_markup_per_kwh,
            price_is_comparable=comparable,
        )
        if threshold is not None
        else None
    )
    direction = find_price_direction(
        intervals,
        now=now,
        grid_fee_per_kwh=context.grid_fee_per_kwh,
        grid_fee_at=grid_fee_at,
        energy_tax_per_kwh=context.energy_tax_per_kwh,
        energy_tax_at=energy_tax_at,
        supplier_markup_per_kwh=context.supplier_markup_per_kwh,
        grid_fee_change_times=grid_fee_change_times(
            now, now.astimezone(UTC) + timedelta(hours=2)
        ),
    )
    return ForecastResults(
        cheapest_1h_window=cheapest_1h,
        cheapest_2h_window=cheapest_2h,
        cheapest_3h_window=cheapest_3h,
        next_inexpensive_1h_window=next_inexpensive,
        prices_are_comparable=comparable,
        adaptive_prices=adaptive_prices,
        price_direction=direction,
    )
