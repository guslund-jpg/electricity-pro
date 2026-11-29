"""Keep the published Good Time entity compatible with on/off automations."""

import pytest
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.electricity_pro.pricing import PriceCompleteness

GOOD_TIME = "binary_sensor.electricity_pro_good_time_to_use_electricity"
TARGET = "switch.test_dehumidifier"


@pytest.mark.parametrize("mode", ["fixed", "adaptive"])
@pytest.mark.parametrize("initial_price", ["0.80", "1.20", "unavailable"])
async def test_good_time_controls_on_off_automation(
    hass, freezer, setup_electricity_pro, mode, initial_price
):
    """Startup and state changes retain commands; missing prices cause no command."""
    freezer.move_to("2026-09-07T12:30:00+00:00")
    turn_on = async_mock_service(hass, "switch", "turn_on")
    turn_off = async_mock_service(hass, "switch", "turn_off")
    entry = await setup_electricity_pro(
        price_value=initial_price,
        price_completeness=PriceCompleteness.COMPLETE,
        good_price_mode=mode,
        good_price_threshold=1.0,
    )
    registry = er.async_get(hass)
    original = registry.async_get(GOOD_TIME)
    assert original.unique_id == f"{entry.entry_id}_good_time_to_use_electricity"
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": [
                {
                    "alias": "Good Time on/off consumer",
                    "triggers": [
                        {"trigger": "state", "entity_id": GOOD_TIME, "to": ["on"]},
                        {"trigger": "state", "entity_id": GOOD_TIME, "to": ["off"]},
                        {"trigger": "homeassistant", "event": "start"},
                    ],
                    "actions": [
                        {
                            "choose": [
                                {
                                    "conditions": [
                                        {
                                            "condition": "state",
                                            "entity_id": GOOD_TIME,
                                            "state": [state],
                                        }
                                    ],
                                    "sequence": [
                                        {
                                            "action": f"switch.turn_{state}",
                                            "target": {"entity_id": TARGET},
                                        }
                                    ],
                                }
                                for state in ("on", "off")
                            ]
                        }
                    ],
                    "mode": "restart",
                }
            ]
        },
    )
    await hass.async_start()
    await hass.async_block_till_done(wait_background_tasks=True)
    on_count = int(initial_price == "0.80")
    off_count = int(initial_price == "1.20")
    assert (len(turn_on), len(turn_off)) == (on_count, off_count)

    missing_state = "unavailable" if mode == "fixed" else "unknown"
    previous_state = hass.states.get(GOOD_TIME).state
    for price, expected in (
        ("0.50", "on"),
        ("1.50", "off"),
        ("unavailable", missing_state),
        ("0.00", "on"),
        ("-0.20", "on"),
        ("1.50", "off"),
        ("unavailable", missing_state),
    ):
        source = hass.states.get("sensor.test_price")
        hass.states.async_set(source.entity_id, price, source.attributes)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert hass.states.get(GOOD_TIME).state == expected
        on_count += int(expected == "on" and previous_state != "on")
        off_count += int(expected == "off" and previous_state != "off")
        assert (len(turn_on), len(turn_off)) == (on_count, off_count)
        assert all(call.data["entity_id"] == [TARGET] for call in turn_on + turn_off)
        previous_state = expected

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    current = registry.async_get(GOOD_TIME)
    assert (current.id, current.unique_id) == (original.id, original.unique_id)
    assert hass.states.get(GOOD_TIME).state == missing_state
    assert (len(turn_on), len(turn_off)) == (on_count, off_count)
