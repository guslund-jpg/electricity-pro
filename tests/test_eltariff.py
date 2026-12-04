"""Public provider fixtures and synthetic price/validity failure contracts."""

from copy import deepcopy
from datetime import UTC, datetime, timedelta
from decimal import Decimal
import json
from pathlib import Path

import pytest

from custom_components.electricity_pro.eltariff import (
    OPERATORS,
    EltariffError,
    tariff_previews,
)

NOW = datetime(2026, 12, 4, 12, tzinfo=UTC)
FIXTURES = Path(__file__).parent / "fixtures" / "eltariff"


def provider_data(key="goteborg"):
    return json.loads((FIXTURES / f"{key}.json").read_text(), parse_float=Decimal)


def preview(data, key="goteborg", at=NOW):
    return tariff_previews(OPERATORS[key], data["info"], data["response"], at)[0]


def tariff(data):
    return data["response"]["tariffs"][0]


def component(data, group="energyPrice", index=0):
    return tariff(data)[group]["components"][index]


@pytest.mark.parametrize(
    ("operator", "monthly", "transfer", "tax", "period"),
    [
        ("goteborg", Decimal(205), Decimal("0.23"), Decimal("0.45"), "P1Y"),
        ("halmstad", Decimal(1225) / 12, Decimal("0.28"), Decimal("0.45"), "P1Y"),
        ("falu", Decimal(135), Decimal("0.1125"), Decimal("0.45"), "P1M"),
    ],
)
def test_real_provider_rates_are_separate_gross_and_period_aware(
    operator, monthly, transfer, tax, period
):
    data = provider_data(operator)
    before = deepcopy(data)
    result = preview(data, operator)
    assert result.fixed.amount == monthly
    assert result.transfer.amount == transfer
    assert result.tax.amount == tax
    assert [c.status for c in (result.fixed, result.transfer, result.tax)] == [
        "known"
    ] * 3
    assert result.fixed.published[0].endswith(period)
    assert result.excluded_components == (0 if operator == "halmstad" else 1)
    assert data == before


@pytest.mark.parametrize("operator", OPERATORS)
def test_zero_is_known_and_does_not_create_missing_or_vat_added_amount(operator):
    data = provider_data(operator)
    for group in ("fixedPrice", "energyPrice"):
        for row in tariff(data)[group]["components"]:
            row["price"]["priceExVat"] = 0
            row["price"]["priceIncVat"] = 0
    result = preview(data, operator)
    assert [c.amount for c in (result.fixed, result.transfer, result.tax)] == [0, 0, 0]
    assert result.transfer.status == "known"


def test_per_kwh_precision_is_not_rounded_to_sensor_display_precision():
    data = provider_data()
    component(data)["price"].update(
        priceIncVat="0.1234567890123456789", priceExVat="0.1"
    )
    assert preview(data).transfer.amount == Decimal("0.1234567890123456789")


@pytest.mark.parametrize("group", ["fixedPrice", "energyPrice"])
def test_absent_groups_and_expired_components_are_missing_not_free(group):
    data = provider_data()
    tariff(data)[group] = None
    result = preview(data)
    assert (
        result.fixed if group == "fixedPrice" else result.transfer
    ).status == "missing"
    data = provider_data()
    for row in tariff(data)[group]["components"]:
        row["validPeriod"]["toExcluding"] = "2026-12-04"
    result = preview(data)
    charge = result.fixed if group == "fixedPrice" else result.transfer
    assert charge.status == "missing" and charge.amount is None


@pytest.mark.parametrize(
    ("change", "status"),
    [
        ({"unit": "kW"}, "unsupported"),
        ({"type": "spot"}, "unsupported"),
        ({"url": "/prices?product=x"}, "unsupported"),
        ({"recurringPeriods": [{"frequency": "P1D"}]}, "unsupported"),
        ({"price": None}, "invalid"),
        ({"price": {"priceExVat": "0.1", "currency": "SEK"}}, "vat_missing"),
        (
            {"price": {"priceExVat": "0.1", "priceIncVat": "0.2", "currency": "EUR"}},
            "unsupported",
        ),
    ],
)
def test_unknown_units_dynamic_schedules_and_missing_vat_are_not_guessed(
    change, status
):
    data = provider_data()
    component(data).update(change)
    result = preview(data)
    assert result.transfer.status == status and result.transfer.amount is None
    assert result.tax.amount == Decimal("0.45")


@pytest.mark.parametrize(
    "amount", [True, None, [], {}, "abc", "NaN", "Infinity", "-0.01"]
)
def test_invalid_amounts_never_become_zero(amount):
    data = provider_data()
    component(data)["price"]["priceIncVat"] = amount
    assert preview(data).transfer.amount is None
    assert preview(data).transfer.status == (
        "vat_missing" if amount is None else "invalid"
    )


def test_contradictory_gross_price_is_rejected():
    data = provider_data()
    component(data)["price"].update(priceIncVat="0.1", priceExVat="0.2")
    assert preview(data).transfer.status == "invalid"


@pytest.mark.parametrize("period", [None, "P1D", "P3M"])
def test_unknown_fixed_period_is_not_treated_as_an_annual_fee(period):
    data = provider_data()
    component(data, "fixedPrice")["pricedPeriod"] = period
    assert preview(data).fixed.status == "unsupported"


def test_multiple_fixed_components_normalize_each_period_before_summing():
    data = provider_data()
    extra = deepcopy(component(data, "fixedPrice"))
    extra.update(id="extra", pricedPeriod="P1M")
    extra["price"].update(priceIncVat=5, priceExVat=4)
    tariff(data)["fixedPrice"]["components"].append(extra)
    assert preview(data).fixed.amount == 210


@pytest.mark.parametrize("group", ["fixedPrice", "energyPrice"])
def test_duplicate_component_identity_does_not_double_count(group):
    data = provider_data()
    tariff(data)[group]["components"].append(deepcopy(component(data, group)))
    result = preview(data)
    assert (
        result.fixed if group == "fixedPrice" else result.transfer
    ).status == "invalid"


def test_additive_energy_components_sum_without_mixing_tax_or_unknown_charges():
    data = provider_data()
    extra = deepcopy(component(data))
    extra["id"] = "extra"
    tariff(data)["energyPrice"]["components"].append(extra)
    result = preview(data)
    assert result.transfer.amount == Decimal("0.46") and result.tax.amount == Decimal(
        "0.45"
    )
    extra["reference"] = "other"
    result = preview(data)
    assert result.transfer.amount == Decimal("0.23")
    assert (
        result.excluded_components == 2
    )  # other energy component and original demand component


@pytest.mark.parametrize("group", ["fixedPrice", "energyPrice"])
def test_unrecognized_cost_function_is_not_executed_or_approximated(group):
    data = provider_data()
    tariff(data)[group]["costFunction"] = "unsupported_function()"
    result = preview(data)
    assert (
        result.fixed if group == "fixedPrice" else result.transfer
    ).status == "unsupported"


@pytest.mark.parametrize(
    "change", [{"direction": "production"}, {"companyOrgNo": "other"}]
)
def test_export_and_other_operators_are_never_offered_as_import_tariffs(change):
    data = provider_data()
    tariff(data).update(change)
    with pytest.raises(EltariffError, match="no_tariffs"):
        preview(data)


def test_tariff_and_component_validity_use_local_dates_and_exclusive_end():
    data = provider_data()
    at = datetime(2026, 12, 3, 23, 30, tzinfo=UTC)  # 4 December in Stockholm
    tariff(data)["validPeriod"]["fromIncluding"] = "2026-12-04"
    result = preview(data, at=at)
    assert result.evaluated_on.isoformat() == "2026-12-04"
    assert result.valid_at(at)
    assert not result.valid_at(at + timedelta(days=1))  # re-fetch for another price day
    tariff(data)["validPeriod"]["toExcluding"] = "2026-12-04"
    with pytest.raises(EltariffError, match="invalid_response"):
        preview(data, at=at)


@pytest.mark.parametrize(
    "at", [datetime(2025, 12, 31, 12, tzinfo=UTC), datetime(2027, 1, 1, tzinfo=UTC)]
)
def test_future_or_expired_tariff_is_not_offered(at):
    with pytest.raises(EltariffError, match="no_tariffs"):
        preview(provider_data(), at=at)


@pytest.mark.parametrize("version", ["0.2.0", "0.3.1", "0.3.2", "0.4.0"])
def test_explicit_supported_api_versions_share_the_simple_price_contract(version):
    data = provider_data()
    data["info"]["apiVersion"] = version
    assert preview(data).fixed.amount == 205


def test_missing_tariff_timezone_can_use_explicit_info_timezone():
    data = provider_data()
    tariff(data).pop("timeZone")
    assert preview(data).timezone == "Europe/Stockholm"


@pytest.mark.parametrize(
    "failure",
    ["info", "version", "tariffs", "duplicate", "timezone", "date", "name", "naive"],
)
def test_malformed_catalogue_is_rejected_without_selecting_a_default(failure):
    data = provider_data()
    at = NOW
    if failure == "info":
        data["info"] = []
    elif failure == "version":
        data["info"]["apiVersion"] = "99.0.0"
    elif failure == "tariffs":
        data["response"]["tariffs"] = {}
    elif failure == "duplicate":
        data["response"]["tariffs"] *= 2
    elif failure == "timezone":
        tariff(data)["timeZone"] = "Unknown/Zone"
    elif failure == "date":
        tariff(data)["validPeriod"]["fromIncluding"] = "bad"
    elif failure == "name":
        tariff(data)["name"] = ""
    else:
        at = NOW.replace(tzinfo=None)
    with pytest.raises(EltariffError):
        preview(data, at=at)
