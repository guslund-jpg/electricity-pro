"""The native Grid menu shows actual fees and routes clicks without saving."""

from copy import deepcopy
from dataclasses import replace
from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant.helpers.translation import async_get_translations
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.electricity_pro.const import DOMAIN
from custom_components.electricity_pro.config_flow import ElectricityProOptionsFlow
from custom_components.electricity_pro.flow_navigation import BACK_STEP, NAVIGATION
from tests.test_eltariff_activation import (
    setup,
    hass_storage as hass_storage,
    hass_config_dir as hass_config_dir,
)
from tests.test_grid_selection import (
    choose_api,
    http_session as http_session,
)
from tests.test_eltariff_config import serve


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
    assert menu["menu_options"][-1] == BACK_STEP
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
        assert "grid_refresh" not in menu["menu_options"]
        root = await manager.async_configure(
            menu["flow_id"], {"next_step_id": BACK_STEP}
        )
        assert root["step_id"] == "menu"
    assert (entry.data, entry.options) == before
    save.assert_not_called()
    manager.async_abort(root["flow_id"])


@pytest.mark.parametrize("language", ["sv", "en"])
@pytest.mark.parametrize("expired", [False, True])
async def test_api_summary_shows_rates_and_validity_and_keeps_saved_prices(
    hass, setup_electricity_pro, freezer, language, expired
):
    entry = await setup(hass, setup_electricity_pro, freezer)
    await entry.runtime_data.async_activate_eltariff(0)
    before = deepcopy(
        (dict(entry.data), dict(entry.options), entry.runtime_data.grid_prices)
    )
    if expired:
        freezer.move_to("2027-01-01T00:00:00Z")
    with patch("homeassistant.helpers.storage.Store.async_save") as save:
        manager, menu = await open_grid(hass, entry)
        assert menu["step_id"] == ("grid_choice_expired" if expired else "grid_choice")
        text = await rendered(hass, language, menu)
        assert "Göteborg Energi Nät" in text
        for value in (
            "620.00 SEK",
            "0.23 SEK/kWh",
            "0.45 SEK/kWh",
            "2026-01-01",
            "2027-01-01",
        ):
            assert value in text
        if expired:
            assert ("inte giltiga" if language == "sv" else "not valid") in text
        await manager.async_configure(menu["flow_id"], {"next_step_id": BACK_STEP})
    assert (entry.data, entry.options, entry.runtime_data.grid_prices) == before
    save.assert_not_called()
    manager.async_abort(menu["flow_id"])


async def test_refresh_only_fetches_a_review_and_cancellation_does_not_activate(
    hass, setup_electricity_pro, freezer, http_session
):
    entry = await setup(hass, setup_electricity_pro, freezer)
    await entry.runtime_data.async_activate_eltariff(0)
    prices = deepcopy(entry.runtime_data.grid_prices)
    manager, menu = await open_grid(hass, entry)
    serve(http_session)
    with (
        patch.object(entry.runtime_data, "async_change_grid_prices") as activate,
        patch("homeassistant.helpers.storage.Store.async_save") as save,
    ):
        review = await manager.async_configure(
            menu["flow_id"], {"next_step_id": "grid_refresh"}
        )
        assert review["step_id"] == "grid_tariff"
        menu = await manager.async_configure(review["flow_id"], {NAVIGATION: "back"})
        assert menu["step_id"] == "grid_choice"
    assert entry.runtime_data.grid_prices == prices
    activate.assert_not_called()
    save.assert_not_called()
    manager.async_abort(menu["flow_id"])


async def test_failed_fetch_has_localized_error_and_can_return_to_manual_without_writes(
    hass, setup_electricity_pro, freezer, http_session
):
    entry = await setup(hass, setup_electricity_pro, freezer)
    await entry.runtime_data.async_activate_eltariff(0)
    before = deepcopy(
        (dict(entry.data), dict(entry.options), entry.runtime_data.grid_prices)
    )
    manager, menu = await open_grid(hass, entry)
    http_session.get.side_effect = TimeoutError()
    with patch("homeassistant.helpers.storage.Store.async_save") as save:
        error = await manager.async_configure(
            menu["flow_id"], {"next_step_id": "grid_refresh"}
        )
        assert error["step_id"] == "grid_menu_error"
        assert error["errors"] == {"base": "eltariff_cannot_connect"}
        for language in ("sv", "en"):
            labels = await async_get_translations(hass, language, "options", {DOMAIN})
            assert labels[f"component.{DOMAIN}.options.step.grid_menu_error.title"]
            assert labels[f"component.{DOMAIN}.options.error.eltariff_cannot_connect"]
        menu = await manager.async_configure(error["flow_id"], {NAVIGATION: "back"})
        error = await manager.async_configure(
            menu["flow_id"], {"next_step_id": "grid_refresh"}
        )
        menu = await manager.async_configure(error["flow_id"], {})
        editor = await manager.async_configure(
            menu["flow_id"], {"next_step_id": "grid_manual"}
        )
        assert editor["step_id"] == "grid"
    assert (entry.data, entry.options, entry.runtime_data.grid_prices) == before
    save.assert_not_called()
    manager.async_abort(editor["flow_id"])


async def test_confirmed_api_choice_returns_to_current_menu_and_back_goes_to_root(
    hass, setup_electricity_pro, freezer, http_session
):
    entry = await setup(hass, setup_electricity_pro, freezer)
    freezer.tick(timedelta(minutes=1))
    manager, menu = await open_grid(hass, entry)
    assert menu["step_id"] == "grid_choice_manual"
    review = await choose_api(manager, menu, http_session)
    menu = await manager.async_configure(review["flow_id"], {"decision": "use"})
    assert menu["type"] == "menu" and menu["step_id"] == "grid_choice"
    assert entry.runtime_data.grid_prices.selected is not None
    revision = entry.runtime_data.grid_prices.revision
    root = await manager.async_configure(menu["flow_id"], {"next_step_id": BACK_STEP})
    assert root["step_id"] == "menu"  # Never back to the superseded manual summary.
    assert entry.runtime_data.grid_prices.revision == revision
    manager.async_abort(root["flow_id"])


async def test_operator_names_are_literal_markdown_and_stale_refresh_is_harmless(
    hass, setup_electricity_pro, freezer
):
    entry = await setup(hass, setup_electricity_pro, freezer)
    await entry.runtime_data.async_activate_eltariff(0)
    terms = replace(
        entry.runtime_data.grid_prices.selected,
        name="[not a link](https://example.test)\n**literal**",
    )
    with patch.object(
        ElectricityProOptionsFlow, "_grid_active_terms", return_value=terms
    ):
        manager, menu = await open_grid(hass, entry)
    assert menu["description_placeholders"]["tariff"].startswith(
        r"\[not a link\]\(https://example.test\)"
    )
    assert "\n" not in menu["description_placeholders"]["tariff"]
    # Another confirmed flow may have changed the source since a menu was shown.
    with patch.object(
        ElectricityProOptionsFlow,
        "_grid_active_terms",
        return_value=None,
    ):
        menu = await manager.async_configure(
            menu["flow_id"], {"next_step_id": "grid_refresh"}
        )
        assert menu["step_id"] == "grid_choice_manual"
    manager.async_abort(menu["flow_id"])
