"""Supplier price excludes grid charges and preserves source-price history."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.electricity_pro.calculations import calculate_supplier_price
from custom_components.electricity_pro.coordinator import ElectricityProCoordinator
from custom_components.electricity_pro.forecast import NORDPOOL_MARKET_PRICE_METADATA
from custom_components.electricity_pro.pricing import (
    PriceComponent,
    PricingStrategy,
    VatTreatment,
)
from custom_components.electricity_pro.sensor import (
    SENSOR_DESCRIPTIONS,
    ElectricityProSensor,
    supplier_price,
)


def _coordinator(hass, price, settings, *, external):
    """Use the same supplier contract with local or external daily cost totals."""
    for name, value, unit in (
        ("power", "1000", "W"),
        ("price", price, "SEK/kWh"),
        ("energy", "1000", "kWh"),
        ("cost", "12.34", "SEK"),
    ):
        hass.states.async_set(f"sensor.{name}", value, {"unit_of_measurement": unit})
    entry = MockConfigEntry(
        domain="electricity_pro",
        data={
            "power_entity": "sensor.power",
            "price_entity": "sensor.price",
            "energy_entity": "sensor.energy",
            "energy_source_type": "lifetime",
            "accumulated_cost_today_entity": "sensor.cost" if external else None,
            "pricing_strategy": "market_price_plus_tariff",
            "price_included_components": ["market_energy"],
            "price_vat_treatment": "excluded",
            "price_completeness": "partial",
            "price_vat_rate": 25,
            "supplier_markup_per_kwh": 0.18,
            "grid_fee_per_kwh": 0.5,
            "energy_tax_per_kwh": 0.1,
            **settings,
        },
    )
    return ElectricityProCoordinator(hass, entry), entry


@pytest.mark.parametrize("external", [False, True], ids=["local-cost", "external-cost"])
@pytest.mark.parametrize(
    "price,settings,expected",
    [
        ("2", {}, Decimal("2.68")),
        ("-1", {}, Decimal("-1.07")),
        ("0", {"supplier_markup_per_kwh": 0}, Decimal(0)),
        ("2", {"price_vat_treatment": "included"}, Decimal("2.18")),
        (
            "2",
            {
                "pricing_strategy": "supplier_contracted_price",
                "price_included_components": ["market_energy", "supplier_markup"],
                "price_vat_treatment": "included",
            },
            Decimal(2),
        ),
        ("2", {"supplier_markup_per_kwh": None}, None),
        ("2", {"price_vat_rate": None}, None),
        ("2", {"price_vat_treatment": "unknown"}, None),
        ("2", {"pricing_strategy": "external_complete_price"}, None),
        ("2", {"price_included_components": ["market_energy", "energy_tax"]}, None),
        ("unavailable", {}, None),
    ],
)
def test_supplier_value_and_ledger_keep_the_same_price_contract(
    hass, price, settings, expected, external
):
    """Characterize shared values without splitting combined or unknown prices."""
    subject, entry = _coordinator(hass, price, settings, external=external)
    with (
        patch(
            "custom_components.electricity_pro.coordinator.calculate_supplier_price",
            wraps=calculate_supplier_price,
        ) as calculate,
        patch.object(
            subject._local_costs, "update", wraps=subject._local_costs.update
        ) as book,
    ):
        data = subject._read()
        subject.async_set_updated_data(data)
        assert data.results.current_supplier_price == expected
        assert book.call_args.args[2] is data.results.current_supplier_price
        assert supplier_price(data) == expected
        description = next(
            item for item in SENSOR_DESCRIPTIONS if item.key == "current_supplier_price"
        )
        sensor = ElectricityProSensor(subject, entry, description)
        for _ in range(3):
            assert sensor.native_value == expected
            assert sensor.available is (expected is not None)
            assert sensor.native_unit_of_measurement == (
                None if price == "unavailable" else "SEK/kWh"
            )
            assert sensor.extra_state_attributes == (
                {"price_completeness": "unknown"}
                if expected is None
                else {
                    "price_components": ["market_energy", "supplier_markup"],
                    "vat_treatment": "included",
                    "price_completeness": "partial",
                }
            )
        calculate.assert_called_once_with(
            data.readings.current_price,
            data.context.pricing_metadata,
            data.context.supplier_markup_per_kwh,
        )
        assert "current_supplier_price" not in subject._statistics_data()


@pytest.mark.parametrize("external", [False, True], ids=["local-cost", "external-cost"])
async def test_supplier_price_change_keeps_previous_interval_accounting(
    hass, freezer, external
):
    """A new price applies after the previous measured interval has been closed."""
    await hass.config.async_set_time_zone("UTC")
    start = datetime(2026, 11, 30, 12, tzinfo=UTC)
    freezer.move_to(start)
    subject, _ = _coordinator(hass, "2", {}, external=external)
    first = subject._read()
    for minutes, meter, price in (
        (10, "1001", "2"),
        (20, "1002", "0"),
        (30, "1003", "0"),
    ):
        freezer.move_to(start + timedelta(minutes=minutes))
        hass.states.async_set("sensor.energy", meter, {"unit_of_measurement": "kWh"})
        hass.states.async_set("sensor.price", price, {"unit_of_measurement": "SEK/kWh"})
        current = subject._read()
    assert subject._local_costs.daily_supplier == Decimal("5.54")
    assert current.results.accumulated_cost_today == (
        Decimal("12.34") if external else Decimal("5.54")
    )
    assert supplier_price(first) == Decimal("2.68")
    assert supplier_price(current) == Decimal("0.18")


@pytest.mark.parametrize(
    "price,markup,expected",
    [
        ("2.99", "0.18", "3.9175"),
        ("2", "0", "2.50"),
        ("-1", "0.18", "-1.07"),
    ],
)
def test_market_supplier_price(price, markup, expected):
    metadata = replace(NORDPOOL_MARKET_PRICE_METADATA, vat_rate=Decimal(25))
    assert calculate_supplier_price(
        Decimal(price), metadata, Decimal(markup)
    ) == Decimal(expected)


def test_included_supplier_price_is_not_taxed_or_marked_up_again():
    metadata = replace(
        NORDPOOL_MARKET_PRICE_METADATA,
        strategy=PricingStrategy.SUPPLIER_CONTRACTED_PRICE,
        scope=replace(
            NORDPOOL_MARKET_PRICE_METADATA.scope,
            included=frozenset(
                {PriceComponent.MARKET_ENERGY, PriceComponent.SUPPLIER_MARKUP}
            ),
            vat=VatTreatment.INCLUDED,
        ),
        vat_rate=Decimal(25),
    )
    assert calculate_supplier_price(
        Decimal("3.92"), metadata, Decimal("0.18")
    ) == Decimal("3.92")


@pytest.mark.parametrize(
    "component", [PriceComponent.ENERGY_TAX, PriceComponent.VARIABLE_GRID_FEE]
)
def test_cannot_extract_supplier_price_from_combined_source(component):
    metadata = replace(
        NORDPOOL_MARKET_PRICE_METADATA,
        scope=replace(
            NORDPOOL_MARKET_PRICE_METADATA.scope,
            included=frozenset({PriceComponent.MARKET_ENERGY, component}),
        ),
        vat_rate=Decimal(25),
    )
    assert calculate_supplier_price(Decimal("2"), metadata, Decimal("0.18")) is None


def test_unknown_markup_or_vat_is_not_assumed():
    metadata = replace(NORDPOOL_MARKET_PRICE_METADATA, vat_rate=Decimal(25))
    assert calculate_supplier_price(Decimal("2"), metadata) is None
    assert (
        calculate_supplier_price(
            Decimal("2"), NORDPOOL_MARKET_PRICE_METADATA, Decimal("0.18")
        )
        is None
    )
    complete = replace(metadata, strategy=PricingStrategy.EXTERNAL_COMPLETE_PRICE)
    assert calculate_supplier_price(Decimal("2"), complete, Decimal("0.18")) is None


async def test_supplier_entity_updates_without_changing_source_or_effective_price(hass):
    hass.states.async_set("sensor.power", "1000", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.price", "2.99", {"unit_of_measurement": "SEK/kWh"})
    entry = MockConfigEntry(
        domain="electricity_pro",
        data={
            "power_entity": "sensor.power",
            "price_entity": "sensor.price",
            "pricing_strategy": "market_price_plus_tariff",
            "price_included_components": ["market_energy"],
            "price_vat_treatment": "excluded",
            "price_completeness": "partial",
            "price_vat_rate": 25,
            "supplier_markup_per_kwh": 0.18,
            "grid_fee_per_kwh": 0.5,
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    supplier_id = "sensor.electricity_pro_current_supplier_price"
    source_id = "sensor.electricity_pro_current_price"
    effective_id = "sensor.electricity_pro_effective_price"
    assert Decimal(hass.states.get(supplier_id).state) == Decimal("3.9175")
    assert hass.states.get(supplier_id).attributes["vat_treatment"] == "included"
    assert Decimal(hass.states.get(source_id).state) == Decimal("2.99")
    assert Decimal(hass.states.get(effective_id).state) == Decimal("4.4175")

    hass.states.async_set("sensor.price", "2", {"unit_of_measurement": "SEK/kWh"})
    await hass.async_block_till_done()
    assert Decimal(hass.states.get(supplier_id).state) == Decimal("2.68")
    hass.states.async_set("sensor.price", "unavailable")
    await hass.async_block_till_done()
    assert hass.states.get(supplier_id).state == "unavailable"
