"""The plan_flexible_load action: inputs, response, errors and translations."""

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import probatio as vol
import pytest
import yaml
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.template import Template
from homeassistant.helpers.translation import async_get_translations
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_mock_service,
)

from custom_components.electricity_pro.const import (
    ATTR_CONFIG_ENTRY_ID,
    DOMAIN,
    SERVICE_PLAN_FLEXIBLE_LOAD,
)
from custom_components.electricity_pro.forecast import NORDPOOL_MARKET_PRICE_METADATA
from custom_components.electricity_pro.pricing import VatTreatment

ROOT = Path(__file__).resolve().parents[1] / "custom_components/electricity_pro"
# 11:00 in Stockholm, before the next market day is requested.
NOW = datetime(2026, 12, 22, 10, tzinfo=UTC)


def source_prices(*per_kwh, start=NOW):
    """Return hourly Nord Pool-shaped prices per MWh."""
    return [
        {
            "start": (start + timedelta(hours=index)).isoformat(),
            "end": (start + timedelta(hours=index + 1)).isoformat(),
            "price": price * 1000,
        }
        for index, price in enumerate(per_kwh)
    ]


@pytest.fixture
async def forecast_entry(hass, setup_electricity_pro, freezer):
    """Set up six known hours with every configured price component."""
    await hass.config.async_set_time_zone("Europe/Stockholm")
    freezer.move_to(NOW)
    return await setup_electricity_pro(
        forecast_price_area="SE3",
        forecast_currency="SEK",
        forecast_nordpool_config_entry="nordpool-entry-id",
        forecast_intervals=source_prices(2, 1, 0.4, 0.4, 1, 2),
        grid_fee_per_kwh=0.2,
        energy_tax_per_kwh=0.5,
        supplier_markup_per_kwh=0.1,
    )


async def call(hass, entry, **data):
    """Call the action for one entry."""
    return await hass.services.async_call(
        DOMAIN,
        SERVICE_PLAN_FLEXIBLE_LOAD,
        {ATTR_CONFIG_ENTRY_ID: entry.entry_id, **data},
        blocking=True,
        return_response=True,
    )


async def test_returns_a_plan_in_local_time(hass, forecast_entry):
    """Times without an offset are Home Assistant local times."""
    response = await call(
        hass, forecast_entry, duration="02:00:00", deadline="2026-12-22 17:00:00"
    )
    prices = {
        key: response.pop(key)
        for key in ("average_scheduling_price", "latest_start_average_price")
    }
    assert response == {
        "status": "planned",
        "start": "2026-12-22T13:00:00+01:00",
        "end": "2026-12-22T15:00:00+01:00",
        "latest_start": "2026-12-22T15:00:00+01:00",
        "prices_until": "2026-12-22T17:00:00+01:00",
        "currency": "SEK",
        "area": "SE3",
        "price_components": [
            "energy_tax",
            "market_energy",
            "supplier_markup",
            "variable_grid_fee",
        ],
        "vat_treatment": "included",
        "price_completeness": "partial",
        "periods": [
            {
                "start": "2026-12-22T13:00:00+01:00",
                "end": "2026-12-22T15:00:00+01:00",
                "average_scheduling_price": prices["average_scheduling_price"],
            }
        ],
        "continuous_average_price": prices["average_scheduling_price"],
    }
    insight = forecast_entry.runtime_data.cheapest_2h_window
    assert prices["average_scheduling_price"] == pytest.approx(
        float(insight.average_scheduling_price)
    )
    assert prices["latest_start_average_price"] > prices["average_scheduling_price"] + 1
    json.dumps(response)


@pytest.fixture
async def two_valleys_entry(hass, setup_electricity_pro, freezer):
    """Set up six hours where the cheap ones are apart."""
    await hass.config.async_set_time_zone("Europe/Stockholm")
    freezer.move_to(NOW)
    return await setup_electricity_pro(
        forecast_price_area="SE3",
        forecast_currency="SEK",
        forecast_nordpool_config_entry="nordpool-entry-id",
        forecast_intervals=source_prices(2, 0.5, 2, 2, 1, 2),
    )


@pytest.mark.parametrize("max_periods", [2, 2.0, "2"])
async def test_an_allowed_pause_returns_both_periods(
    hass, two_valleys_entry, max_periods
):
    """Number selectors and templates may send a float or text."""
    response = await call(
        hass,
        two_valleys_entry,
        duration="02:00:00",
        deadline="2026-12-22 17:00:00",
        max_periods=max_periods,
    )
    first, second = response["periods"]
    assert (first["start"], first["end"]) == (
        "2026-12-22T12:00:00+01:00",
        "2026-12-22T13:00:00+01:00",
    )
    assert (second["start"], second["end"]) == (
        "2026-12-22T15:00:00+01:00",
        "2026-12-22T16:00:00+01:00",
    )
    assert (response["start"], response["end"]) == (first["start"], second["end"])
    assert response["latest_start"] == "2026-12-22T15:00:00+01:00"
    assert response["average_scheduling_price"] == pytest.approx(
        (first["average_scheduling_price"] + second["average_scheduling_price"]) / 2
    )
    assert response["continuous_average_price"] > response["average_scheduling_price"]
    json.dumps(response)


@pytest.mark.parametrize("choice", [{}, {"max_periods": 1}])
async def test_a_pause_must_be_requested(hass, two_valleys_entry, choice):
    response = await call(
        hass,
        two_valleys_entry,
        duration="02:00:00",
        deadline="2026-12-22 17:00:00",
        **choice,
    )
    assert len(response["periods"]) == 1
    assert response["average_scheduling_price"] == response["continuous_average_price"]


@pytest.mark.parametrize("max_periods", [0, 3, "many", None])
async def test_unsupported_number_of_periods(hass, forecast_entry, max_periods):
    with pytest.raises(vol.Invalid):
        await call(
            hass,
            forecast_entry,
            duration="02:00:00",
            deadline="2026-12-22 17:00:00",
            max_periods=max_periods,
        )


async def test_guide_lists_every_period(hass, two_valleys_entry):
    """The published template shows both periods in local time."""
    guide = (ROOT.parents[1] / "docs/guides/flexible-loads.md").read_text()
    template = guide.split("```jinja\n")[1].split("```")[0]
    plan = await call(
        hass,
        two_valleys_entry,
        duration="02:00:00",
        deadline="2026-12-22 17:00:00",
        max_periods=2,
    )
    text = Template(template, hass).async_render({"plan": plan})
    assert text.split() == ["12:00–13:00", "15:00–16:00"]


@pytest.mark.parametrize(
    "duration", [{"hours": 1, "minutes": 30}, "01:30:00", "01:30", 5400]
)
async def test_accepts_duration_formats_and_explicit_offsets(
    hass, forecast_entry, duration
):
    response = await call(
        hass,
        forecast_entry,
        duration=duration,
        deadline="2026-12-22T16:00:00+00:00",
        earliest_start="2026-12-22 14:00:00",
    )
    assert response["start"] == "2026-12-22T14:00:00+01:00"
    assert response["end"] == "2026-12-22T15:30:00+01:00"


async def test_unpublished_prices_wait_but_keep_the_latest_start(hass, forecast_entry):
    response = await call(
        hass, forecast_entry, duration="04:00:00", deadline="2026-12-23 07:00:00"
    )
    assert response["status"] == "waiting_for_prices"
    assert response["latest_start"] == "2026-12-23T03:00:00+01:00"
    assert response["prices_until"] == "2026-12-22T17:00:00+01:00"
    assert response["start"] is response["end"] is None
    assert response["average_scheduling_price"] is None
    assert response["periods"] == []
    assert response["continuous_average_price"] is None


async def test_configured_forecast_without_prices_waits(
    hass, setup_electricity_pro, freezer
):
    """A failed or late first retrieval is temporary, not an invalid request."""
    freezer.move_to(NOW)
    entry = await setup_electricity_pro(
        forecast_price_area="SE3",
        forecast_currency="SEK",
        forecast_nordpool_config_entry="nordpool-entry-id",
    )
    response = await call(
        hass, entry, duration="01:00:00", deadline=(NOW + timedelta(hours=3))
    )
    assert response["status"] == "waiting_for_prices"
    assert datetime.fromisoformat(response["latest_start"]) == NOW + timedelta(hours=2)
    assert {response[key] for key in ("prices_until", "currency", "vat_treatment")} == {
        None
    }


async def test_too_short_time_is_reported(hass, forecast_entry):
    response = await call(
        hass, forecast_entry, duration="04:00:00", deadline="2026-12-22 13:00:00"
    )
    assert response["status"] == "not_enough_time"
    assert response["latest_start"] == "2026-12-22T09:00:00+01:00"


async def test_does_not_change_states_or_forecast_results(hass, forecast_entry):
    coordinator = forecast_entry.runtime_data
    states = {state.entity_id: state for state in hass.states.async_all()}
    window = coordinator.cheapest_3h_window
    await call(
        hass, forecast_entry, duration="01:00:00", deadline="2026-12-22 17:00:00"
    )
    await hass.async_block_till_done()
    assert {state.entity_id: state for state in hass.states.async_all()} == states
    assert coordinator.cheapest_3h_window is window


@pytest.mark.parametrize(
    ("data", "key"),
    [
        ({"duration": "00:10:00"}, "load_duration_invalid"),
        ({"duration": "24:15:00"}, "load_duration_invalid"),
        ({"deadline": "2026-12-22 10:59:00"}, "load_deadline_passed"),
        ({"earliest_start": "2026-12-22 17:00:00"}, "load_earliest_start_invalid"),
    ],
)
async def test_invalid_requests_have_translated_errors(hass, forecast_entry, data, key):
    request = {"duration": "01:00:00", "deadline": "2026-12-22 17:00:00", **data}
    with pytest.raises(ServiceValidationError) as raised:
        await call(hass, forecast_entry, **request)
    assert raised.value.translation_domain == DOMAIN
    assert raised.value.translation_key == key


async def test_missing_forecast_setup_is_an_error(hass, setup_electricity_pro):
    entry = await setup_electricity_pro()
    with pytest.raises(ServiceValidationError) as raised:
        await call(hass, entry, duration="01:00:00", deadline="2099-01-01 00:00:00")
    assert raised.value.translation_key == "load_forecast_required"


async def test_unresolved_vat_is_an_error(hass, setup_electricity_pro, freezer):
    """Waiting could never resolve an incomplete VAT setting."""
    freezer.move_to(NOW)
    unknown_vat = replace(
        NORDPOOL_MARKET_PRICE_METADATA,
        scope=replace(NORDPOOL_MARKET_PRICE_METADATA.scope, vat=VatTreatment.UNKNOWN),
    )
    entry = await setup_electricity_pro(
        forecast_price_area="SE3",
        forecast_currency="SEK",
        forecast_nordpool_config_entry="nordpool-entry-id",
        forecast_intervals=source_prices(1, 1),
        forecast_pricing_metadata=unknown_vat,
    )
    with pytest.raises(ServiceValidationError) as raised:
        await call(hass, entry, duration="01:00:00", deadline=NOW + timedelta(hours=2))
    assert raised.value.translation_key == "load_vat_required"


@pytest.mark.parametrize("missing", ["duration", "deadline"])
async def test_required_fields(hass, forecast_entry, missing):
    request = {"duration": "01:00:00", "deadline": "2026-12-22 17:00:00"}
    del request[missing]
    with pytest.raises(vol.Invalid):
        await call(hass, forecast_entry, **request)


@pytest.mark.parametrize("kind", ["missing", "foreign", "unloaded"])
async def test_only_loaded_owned_entries_are_used(hass, setup_electricity_pro, kind):
    entry = await setup_electricity_pro()
    if kind == "unloaded":
        await hass.config_entries.async_unload(entry.entry_id)
    else:
        entry = MockConfigEntry(domain="other_domain")
        if kind == "foreign":
            entry.add_to_hass(hass)
    with pytest.raises(ServiceValidationError) as raised:
        await call(hass, entry, duration="01:00:00", deadline="2099-01-01 00:00:00")
    assert raised.value.translation_key == (
        "config_entry_not_loaded" if kind == "unloaded" else "config_entry_not_found"
    )


@pytest.mark.parametrize("language", ["en", "sv"])
async def test_every_field_is_translated(hass, setup_electricity_pro, language):
    await setup_electricity_pro()
    catalog = await async_get_translations(hass, language, "services", {DOMAIN})
    prefix = f"component.{DOMAIN}.services.{SERVICE_PLAN_FLEXIBLE_LOAD}"
    fields = yaml.safe_load((ROOT / "services.yaml").read_text())[
        SERVICE_PLAN_FLEXIBLE_LOAD
    ]["fields"]
    expected = {f"{prefix}.name", f"{prefix}.description"} | {
        f"{prefix}.fields.{field}.{text}"
        for field in fields
        for text in ("name", "description")
    }
    assert {key for key in catalog if key.startswith(prefix)} == expected
    assert all(catalog[key].strip() for key in expected)


def test_english_action_texts_match_the_source():
    source, english = (
        json.loads((ROOT / name).read_text())["services"]
        for name in ("strings.json", "translations/en.json")
    )
    assert source == english


@pytest.mark.parametrize(
    ("deadline", "expected"),
    [
        (
            "2026-12-22 17:00:00",
            "Start 2026-12-22 13:00. Average 1.2 SEK/kWh, compared with"
            " 2.3 for the latest start.",
        ),
        ("2026-12-23 07:00:00", "Latest start 2026-12-23 05:00."),
        ("2026-12-22 12:00:00", "There is not enough time before the deadline."),
    ],
)
async def test_guide_example_reports_every_status(
    hass, forecast_entry, deadline, expected
):
    """The published script runs unchanged and only creates a notification."""
    guide = (ROOT.parents[1] / "docs/guides/flexible-loads.md").read_text()
    script = yaml.safe_load(guide.split("```yaml\n")[1].split("```")[0])
    notifications = async_mock_service(hass, "persistent_notification", "create")
    assert await async_setup_component(hass, "script", {"script": {"plan": script}})
    await hass.services.async_call(
        "script",
        "plan",
        {"duration": {"hours": 2}, "deadline": deadline},
        blocking=True,
    )
    assert len(notifications) == 1
    assert " ".join(notifications[0].data["message"].split()).endswith(expected)
