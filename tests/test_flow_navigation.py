"""Back discards the current screen without validating, saving or activating it."""

from copy import deepcopy
import json
from pathlib import Path
from unittest.mock import patch

import probatio as vol
import pytest
from homeassistant import config_entries
from homeassistant.data_entry_flow import section
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import selector
from pytest_homeassistant_custom_component.common import MockConfigEntry

from tests.flow_helpers import choose_grid_action, form_values

from custom_components.electricity_pro.config_flow import (
    ElectricityProConfigFlow,
    ElectricityProOptionsFlow,
)
from custom_components.electricity_pro.const import DOMAIN
from custom_components.electricity_pro.flow_navigation import (
    BACK_STEP,
    NAVIGATION,
    NavigationSchema,
)

COMMON_STEPS = (
    "measurements",
    "measurement_energy",
    "market_prices",
    "market_area",
    "supplier",
    "supplier_tibber",
    "grid_choice",
    "grid_operator",
    "grid_tariff",
    "grid_tariff_review",
    "grid",
    "energy_flows",
    "flow_compatibility",
    "fixed_export_price",
    "insights",
    "insights_adaptive",
    "vat_country",
    "vat_context",
    "vat_review",
    "tibber_markup_estimate",
    "tibber_markup_review",
)
OPTIONS_STEPS = (
    "overview",
    "hourly_import",
    "demand_tariff",
    "eltariff",
    "eltariff_tariff",
    "eltariff_preview",
    "eltariff_saved",
    "eltariff_use",
    "eltariff_activate",
)


def test_back_bypasses_missing_and_invalid_fields_but_continue_keeps_exact_validation():
    original = vol.Schema(
        {
            vol.Required("amount"): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0)
            ),
            vol.Required("advanced"): section(
                vol.Schema({vol.Required("source"): str})
            ),
            vol.Optional("confirm", default=False): bool,
        }
    )
    schema = NavigationSchema(original)
    assert schema({NAVIGATION: "back", "amount": "bad", "confirm": True}) == {
        NAVIGATION: "back"
    }
    with pytest.raises(vol.Invalid):
        schema({"amount": -1, "advanced": {"source": "sensor.import"}})
    with pytest.raises(vol.Invalid):
        schema({})
    with pytest.raises(vol.Invalid):
        schema({NAVIGATION: "unknown"})
    with pytest.raises(vol.Invalid):
        schema([])
    good = {"amount": 0, "advanced": {"source": "sensor.import"}}
    assert schema({NAVIGATION: "continue", **good}) == original(good)
    assert schema(good) == original(good)
    # Exercise HA's actual schema serializer: the browser must allow empty Back.
    shown = vol.to_field_list(schema, custom_serializer=cv.custom_serializer)
    assert shown[0]["name"] == NAVIGATION
    assert not any(field.get("required") for field in shown)
    advanced = next(field for field in shown if field["name"] == "advanced")
    assert not any(field.get("required") for field in advanced["schema"])
    assert isinstance(next(iter(original.schema)), vol.Required)


@pytest.mark.parametrize(
    ("flow_class", "step"),
    [
        *[
            (ElectricityProConfigFlow, name)
            for name in (*COMMON_STEPS, "tibber", "review")
        ],
        *[
            (ElectricityProOptionsFlow, name)
            for name in (*COMMON_STEPS, *OPTIONS_STEPS)
        ],
    ],
)
async def test_every_form_handles_back_before_side_effects_or_field_access(
    hass, flow_class, step
):
    """Even consent flags and malformed fields cannot enter a leaf's save path."""
    flow = flow_class()
    flow.hass, flow.flow_id, flow.handler = hass, "navigation-test", DOMAIN
    flow._grid_manual_from_api = False
    parent = flow.async_show_form(step_id="parent", data_schema=vol.Schema({}))
    child = flow.async_show_form(
        step_id=step, data_schema=vol.Schema({vol.Required("amount"): int})
    )
    flow._grid_manual_from_api = True
    flow._supplier_values = {"unsaved": True}
    submitted = child["data_schema"](
        {
            NAVIGATION: "back",
            "amount": "bad",
            "confirm": True,
            "save_prices": True,
            "use_estimate": True,
        }
    )
    with (
        patch("homeassistant.helpers.storage.Store.async_save") as save,
        patch(
            "custom_components.electricity_pro.coordinator.ElectricityProCoordinator.async_activate_eltariff"
        ) as activate,
        patch(
            "custom_components.electricity_pro.coordinator.ElectricityProCoordinator.async_change_grid_prices"
        ) as change,
    ):
        result = await getattr(flow, f"async_step_{step}")(submitted)
    assert result["step_id"] == parent["step_id"]
    assert flow._grid_manual_from_api is False
    assert "_supplier_values" not in flow.__dict__
    save.assert_not_called()
    activate.assert_not_called()
    change.assert_not_called()


async def test_options_back_traverses_immediate_parents_and_preserves_settings(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"power_entity": "sensor.power"},
        options={"fixed_grid_fee_monthly": 0},
    )
    entry.add_to_hass(hass)
    before = deepcopy((dict(entry.data), dict(entry.options)))
    manager = hass.config_entries.options
    root = await manager.async_init(entry.entry_id)
    assert BACK_STEP not in root["menu_options"]
    grid = await manager.async_configure(
        root["flow_id"], {"next_step_id": "grid_settings"}
    )
    advanced = await choose_grid_action(manager, grid, "advanced")
    demand = await manager.async_configure(
        advanced["flow_id"], {"next_step_id": "demand_settings"}
    )
    leaf = await manager.async_configure(
        demand["flow_id"], {"next_step_id": "demand_tariff"}
    )
    with patch("homeassistant.helpers.storage.Store.async_save") as save:
        for expected, payload in (
            ("demand_settings", {NAVIGATION: "back", "confirm": True}),
            ("grid_advanced", {"next_step_id": BACK_STEP}),
            ("grid_choice_manual", {"next_step_id": BACK_STEP}),
            ("menu", {"next_step_id": BACK_STEP}),
        ):
            leaf = await manager.async_configure(leaf["flow_id"], payload)
            assert leaf["step_id"] == expected
    assert (entry.data, entry.options) == before
    save.assert_not_called()
    manager.async_abort(leaf["flow_id"])


async def test_setup_back_retains_entered_values_and_revalidates_before_forward(hass):
    manager = hass.config_entries.flow
    result = await manager.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert NAVIGATION not in result["data_schema"].schema
    result = await manager.async_configure(
        result["flow_id"], {"setup_method": "custom"}
    )
    result = await manager.async_configure(
        result["flow_id"], {"power_entity": "sensor.changed"}
    )
    assert result["step_id"] == "market_prices"
    result = await manager.async_configure(result["flow_id"], {NAVIGATION: "back"})
    assert result["step_id"] == "measurements"
    assert form_values(result)["power_entity"] == "sensor.changed"
    assert not hass.config_entries.async_entries(DOMAIN)
    # Continue still requires the source; Back also works after that validation error.
    with pytest.raises(vol.Invalid):
        await manager.async_configure(result["flow_id"], {NAVIGATION: "continue"})
    result = await manager.async_configure(result["flow_id"], {NAVIGATION: "back"})
    assert result["step_id"] == "user"
    manager.async_abort(result["flow_id"])


@pytest.mark.parametrize(
    "filename", ["strings.json", "translations/en.json", "translations/sv.json"]
)
def test_every_back_control_has_nonempty_translations(filename):
    root = Path(__file__).resolve().parents[1] / "custom_components/electricity_pro"
    resource = json.loads((root / filename).read_text())
    assert set(resource["selector"][NAVIGATION]["options"]) == {"continue", "back"}
    for flow, names in (
        ("config", (*COMMON_STEPS, "tibber", "review")),
        ("options", (*COMMON_STEPS, *OPTIONS_STEPS)),
    ):
        for name in names:
            if (flow == "config" and name == "fixed_export_price") or (
                flow == "options" and name == "grid_choice"
            ):
                continue  # Options-only export editor; Grid options use native menu rows.
            step = resource[flow]["step"][name]
            assert step["data"][NAVIGATION].strip()
        for step in ("grid_advanced", "demand_settings") if flow == "options" else ():
            assert resource[flow]["step"][step]["menu_options"][BACK_STEP].strip()


async def test_setup_can_finish_after_backtracking_without_losing_earlier_drafts(hass):
    from tests.flow_helpers import (
        confirm_market,
        confirm_supplier,
        confirm_grid,
        confirm_production,
        confirm_insights,
        confirm_review,
    )

    manager = hass.config_entries.flow
    result = await manager.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await manager.async_configure(
        result["flow_id"], {"setup_method": "custom"}
    )
    result = await manager.async_configure(
        result["flow_id"], {"power_entity": "sensor.original"}
    )
    result = await confirm_market(manager, result)
    assert result["step_id"] == "supplier"
    result = await manager.async_configure(result["flow_id"], {NAVIGATION: "back"})
    assert result["step_id"] == "market_prices"
    result = await manager.async_configure(result["flow_id"], {NAVIGATION: "back"})
    assert result["step_id"] == "measurements"
    assert form_values(result)["power_entity"] == "sensor.original"
    result = await manager.async_configure(
        result["flow_id"], {**form_values(result), "power_entity": "sensor.revised"}
    )
    result = await confirm_market(manager, result)
    result = await confirm_supplier(manager, result)
    result = await confirm_grid(manager, result)
    result = await confirm_production(manager, result)
    result = await confirm_insights(manager, result)
    result = await confirm_review(manager, result)
    assert result["type"] == "create_entry"
    assert result["data"]["power_entity"] == "sensor.revised"
    assert NAVIGATION not in result["data"]
