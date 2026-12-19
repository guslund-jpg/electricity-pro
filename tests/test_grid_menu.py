"""The native Grid menu shows actual fees and routes clicks without saving."""

from copy import deepcopy
from unittest.mock import patch

import pytest
from homeassistant.helpers.translation import async_get_translations
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.electricity_pro.const import DOMAIN
from custom_components.electricity_pro.flow_navigation import BACK_STEP, NAVIGATION


async def open_grid(hass, entry):
    manager = hass.config_entries.options
    root = await manager.async_init(entry.entry_id)
    menu = await manager.async_configure(
        root["flow_id"], {"next_step_id": "grid_settings"}
    )
    return manager, menu


async def rendered(hass, language, menu):
    # The frontend locale selects the description and rows, not Core language.
    hass.config.language = "en" if language == "sv" else "sv"
    labels = await async_get_translations(hass, language, "options", {DOMAIN})
    prefix = f"component.{DOMAIN}.options.step.{menu['step_id']}"
    text = labels[f"{prefix}.description"].format(**menu["description_placeholders"])
    assert all(
        labels[f"{prefix}.menu_options.{choice}"] for choice in menu["menu_options"]
    )
    assert labels[f"{prefix}.menu_options.{BACK_STEP}"] == (
        "Tillbaka" if language == "sv" else "Back"
    )
    assert menu["type"] == "menu"
    assert menu["menu_options"] == ["grid_manual", "demand_settings"]
    assert NAVIGATION not in menu["data_schema"].schema
    assert set(menu["data_schema"].schema) == {"next_step_id"}
    return text


@pytest.mark.parametrize("language", ["sv", "en"])
@pytest.mark.parametrize(
    ("options", "step", "known"),
    [
        ({}, "grid_choice_empty", ()),
        (
            {"fixed_grid_fee_monthly": 0, "grid_fee_per_kwh": 0.125},
            "grid_choice_manual",
            ("0", "0.125", "—"),
        ),
        (
            {
                "grid_fee_per_kwh": 0.1,
                "grid_fee_high_per_kwh": 0.25,
                "energy_tax_per_kwh": 0,
            },
            "grid_choice_time_of_use",
            ("0.1", "0.25", "0"),
        ),
    ],
)
async def test_manual_empty_and_time_of_use_summaries_are_localized_without_writes(
    hass, language, options, step, known
):
    entry = MockConfigEntry(
        domain=DOMAIN, data={"power_entity": "sensor.power"}, options=options
    )
    entry.add_to_hass(hass)
    before = deepcopy((dict(entry.data), dict(entry.options)))
    with patch("homeassistant.helpers.storage.Store.async_save") as save:
        manager, menu = await open_grid(hass, entry)
        assert menu["step_id"] == step
        text = await rendered(hass, language, menu)
        assert all(value in text for value in known)
        assert "SEK" not in text  # Manual fees must not invent a currency.
        assert set(menu["menu_options"]) == {
            "grid_manual",
            "demand_settings",
        }
        manager.async_abort(menu["flow_id"])
    assert (entry.data, entry.options) == before
    save.assert_not_called()
