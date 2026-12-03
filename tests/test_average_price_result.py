"""Characterize achieved-price selection and lifecycle overlays before extraction."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.electricity_pro.calculations import (
    calculate_consumption_weighted_average_price,
)
from custom_components.electricity_pro.coordinator import ElectricityProCoordinator
from custom_components.electricity_pro.data import (
    ElectricityProData,
    IntegrationResults,
)
from custom_components.electricity_pro.price_results import (
    with_consumption_weighted_average_price,
)
from custom_components.electricity_pro.sensor import (
    SENSOR_DESCRIPTIONS,
    ElectricityProSensor,
    consumption_weighted_average_price,
)


def _data(hass, updates):
    entry = MockConfigEntry(
        domain="electricity_pro", data={"power_entity": "sensor.power"}
    )
    inputs = ElectricityProCoordinator(hass, entry)._provider.read()
    data = ElectricityProData(
        readings=inputs.readings,
        context=replace(
            inputs.context, grid_fee_per_kwh=D("0.25"), energy_tax_per_kwh=D("0.10")
        ),
        results=replace(
            IntegrationResults.from_inputs(inputs),
            **{
                "accumulated_cost_today": D(12),
                "accumulated_cost_today_unit": "SEK",
                "current_energy": D(10),
                "current_energy_unit": "kWh",
                "energy_today_period_complete": True,
                "local_effective_cost_today": D("8.6000"),
                "local_priced_energy_today": D("4.3000"),
                **updates,
            },
        ),
    )
    return replace(
        data,
        results=with_consumption_weighted_average_price(data.results, data.context),
    )


@pytest.mark.parametrize(
    "updates,expected",
    [
        ({}, D("1.55")),
        ({"current_energy": D(10000), "current_energy_unit": "Wh"}, D("1.55")),
        ({"accumulated_cost_today": D(0)}, D("0.35")),
        ({"accumulated_cost_today": D(-1)}, None),
        ({"accumulated_cost_today": None}, None),
        ({"current_energy": D(0)}, None),
        ({"current_energy": None}, None),
        ({"current_energy_unit": "MWh"}, None),
        ({"energy_today_period_complete": False}, None),
        ({"local_cost_estimate": True}, D(2)),
        ({"local_cost_estimate": True, "energy_today_period_complete": False}, D(2)),
        ({"local_cost_estimate": True, "local_effective_cost_today": D(0)}, D(0)),
        ({"local_cost_estimate": True, "local_effective_cost_today": D("-8.6")}, D(-2)),
        ({"local_cost_estimate": True, "local_priced_energy_today": D(0)}, None),
        ({"local_cost_estimate": True, "local_priced_energy_today": None}, None),
        ({"local_cost_estimate": True, "local_effective_cost_today": None}, None),
        (
            {
                "local_cost_estimate": True,
                "local_effective_cost_today": D(1),
                "local_priced_energy_today": D(3),
            },
            D("0.3333333333333333333333333333"),
        ),
    ],
)
def test_achieved_average_retains_local_external_coverage_and_precision(
    hass, updates, expected
):
    data = _data(hass, updates)
    assert data.results.consumption_weighted_average_price_today == expected
    assert consumption_weighted_average_price(data) == expected


async def _coordinator(hass, freezer, *, external, start, recorder=False):
    await hass.config.async_set_time_zone("Europe/Stockholm")
    freezer.move_to(start)
    if recorder:
        # Select the existing Recorder-enabled branch without starting a database.
        hass.config.components.add("recorder")
    for name, value, unit in (
        ("power", "1000", "W"),
        ("price", "2", "SEK/kWh"),
        ("energy", "1000", "kWh"),
        ("cost", "4", "SEK"),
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
            "price_vat_treatment": "included",
            "price_completeness": "partial",
            "supplier_markup_per_kwh": 0,
            "grid_fee_per_kwh": 0.1,
            "energy_tax_per_kwh": 0.2,
        },
    )
    subject = ElectricityProCoordinator(hass, entry)
    subject.async_set_updated_data(subject._read())
    # Model a previously established complete-day lifetime baseline.
    subject._energy_today_period_complete = True
    freezer.move_to(start + timedelta(minutes=5))
    hass.states.async_set("sensor.energy", "1002", {"unit_of_measurement": "kWh"})
    subject.async_set_updated_data(subject._read())
    assert consumption_weighted_average_price(subject.data) == D("2.3")
    return subject, entry


@pytest.mark.parametrize("external", [False, True], ids=["local", "external"])
@pytest.mark.parametrize(
    "recorder", [False, True], ids=["without-recorder", "with-recorder"]
)
@pytest.mark.parametrize("month_boundary", [False, True], ids=["day", "month"])
async def test_rollover_reselects_the_average_from_the_existing_overlay(
    hass, freezer, external, recorder, month_boundary
):
    start = datetime(2026, 11, 30 if month_boundary else 29, 22, 50, tzinfo=UTC)
    subject, _ = await _coordinator(
        hass, freezer, external=external, start=start, recorder=recorder
    )
    before = subject.data
    midnight = start + timedelta(minutes=10)
    freezer.move_to(midnight)
    subject._async_daily_rollover(midnight)
    expected = None if external or (month_boundary and recorder) else D("2.3")
    assert consumption_weighted_average_price(subject.data) == expected
    assert subject.data.results.current_energy == 0
    assert consumption_weighted_average_price(before) == D("2.3")

    freezer.move_to(midnight + timedelta(minutes=5))
    hass.states.async_set("sensor.energy", "1003", {"unit_of_measurement": "kWh"})
    hass.states.async_set("sensor.cost", "2", {"unit_of_measurement": "SEK"})
    subject.async_set_updated_data(subject._read())
    assert consumption_weighted_average_price(subject.data) == D("2.3")


@pytest.mark.parametrize("external", [False, True], ids=["local", "external"])
@pytest.mark.parametrize("action", ["monthly-reset", "meter-reset", "restart"])
async def test_average_survives_actions_and_restore_without_reusing_an_old_day(
    hass, freezer, external, action
):
    start = datetime(2026, 11, 30, 12, tzinfo=UTC)
    subject, entry = await _coordinator(hass, freezer, external=external, start=start)
    before = subject.data
    with patch.object(subject._store, "async_save"):
        if action == "monthly-reset":
            await subject.async_reset_monthly_energy()
        elif action == "meter-reset":
            await subject.async_confirm_meter_reset()
        else:
            stored = subject._statistics_data()
            restored = ElectricityProCoordinator(hass, entry)
            with patch.object(restored._store, "async_load", return_value=stored):
                await restored._async_restore_statistics()
            subject = restored
            subject.async_set_updated_data(subject._read())
    expected = None if external and action == "meter-reset" else D("2.3")
    assert consumption_weighted_average_price(subject.data) == expected
    assert consumption_weighted_average_price(before) == D("2.3")


@pytest.mark.parametrize("external", [False, True], ids=["local", "external"])
async def test_average_is_composed_once_from_selected_results_not_entity_reads(
    hass, freezer, external
):
    subject, entry = await _coordinator(
        hass, freezer, external=external, start=datetime(2026, 11, 30, 12, tzinfo=UTC)
    )
    with (
        patch(
            "custom_components.electricity_pro.coordinator.with_consumption_weighted_average_price",
            wraps=with_consumption_weighted_average_price,
        ) as compose,
        patch(
            "custom_components.electricity_pro.price_results.calculate_consumption_weighted_average_price",
            wraps=calculate_consumption_weighted_average_price,
        ) as calculate,
    ):
        data = subject._read()
        subject.async_set_updated_data(data)
        selected = compose.call_args.args[0]
        assert selected.current_energy == D(2)
        assert selected.accumulated_cost_today == D(4)
        assert data.results.consumption_weighted_average_price_today == D("2.3")
        description = next(
            item
            for item in SENSOR_DESCRIPTIONS
            if item.key == "consumption_weighted_average_price_today"
        )
        sensor = ElectricityProSensor(subject, entry, description)
        for _ in range(3):
            assert sensor.native_value == D("2.3")
            assert sensor.available is True
            assert sensor.native_unit_of_measurement == "SEK/kWh"
            _ = sensor.extra_state_attributes
        compose.assert_called_once()
        assert calculate.call_count == (1 if external else 0)
        assert (
            "consumption_weighted_average_price_today" not in subject._statistics_data()
        )
