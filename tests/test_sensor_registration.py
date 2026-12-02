"""Lock configured sensor exposure and static forecast identity and metadata."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.helpers import entity_registry as er
from homeassistant.util import slugify
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.electricity_pro.const import DOMAIN
from custom_components.electricity_pro.coordinator import ElectricityProCoordinator
from custom_components.electricity_pro.forecast import ForecastInterval
from custom_components.electricity_pro.sensor import (
    ElectricityProPriceDirectionSensor,
    async_setup_entry as setup_sensors,
)

BASE = {
    "current_power",
    "peak_power_today",
    "peak_power_time_today",
    "estimated_base_load",
    "average_power_today",
}
PRICE = {
    "current_price",
    "current_supplier_price",
    "current_cost_rate",
    "effective_price",
    "remaining_cost_today",
    "consumption_timing_score_yesterday",
}
ENERGY = {"current_energy", "energy_this_month"}
EXTERNAL = {"cost_today", "cost_this_month"}
LOCAL = EXTERNAL | {
    "consumption_weighted_average_price_today",
    "total_supplier_cost_this_month",
}
MONTHLY = {
    "total_cost_today",
    "total_cost_this_month",
    "monthly_variable_cost_history",
}
FORECAST = (
    "current_market_price",
    "average_market_price_today",
    "cheapest_1h_window_start",
    "cheapest_2h_window_start",
    "cheapest_3h_window_start",
    "cheapest_1h_window_average_effective_price",
    "cheapest_2h_window_average_effective_price",
    "cheapest_3h_window_average_effective_price",
    "price_direction",
)
VARIABLE = {
    "variable_cost_market_energy_this_month",
    "variable_cost_supplier_markup_this_month",
    "variable_cost_energy_tax_this_month",
    "variable_cost_variable_grid_fee_this_month",
    "variable_cost_supplier_price_this_month",
    "variable_cost_bundled_price_this_month",
}
FLOWS = {
    f"{channel}_{period}"
    for channel in ("production", "grid_export", "household")
    for period in ("power", "today", "this_month")
}
EXPORT = {"export_compensation_today", "export_compensation_this_month"}
MEASUREMENTS = {
    "current_l1",
    "current_l2",
    "current_l3",
    "voltage_l1",
    "voltage_l2",
    "voltage_l3",
    "monthly_peak_hour_consumption",
    "monthly_peak_hour_time",
    "fixed_supplier_fee_this_month",
    "fixed_grid_fee_this_month",
}
PRICE_CONFIG = {
    "price_entity": "sensor.price",
    "pricing_strategy": "supplier_contracted_price",
    "price_included_components": ["market_energy"],
    "price_vat_treatment": "included",
    "price_completeness": "partial",
}
ENERGY_CONFIG = {"energy_entity": "sensor.energy", "energy_source_type": "lifetime"}
FORECAST_CONFIG = {
    "forecast_nordpool_config_entry": "nordpool-entry-id",
    "forecast_price_area": "SE3",
    "forecast_currency": "SEK",
    "price_vat_rate": 0,
}
FLOW_CONFIG = {
    f"{channel}_{quantity}_entity": f"sensor.{channel}_{quantity}"
    for channel in ("production", "grid_export", "household")
    for quantity in ("power", "energy")
} | {"flow_compatibility_enabled": True}


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations():
    """Let recorder_mode prepare the database before creating and enabling HA."""


@pytest.fixture(params=[False, True], ids=["without-recorder", "with-recorder"])
async def recorder_mode(async_test_recorder, hass, enable_custom_integrations, request):
    if request.param:
        async with async_test_recorder(hass):
            yield True
    else:
        yield False


def seed_sources(hass):
    for entity, value, unit in (
        ("power", "800", "W"),
        ("price", "1.25", "SEK/kWh"),
        ("energy", "10", "kWh"),
        ("cost", "12.5", "SEK"),
        ("current", "2", "A"),
        ("voltage", "230", "V"),
        ("peak_energy", "3", "kWh"),
    ):
        hass.states.async_set(f"sensor.{entity}", value, {"unit_of_measurement": unit})
    hass.states.async_set("sensor.peak_time", "2026-11-29T10:00:00+00:00")
    for channel in ("production", "grid_export", "household"):
        hass.states.async_set(
            f"sensor.{channel}_power", "0", {"unit_of_measurement": "W"}
        )
        hass.states.async_set(
            f"sensor.{channel}_energy", "100", {"unit_of_measurement": "kWh"}
        )


@pytest.mark.parametrize(
    "readings_available", [False, True], ids=["missing-inputs", "live-inputs"]
)
@pytest.mark.parametrize(
    ("data", "options", "expected", "has_monthly", "has_forecast_data"),
    [
        pytest.param({}, {}, BASE, False, False, id="minimal"),
        pytest.param(PRICE_CONFIG, {}, BASE | PRICE, False, False, id="price-only"),
        pytest.param(ENERGY_CONFIG, {}, BASE | ENERGY, False, False, id="energy-only"),
        pytest.param(
            PRICE_CONFIG | ENERGY_CONFIG,
            {},
            BASE | PRICE | ENERGY | LOCAL | MONTHLY,
            True,
            False,
            id="local-costs",
        ),
        pytest.param(
            {"accumulated_cost_today_entity": "sensor.cost"},
            {},
            BASE | EXTERNAL,
            False,
            False,
            id="external-cost-only",
        ),
        pytest.param(
            PRICE_CONFIG
            | ENERGY_CONFIG
            | {
                "accumulated_cost_today_entity": "sensor.cost",
                "fixed_supplier_fee_monthly": 0,
            },
            {},
            BASE | PRICE | ENERGY | LOCAL | MONTHLY | {"fixed_supplier_fee_this_month"},
            True,
            False,
            id="external-costs-zero-fee",
        ),
        pytest.param(
            PRICE_CONFIG
            | ENERGY_CONFIG
            | {"accumulated_cost_today_entity": "sensor.cost"},
            {"accumulated_cost_today_entity": None},
            BASE | PRICE | ENERGY | LOCAL | MONTHLY,
            True,
            False,
            id="cleared-external-cost",
        ),
        pytest.param(
            FORECAST_CONFIG, {}, BASE | set(FORECAST), False, False, id="empty-forecast"
        ),
        pytest.param(
            FORECAST_CONFIG,
            {},
            BASE | set(FORECAST),
            False,
            True,
            id="available-forecast",
        ),
        pytest.param(
            FORECAST_CONFIG | {"good_price_threshold": 0},
            {},
            BASE | set(FORECAST) | {"next_inexpensive_1h_window_start"},
            False,
            False,
            id="zero-threshold-empty-forecast",
        ),
        pytest.param(
            FORECAST_CONFIG | {"good_price_threshold": 0},
            {"good_price_threshold": None},
            BASE | set(FORECAST),
            False,
            False,
            id="cleared-threshold",
        ),
        pytest.param(
            FORECAST_CONFIG | {"good_price_threshold": 0},
            {"forecast_nordpool_config_entry": None},
            BASE | set(FORECAST),
            False,
            False,
            id="cleared-forecast-with-threshold",
        ),
        pytest.param(
            FORECAST_CONFIG,
            {"forecast_nordpool_config_entry": None},
            BASE | set(FORECAST),
            False,
            False,
            id="null-forecast-binding",
        ),
        pytest.param(
            FORECAST_CONFIG,
            {"forecast_nordpool_config_entry": ""},
            BASE | set(FORECAST),
            False,
            False,
            id="empty-forecast-binding",
        ),
        pytest.param(
            PRICE_CONFIG,
            {"price_entity": None},
            BASE | PRICE,
            False,
            False,
            id="null-price-binding",
        ),
        pytest.param(
            FLOW_CONFIG,
            {},
            BASE | FLOWS | EXPORT | {"flow_power_compatibility"},
            False,
            False,
            id="all-flows-diagnostic",
        ),
        pytest.param(
            FLOW_CONFIG,
            {
                "production_power_entity": "",
                "grid_export_energy_entity": None,
                "flow_compatibility_enabled": False,
            },
            BASE
            | (
                FLOWS
                - {"production_power", "grid_export_today", "grid_export_this_month"}
            ),
            False,
            False,
            id="cleared-flow-bindings",
        ),
        pytest.param(
            PRICE_CONFIG
            | ENERGY_CONFIG
            | FORECAST_CONFIG
            | FLOW_CONFIG
            | {
                **{f"current_l{phase}_entity": "sensor.current" for phase in (1, 2, 3)},
                **{f"voltage_l{phase}_entity": "sensor.voltage" for phase in (1, 2, 3)},
                "monthly_peak_hour_consumption_entity": "sensor.peak_energy",
                "monthly_peak_hour_time_entity": "sensor.peak_time",
                "fixed_supplier_fee_monthly": 0,
                "fixed_grid_fee_monthly": 0,
            },
            {},
            BASE
            | PRICE
            | ENERGY
            | LOCAL
            | MONTHLY
            | set(FORECAST)
            | FLOWS
            | EXPORT
            | MEASUREMENTS
            | {"flow_power_compatibility"},
            True,
            True,
            id="all-groups",
        ),
    ],
)
async def test_sensor_registration_matrix(
    recorder_mode,
    hass,
    freezer,
    readings_available,
    data,
    options,
    expected,
    has_monthly,
    has_forecast_data,
):
    """Observe real registry exposure and capture construction via a public coordinator."""
    freezer.move_to("2026-11-29T12:00:00+00:00")
    await hass.config.async_set_time_zone("UTC")
    if readings_available:
        seed_sources(hass)
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Electricity Pro",
        data={"power_entity": "sensor.power", **data},
        options=options,
    )
    entry.add_to_hass(hass)
    intervals = (
        [
            ForecastInterval(
                datetime(2026, 11, 29, hour, tzinfo=UTC),
                datetime(2026, 11, 29, hour, tzinfo=UTC) + timedelta(hours=1),
                Decimal("0.5"),
                "SEK",
                "SE3",
            )
            for hour in range(24)
        ]
        if has_forecast_data
        else []
    )
    with patch(
        "custom_components.electricity_pro.coordinator.async_get_nordpool_forecast_intervals_for_date",
        AsyncMock(return_value=intervals),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    expected = expected | (VARIABLE if recorder_mode and has_monthly else set())
    registry = er.async_get(hass)
    registered = {
        row.unique_id.removeprefix(f"{entry.entry_id}_"): row
        for row in er.async_entries_for_config_entry(registry, entry.entry_id)
        if row.domain == "sensor"
    }
    assert registered.keys() == expected
    names = json.loads(
        (
            Path(__file__).parents[1] / "custom_components/electricity_pro/strings.json"
        ).read_text()
    )["entity"]["sensor"]
    fixed_ids = {key for key in FORECAST if "average_effective_price" in key} | EXPORT
    for key, row in registered.items():
        object_id = key if key in fixed_ids else slugify(names[key]["name"])
        assert row.entity_id == f"sensor.{DOMAIN}_{object_id}"
        assert row.unique_id == f"{entry.entry_id}_{key}"
        assert row.translation_key == key
        assert row.disabled_by is None
        assert hass.states.get(row.entity_id) is not None

    coordinator = entry.runtime_data

    class PublicCoordinator:
        def __getattr__(self, name):
            assert not name.startswith("_"), f"Private coordinator access: {name}"
            return getattr(coordinator, name)

    # Capture a construction pass without adding duplicate entities to HA.
    entry.runtime_data = PublicCoordinator()
    entities = []
    try:
        await setup_sensors(hass, entry, entities.extend)
    finally:
        entry.runtime_data = coordinator
    assert {entity.entity_description.key for entity in entities} == expected
    forecast = [
        entity for entity in entities if entity.entity_description.key in FORECAST
    ]
    assert [entity.entity_description.key for entity in forecast] == (
        list(FORECAST) if set(FORECAST) <= expected else []
    )
    for entity in forecast:
        key = entity.entity_description.key
        timestamp = key.endswith("window_start")
        direction = key == "price_direction"
        assert entity.unique_id == f"{entry.entry_id}_{key}"
        assert entity.translation_key == key
        name = names[key]["name"]
        if "average_effective_price" in key:
            hours = key.split("_")[1]
            name = f"Cheapest {hours} window average scheduling price"
        assert entity.entity_description.name == name
        assert entity.device_class == (
            "timestamp" if timestamp else "enum" if direction else None
        )
        assert entity.options == (
            ["rising", "falling", "stable"] if direction else None
        )
        assert (
            hass.states.get(registered[key].entity_id).attributes.get("options")
            == entity.options
        )
        assert entity.state_class == (
            "measurement"
            if key in {"current_market_price", "average_market_price_today"}
            else None
        )
        assert entity.native_unit_of_measurement == (
            "SEK/kWh" if has_forecast_data and not timestamp and not direction else None
        )
        assert entity.suggested_display_precision == (
            None
            if timestamp or direction
            else 3
            if key == "average_market_price_today"
            else 2
        )
        assert entity.entity_registry_enabled_default is True
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_price_direction_options_are_isolated_between_instances(hass):
    """One entity's mutable enum options must not leak into other entities."""
    entry = MockConfigEntry(domain=DOMAIN, data={"power_entity": "sensor.power"})
    entry.add_to_hass(hass)
    coordinator = ElectricityProCoordinator(hass, entry)
    first = ElectricityProPriceDirectionSensor(coordinator, entry)
    second = ElectricityProPriceDirectionSensor(coordinator, entry)
    first_options = first.options
    second_options = second.options
    assert first_options == second_options == ["rising", "falling", "stable"]
    assert isinstance(first_options, list)
    assert isinstance(second_options, list)

    first_options.append("unexpected")
    try:
        assert second_options == ["rising", "falling", "stable"]
        third = ElectricityProPriceDirectionSensor(coordinator, entry)
        assert third.options == ["rising", "falling", "stable"]
    finally:
        first_options.pop()
