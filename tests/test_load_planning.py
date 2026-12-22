"""Cheapest continuous period before a deadline, independent of HA state."""

import random
from dataclasses import replace
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from custom_components.electricity_pro.forecast import (
    ForecastInterval,
    NORDPOOL_MARKET_PRICE_METADATA,
)
from custom_components.electricity_pro.grid_tariff import HighLowGridTariff
from custom_components.electricity_pro.load_planning import (
    LoadPlan,
    LoadPlanStatus,
    plan_flexible_load,
)
from custom_components.electricity_pro.pricing import (
    PriceComponent,
    PriceComponentScope,
    VatTreatment,
)

NOW = datetime(2026, 12, 22, 16, tzinfo=UTC)
HOUR = timedelta(hours=1)
QUARTER = timedelta(minutes=15)
STOCKHOLM = ZoneInfo("Europe/Stockholm")
METADATA = replace(NORDPOOL_MARKET_PRICE_METADATA, vat_rate=Decimal(0))


def prices(*values, start=NOW, step=HOUR):
    """Build a gap-free VAT-resolved series."""
    return [
        ForecastInterval(
            start=start + step * index,
            end=start + step * (index + 1),
            market_price=Decimal(str(value)),
            currency="SEK",
            area="SE3",
            pricing_metadata=METADATA,
        )
        for index, value in enumerate(values)
    ]


def plan(series, hours, *, until, now=NOW, **kwargs):
    """Plan a load; `until` counts hours from NOW."""
    return plan_flexible_load(
        series,
        now=now,
        duration=HOUR * hours,
        deadline=NOW + HOUR * until,
        **kwargs,
    )


def test_selects_the_cheapest_period_before_the_deadline():
    """The documented example: four hours between 17:00 and 07:00."""
    series = prices(
        2.1, 2.6, 2.4, 1.9, 1.5, 1.2, 1.0, 0.8, 0.6, 0.55, 0.5, 0.6, 0.9, 1.6
    )
    result = plan(series, 4, until=14)
    assert result == LoadPlan(
        LoadPlanStatus.PLANNED,
        latest_start=NOW + HOUR * 10,
        start=NOW + HOUR * 8,
        end=NOW + HOUR * 12,
        average_scheduling_price=Decimal("0.5625"),
        latest_start_average_price=Decimal("0.9"),
        prices_until=NOW + HOUR * 14,
        currency="SEK",
        area="SE3",
        pricing_metadata=replace(
            METADATA,
            scope=replace(METADATA.scope, vat=VatTreatment.INCLUDED),
            vat_rate=None,
        ),
    )


def test_cheaper_hours_after_the_deadline_are_ignored():
    result = plan(prices(3, 2, 0, 0), 1, until=2)
    assert result.start == NOW + HOUR


def test_source_order_does_not_matter():
    series = prices(3, 1, 2)
    assert plan(series[::-1], 1, until=3) == plan(series, 1, until=3)


def test_equal_periods_choose_the_earliest_start():
    """Sub-cent sums must not create a false preference."""
    series = prices(*(["0.333333"] * 6))
    assert plan(series, 1, until=6).start == NOW


def test_negative_prices_are_valid():
    result = plan(prices("-0.1", "-0.5", 0), 1, until=3)
    assert result.start == NOW + HOUR
    assert result.average_scheduling_price == Decimal("-0.5")


def test_period_can_start_inside_an_hourly_price():
    result = plan(prices(3, 1, 2), 1.25, until=3)
    assert result.start == NOW + HOUR
    assert result.end == NOW + HOUR * 2.25
    assert result.average_scheduling_price == Decimal("1.2")


def test_earliest_start_limits_the_choice():
    result = plan(prices(0, 3, 2, 1), 1, until=3, earliest_start=NOW + HOUR)
    assert result.start == NOW + HOUR * 2


def test_past_earliest_start_does_not_plan_in_the_past():
    result = plan(prices(1, 1), 1, until=2, earliest_start=NOW - HOUR)
    assert result.start == NOW


def test_request_rounds_inward_to_quarter_hours():
    """A plan never starts before now or ends after the requested deadline."""
    now = NOW + timedelta(minutes=1)
    deadline = NOW + timedelta(hours=2, minutes=14, seconds=59)
    result = plan_flexible_load(
        prices(1, 1, 1), now=now, duration=HOUR, deadline=deadline
    )
    assert result.start == NOW + QUARTER
    assert result.latest_start == NOW + HOUR


def test_exact_fit_and_one_quarter_too_short():
    series = prices(1, 2)
    exact = plan(series, 2, until=2)
    assert exact.start == exact.latest_start == NOW
    late = plan(series, 2, until=2, now=NOW + timedelta(seconds=1))
    assert late == LoadPlan(LoadPlanStatus.NOT_ENOUGH_TIME, latest_start=NOW)


def test_no_prices_still_gives_the_latest_start():
    assert plan([], 1, until=4) == LoadPlan(
        LoadPlanStatus.WAITING_FOR_PRICES, latest_start=NOW + HOUR * 3
    )


def test_prices_short_of_the_deadline_give_no_recommendation():
    result = plan(prices(0, 1), 1, until=4)
    assert result.status is LoadPlanStatus.WAITING_FOR_PRICES
    assert result.latest_start == NOW + HOUR * 3
    assert result.prices_until == NOW + HOUR * 2
    assert result.start is result.end is result.average_scheduling_price is None
    assert result.latest_start_average_price is None
    assert (result.currency, result.area) == ("SEK", "SE3")


def test_late_first_price_does_not_claim_known_prices():
    result = plan(prices(1, 1, 1, start=NOW + HOUR), 1, until=4)
    assert result.status is LoadPlanStatus.WAITING_FOR_PRICES
    assert result.prices_until is None


@pytest.mark.parametrize("fault", ["gap", "overlap", "area", "currency", "vat"])
def test_unusable_prices_give_no_recommendation(fault):
    series = prices(1, 1, 0, 1)
    if fault == "gap":
        del series[2]
    elif fault == "overlap":
        series[2] = replace(series[2], start=series[2].start - QUARTER)
    elif fault == "vat":
        unknown = PriceComponentScope(METADATA.scope.included, vat=VatTreatment.UNKNOWN)
        series[2] = replace(
            series[2], pricing_metadata=replace(METADATA, scope=unknown)
        )
    else:
        series[2] = replace(series[2], **{fault: "other"})
    result = plan(series, 1, until=4)
    assert result.status is LoadPlanStatus.WAITING_FOR_PRICES
    assert result.start is None
    assert result.prices_until == NOW + HOUR * 2


def test_partly_known_grid_fee_gives_no_recommendation():
    """An hour without its fee must not look cheap."""
    result = plan(
        prices(1, 1, 1),
        1,
        until=3,
        grid_fee_at=lambda at: Decimal(1) if at < NOW + HOUR * 2 else None,
    )
    assert result.status is LoadPlanStatus.WAITING_FOR_PRICES


def test_fees_tax_and_markup_are_included_and_labelled():
    result = plan(
        prices(1, 1),
        1,
        until=2,
        grid_fee_per_kwh=Decimal("0.2"),
        energy_tax_at=lambda at: Decimal("0.5") if at < NOW + HOUR else Decimal("0.4"),
        supplier_markup_per_kwh=Decimal("0.1"),
    )
    assert result.start == NOW + HOUR
    assert result.average_scheduling_price == Decimal("1.7")
    assert result.pricing_metadata.scope.included == {
        PriceComponent.MARKET_ENERGY,
        PriceComponent.VARIABLE_GRID_FEE,
        PriceComponent.ENERGY_TAX,
        PriceComponent.SUPPLIER_MARKUP,
    }


def test_tariff_change_inside_a_quarter_is_weighted_by_time():
    """A high fee until 18:10 local time affects two thirds of 18:00-18:15."""
    tariff = HighLowGridTariff(
        low_fee_per_kwh=Decimal(0),
        high_fee_per_kwh=Decimal(3),
        high_start_time=time(6),
        high_end_time=time(18, 10),
        high_season_start=(1, 1),
        high_season_end=(12, 31),
        high_weekdays=frozenset(range(7)),
    )
    result = plan(
        prices(1, 1),
        0.25,
        until=1.25,
        earliest_start=NOW + HOUR,
        grid_fee_at=lambda at: tariff.fee_at(at.astimezone(STOCKHOLM)),
        grid_fee_change_times=lambda a, b: tariff.change_boundaries(a, b, STOCKHOLM),
    )
    assert result.average_scheduling_price == 3


@pytest.mark.parametrize(
    ("day", "hours"),
    [(datetime(2026, 3, 29), 23), (datetime(2026, 10, 25), 25)],
)
def test_daylight_saving_days_use_elapsed_time(day, hours):
    """The deadline is local midnight; the duration is elapsed hours."""
    start = day.replace(tzinfo=STOCKHOLM)
    deadline = (day + timedelta(days=1)).replace(tzinfo=STOCKHOLM)
    series = prices(*([2, 2, 1, 1] + [2] * (hours - 4)), start=start.astimezone(UTC))
    result = plan_flexible_load(series, now=start, duration=HOUR * 2, deadline=deadline)
    assert result.status is LoadPlanStatus.PLANNED
    assert result.start == start.astimezone(UTC) + HOUR * 2
    assert result.end - result.start == HOUR * 2
    assert result.latest_start == start.astimezone(UTC) + HOUR * (hours - 2)


def test_agrees_with_an_exhaustive_search():
    rng = random.Random(17)
    for _ in range(200):
        count = rng.randint(1, 40)
        length = rng.randint(1, count)
        values = [Decimal(rng.randint(-5, 9)) / 10 for _ in range(count)]
        expected = min(
            (sum(values[i : i + length]), i) for i in range(count - length + 1)
        )
        result = plan(prices(*values, step=QUARTER), length / 4, until=count / 4)
        assert result.start == NOW + QUARTER * expected[1]
        assert result.average_scheduling_price == expected[0] / length


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"now": NOW.replace(tzinfo=None)}, "timezone-aware"),
        ({"deadline": NOW.replace(tzinfo=None)}, "timezone-aware"),
        ({"earliest_start": NOW.replace(tzinfo=None)}, "timezone-aware"),
        ({"duration": timedelta(0)}, "duration"),
        ({"duration": timedelta(minutes=20)}, "duration"),
        ({"duration": timedelta(hours=24, minutes=15)}, "duration"),
        ({"deadline": NOW}, "deadline"),
        ({"earliest_start": NOW + HOUR * 2}, "earliest start"),
    ],
)
def test_invalid_requests_are_rejected(change, message):
    request = {"now": NOW, "duration": HOUR, "deadline": NOW + HOUR * 2, **change}
    with pytest.raises(ValueError, match=message):
        plan_flexible_load(prices(1, 1), **request)
