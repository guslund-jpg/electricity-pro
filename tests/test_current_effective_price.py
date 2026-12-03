"""One current-price result shared by live consumers, separate from forecasts."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.electricity_pro.binary_sensor import evaluate_good_time
from custom_components.electricity_pro.calculations import (
    calculate_current_cost_rate,
    calculate_declared_effective_price,
)
from custom_components.electricity_pro.coordinator import ElectricityProCoordinator
from custom_components.electricity_pro.forecast import ForecastInterval
from custom_components.electricity_pro.pricing import PriceComponent
from custom_components.electricity_pro.sensor import (
    SENSOR_DESCRIPTIONS,
    ElectricityProSensor,
    current_cost_rate,
    effective_price,
    projected_remaining_cost,
)

_NOW = datetime(2026, 11, 30, 20, tzinfo=UTC)  # Monday, 21:00 in Stockholm.


def _coordinator(hass, price, settings):
    """Use real normalized inputs and explicitly declared source semantics."""
    hass.states.async_set("sensor.power", "2000", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.price", price, {"unit_of_measurement": "SEK/kWh"})
    entry = MockConfigEntry(
        domain="electricity_pro",
        data={
            "power_entity": "sensor.power",
            "price_entity": "sensor.price",
            "pricing_strategy": "market_price_plus_tariff",
            "price_included_components": ["market_energy"],
            "price_vat_treatment": "included",
            "price_completeness": "partial",
            "grid_fee_per_kwh": 0.5,
            "energy_tax_per_kwh": 0.1,
            "supplier_markup_per_kwh": 0.18,
            "good_price_threshold": 1,
            **settings,
        },
    )
    return ElectricityProCoordinator(hass, entry), entry


@pytest.mark.parametrize(
    "price,settings,expected",
    [
        ("2", {}, Decimal("2.78")),
        (
            "2",
            {"price_vat_treatment": "excluded", "price_vat_rate": 25},
            Decimal("3.28"),
        ),
        (
            "2",
            {"price_vat_treatment": "excluded", "price_vat_rate": 0},
            Decimal("2.78"),
        ),
        (
            "-2",
            {"price_vat_treatment": "excluded", "price_vat_rate": 25},
            Decimal("-1.72"),
        ),
        (
            "0",
            {
                "grid_fee_per_kwh": 0,
                "energy_tax_per_kwh": 0,
                "supplier_markup_per_kwh": 0,
            },
            Decimal(0),
        ),
        ("unavailable", {}, None),
        ("2", {"price_vat_treatment": "unknown"}, None),
        ("2", {"price_vat_treatment": "excluded"}, None),
        ("2", {"price_included_components": None}, None),
        (
            "2",
            {
                "pricing_strategy": "external_complete_price",
                "price_included_components": list(PriceComponent),
                "price_completeness": "complete",
            },
            Decimal(2),
        ),
    ],
)
def test_one_calculation_supplies_histories_sensors_cost_rate_and_good_time(
    hass, price, settings, expected
):
    """Preserve known amounts/unknowns without recalculating during entity reads."""
    coordinator, entry = _coordinator(hass, price, settings)
    with (
        patch(
            "custom_components.electricity_pro.coordinator.calculate_declared_effective_price",
            wraps=calculate_declared_effective_price,
        ) as calculate,
        patch(
            "custom_components.electricity_pro.coordinator.calculate_current_cost_rate",
            wraps=calculate_current_cost_rate,
        ) as calculate_rate,
        patch.object(coordinator._timing_observation, "set_effective_price") as timing,
        patch.object(
            coordinator._adaptive_price_observation, "set_price", return_value=False
        ) as adaptive,
    ):
        data = coordinator._read(power_observed=True)
        coordinator.async_set_updated_data(data)
        assert data.results.current_effective_price == expected
        expected_rate = None if expected is None else expected * 2
        assert data.results.current_cost_rate == expected_rate
        timing.assert_called_once_with(expected)
        assert adaptive.call_args.kwargs["effective_price"] == expected
        for key, value in (
            ("effective_price", expected),
            ("current_cost_rate", None if expected is None else expected * 2),
        ):
            description = next(item for item in SENSOR_DESCRIPTIONS if item.key == key)
            sensor = ElectricityProSensor(coordinator, entry, description)
            assert sensor.native_value == value
            assert sensor.available is (value is not None)
            _ = sensor.extra_state_attributes
        result = evaluate_good_time(data, evaluation_time=_NOW)
        assert result.is_good is (None if expected is None else expected <= 1)
        assert result.attributes["current_price"] == (
            None if expected is None else str(expected)
        )
        assert calculate.call_count == 1
        for _ in range(3):
            assert current_cost_rate(data) == expected_rate
            projected_remaining_cost(data)
        calculate_rate.assert_called_once_with(Decimal(2000), expected)


async def test_price_changes_missing_values_and_source_reload_do_not_reuse_old_price(
    hass, setup_electricity_pro
):
    """Publish fresh prices to actual HA entities and accept a new source on reload."""
    entry = await setup_electricity_pro(
        price_value="1",
        power_value="2000",
        grid_fee_per_kwh=0.2,
        energy_tax_per_kwh=0.1,
        supplier_markup_per_kwh=0.1,
        good_price_threshold=1,
    )
    for price, expected in (
        ("2", Decimal("2.4")),
        ("unavailable", None),
        ("0", Decimal("0.4")),
        ("-1", Decimal("-0.6")),
    ):
        hass.states.async_set(
            "sensor.test_price", price, {"unit_of_measurement": "SEK/kWh"}
        )
        await hass.async_block_till_done()
        data = entry.runtime_data.data
        assert effective_price(data) == data.results.current_effective_price == expected
        assert current_cost_rate(data) == (None if expected is None else expected * 2)
        state = hass.states.get("sensor.electricity_pro_effective_price")
        advice = hass.states.get(
            "binary_sensor.electricity_pro_good_time_to_use_electricity"
        )
        if expected is None:
            assert state.state == "unavailable"
        else:
            assert Decimal(state.state) == expected
        assert advice.state == (
            "unavailable" if expected is None else "on" if expected <= 1 else "off"
        )

    hass.states.async_set(
        "sensor.replacement_price", "1", {"unit_of_measurement": "SEK/kWh"}
    )
    hass.config_entries.async_update_entry(
        entry,
        options={"price_entity": "sensor.replacement_price", "grid_fee_per_kwh": 0.7},
    )
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.data.results.current_effective_price == Decimal("1.9")
    hass.states.async_set("sensor.test_price", "99", {"unit_of_measurement": "SEK/kWh"})
    await hass.async_block_till_done()
    assert entry.runtime_data.data.results.current_effective_price == Decimal("1.9")


@pytest.mark.parametrize(
    "power,unit,expected",
    [
        ("1000", "W", Decimal("2")),
        ("0", "W", Decimal(0)),
        ("1.5", "kW", Decimal("3")),
        ("1.5", "W", Decimal("0.003")),
        ("-500", "W", None),
        ("unknown", "W", None),
        ("NaN", "W", None),
        ("inf", "W", None),
        ("1000", "A", None),
    ],
)
def test_cost_rate_preserves_normalized_power_and_unavailable_inputs(
    hass, power, unit, expected
):
    """Keep import/export, finite-value and W/kW semantics at the result boundary."""
    coordinator, _ = _coordinator(
        hass,
        "2",
        {"grid_fee_per_kwh": 0, "energy_tax_per_kwh": 0, "supplier_markup_per_kwh": 0},
    )
    hass.states.async_set("sensor.power", power, {"unit_of_measurement": unit})
    data = coordinator._read()
    assert data.results.current_cost_rate == expected
    assert current_cost_rate(data) == expected


def test_cost_rate_snapshot_retains_its_own_inputs_and_recovers_after_missing_power(
    hass,
):
    """Signed prices and unavailable readings must not reuse a previous result."""
    coordinator, _ = _coordinator(
        hass,
        "2",
        {"grid_fee_per_kwh": 0, "energy_tax_per_kwh": 0, "supplier_markup_per_kwh": 0},
    )
    first = coordinator._read()
    hass.states.async_set("sensor.power", "500", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.price", "-1", {"unit_of_measurement": "SEK/kWh"})
    second = coordinator._read()
    hass.states.async_set("sensor.power", "unavailable", {"unit_of_measurement": "W"})
    missing = coordinator._read()
    hass.states.async_set("sensor.power", "1500", {"unit_of_measurement": "W"})
    recovered = coordinator._read()
    assert current_cost_rate(first) == Decimal(4)
    assert current_cost_rate(second) == Decimal("-0.5")
    assert current_cost_rate(missing) is None
    assert current_cost_rate(recovered) == Decimal("-1.5")
    assert first.readings.current_power == Decimal(2000)
    assert second.readings.current_power == Decimal(500)


async def test_forecasts_keep_interval_prices_and_future_tariffs(hass, freezer):
    """A shared high-tariff live price cannot replace low-tariff future prices."""
    freezer.move_to(_NOW)
    await hass.config.async_set_time_zone("Europe/Stockholm")
    coordinator, _ = _coordinator(
        hass,
        "1",
        {
            "price_vat_treatment": "excluded",
            "price_vat_rate": 0,
            "grid_fee_per_kwh": 0.2,
            "grid_fee_high_per_kwh": 0.8,
            "energy_tax_per_kwh": 0.1,
            "supplier_markup_per_kwh": 0.1,
        },
    )
    coordinator.async_set_updated_data(coordinator._read())
    intervals = [
        ForecastInterval(
            start=_NOW + timedelta(hours=hour),
            end=_NOW + timedelta(hours=hour + 1),
            market_price=Decimal(price),
            currency="SEK",
            area="SE3",
        )
        for hour, price in ((0, "1"), (1, "0.4"), (2, "-0.5"))
    ]
    coordinator.forecast_intervals[:] = intervals
    coordinator._recalculate_forecast_insights()
    assert coordinator.data.results.current_effective_price == Decimal("2.0")
    assert [
        price.effective_price for price in coordinator.adaptive_forecast_prices
    ] == [Decimal("2.0"), Decimal("0.8"), Decimal("-0.1")]
    assert coordinator.cheapest_1h_window.start == intervals[2].start
    assert coordinator.cheapest_1h_window.average_scheduling_price == Decimal("-0.1")
    assert coordinator.forecast_intervals == intervals
    freezer.move_to(_NOW + timedelta(hours=1))
    coordinator.async_set_updated_data(coordinator._read())
    assert coordinator.data.results.current_effective_price == Decimal("1.4")
