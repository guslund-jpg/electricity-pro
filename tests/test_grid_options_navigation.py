"""Grouped grid menus preserve the existing leaf forms and saved settings."""

from copy import deepcopy
import json
from pathlib import Path

import pytest
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.electricity_pro.const import DOMAIN
from custom_components.electricity_pro.demand_tariff import (
    DEMAND_ENABLED,
    DEMAND_PERIODS,
    DEMAND_SCOPE,
)
from custom_components.electricity_pro.hourly_import_settings import (
    HOURLY_IMPORT_ENTITY,
    HOURLY_IMPORT_CONFIRMED,
    HOURLY_IMPORT_REVISION,
    HOURLY_IMPORT_TIMESTAMP,
)
from tests.flow_helpers import (
    confirm_grid,
    form_values,
    start_grid_section,
    grid_advanced,
)

SAVED = {
    "fixed_grid_fee_monthly": 0,
    "supplier_markup_per_kwh": 0,
    HOURLY_IMPORT_ENTITY: "sensor.import",
    HOURLY_IMPORT_CONFIRMED: True,
    HOURLY_IMPORT_TIMESTAMP: None,
    HOURLY_IMPORT_REVISION: 7,
    DEMAND_ENABLED: True,
    DEMAND_SCOPE: {"source": "sensor.import", "meter_epoch": 0},
    DEMAND_PERIODS: [
        {
            "valid_from": "2026-12-01",
            "price_per_kw": "49",
            "vat_included": True,
            "vat_rate": "25",
        }
    ],
}


def entry(hass):
    result = MockConfigEntry(
        domain=DOMAIN,
        data={"power_entity": "sensor.power", "energy_entity": "sensor.energy"},
        options=deepcopy(SAVED),
    )
    result.add_to_hass(hass)
    return result


async def choose(manager, result, step):
    assert result["type"] is FlowResultType.MENU
    assert step in result["menu_options"]
    result = await manager.async_configure(result["flow_id"], {"next_step_id": step})
    return await grid_advanced(manager, result)


async def test_grid_and_demand_back_navigation_never_saves_or_enables_anything(hass):
    config = entry(hass)
    before_data, before_options = (
        deepcopy(dict(config.data)),
        deepcopy(dict(config.options)),
    )
    manager = hass.config_entries.options
    root = await manager.async_init(config.entry_id)
    assert "grid_settings" in root["menu_options"]
    assert not {"grid", "hourly_import", "demand_tariff"} & set(root["menu_options"])
    grid = await choose(manager, root, "grid_settings")
    assert list(grid["menu_options"]) == [
        "grid",
        "eltariff",
        "eltariff_saved",
        "eltariff_use",
        "demand_settings",
        "navigation_back",
    ]
    demand = await choose(manager, grid, "demand_settings")
    assert list(demand["menu_options"]) == [
        "hourly_import",
        "demand_tariff",
        "navigation_back",
    ]
    grid = await choose(manager, demand, "navigation_back")
    choice = await manager.async_configure(
        grid["flow_id"], {"next_step_id": "navigation_back"}
    )
    back = await manager.async_configure(
        choice["flow_id"], {"configuration_navigation": "back"}
    )
    assert back["menu_options"] == root["menu_options"]
    manager.async_abort(back["flow_id"])
    assert config.data == before_data and config.options == before_options


@pytest.mark.parametrize("leaf", ["grid", "hourly_import", "demand_tariff"])
async def test_canceling_each_nested_form_preserves_all_saved_choices(hass, leaf):
    config = entry(hass)
    before_data, before_options = (
        deepcopy(dict(config.data)),
        deepcopy(dict(config.options)),
    )
    manager = hass.config_entries.options
    result = await start_grid_section(manager, config.entry_id, leaf)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == leaf
    manager.async_abort(result["flow_id"])
    assert config.data == before_data and config.options == before_options


async def test_grid_charge_save_preserves_hour_binding_and_tariff_periods(hass):
    config = entry(hass)
    manager = hass.config_entries.options
    result = await start_grid_section(manager, config.entry_id, "grid")
    result = await confirm_grid(manager, result, {"fixed_grid_fee_monthly": 12})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert config.options["fixed_grid_fee_monthly"] == 12
    assert all(
        config.options[key] == value
        for key, value in SAVED.items()
        if key != "fixed_grid_fee_monthly"
    )


@pytest.mark.parametrize("replacement", [False, True])
async def test_measurement_save_never_rebinds_or_reprices_the_tariff(hass, replacement):
    config = entry(hass)
    source = "sensor.new_import" if replacement else SAVED[HOURLY_IMPORT_ENTITY]
    hass.states.async_set(
        source,
        "100",
        {
            "unit_of_measurement": "kWh",
            "device_class": "energy",
            "state_class": "total",
        },
    )
    manager = hass.config_entries.options
    result = await start_grid_section(manager, config.entry_id, "hourly_import")
    values = form_values(result)
    result = await manager.async_configure(
        result["flow_id"],
        {
            **values,
            "collect_hourly_import": True,
            HOURLY_IMPORT_ENTITY: source,
            "confirm_lifetime_import": True,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert config.options[HOURLY_IMPORT_ENTITY] == source
    assert config.options[HOURLY_IMPORT_REVISION] == 7 + replacement
    for key in (
        DEMAND_ENABLED,
        DEMAND_SCOPE,
        DEMAND_PERIODS,
        "fixed_grid_fee_monthly",
        "supplier_markup_per_kwh",
    ):
        assert config.options[key] == SAVED[key]


@pytest.mark.parametrize(
    "filename", ["strings.json", "translations/en.json", "translations/sv.json"]
)
def test_every_grouped_menu_choice_has_a_translation(filename):
    root = Path(__file__).resolve().parents[1] / "custom_components/electricity_pro"
    resource = json.loads((root / filename).read_text())
    steps = resource["options"]["step"]
    expected = {
        "grid_advanced": {
            "grid",
            "eltariff",
            "eltariff_saved",
            "eltariff_use",
            "demand_settings",
            "navigation_back",
        },
        "demand_settings": {"hourly_import", "demand_tariff", "navigation_back"},
    }
    for name, choices in expected.items():
        assert set(steps[name]["menu_options"]) == choices
        assert all(steps[name]["menu_options"].values())
