"""Source-period accrual, prospective adoption and retained checkpoint meaning."""

from copy import deepcopy
from dataclasses import replace
from datetime import UTC, timedelta
from decimal import Decimal as D
import json

import pytest

from custom_components.electricity_pro.grid_prices import GridPeriod, GridPrices
from tests.test_grid_prices import annual_tariff, local, tariff, ZONE


def test_annual_day_accrual_matches_the_observed_91_day_basis_at_full_precision():
    source = annual_tariff()
    prices = GridPrices(str(ZONE)).change(local(1, month=9), source, D(0))
    amount = D(0)
    for next_month in (10, 11, 12):
        end = local(1, month=next_month) - timedelta(microseconds=1)
        amount += prices.fixed_fees(end, D(0), D(999)).grid_month
    assert amount.quantize(D(".00000001")) == (D(2460) * 91 / 365).quantize(
        D(".00000001")
    )
    # This PR changes accrual, not the operator's separate net/VAT rounding.
    assert amount.quantize(D(".01")) == D("613.32")
    assert source.gross_amounts()["fixed"] == D(205)


@pytest.mark.parametrize("year,annual,days", [(2027, "3650", 28), (2028, "3660", 29)])
def test_annual_rate_uses_the_calendar_year_including_leap_day(year, annual, days):
    source = annual_tariff(annual, year)
    prices = GridPrices(str(ZONE)).change(local(1, month=1, year=year), source, D(0))
    end = local(1, month=3, year=year) - timedelta(microseconds=1)
    assert prices.fixed_fees(end, D(0), None).grid_month.quantize(D(".00000001")) == D(
        days * 10
    )


def test_same_annual_source_uses_the_new_year_divisor_after_year_rollover():
    source = annual_tariff("3650", 2027, end_year=2029)
    prices = GridPrices(str(ZONE)).change(local(1, year=2027), source, D(0))
    assert prices.fixed_fees(local(2, year=2027), D(0), None).grid_month == D(10)
    assert prices.fixed_fees(local(1, month=1, year=2028), D(0), None).grid_month == 0
    assert (
        prices.fixed_fees(local(2, month=1, year=2028), D(0), None).grid_month
        == D(3650) / 366
    )


def test_price_change_and_manual_return_preserve_all_earlier_fee_segments():
    prices = GridPrices(str(ZONE)).change(local(10), annual_tariff("3650"), D(310))
    prices = prices.change(local(15, 12), annual_tariff("7300"), D(999))
    prices = GridPrices.from_dict(json.loads(json.dumps(prices.as_dict())), str(ZONE))
    assert prices.fixed_fees(local(16), D(0), None).grid_month == D(145 + 10)
    prices = prices.change(local(16), None, D(1240))
    assert prices.fixed_fees(local(17), D(0), None).grid_month == D(195)
    prices = prices.change(local(17), None, D(1550))
    assert prices.fixed_fees(local(18), D(0), None).grid_month == D(245)


def test_old_checkpoint_stays_monthly_until_explicit_same_price_reactivation():
    source = annual_tariff("3650")
    old = GridPrices(
        str(ZONE), 1, (GridPeriod(local(1).astimezone(UTC), source, D(310)),)
    )
    checkpoint = json.loads(json.dumps(old.as_dict()))
    assert checkpoint["version"] == 1
    assert "fixed_accrual_version" not in checkpoint["periods"][0]
    restored = GridPrices.from_dict(checkpoint, str(ZONE))
    assert restored.as_dict() == checkpoint
    at = local(15, 12)
    before = restored.fixed_fees(at, D(0), None).grid_month
    assert before == D(3650) / 12 / 31 * D("14.5")
    changed = restored.change(at, source, D(999))
    assert changed.fixed_fees(at, D(0), None).grid_month == before
    assert changed.as_dict()["periods"][:-1] == checkpoint["periods"]
    assert changed.as_dict()["version"] == 2
    assert changed.change(local(16), source, D(123)) is changed
    reloaded = GridPrices.from_dict(
        json.loads(json.dumps(changed.as_dict())), str(ZONE)
    )
    assert reloaded == changed
    assert reloaded.fixed_fees(local(16, 12), D(0), None).grid_month == before + D(10)
    assert checkpoint == old.as_dict()


def test_mixed_annual_and_monthly_components_accrue_separately():
    source = annual_tariff("3650")
    monthly = next(c for c in tariff("62").components if c.role == "fixed")
    monthly = replace(monthly, id="additional-monthly-fee")
    source = replace(source, components=(*source.components, monthly))
    prices = GridPrices(str(ZONE)).change(local(1), source, None)
    assert prices.fixed_fees(local(2), D(0), None).grid_month == D(12)
    assert prices.fixed_fees(local(2, 12), D(0), None).grid_month == D(18)


def test_multiple_monthly_components_retain_previous_precision_at_a_cent_boundary():
    source = tariff(".01")
    extra = next(c for c in tariff(".08").components if c.role == "fixed")
    source = replace(
        source, components=(*source.components, replace(extra, id="second-monthly"))
    )
    old = GridPrices(
        str(ZONE), 1, (GridPeriod(local(1).astimezone(UTC), source, None),)
    )
    new = GridPrices(str(ZONE)).change(local(1), source, None)
    assert new.fixed_fees(local(16, 12), D(0), None) == old.fixed_fees(
        local(16, 12), D(0), None
    )


@pytest.mark.parametrize("day,month,hours", [(29, 3, 23), (25, 10, 25)])
def test_mid_dst_day_activation_accrues_a_calendar_fraction(day, month, hours):
    midnight = local(day, month=month)
    half = (midnight.astimezone(UTC) + timedelta(hours=hours / 2)).astimezone(ZONE)
    prices = GridPrices(str(ZONE)).change(half, annual_tariff("7300"), D(310))
    end = local(day + 1, month=month) - timedelta(microseconds=1)
    assert prices.fixed_fees(end, D(0), None).today.quantize(D(".00000001")) == D(15)


def test_known_annual_zero_and_expiry_do_not_fill_unknown_manual_fees():
    source = replace(annual_tariff("0"), valid_until=local(20).date())
    prices = GridPrices(str(ZONE)).change(local(10), source, None)
    assert prices.fixed_fees(local(15), D(0), D(999)).grid_month == 0
    assert prices.fixed_fees(local(15), D(0), D(999)).missing == ("fixed_grid_fee",)
    assert prices.fixed_fees(local(22), D(0), D(999)).grid_month == 0
    assert prices.fixed_fees(local(22), D(0), D(999)).missing == ("fixed_grid_fee",)
    assert (
        prices.fixed_fees(local(2, month=1, year=2027), D(0), D(999)).grid_month is None
    )


@pytest.mark.parametrize("fault", [True, "2", None, 0, 3])
def test_unknown_accrual_versions_cannot_reinterpret_a_saved_period(fault):
    prices = GridPrices(str(ZONE)).change(local(10), annual_tariff(), D(310))
    data = deepcopy(prices.as_dict())
    data["periods"][-1]["fixed_accrual_version"] = fault
    with pytest.raises(ValueError, match="accrual version"):
        GridPrices.from_dict(data, str(ZONE))
    assert prices.periods[-1].fixed_accrual_version == 2


@pytest.mark.parametrize(
    "fault", ["v1_with_new_period", "manual_with_source_basis", "future_version"]
)
def test_invalid_checkpoint_versions_fail_closed(fault):
    prices = GridPrices(str(ZONE)).change(local(10), annual_tariff(), D(310))
    data = deepcopy(prices.as_dict())
    if fault == "v1_with_new_period":
        data["version"] = 1
    if fault == "manual_with_source_basis":
        data["periods"][0]["fixed_accrual_version"] = 2
    if fault == "future_version":
        data["version"] = 3
    with pytest.raises(ValueError):
        GridPrices.from_dict(data, str(ZONE))
