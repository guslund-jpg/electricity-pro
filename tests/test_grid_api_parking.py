"""Manual setup has no tariff acquisition or saved-import activation paths."""

from pathlib import Path
from unittest.mock import patch

import pytest
from homeassistant import config_entries
from homeassistant.helpers import device_registry as dr, entity_registry as er
from custom_components.electricity_pro.const import DOMAIN
from custom_components.electricity_pro.config_flow import (
    ElectricityProConfigFlow,
    ElectricityProOptionsFlow,
)
from pytest_homeassistant_custom_component.common import MockConfigEntry
from tests.flow_helpers import (
    TIBBER_CONTRACT,
    confirm_measurements,
    confirm_market,
    confirm_supplier,
    confirm_grid,
    confirm_production,
    confirm_review,
)


@pytest.mark.parametrize("profile", ["custom", "tibber"])
async def test_new_installation_goes_directly_to_manual_fees_without_api_or_import_store(
    hass, freezer, profile
):
    hass.states.async_set("sensor.power", "1000", {"unit_of_measurement": "W"})
    if profile == "tibber":
        native = MockConfigEntry(domain="tibber")
        native.add_to_hass(hass)
        device = dr.async_get(hass).async_get_or_create(
            config_entry_id=native.entry_id, identifiers={("tibber", "home")}
        )
        for key in ("power", "electricity_price"):
            er.async_get(hass).async_get_or_create(
                "sensor", "tibber", key, translation_key=key, device_id=device.id
            )
    manager = hass.config_entries.flow
    with patch(
        "homeassistant.helpers.aiohttp_client.async_get_clientsession"
    ) as client:
        result = await manager.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await manager.async_configure(
            result["flow_id"], {"setup_method": profile}
        )
        result = await confirm_measurements(
            manager, result, {"power_entity": "sensor.power"}
        )
        result = await confirm_market(manager, result)
        result = await confirm_supplier(manager, result, TIBBER_CONTRACT)
        assert result["step_id"] == "grid"
        result = await confirm_grid(
            manager,
            result,
            {
                "grid_fee_per_kwh": 0,
                "energy_tax_per_kwh": 0.45,
                "fixed_grid_fee_monthly": 205,
            },
        )
        result = await confirm_production(manager, result)
        result = await manager.async_configure(result["flow_id"], {})
        with patch(
            "custom_components.electricity_pro.async_setup_entry", return_value=True
        ):
            result = await confirm_review(manager, result)
        client.assert_not_called()
    assert result["type"] == "create_entry"
    assert result["data"]["grid_fee_per_kwh"] == 0
    assert result["data"]["fixed_grid_fee_monthly"] == 205
    assert "initial_grid_tariff" not in result["data"]
    assert not list(Path(hass.config.path(".storage")).glob("*.eltariff_imports"))


@pytest.mark.parametrize(
    "flow_class", [ElectricityProConfigFlow, ElectricityProOptionsFlow]
)
def test_archived_acquisition_and_activation_steps_are_not_available(flow_class):
    for name in (
        "grid_operator",
        "grid_refresh",
        "grid_tariff",
        "grid_tariff_review",
        "eltariff",
        "eltariff_tariff",
        "eltariff_preview",
        "eltariff_saved",
        "eltariff_use",
        "eltariff_activate",
    ):
        assert not hasattr(flow_class, f"async_step_{name}")
