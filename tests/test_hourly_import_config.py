"""Configure hour collection without changing existing source/cost options."""

import pytest
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.electricity_pro.const import DOMAIN
from custom_components.electricity_pro.hourly_import_settings import (
    HOURLY_IMPORT_ENTITY,
    HOURLY_IMPORT_CONFIRMED,
    HOURLY_IMPORT_CONFIRMATION,
    HOURLY_IMPORT_TIMESTAMP,
    HOURLY_IMPORT_REVISION,
    HourlyImportSettings,
)
from tests.flow_helpers import start_grid_section

ENTITY = "sensor.import"
ENABLED = "collect_hourly_import"
CONFIRM = "confirm_lifetime_import"


async def form(hass, data=None, options=None):
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=data or {"power_entity": "sensor.power"},
        options=options or {},
    )
    entry.add_to_hass(hass)
    result = await start_grid_section(
        hass.config_entries.options, entry.entry_id, "hourly_import"
    )
    return entry, result


def source(hass, value="0", entity=ENTITY, **attrs):
    hass.states.async_set(
        entity,
        value,
        {
            "unit_of_measurement": "kWh",
            "device_class": "energy",
            "state_class": "total_increasing",
            **attrs,
        },
    )


async def save(hass, result, **values):
    return await hass.config_entries.options.async_configure(
        result["flow_id"],
        {ENABLED: True, HOURLY_IMPORT_ENTITY: ENTITY, CONFIRM: True, **values},
    )


async def test_default_off_and_zero_source_can_be_explicitly_enabled(hass):
    source(hass)
    entry, result = await form(hass, options={"unrelated": 42})
    defaults = {
        marker.schema: marker.default()
        for marker in result["data_schema"].schema
        if callable(marker.default)
    }
    assert defaults[ENABLED] is False and defaults[CONFIRM] is False
    assert HOURLY_IMPORT_ENTITY not in entry.options
    result = await save(hass, result, **{HOURLY_IMPORT_TIMESTAMP: " report_seen "})
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert entry.options == {
        "unrelated": 42,
        HOURLY_IMPORT_ENTITY: ENTITY,
        HOURLY_IMPORT_CONFIRMED: True,
        HOURLY_IMPORT_TIMESTAMP: "report_seen",
        HOURLY_IMPORT_REVISION: 1,
        HOURLY_IMPORT_CONFIRMATION: {
            "sources": {
                HOURLY_IMPORT_ENTITY: {
                    "entity_id": ENTITY,
                    "registry_id": None,
                    "unique_id": None,
                    "device_id": None,
                }
            },
            "timestamp_attribute": "report_seen",
        },
    }


async def test_same_binding_keeps_revision_and_clearing_timestamp_changes_it(hass):
    source(hass)
    options = {
        HOURLY_IMPORT_ENTITY: ENTITY,
        HOURLY_IMPORT_CONFIRMED: True,
        HOURLY_IMPORT_TIMESTAMP: "report_seen",
        HOURLY_IMPORT_REVISION: 7,
    }
    entry, result = await form(hass, options=options)
    await save(hass, result, **{HOURLY_IMPORT_TIMESTAMP: "report_seen"})
    assert entry.options[HOURLY_IMPORT_REVISION] == 7
    result = await start_grid_section(
        hass.config_entries.options, entry.entry_id, "hourly_import"
    )
    await save(hass, result, **{HOURLY_IMPORT_TIMESTAMP: ""})
    assert entry.options[HOURLY_IMPORT_TIMESTAMP] is None
    assert entry.options[HOURLY_IMPORT_REVISION] == 8


async def test_disabled_values_override_setup_data_without_touching_import_cost_sources(
    hass,
):
    saved = {
        "power_entity": "sensor.power",
        "energy_entity": "sensor.cost_import",
        HOURLY_IMPORT_ENTITY: ENTITY,
        HOURLY_IMPORT_CONFIRMED: True,
        HOURLY_IMPORT_REVISION: 3,
    }
    entry, result = await form(hass, data=saved, options={"good_price_threshold": 1})
    result = await save(hass, result, **{ENABLED: False, CONFIRM: False})
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert entry.data == saved
    assert entry.options[HOURLY_IMPORT_ENTITY] is None
    assert entry.options[HOURLY_IMPORT_CONFIRMED] is False
    assert entry.options[HOURLY_IMPORT_REVISION] == 4
    assert entry.options["good_price_threshold"] == 1
    assert "energy_entity" not in entry.options


@pytest.mark.parametrize(
    ("value", "attrs"),
    [
        ("1", {"unit_of_measurement": "W"}),
        ("1", {"device_class": "power"}),
        ("1", {"state_class": "measurement"}),
        ("NaN", {}),
        ("Infinity", {}),
        ("-1", {}),
        ("abc", {}),
    ],
)
async def test_invalid_source_metadata_or_value_cannot_be_saved(hass, value, attrs):
    source(hass, value, **attrs)
    entry, result = await form(hass)
    result = await save(hass, result)
    assert result["errors"] == {HOURLY_IMPORT_ENTITY: "hourly_import_invalid_source"}
    assert not entry.options


@pytest.mark.parametrize("value", [None, "unknown", "unavailable"])
async def test_new_offline_source_is_rejected_but_existing_binding_is_retained(
    hass, value
):
    if value is not None:
        source(hass, value)
    entry, result = await form(hass)
    result = await save(hass, result)
    assert result["errors"] == {
        HOURLY_IMPORT_ENTITY: "hourly_import_source_unavailable"
    }
    assert not entry.options
    existing = {
        HOURLY_IMPORT_ENTITY: ENTITY,
        HOURLY_IMPORT_CONFIRMED: True,
        HOURLY_IMPORT_REVISION: 5,
    }
    entry2, result2 = await form(hass, options=existing)
    result2 = await save(hass, result2)
    assert result2["type"] == FlowResultType.CREATE_ENTRY
    assert entry2.options[HOURLY_IMPORT_ENTITY] == ENTITY
    assert entry2.options[HOURLY_IMPORT_REVISION] == 5


@pytest.mark.parametrize(
    ("kind", "error"),
    [
        ("confirmation", "hourly_import_confirmation_required"),
        ("own", "electricity_pro_source"),
        ("export", "hourly_import_not_import"),
        ("missing", "hourly_import_source_required"),
    ],
)
async def test_source_role_and_ownership_require_explicit_valid_selection(
    hass, kind, error
):
    entity = ENTITY
    source(hass)
    options = {}
    if kind == "own":
        row = er.async_get(hass).async_get_or_create("sensor", DOMAIN, "hourly_output")
        entity = row.entity_id
        source(hass, entity=entity)
    elif kind == "export":
        options["grid_export_energy_entity"] = entity
    elif kind == "missing":
        entity = "switch.invalid"
    entry, result = await form(hass, options=options)
    if kind == "missing":
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {ENABLED: True, CONFIRM: True}
        )
    else:
        result = await save(
            hass,
            result,
            **{HOURLY_IMPORT_ENTITY: entity, CONFIRM: kind != "confirmation"},
        )
    assert error in result["errors"].values()
    assert entry.options == options


@pytest.mark.parametrize("revision", [False, -1])
async def test_invalid_old_revision_is_repaired_only_on_explicit_configuration_save(
    hass, revision
):
    source(hass)
    entry, result = await form(hass, options={HOURLY_IMPORT_REVISION: revision})
    await save(hass, result)
    assert entry.options[HOURLY_IMPORT_REVISION] == 1


@pytest.mark.parametrize(
    "values",
    [
        {HOURLY_IMPORT_ENTITY: "switch.meter", HOURLY_IMPORT_CONFIRMED: True},
        {HOURLY_IMPORT_ENTITY: "invalid", HOURLY_IMPORT_CONFIRMED: True},
        {HOURLY_IMPORT_ENTITY: ENTITY},
        {HOURLY_IMPORT_ENTITY: 42, HOURLY_IMPORT_CONFIRMED: True},
        {
            HOURLY_IMPORT_ENTITY: ENTITY,
            HOURLY_IMPORT_CONFIRMED: True,
            HOURLY_IMPORT_REVISION: True,
        },
        {
            HOURLY_IMPORT_ENTITY: ENTITY,
            HOURLY_IMPORT_CONFIRMED: True,
            HOURLY_IMPORT_REVISION: -1,
        },
        {
            HOURLY_IMPORT_ENTITY: ENTITY,
            HOURLY_IMPORT_CONFIRMED: True,
            HOURLY_IMPORT_TIMESTAMP: "",
        },
        {
            HOURLY_IMPORT_ENTITY: ENTITY,
            HOURLY_IMPORT_CONFIRMED: True,
            HOURLY_IMPORT_TIMESTAMP: False,
        },
    ],
)
def test_runtime_configuration_never_invents_source_confirmation(values):
    with pytest.raises(ValueError):
        HourlyImportSettings.from_settings(values)
