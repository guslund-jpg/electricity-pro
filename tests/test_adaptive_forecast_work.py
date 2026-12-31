"""The forecast comparison must stay cheap without changing a decision (#613)."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from random import Random
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest

from custom_components.electricity_pro import adaptive_price
from custom_components.electricity_pro.adaptive_price import (
    AdaptiveForecastPrice,
    ForecastComparisonStatus,
    HistoricalPriceObservation,
    evaluate_adaptive_forecast,
    evaluate_adaptive_good_price,
)
from tests.test_adaptive_price import _SCOPE

ZONE = ZoneInfo("Europe/Stockholm")
LOOK_AHEAD = timedelta(hours=6)


def scenario(now, seed):
    """Build four weeks of hourly prices and a day of quarter-hour forecasts."""
    random = Random(seed)
    levels = [random.uniform(0, 2) for _ in range(24)]

    def price(instant):
        level = levels[instant.astimezone(ZONE).hour]
        return Decimal(str(round(level + random.uniform(-0.4, 0.4), 2)))

    hour = now.astimezone(UTC).replace(minute=0, second=0)
    observations = tuple(
        HistoricalPriceObservation(
            start=start.astimezone(ZONE),
            end=(start + timedelta(hours=1)).astimezone(ZONE),
            effective_price=price(start),
            covered_duration=timedelta(minutes=random.choice((60, 60, 54, 50))),
            scope=_SCOPE,
        )
        for start in (hour - timedelta(hours=age) for age in range(28 * 24, 0, -1))
    )
    forecasts = tuple(
        AdaptiveForecastPrice(
            start, start + timedelta(minutes=15), price(start), _SCOPE
        )
        for start in (hour + timedelta(minutes=15 * step) for step in range(96))
    )
    return observations, forecasts


def first_better_forecast(forecasts, now, current_price, material, options):
    """Apply the documented rule directly: evaluate every forecast on its own."""
    for forecast in forecasts:
        if not now <= forecast.start < now + LOOK_AHEAD:
            continue
        future = evaluate_adaptive_good_price(
            current_price=forecast.effective_price,
            evaluation_time=forecast.start.astimezone(ZONE),
            **options,
        )
        if future.is_good and current_price - forecast.effective_price >= material:
            return forecast
    return None


@pytest.mark.parametrize(
    "now",
    [
        datetime(2026, 12, 27, 14, 7, tzinfo=ZONE),
        datetime(2026, 12, 25, 21, 0, tzinfo=ZONE),  # Friday into Saturday
        datetime(2026, 3, 28, 22, 40, tzinfo=ZONE),  # Spring clock change
        datetime(2026, 10, 24, 23, 20, tzinfo=ZONE),  # Autumn clock change
    ],
)
@pytest.mark.parametrize("ceiling", [None, Decimal("0.8")])
def test_shared_cohorts_match_evaluating_every_forecast(now, ceiling):
    """Reuse of history must select exactly the same better interval."""
    statuses = set()
    for seed in range(12):
        observations, forecasts = scenario(now, seed)
        options = {
            "current_scope": _SCOPE,
            "observations": observations,
            "target_percentile": Decimal("0.5"),
            "absolute_ceiling": ceiling,
        }
        reference = evaluate_adaptive_good_price(
            current_price=Decimal(-9), evaluation_time=now, **options
        )
        current_price = min(reference.threshold, ceiling or reference.threshold)
        current = evaluate_adaptive_good_price(
            current_price=current_price, evaluation_time=now, **options
        )
        assert current.is_good is True

        result = evaluate_adaptive_forecast(
            current_result=current,
            current_price=current_price,
            forecast_prices=forecasts,
            evaluation_time=now,
            **options,
        )

        material = result.reference_range * Decimal("0.10")
        expected = first_better_forecast(
            forecasts, now, current_price, material, options
        )
        assert result.interval == expected
        assert result.suppress is (expected is not None)
        statuses.add(result.status)
    assert ForecastComparisonStatus.SUPPRESSED in statuses


def test_history_is_scanned_once_per_local_date():
    """A frequent meter must not rescan four weeks for every quarter-hour."""
    now = datetime(2026, 12, 27, 21, 0, tzinfo=ZONE)
    observations, _ = scenario(now, 1)
    options = {"current_scope": _SCOPE, "observations": observations}
    current_price = Decimal(9)
    current = evaluate_adaptive_good_price(
        current_price=current_price,
        evaluation_time=now,
        target_percentile=Decimal("0.25"),
        **options,
    )
    # Cheaper than now, but above every threshold: the most expensive case.
    forecasts = tuple(
        AdaptiveForecastPrice(start, start + timedelta(minutes=15), Decimal(5), _SCOPE)
        for start in (now + timedelta(minutes=15 * step) for step in range(24))
    )
    with (
        patch.object(
            adaptive_price,
            "_eligible_observations",
            wraps=adaptive_price._eligible_observations,
        ) as scans,
        patch.object(
            adaptive_price, "_select_cohort", wraps=adaptive_price._select_cohort
        ) as cohorts,
    ):
        result = evaluate_adaptive_forecast(
            current_result=_as_good(current),
            current_price=current_price,
            forecast_prices=forecasts,
            evaluation_time=now,
            **options,
        )

    assert result.status is ForecastComparisonStatus.NO_MATERIALLY_BETTER_PRICE
    assert scans.call_count == 2  # Today and tomorrow
    assert cohorts.call_count == 6  # One per local hour


def _as_good(result):
    """Keep the comparison reachable for a deliberately high current price."""
    return replace(result, is_good=True)
