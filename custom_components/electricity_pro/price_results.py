"""Pure selection of achieved prices from final daily cost and energy results."""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

from .calculations import calculate_consumption_weighted_average_price
from .data import CalculationContext, IntegrationResults


def with_consumption_weighted_average_price(
    results: IntegrationResults, context: CalculationContext
) -> IntegrationResults:
    """Select the existing local/external average after daily result updates."""
    average: Decimal | None = None
    if results.local_cost_estimate:
        if (
            results.local_priced_energy_today
            and results.local_effective_cost_today is not None
        ):
            average = (
                results.local_effective_cost_today / results.local_priced_energy_today
            )
    elif results.energy_today_period_complete:
        average = calculate_consumption_weighted_average_price(
            results.accumulated_cost_today,
            results.current_energy,
            results.current_energy_unit,
            context.grid_fee_per_kwh,
            context.energy_tax_per_kwh,
        )
    return replace(results, consumption_weighted_average_price_today=average)
