"""Import evidence, exact duplicate semantics and UTC period boundaries."""

from copy import deepcopy
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
import json

import pytest

from custom_components.electricity_pro.eltariff import OPERATORS, tariff_previews
from custom_components.electricity_pro.eltariff_prices import (
    ImportedComponent,
    confirm_period,
    restore_periods,
)
from tests.test_eltariff import NOW, provider_data, component, tariff


def terms(operator="goteborg", data=None, at=NOW):
    data = data or provider_data(operator)
    result = tariff_previews(OPERATORS[operator], data["info"], data["response"], at)[
        0
    ].import_terms
    assert result is not None
    return result


def encoded(periods):
    return {"version": 1, "periods": [p.as_dict() for p in periods]}


@pytest.mark.parametrize("operator", OPERATORS)
def test_provider_source_prices_units_and_periods_round_trip_exactly(operator):
    evidence = terms(operator)
    periods = confirm_period((), evidence, NOW)
    restored = restore_periods(json.loads(json.dumps(encoded(periods))))
    assert restored == periods
    assert restored[0].terms.as_dict() == evidence.as_dict()
    assert {c.role for c in evidence.components} == {"fixed", "transfer", "tax"}
    assert all(c.net <= c.gross for c in evidence.components)
    assert next(c.unit for c in evidence.components if c.role == "fixed") == (
        "P1M" if operator == "falu" else "P1Y"
    )
    if operator == "falu":
        assert evidence.valid_until == date(2027, 1, 1)
        assert evidence.tariff_until > evidence.valid_until
        assert next(
            c.gross for c in evidence.components if c.role == "transfer"
        ) == Decimal("0.1125")


def test_future_component_start_limits_the_import_even_when_current_rows_continue():
    data = provider_data()
    future = deepcopy(component(data, "fixedPrice"))
    future["id"] = "future-addition"
    future["validPeriod"]["fromIncluding"] = "2026-12-05"
    tariff(data)["fixedPrice"]["components"].append(future)
    evidence = terms(data=data)
    assert evidence.valid_until == date(2026, 12, 5)
    period = confirm_period((), evidence, NOW)[0]
    assert period.end == datetime(2026, 12, 4, 23, tzinfo=UTC)


@pytest.mark.parametrize(
    "change",
    ["missing_vat", "unknown_charge", "dynamic", "scheduled", "duplicate_role_id"],
)
def test_incomplete_or_unsupported_base_price_evidence_cannot_be_imported(change):
    data = provider_data()
    row = component(data)
    if change == "missing_vat":
        row["price"].pop("priceIncVat")
    elif change == "dynamic":
        row["url"] = "/prices?product=x"
    elif change == "scheduled":
        row["recurringPeriods"] = [{"frequency": "P1D"}]
    elif change == "duplicate_role_id":
        row["id"] = component(data, "fixedPrice")["id"]
    else:
        extra = deepcopy(row)
        extra.update(id="unknown", reference="extra")
        tariff(data)["energyPrice"]["components"].append(extra)
    result = tariff_previews(
        OPERATORS["goteborg"], data["info"], data["response"], NOW
    )[0]
    assert result.import_terms is None


def test_reordered_components_fetch_time_name_and_decimal_representation_are_duplicates():
    first = terms()
    periods = confirm_period((), first, NOW)
    second = replace(
        first,
        components=tuple(reversed(first.components)),
        fetched_at=NOW + timedelta(seconds=1),
        name="Updated display name",
    )
    second = replace(
        second,
        components=tuple(
            replace(c, gross=Decimal(str(c.gross) + "0")) if "." in str(c.gross) else c
            for c in second.components
        ),
    )
    assert confirm_period(periods, second, NOW + timedelta(seconds=2)) is periods
    assert periods[0].confirmed_at == NOW


def test_price_change_closes_previous_period_exactly_once_and_keeps_source_terms():
    first = terms()
    change = NOW + timedelta(hours=1)
    second = replace(
        first,
        components=tuple(
            replace(c, gross=c.gross + Decimal("0.01")) if c.role == "transfer" else c
            for c in first.components
        ),
    )
    old = confirm_period((), first, NOW)
    new = confirm_period(old, second, change)
    assert old[0].end > new[0].end
    assert new[0].end == new[1].start == change
    assert new[0].terms == first and new[1].terms == second
    assert restore_periods(encoded(new)) == new
    assert confirm_period(new, second, change + timedelta(seconds=1)) is new


@pytest.mark.parametrize(
    "at",
    [
        NOW.replace(tzinfo=None),
        NOW - timedelta(seconds=1),
        datetime(2027, 1, 1, tzinfo=UTC),
    ],
)
def test_invalid_or_expired_confirmation_time_never_adds_a_period(at):
    with pytest.raises(ValueError):
        confirm_period((), terms(), at)


def test_conflicting_confirmation_at_same_instant_does_not_replace_first_evidence():
    first = terms()
    periods = confirm_period((), first, NOW)
    with pytest.raises(ValueError):
        confirm_period(periods, replace(first, product="other"), NOW)
    assert periods[0].terms == first


def test_year_boundary_uses_exclusive_source_end_and_preserves_a_gap():
    first = terms()
    old = confirm_period((), first, NOW)
    boundary = old[0].end
    next_terms = replace(
        first,
        tariff_id="2027",
        tariff_from=date(2027, 1, 1),
        tariff_until=date(2028, 1, 1),
        valid_from=date(2027, 1, 1),
        valid_until=date(2028, 1, 1),
        fetched_at=boundary,
        components=tuple(
            replace(c, valid_from=date(2027, 1, 1), valid_until=date(2028, 1, 1))
            for c in first.components
        ),
    )
    combined = confirm_period(old, next_terms, boundary)
    assert (
        combined[0].end == combined[1].start == datetime(2026, 12, 31, 23, tzinfo=UTC)
    )
    delayed = confirm_period(old, next_terms, boundary + timedelta(minutes=5))
    assert delayed[0].end == boundary < delayed[1].start


@pytest.mark.parametrize(("day", "expected"), [("2026-03-29", 23), ("2026-10-25", 25)])
def test_price_date_boundaries_keep_real_dst_day_lengths(day, expected):
    at = datetime.fromisoformat(day).replace(tzinfo=UTC) + timedelta(hours=12)
    evidence = terms(at=at)
    start = date.fromisoformat(day)
    assert evidence.boundary(start + timedelta(days=1)) - evidence.boundary(
        start
    ) == timedelta(hours=expected)


@pytest.mark.parametrize(
    "mutation",
    [
        "version",
        "bool_version",
        "unit",
        "amount",
        "timezone",
        "end",
        "duplicate",
        "overlap",
        "missing_role",
    ],
)
def test_corrupt_saved_periods_are_rejected(mutation):
    raw = encoded(confirm_period((), terms(), NOW))
    record = raw["periods"][0]
    source = record["terms"]
    if mutation == "version":
        raw["version"] = 2
    elif mutation == "bool_version":
        raw["version"] = True
    elif mutation == "unit":
        source["components"][0]["unit"] = "kW"
    elif mutation == "amount":
        source["components"][0]["gross"] = "NaN"
    elif mutation == "timezone":
        source["timezone"] = "Unknown/Zone"
    elif mutation == "end":
        record["end"] = record["start"]
    elif mutation == "duplicate":
        source["components"].append(deepcopy(source["components"][0]))
    elif mutation == "missing_role":
        source["components"].pop()
    else:
        raw["periods"].append(deepcopy(record))
    with pytest.raises((ValueError, KeyError, ArithmeticError)):
        restore_periods(raw)


def test_import_component_rejects_contradictory_net_and_gross():
    with pytest.raises(ValueError):
        ImportedComponent(
            "tax",
            "x",
            date(2026, 1, 1),
            date(2027, 1, 1),
            Decimal(2),
            Decimal(1),
            "kWh",
        )
