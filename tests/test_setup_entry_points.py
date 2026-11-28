"""Current guided setup entry points never save former flat setup input."""

import pytest
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType, InvalidData

DOMAIN = "electricity_pro"


@pytest.mark.parametrize(
    "values",
    [
        {"power_entity": "sensor.former_power"},
        {
            "power_entity": "sensor.former_power",
            "energy_entity": "sensor.former_energy",
            "energy_source_type": "lifetime",
            "price_entity": "sensor.former_price",
            "fixed_grid_fee_monthly": 0,
        },
        {"power_entity": "sensor.former_power", "source_profile": "tibber"},
    ],
    ids=["minimal", "flat-custom", "flat-tibber"],
)
async def test_initial_flat_data_requires_guided_setup_without_saving(hass, values):
    manager = hass.config_entries.flow
    result = await manager.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}, data=values
    )
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "user"
    assert hass.config_entries.async_entries(DOMAIN) == []
    result = await manager.async_configure(
        result["flow_id"], {"setup_method": "custom"}
    )
    assert result["step_id"] == "measurements"
    suggested = {
        key.schema: (key.description or {}).get("suggested_value")
        for key in result["data_schema"].schema
    }
    assert suggested["power_entity"] is None
    assert suggested["energy_entity"] is None
    manager.async_abort(result["flow_id"])
    assert hass.config_entries.async_entries(DOMAIN) == []


@pytest.mark.parametrize("include_method", [False, True])
async def test_current_first_form_rejects_legacy_fields(hass, include_method):
    manager = hass.config_entries.flow
    result = await manager.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["step_id"] == "user"
    values = {"power_entity": "sensor.power"}
    if include_method:
        values["setup_method"] = "custom"
    with pytest.raises(InvalidData):
        await manager.async_configure(result["flow_id"], values)
    assert hass.config_entries.async_entries(DOMAIN) == []
    result = await manager.async_configure(
        result["flow_id"], {"setup_method": "custom"}
    )
    assert result["step_id"] == "measurements"
    manager.async_abort(result["flow_id"])
    assert hass.config_entries.async_entries(DOMAIN) == []
