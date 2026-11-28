"""Retained first-form Python submissions, separate from current guided setup.

Initial flow data bypasses the displayed first-form schema in HA. Continue any
returned legacy forms through the real flow manager, without guided shortcuts.
These tests do not establish external usage or a legacy HTTP submission API.
"""

import pytest
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType, InvalidData
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

DOMAIN = "electricity_pro"


async def start_legacy_setup(hass, **values):
    return await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_USER},
        data={"power_entity": "sensor.power", **values},
    )


def assert_saved_entry(hass, result):
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert result["title"] == "Electricity Pro"
    entries = hass.config_entries.async_entries(DOMAIN)
    assert len(entries) == 1
    assert entries[0].data == result["data"]
    assert entries[0].options == {}
    return result["data"]


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ({}, {"power_entity": "sensor.power"}),
        (
            {
                "energy_entity": "sensor.energy",
                "energy_source_type": "lifetime",
                "grid_fee_per_kwh": 0,
                "fixed_supplier_fee_monthly": 0,
                "fixed_grid_fee_monthly": 0,
                "price_vat_rate": 0,
                "good_price_threshold": 0,
            },
            {
                "power_entity": "sensor.power",
                "energy_entity": "sensor.energy",
                "energy_source_type": "lifetime",
                "grid_fee_per_kwh": 0,
                "fixed_supplier_fee_monthly": 0,
                "fixed_grid_fee_monthly": 0,
                "price_vat_rate": 0,
                "good_price_threshold": 0,
            },
        ),
        (
            {
                "price_entity": "sensor.price",
                "pricing_strategy": "supplier_contracted_price",
                "price_included_components": ["supplier_markup", "market_energy"],
                "price_vat_treatment": "included",
            },
            {
                "power_entity": "sensor.power",
                "price_entity": "sensor.price",
                "pricing_strategy": "supplier_contracted_price",
                "price_included_components": ["market_energy", "supplier_markup"],
                "price_vat_treatment": "included",
                "price_completeness": "partial",
            },
        ),
    ],
    ids=["minimal", "known-zero-and-lifetime", "normalized-price-declaration"],
)
async def test_legacy_initial_data_saves_without_guided_defaults(
    hass, values, expected
):
    result = await start_legacy_setup(hass, **values)
    assert assert_saved_entry(hass, result) == expected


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


@pytest.mark.parametrize(
    ("values", "error", "correction"),
    [
        (
            {
                "grid_fee_per_kwh": 0.15,
                "grid_fee_high_per_kwh": 0.25,
                "grid_fee_high_start": "not-a-time",
            },
            "invalid_grid_tariff",
            {"grid_fee_high_start": "06:00"},
        ),
        (
            {"good_price_mode": "adaptive", "adaptive_target_percentile": 101},
            "invalid_good_price_settings",
            {"adaptive_target_percentile": 25},
        ),
        (
            {"price_entity": "sensor.price"},
            "pricing_metadata_required",
            {
                "pricing_strategy": "market_price_plus_tariff",
                "price_included_components": ["market_energy"],
                "price_vat_treatment": "excluded",
            },
        ),
    ],
    ids=["tariff", "insights", "price-declaration"],
)
async def test_legacy_validation_retries_preserve_submitted_values(
    hass, values, error, correction
):
    result = await start_legacy_setup(hass, **values)
    assert result["step_id"] == "manual"
    assert result["errors"] == {"base": error}
    assert hass.config_entries.async_entries(DOMAIN) == []
    suggested = {
        marker.schema: (marker.description or {}).get("suggested_value")
        for marker in result["data_schema"].schema
    }
    assert suggested.items() >= values.items()
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"power_entity": "sensor.power", **values, **correction}
    )
    saved = assert_saved_entry(hass, result)
    assert saved.items() >= {**values, **correction}.items()


async def test_legacy_source_rejection_can_be_corrected_without_partial_entry(hass):
    own = er.async_get(hass).async_get_or_create(
        "sensor", DOMAIN, "power", suggested_object_id="renamed_output"
    )
    result = await start_legacy_setup(hass, power_entity=own.entity_id)
    assert result["step_id"] == "manual"
    assert result["errors"] == {"power_entity": "electricity_pro_source"}
    assert hass.config_entries.async_entries(DOMAIN) == []
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"power_entity": "sensor.power"}
    )
    assert assert_saved_entry(hass, result)["power_entity"] == "sensor.power"


@pytest.mark.parametrize("accept", [False, True])
async def test_legacy_vat_review_returns_to_manual_with_confirmed_or_saved_rate(
    hass, freezer, accept
):
    freezer.move_to("2026-11-28T12:00:00Z")
    nordpool = MockConfigEntry(domain="nordpool", data={"areas": ["SE3"]})
    nordpool.add_to_hass(hass)
    result = await start_legacy_setup(
        hass,
        forecast_nordpool_config_entry=nordpool.entry_id,
        price_vat_rate=17.2,
        suggest_vat_rate=True,
    )
    assert result["step_id"] == "vat_review"
    assert float(result["description_placeholders"]["previous"]) == 17.2
    assert hass.config_entries.async_entries(DOMAIN) == []
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"price_vat_rate": 0, "use_vat_suggestion": accept}
    )
    saved = assert_saved_entry(hass, result)
    assert saved == {
        "power_entity": "sensor.power",
        "forecast_nordpool_config_entry": nordpool.entry_id,
        "price_vat_rate": 0 if accept else 17.2,
    }


async def test_legacy_vat_manual_escape_retains_rate_and_discards_assistance_flags(
    hass,
):
    result = await start_legacy_setup(hass, price_vat_rate=0, suggest_vat_rate=True)
    assert result["step_id"] == "vat_country"
    assert hass.config_entries.async_entries(DOMAIN) == []
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"vat_country": "manual"}
    )
    assert assert_saved_entry(hass, result) == {
        "power_entity": "sensor.power",
        "price_vat_rate": 0,
    }


@pytest.mark.parametrize(
    ("areas", "selected", "prompt", "expected"),
    [
        (["SE3"], "stale", False, None),
        (["SE3", "SE4"], None, True, "SE4"),
        (["SE3", "SE4"], "stale", True, "SE4"),
        (["SE3", "SE4"], "SE3", False, "SE3"),
    ],
    ids=["single-inherited", "missing-multi", "invalid-multi", "saved-multi"],
)
async def test_legacy_forecast_area_preserves_draft_until_valid_selection(
    hass, areas, selected, prompt, expected
):
    nordpool = MockConfigEntry(domain="nordpool", data={"areas": areas})
    nordpool.add_to_hass(hass)
    result = await start_legacy_setup(
        hass,
        forecast_nordpool_config_entry=nordpool.entry_id,
        forecast_price_area=selected,
        price_vat_rate=0,
        fixed_grid_fee_monthly=0,
    )
    if prompt:
        assert result["step_id"] == "forecast_area"
        assert hass.config_entries.async_entries(DOMAIN) == []
        with pytest.raises(InvalidData):
            await hass.config_entries.flow.async_configure(
                result["flow_id"], {"forecast_price_area": "not-an-area"}
            )
        assert hass.config_entries.async_entries(DOMAIN) == []
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"forecast_price_area": expected}
        )
    saved = assert_saved_entry(hass, result)
    assert saved == {
        "power_entity": "sensor.power",
        "forecast_nordpool_config_entry": nordpool.entry_id,
        "price_vat_rate": 0,
        "fixed_grid_fee_monthly": 0,
        **({"forecast_price_area": expected} if expected is not None else {}),
    }
