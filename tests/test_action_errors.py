"""Known action failures use HA exception translations without changing state."""

from collections import Counter
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from decimal import Decimal
import json
from pathlib import Path
from string import Formatter
from unittest.mock import PropertyMock, patch

import pytest
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.translation import async_get_translations

from custom_components.electricity_pro.const import DOMAIN
from custom_components.electricity_pro.exceptions import ActionValidationError
from custom_components.electricity_pro.forecast import ForecastInterval

ROOT = Path(__file__).resolve().parents[1] / "custom_components/electricity_pro"
ERROR_KEYS = {
    "config_entry_not_found",
    "config_entry_not_loaded",
    "config_entry_must_be_loaded",
    "forecast_unavailable",
    "forecast_mixed_metadata",
    "forecast_conflicting_duplicates",
    "forecast_overlapping_intervals",
    "lifetime_energy_required",
    "energy_reading_required_to_confirm",
    "energy_reading_required_to_reset",
    "flow_source_mismatch",
    "flow_energy_reading_required",
    "load_forecast_required",
    "load_vat_required",
    "load_duration_invalid",
    "load_deadline_passed",
    "load_earliest_start_invalid",
}


async def test_retained_actions_register_without_parked_invoice_action(hass):
    from custom_components.electricity_pro import async_setup

    assert await async_setup(hass, {})
    assert set(hass.services.async_services()[DOMAIN]) == {
        "get_market_price_forecast",
        "reset_monthly_energy",
        "confirm_meter_reset",
        "confirm_flow_meter_reset",
        "plan_flexible_load",
    }


def messages(filename):
    return {
        key: value["message"]
        for key, value in json.loads((ROOT / filename).read_text())[
            "exceptions"
        ].items()
    }


def placeholders(message):
    return Counter(
        (name, spec, conversion)
        for _, name, spec, conversion in Formatter().parse(message)
        if name is not None
    )


def test_action_error_resources_cover_keys_values_and_placeholders():
    source = messages("strings.json")
    english = messages("translations/en.json")
    swedish = messages("translations/sv.json")
    assert source.keys() == english.keys() == swedish.keys() == ERROR_KEYS
    assert english == source
    for key in source:
        assert source[key].strip()
        assert swedish[key].strip()
        assert placeholders(source[key]) == placeholders(swedish[key])


@pytest.mark.parametrize("language", ["en", "sv"])
async def test_action_errors_load_and_render_through_ha(
    hass, setup_electricity_pro, language
):
    await setup_electricity_pro()
    catalog = await async_get_translations(hass, language, "exceptions", {DOMAIN})
    expected = messages(f"translations/{language}.json")
    for key in ERROR_KEYS:
        text = catalog[f"component.{DOMAIN}.exceptions.{key}.message"]
        assert text.format() == expected[key]


def invalid_forecast(case):
    start = datetime(2026, 11, 28, 12, tzinfo=UTC)
    first = ForecastInterval(
        start, start + timedelta(hours=1), Decimal(1), "SEK", "SE3"
    )
    if case == "forecast_mixed_metadata":
        second = ForecastInterval(
            first.end, first.end + timedelta(hours=1), Decimal(1), "EUR", "SE3"
        )
    elif case == "forecast_conflicting_duplicates":
        second = ForecastInterval(first.start, first.end, Decimal(2), "SEK", "SE3")
    else:
        second = ForecastInterval(
            start + timedelta(minutes=30),
            start + timedelta(hours=2),
            Decimal(1),
            "SEK",
            "SE3",
        )
    return [first, second]


@pytest.mark.parametrize(
    ("key", "action", "message"),
    [
        (
            "forecast_unavailable",
            "get_market_price_forecast",
            "Market-price forecast is unavailable",
        ),
        (
            "forecast_mixed_metadata",
            "get_market_price_forecast",
            "Forecast series contains mixed metadata",
        ),
        (
            "forecast_conflicting_duplicates",
            "get_market_price_forecast",
            "Forecast series contains conflicting duplicates",
        ),
        (
            "forecast_overlapping_intervals",
            "get_market_price_forecast",
            "Forecast series contains overlapping intervals",
        ),
        (
            "lifetime_energy_required",
            "confirm_meter_reset",
            "This action requires a lifetime accumulated energy source",
        ),
        (
            "energy_reading_required_to_confirm",
            "confirm_meter_reset",
            "A valid energy reading is required before confirming",
        ),
        (
            "energy_reading_required_to_reset",
            "reset_monthly_energy",
            "A valid energy reading is required before resetting",
        ),
        (
            "flow_source_mismatch",
            "confirm_flow_meter_reset",
            "Select the currently configured directional energy source",
        ),
        (
            "flow_energy_reading_required",
            "confirm_flow_meter_reset",
            "A valid fresh lifetime energy reading is required",
        ),
    ],
)
async def test_known_action_failures_keep_messages_causes_and_do_not_save(
    hass, freezer, setup_electricity_pro, key, action, message
):
    freezer.move_to("2026-11-28T12:00:00Z")
    settings = {}
    if key == "lifetime_energy_required":
        settings.update(energy_value="10", energy_source_type="daily")
    elif key == "energy_reading_required_to_confirm":
        settings.update(energy_value="unavailable", energy_source_type="lifetime")
    elif action == "confirm_flow_meter_reset":
        settings["include_flow_sources"] = True
    entry = await setup_electricity_pro(**settings)
    coordinator = entry.runtime_data
    data = {"config_entry_id": entry.entry_id}
    if action != "get_market_price_forecast":
        data["confirm_reset"] = True
    if action == "confirm_flow_meter_reset":
        data.update(
            channel="production",
            source_entity="sensor.other_energy"
            if key == "flow_source_mismatch"
            else entry.data["production_energy_entity"],
        )
    # Inject invalid cached series only for serializer-failure cases. All other
    # cases use the real sources and coordinator validation without backend mocks.
    patcher = (
        patch.object(
            type(coordinator._forecast_cache),
            "intervals",
            new_callable=PropertyMock,
            return_value=invalid_forecast(key),
        )
        if key.startswith("forecast_") and key != "forecast_unavailable"
        else nullcontext()
    )
    with patcher, patch.object(coordinator._store, "async_save") as save:
        with pytest.raises(ServiceValidationError) as raised:
            await hass.services.async_call(
                DOMAIN,
                action,
                data,
                blocking=True,
                return_response=action == "get_market_price_forecast",
            )
        save.assert_not_awaited()
    error = raised.value
    assert str(error) == message
    assert error.translation_domain == DOMAIN
    assert error.translation_key == key
    assert error.translation_placeholders is None
    assert isinstance(error.__cause__, ActionValidationError)
    assert isinstance(error.__cause__, ValueError)
    assert str(error.__cause__) == message
    assert error.__cause__.translation_key == key
