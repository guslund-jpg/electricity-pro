"""Exercise the maintained dashboard's signed export cards without fallbacks."""

from pathlib import Path

import pytest
import yaml

from tests.test_dashboard_examples import _walk

DASHBOARDS = Path(__file__).parents[1] / "examples" / "dashboards"
PREFIX = "sensor.electricity_pro_"


@pytest.fixture(params=sorted(DASHBOARDS.glob("*.yaml")), ids=lambda p: p.stem)
def dashboard(request):
    return yaml.safe_load(request.param.read_text())


def visible(conditions, hass):
    """Evaluate frontend state/or guards, including absent = unknown."""

    def check(condition):
        if condition["condition"] == "or":
            return any(check(child) for child in condition["conditions"])
        assert condition["condition"] == "state"
        state = hass.states.get(condition["entity"])
        return (state.state if state is not None else "unknown") != condition[
            "state_not"
        ]

    return all(check(condition) for condition in conditions)


def amount_card(dashboard, period):
    entity = PREFIX + "export_compensation_" + period
    view = next(v for v in dashboard["views"] if v["path"] == "energy")
    return next(
        c
        for c in _walk(view)
        if isinstance(c, dict) and c.get("card", {}).get("entity") == entity
    )


@pytest.mark.parametrize("period", ["today", "this_month"])
@pytest.mark.parametrize(
    "state", [None, "unknown", "unavailable", "0", "-0.40", "1.25"]
)
async def test_export_cards_keep_signed_state_currency_and_missing_data(
    hass, dashboard, period, state
):
    card = amount_card(dashboard, period)
    entity = card["card"]["entity"]
    if state is not None:
        hass.states.async_set(entity, state, {"unit_of_measurement": "EUR"})
    assert visible(card["conditions"], hass) == (
        state not in (None, "unknown", "unavailable")
    )
    assert card["card"]["tap_action"] == {"action": "more-info"}
    assert card["card"]["type"] == "custom:mushroom-entity-card"
    assert (
        not {"content", "primary", "secondary", "unit", "state"} & card["card"].keys()
    )
    if state not in (None, "unknown", "unavailable"):
        reading = hass.states.get(entity)
        assert reading.state == state
        assert reading.attributes["unit_of_measurement"] == "EUR"


@pytest.mark.parametrize("period", ["today", "this_month"])
@pytest.mark.parametrize(
    "source_status", [None, "invalid_or_missing_source", "waiting_for_baseline"]
)
@pytest.mark.parametrize("enabled", [False, True])
async def test_booked_amount_survives_source_gap_and_disabled_price(
    hass, dashboard, period, source_status, enabled
):
    card = amount_card(dashboard, period)
    entity = card["card"]["entity"]
    hass.states.async_set(
        entity,
        "1.25",
        {
            "source_status": source_status,
            "fixed_export_price_enabled": enabled,
            "unit_of_measurement": "EUR",
            "observed_export_kwh": "3",
            "priced_export_kwh": "1",
        },
    )
    assert visible(card["conditions"], hass)
    assert hass.states.get(entity).state == "1.25"
    # Status and coverage remain accessible through More info; the card does
    # not calculate a replacement amount or deduct it from import costs.
    assert card["card"]["tap_action"] == {"action": "more-info"}
    assert "float" not in str(card) and "SEK" not in str(card)


async def test_day_rollover_does_not_reuse_month_or_previous_day(hass, dashboard):
    daily = amount_card(dashboard, "today")
    monthly = amount_card(dashboard, "this_month")
    day, month = (card["card"]["entity"] for card in (daily, monthly))
    hass.states.async_set(day, "5.12")
    hass.states.async_set(month, "25.12")
    hass.states.async_set(day, "unavailable")
    assert not visible(daily["conditions"], hass)
    assert visible(monthly["conditions"], hass)
    hass.states.async_set(day, "0")
    assert visible(daily["conditions"], hass)
