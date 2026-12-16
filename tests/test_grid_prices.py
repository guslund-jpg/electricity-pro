"""Selection boundaries, exact fixed-fee accrual and defensive checkpoints."""

from copy import deepcopy
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D
from zoneinfo import ZoneInfo

import pytest

from custom_components.electricity_pro.grid_prices import GridPrices, GridPeriod
from tests.saved_grid_helpers import saved_terms as terms

ZONE = ZoneInfo("Europe/Stockholm")


def local(day, hour=0, month=12, year=2026):
    return datetime(year, month, day, hour, tzinfo=ZONE)


def tariff(fixed="620", end=date(2027, 1, 1), **kwargs):
    source = terms()
    return replace(
        source,
        fetched_at=local(1),
        valid_until=end,
        components=tuple(
            replace(c, gross=D(fixed), net=D(fixed) / D("1.25"), unit="P1M")
            if c.role == "fixed"
            else c
            for c in source.components
        ),
        **kwargs,
    )


def annual_tariff(fixed="2460", year=2026, end_year=None):
    start, end = date(year, 1, 1), date(end_year or year + 1, 1, 1)
    source = terms()
    return replace(
        source,
        fetched_at=local(1, month=1, year=year).astimezone(UTC),
        tariff_from=start,
        tariff_until=end,
        valid_from=start,
        valid_until=end,
        components=tuple(
            replace(
                c,
                valid_from=start,
                valid_until=end,
                **(
                    {"gross": D(fixed), "net": D(fixed) / D("1.25"), "unit": "P1Y"}
                    if c.role == "fixed"
                    else {}
                ),
            )
            for c in source.components
        ),
    )


def test_month_change_example_retains_old_rate_instead_of_repricing_month():
    prices = GridPrices(str(ZONE)).change(local(15), tariff(), D(310))
    fees = prices.fixed_fees(
        local(31, 0) + timedelta(days=1, microseconds=-1), D(0), D(999)
    )
    assert fees.grid_month.quantize(D(".01")) == D("480.00")
    assert prices.fixed_fees(local(15), D(0), D(999)).grid_month == D(140)
    assert prices.amount_at("transfer", local(14), D(".99")) == D(".99")
    assert prices.amount_at("transfer", local(15), D(".99")) == D(".23")


def test_price_change_return_manual_and_subsequent_manual_change():
    prices = GridPrices(str(ZONE)).change(local(15), tariff(), D(310))
    prices = prices.change(local(20), tariff("930"), D(999))
    prices = prices.change(local(25), None, D(1240))
    prices = prices.change(local(27), None, None)
    fees = prices.fixed_fees(local(28), D(31), D(9999))
    assert fees.grid_month == D(140 + 100 + 150 + 80)
    assert fees.supplier_month == D(27)
    assert fees.missing == ("fixed_grid_fee",)
    assert prices.amount_at("tax", local(26), D(".9")) == D(".9")
    assert GridPrices.from_dict(prices.as_dict(), str(ZONE)) == prices


def test_unknown_opening_fees_are_not_filled_and_known_zero_is_preserved():
    prices = GridPrices(str(ZONE)).change(local(15, 12), tariff("0"), None)
    fees = prices.fixed_fees(local(16), D(0), D(999))
    assert fees.grid_month == 0
    assert fees.missing == ("fixed_grid_fee",)
    assert (
        prices.fixed_fees(local(1, month=1, year=2027), D(0), D(999)).grid_month is None
    )


def test_expiry_keeps_known_accrual_but_never_falls_back_to_manual_prices():
    prices = GridPrices(str(ZONE)).change(
        local(10), tariff(end=date(2026, 12, 20)), D(310)
    )
    fees = prices.fixed_fees(local(22), D(0), D(999))
    assert fees.grid_month == D(90 + 200)
    assert fees.missing == ("fixed_grid_fee",)
    assert prices.amount_at("transfer", local(20), D(99)) is None
    assert prices.covers(local(19, 23), local(20))
    assert not prices.covers(local(19, 23), local(20, 1))
    assert not prices.covers(local(20), local(21))


@pytest.mark.parametrize("day,month,hours", [(29, 3, 23), (25, 10, 25)])
def test_mid_dst_day_change_uses_actual_fraction_and_survives_round_trip(
    day, month, hours
):
    old = tariff("620", end=date(2027, 1, 1))
    old = replace(old, fetched_at=local(1, month=month), valid_from=date(2026, 1, 1))
    midnight = local(day, month=month)
    half = (midnight.astimezone(UTC) + timedelta(hours=hours / 2)).astimezone(ZONE)
    prices = GridPrices(str(ZONE)).change(half, old, D(310))
    restored = GridPrices.from_dict(prices.as_dict(), str(ZONE))
    end = local(day + 1, month=month)
    assert restored.fixed_fees(
        end - timedelta(microseconds=1), D(0), None
    ).today.quantize(D(".01")) == D(15)


def test_month_rollover_retains_annual_day_rate_without_month_normalization():
    source = replace(terms("halmstad"), fetched_at=local(1))
    prices = GridPrices(str(ZONE)).change(local(15), source, D(31))
    feb = local(2, month=2, year=2027)
    # Extend source validity for a synthetic seasonal rollover, with exact annual fee.
    source = replace(
        source,
        valid_until=date(2028, 1, 1),
        tariff_until=date(2028, 1, 1),
        components=tuple(
            replace(c, valid_until=date(2028, 1, 1)) for c in source.components
        ),
    )
    prices = GridPrices(str(ZONE)).change(local(15), source, D(31))
    assert prices.fixed_fees(feb, D(0), None).grid_month == D(1225) / 365
    assert prices.fixed_fees(local(1, month=1, year=2027), D(0), None).month == 0
    assert prices.fixed_fees(feb, D(0), None).missing == ()


def test_duplicate_activation_and_manual_selection_do_not_add_periods():
    prices = GridPrices(str(ZONE)).change(local(15), tariff(), D(310))
    assert prices.change(local(16), tariff(), D(999)) is prices
    manual = prices.change(local(17), None, D(0))
    assert manual.change(local(18), None, D(0)) is manual
    assert prices.boundaries(local(14), local(16)) == (local(15).astimezone(UTC),)


@pytest.mark.parametrize(
    "fault", ["zone", "expired", "future", "naive", "backwards", "limit"]
)
def test_invalid_changes_are_rejected_without_mutating_current_state(fault):
    prices = GridPrices(str(ZONE)).change(local(15), tariff(), D(310))
    at, chosen = local(16), tariff("930")
    if fault == "zone":
        chosen = replace(chosen, timezone="Europe/Helsinki")
    if fault == "expired":
        at = local(1, month=1, year=2027)
    if fault == "future":
        chosen = replace(chosen, fetched_at=local(17))
    if fault == "naive":
        at = datetime(2026, 12, 16)
    if fault == "backwards":
        at = local(14)
    if fault == "limit":
        prices = replace(
            prices,
            periods=tuple(
                GridPeriod(local(1) + timedelta(minutes=i), None, D(0))
                for i in range(120)
            ),
        )
    before = prices.as_dict()
    with pytest.raises(ValueError):
        prices.change(at, chosen, D(0))
    assert prices.as_dict() == before


@pytest.mark.parametrize(
    "fault",
    [
        "version",
        "bool_revision",
        "revision",
        "zone",
        "naive",
        "negative",
        "nonfinite",
        "order",
        "terms",
        "empty",
        "huge",
        "provider",
        "api",
        "fetched",
    ],
)
def test_invalid_checkpoints_fail_closed(fault):
    prices = GridPrices(str(ZONE)).change(local(15), tariff(), D(310))
    data = deepcopy(prices.as_dict())
    if fault == "version":
        data["version"] = True
    if fault == "bool_revision":
        data["revision"] = True
    if fault == "revision":
        data["revision"] = -1
    if fault == "zone":
        data["timezone"] = "UTC"
    if fault == "naive":
        data["periods"][0]["start"] = "2026-12-01T00:00:00"
    if fault == "negative":
        data["periods"][0]["manual_fixed"] = "-1"
    if fault == "nonfinite":
        data["periods"][0]["manual_fixed"] = "NaN"
    if fault == "order":
        data["periods"].reverse()
    if fault == "terms":
        data["periods"][1]["start"] = "2028-01-01T00:00:00+00:00"
    if fault == "empty":
        data["periods"] = []
    if fault == "provider":
        data["periods"][1]["terms"]["operator"] = "unknown"
    if fault == "api":
        data["periods"][1]["terms"]["api_version"] = "99.0.0"
    if fault == "fetched":
        data["periods"][1]["terms"]["fetched_at"] = "2028-01-01T00:00:00+00:00"
    if fault == "huge":
        data["periods"] *= 121
    with pytest.raises((ValueError, KeyError)):
        GridPrices.from_dict(data, str(ZONE))


def test_selecting_current_manual_default_needs_no_new_checkpoint():
    prices = GridPrices(str(ZONE))
    assert prices.change(local(15), None, D(310)) is prices
