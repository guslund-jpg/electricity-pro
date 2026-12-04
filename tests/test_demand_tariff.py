"""Tariff peaks, exact arithmetic and the explicit fixed-normal-time calendar."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
import json

import pytest

from custom_components.electricity_pro.demand_tariff import (
    DemandScope,
    DemandTariffPeriod,
    calculate_demand,
    demand_settings,
    input_month,
    price_for_month,
    tariff_month,
    tariff_periods,
    updated_tariff_periods,
)
from custom_components.electricity_pro.hourly_import import HourlyImportBlock
from custom_components.electricity_pro.hourly_import_history import ImportBlockRecord

MONTH = date(2026, 12, 1)
NOW = datetime(2026, 12, 5, tzinfo=UTC)
SCOPE = DemandScope("sensor.import", 2)
PRICE = DemandTariffPeriod(MONTH, Decimal(49), True, Decimal(25))


def hour(day, power, *, at=10, source="sensor.import", epoch=2, start=None):
    start = start or datetime(2026, 12, day, at, tzinfo=UTC)
    return ImportBlockRecord(
        HourlyImportBlock(
            source,
            epoch,
            start,
            start + timedelta(hours=1),
            Decimal(str(power)),
            False,
            False,
        ),
        "ha_receipt",
    )


def three_days():
    return [hour(1, 8), hour(1, "7.5", at=11), hour(2, 7), hour(3, 6)]


def test_example_selects_one_hour_per_day_then_three_highest_days():
    result = calculate_demand(three_days(), SCOPE, [PRICE], NOW)
    assert [row.block.mean_kw for row in result.peaks] == [8, 7, 6]
    assert result.mean_kw == 7
    assert result.gross_amount == 343
    assert result.displayed_amount == "343.00"
    assert result.status == "partial"
    assert result.known_hours == 4
    assert result.expected_hours == 97
    assert result.interpolated_hours == 0


def test_equal_peaks_keep_earliest_hour_and_day_regardless_of_input_order():
    rows = [hour(4, 8), hour(1, 8, at=11), hour(3, 8), hour(1, 8), hour(2, 8)]
    result = calculate_demand(rows, SCOPE, [PRICE], NOW)
    assert [row.block.start for row in result.peaks] == [
        hour(day, 8).block.start for day in (1, 2, 3)
    ]


def test_precision_is_not_rounded_before_selection_or_mean():
    rows = [
        hour(1, "6.0001"),
        hour(1, "6.0002", at=11),
        hour(2, "6.0001"),
        hour(3, "6.0001"),
    ]
    result = calculate_demand(
        rows, SCOPE, [replace(PRICE, price_per_kw=Decimal("1"))], NOW
    )
    assert result.peaks[0].block.mean_kw == Decimal("6.0002")
    assert result.mean_kw > Decimal("6.0001")
    assert result.displayed_amount == "6.00"


@pytest.mark.parametrize(
    ("included", "price", "vat", "amount"),
    [
        (True, "49", "25", "343"),
        (False, "39.2", "25", "343"),
        (False, "49", "0", "343"),
        (True, "0", "25", "0"),
    ],
)
def test_vat_is_applied_once_and_known_zero_price_is_valid(
    included, price, vat, amount
):
    period = DemandTariffPeriod(MONTH, Decimal(price), included, Decimal(vat))
    result = calculate_demand(three_days(), SCOPE, [period], NOW)
    assert result.gross_amount == Decimal(amount)


@pytest.mark.parametrize(("price", "expected"), [("0.005", "0.00"), ("0.015", "0.02")])
def test_final_amount_uses_existing_half_even_currency_rounding(price, expected):
    result = calculate_demand(
        [hour(d, 1) for d in (1, 2, 3)],
        SCOPE,
        [replace(PRICE, price_per_kw=Decimal(price))],
        NOW,
    )
    assert result.displayed_amount == expected


@pytest.mark.parametrize("days", [0, 1, 2])
def test_fewer_than_three_days_never_zero_fills_missing_peaks(days):
    result = calculate_demand(
        [hour(d, 8) for d in range(1, days + 1)], SCOPE, [PRICE], NOW
    )
    assert len(result.peaks) == days
    assert result.status == "insufficient_days"
    assert result.mean_kw is None and result.gross_amount is None
    assert result.displayed_amount is None


def test_three_known_zero_days_give_numeric_zero_despite_other_gaps():
    result = calculate_demand([hour(d, 0) for d in (1, 2, 3)], SCOPE, [PRICE], NOW)
    assert result.mean_kw == 0 and result.displayed_amount == "0.00"
    assert result.status == "partial"


def test_old_source_epochs_and_open_or_future_hours_are_excluded():
    rows = [
        *three_days(),
        hour(4, 999, source="sensor.other"),
        hour(4, 999, epoch=1),
        hour(5, 999, at=0),
        hour(5, 999, at=1),
    ]
    result = calculate_demand(rows, SCOPE, [PRICE], NOW + timedelta(minutes=30))
    assert result.gross_amount == 343
    assert result.known_hours == 4


def test_replays_are_idempotent_and_conflicts_are_rejected():
    rows = three_days()
    result = calculate_demand([*rows, rows[0]], SCOPE, [PRICE], NOW)
    assert result.known_hours == 4 and result.gross_amount == 343
    with pytest.raises(ValueError, match="Conflicting"):
        calculate_demand([*rows, hour(1, 9)], SCOPE, [PRICE], NOW)


def test_complete_elapsed_hours_still_produce_an_estimate_not_a_final_bill():
    start = datetime(2026, 11, 30, 23, tzinfo=UTC)
    now = start + timedelta(hours=72, minutes=30)
    rows = [hour(1, 0, start=start + timedelta(hours=n)) for n in range(72)]
    rows[2] = replace(rows[2], block=replace(rows[2].block, start_interpolated=True))
    result = calculate_demand(rows, SCOPE, [PRICE], now)
    assert result.status == "covered_so_far"
    assert result.known_hours == result.expected_hours == 72
    assert result.interpolated_hours == 1
    assert result.gross_amount == 0


@pytest.mark.parametrize(
    "day", [datetime(2026, 3, 29, tzinfo=UTC), datetime(2026, 10, 25, tzinfo=UTC)]
)
def test_dst_dates_still_have_distinct_24_hour_normal_time_tariff_days(day):
    start = day - timedelta(hours=1)
    rows = [hour(1, n, start=start + timedelta(hours=n)) for n in range(48)]
    period = replace(PRICE, valid_from=day.date().replace(day=1))
    result = calculate_demand(rows, SCOPE, [period], start + timedelta(hours=48))
    assert [row.block.mean_kw for row in result.peaks] == [47, 23]
    assert len(result.peaks) == 2


def test_summer_month_clock_is_an_explicit_profile_rule_pending_operator_comparison():
    # 00:00 summer local time is still 23:00 on the preceding normal-time day.
    old_hour = hour(1, 999, start=datetime(2026, 5, 31, 22, tzinfo=UTC))
    new_hour = hour(1, 8, start=datetime(2026, 5, 31, 23, tzinfo=UTC))
    result = calculate_demand(
        [old_hour, new_hour],
        SCOPE,
        [replace(PRICE, valid_from=date(2026, 6, 1))],
        datetime(2026, 6, 2, tzinfo=UTC),
    )
    assert result.month == date(2026, 6, 1)
    assert result.peaks == (new_hour,)


def test_year_boundary_uses_new_price_and_keeps_old_month_unchanged():
    following = replace(PRICE, valid_from=date(2027, 1, 1), price_per_kw=Decimal(53))
    periods = [PRICE, following]
    assert calculate_demand(three_days(), SCOPE, periods, NOW).gross_amount == 343
    rows = [
        hour(d, power, start=datetime(2027, 1, d, 10, tzinfo=UTC))
        for d, power in [(1, 8), (2, 7), (3, 6)]
    ]
    assert (
        calculate_demand(
            rows, SCOPE, periods, datetime(2027, 1, 4, tzinfo=UTC)
        ).gross_amount
        == 371
    )
    assert tariff_month(datetime(2026, 12, 31, 23, tzinfo=UTC)) == date(2027, 1, 1)
    assert tariff_month(datetime(2026, 12, 31, 22, 59, tzinfo=UTC)) == MONTH


def test_future_price_is_not_applied_to_the_current_month():
    result = calculate_demand(
        three_days(), SCOPE, [replace(PRICE, valid_from=date(2027, 1, 1))], NOW
    )
    assert result.status == "no_price"
    assert result.mean_kw == 7 and result.gross_amount is None
    assert price_for_month([], MONTH) is None


def test_tariff_period_roundtrip_preserves_scope_vat_and_price_history():
    values = {
        "demand_tariff_scope": SCOPE.as_dict(),
        "demand_tariff_periods": [PRICE.as_dict()],
    }
    scope, periods = demand_settings(json.loads(json.dumps(values)))
    assert scope == SCOPE and periods == (PRICE,)
    assert input_month("2026-12") == MONTH


def test_price_edit_is_current_or_future_only_and_identical_saves_are_idempotent():
    old = replace(PRICE, valid_from=date(2026, 11, 1))
    periods = (old, PRICE)
    assert updated_tariff_periods(periods, old, NOW) == periods
    with pytest.raises(ValueError, match="Closed"):
        updated_tariff_periods(periods, replace(old, price_per_kw=Decimal(1)), NOW)
    with pytest.raises(ValueError, match="Closed"):
        updated_tariff_periods(periods, replace(old, valid_from=date(2026, 10, 1)), NOW)
    edited = replace(PRICE, price_per_kw=Decimal(50))
    future = replace(PRICE, valid_from=date(2027, 1, 1), price_per_kw=Decimal(53))
    assert updated_tariff_periods(periods, edited, NOW) == (old, edited)
    assert updated_tariff_periods(periods, future, NOW) == (old, PRICE, future)


@pytest.mark.parametrize(
    "mutation",
    [
        "negative",
        "nan",
        "infinity",
        "day",
        "vat",
        "vat_negative",
        "vat_nan",
        "included",
    ],
)
def test_invalid_tariff_periods_are_rejected(mutation):
    changes = {
        "negative": {"price_per_kw": Decimal(-1)},
        "nan": {"price_per_kw": Decimal("NaN")},
        "infinity": {"price_per_kw": Decimal("Infinity")},
        "day": {"valid_from": date(2026, 12, 2)},
        "vat": {"vat_rate": Decimal(101)},
        "vat_negative": {"vat_rate": Decimal(-1)},
        "vat_nan": {"vat_rate": Decimal("NaN")},
        "included": {"vat_included": 1},
    }
    with pytest.raises(ValueError):
        replace(PRICE, **changes[mutation])


@pytest.mark.parametrize("value", ["", "2026-13", "2026-1", "2026-12-01", "abc"])
def test_invalid_month_input_is_rejected(value):
    with pytest.raises(ValueError):
        input_month(value)


@pytest.mark.parametrize(
    "value",
    [
        None,
        {},
        [PRICE.as_dict(), PRICE.as_dict()],
        [replace(PRICE, valid_from=date(2027, 1, 1)).as_dict(), PRICE.as_dict()],
    ],
)
def test_invalid_period_history_is_not_silently_sorted_or_dropped(value):
    with pytest.raises((ValueError, KeyError, TypeError)):
        tariff_periods(value)


@pytest.mark.parametrize("epoch", [-1, True, "2"])
def test_invalid_source_scope_never_matches_valid_hours(epoch):
    with pytest.raises(ValueError):
        DemandScope.from_dict({"source": "sensor.import", "meter_epoch": epoch})


@pytest.mark.parametrize("kind", ["naive", "duration", "alignment", "negative", "nan"])
def test_malformed_hours_cannot_create_a_monetary_estimate(kind):
    row = hour(1, 8)
    block = row.block
    replacements = {
        "naive": {"start": block.start.replace(tzinfo=None)},
        "duration": {"end": block.end + timedelta(hours=1)},
        "alignment": {"start": block.start + timedelta(minutes=1)},
        "negative": {"imported_kwh": Decimal(-1)},
        "nan": {"imported_kwh": Decimal("NaN")},
    }
    with pytest.raises(ValueError):
        calculate_demand(
            [replace(row, block=replace(block, **replacements[kind]))],
            SCOPE,
            [PRICE],
            NOW,
        )


def test_naive_now_and_implicit_vat_are_rejected():
    with pytest.raises(ValueError):
        tariff_month(NOW.replace(tzinfo=None))
    with pytest.raises(ValueError):
        DemandTariffPeriod.from_dict({**PRICE.as_dict(), "vat_included": 1})
    with pytest.raises(ValueError):
        DemandScope("", 0)
