"""Frontend-language labels and the actual grouped Grid menu contracts."""

from copy import deepcopy

import pytest
from homeassistant.helpers.translation import async_get_translations
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.electricity_pro.const import DOMAIN
from tests.flow_helpers import grid_advanced
from tests.flow_helpers import form_values
from tests.test_eltariff_activation import (
    hass_config_dir as hass_config_dir,
    hass_storage as hass_storage,
    open_activation,
    setup,
)


def fields(result):
    return {key.schema: value for key, value in result["data_schema"].schema.items()}


@pytest.mark.parametrize(("language", "manual"), [("en", "Manual"), ("sv", "Manuell")])
async def test_manual_picker_and_review_use_frontend_language_not_core_language(
    hass, setup_electricity_pro, freezer, language, manual
):
    hass.config.language = "sv" if language == "en" else "en"
    entry = await setup(hass, setup_electricity_pro, freezer)
    before = deepcopy((dict(entry.data), dict(entry.options)))
    labels = await async_get_translations(hass, language, "selector", {DOMAIN})
    manager = hass.config_entries.options
    result = await manager.async_init(entry.entry_id)
    result = await manager.async_configure(
        result["flow_id"], {"next_step_id": "grid_settings"}
    )
    result = await grid_advanced(manager, result)
    result = await manager.async_configure(
        result["flow_id"], {"next_step_id": "eltariff_use"}
    )
    source = fields(result)["source"].config
    key = source["translation_key"]
    assert labels[f"component.{DOMAIN}.selector.{key}.options.manual"] == manual
    assert source["options"][0]["value"] == "manual"
    assert source["options"][1]["value"] == "0"
    assert source["options"][1]["label"]  # Operator-supplied names stay intact.
    result = await manager.async_configure(result["flow_id"], {"source": "0"})
    for field in ("active", "selected"):
        if field == "selected":
            manager.async_abort(result["flow_id"])
            await entry.runtime_data.async_activate_eltariff(0)
            manager, result = await open_activation(hass, entry, "manual")
        review = fields(result)[field].config
        assert review["read_only"] is True
        value = form_values(result)[field]
        assert value == "manual" and review["options"] == [value]
        key = review["translation_key"]
        assert labels[f"component.{DOMAIN}.selector.{key}.options.{value}"] == manual
        assert form_values(result)["confirm"] is False
    assert (entry.data, entry.options) == before
    manager.async_abort(result["flow_id"])


@pytest.mark.parametrize(("language", "grid"), [("en", "Grid"), ("sv", "Elnät")])
async def test_grid_menu_and_both_submenus_resolve_all_labels_in_ha(
    hass, language, grid
):
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    manager = hass.config_entries.options
    result = await manager.async_init(entry.entry_id)
    labels = await async_get_translations(hass, language, "options", {DOMAIN})
    assert (
        labels[f"component.{DOMAIN}.options.step.menu.menu_options.grid_settings"]
        == grid
    )
    for next_step in (None, "grid_settings", "demand_settings"):
        if next_step:
            result = await manager.async_configure(
                result["flow_id"], {"next_step_id": next_step}
            )
            result = await grid_advanced(manager, result)
        prefix = f"component.{DOMAIN}.options.step.{result['step_id']}"
        assert labels[f"{prefix}.title"].strip()
        assert labels[f"{prefix}.description"].strip()
        for option in result["menu_options"]:
            assert labels[f"{prefix}.menu_options.{option}"].strip()
    manager.async_abort(result["flow_id"])


@pytest.mark.parametrize(
    ("language", "status"),
    [("en", "Saved price periods"), ("sv", "Sparade prisperioder")],
)
async def test_saved_price_status_is_neutral_even_while_prices_are_active(
    hass, setup_electricity_pro, freezer, language, status
):
    entry = await setup(hass, setup_electricity_pro, freezer)
    await entry.runtime_data.async_activate_eltariff(0)
    selected = entry.runtime_data.grid_prices
    manager = hass.config_entries.options
    result = await manager.async_init(entry.entry_id)
    result = await manager.async_configure(
        result["flow_id"], {"next_step_id": "grid_settings"}
    )
    result = await grid_advanced(manager, result)
    result = await manager.async_configure(
        result["flow_id"], {"next_step_id": "eltariff_saved"}
    )
    config = fields(result)["import_status"].config
    labels = await async_get_translations(hass, language, "selector", {DOMAIN})
    key = config["translation_key"]
    value = form_values(result)["import_status"]
    assert labels[f"component.{DOMAIN}.selector.{key}.options.{value}"] == status
    assert form_values(result)["period_count"] == "1"
    assert entry.runtime_data.grid_prices == selected
    manager.async_abort(result["flow_id"])
