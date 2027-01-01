"""Consent belongs to activation and source identity, not routine price edits."""

from copy import deepcopy
from dataclasses import replace

import pytest
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.electricity_pro.const import DOMAIN
from custom_components.electricity_pro.flow_navigation import BACK_STEP, NAVIGATION
from custom_components.electricity_pro.hourly_import_settings import (
    HOURLY_IMPORT_CONFIRMATION,
    HOURLY_IMPORT_REVISION,
)
from custom_components.electricity_pro.production_config import CONF_FLOW_CONFIRMATION
from custom_components.electricity_pro.source_confirmation import (
    previously_confirmed,
    replaced_while_editing,
    source_fingerprints,
)
from tests.flow_helpers import (
    confirm_production,
    form_values,
    start_production,
    start_grid_section,
)
from tests.test_demand_tariff_config import configured, open_form, submit


def registered_source(hass, name="import", quantity="energy", unique="meter"):
    entry = er.async_get(hass).async_get_or_create(
        "sensor",
        "test",
        unique,
        suggested_object_id=name,
    )
    hass.states.async_set(
        entry.entity_id,
        "10",
        {
            "unit_of_measurement": "kWh" if quantity == "energy" else "W",
            "device_class": quantity,
            "state_class": "total_increasing",
        },
    )
    return entry


def replace_meter(hass, entry, quantity="energy"):
    er.async_get(hass).async_remove(entry.entity_id)
    hass.states.async_remove(entry.entity_id)
    replacement = registered_source(
        hass,
        entry.entity_id.split(".", 1)[1],
        quantity,
        "replacement",
    )
    assert replacement.entity_id == entry.entity_id and replacement.id != entry.id
    return replacement


async def test_registry_identity_is_stable_across_readings_but_not_meter_replacement(
    hass,
):
    entry = registered_source(hass)
    bindings = {"import": entry.entity_id}
    before = source_fingerprints(hass, bindings)
    hass.states.async_set(entry.entity_id, "11", {"unit_of_measurement": "kWh"})
    assert previously_confirmed(before, source_fingerprints(hass, bindings))
    replace_meter(hass, entry)
    after = source_fingerprints(hass, bindings)
    assert not previously_confirmed(before, after)
    assert replaced_while_editing(before, after)
    assert not previously_confirmed(None, after)
    assert not previously_confirmed({}, {})
    unregistered = source_fingerprints(hass, {"import": "sensor.unregistered"})
    assert not previously_confirmed(unregistered, unregistered)
    assert source_fingerprints(hass, {"missing": None}) == {}


@pytest.mark.parametrize(
    "section",
    [
        "measurements",
        "market_prices",
        "supplier",
        "grid_settings",
        "energy_flows",
        "insights",
        "overview",
    ],
)
async def test_seven_options_sections_have_no_navigation_and_abort_saves_nothing(
    hass, section
):
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"power_entity": "sensor.power"},
        options={"fixed_grid_fee_monthly": 17},
    )
    entry.add_to_hass(hass)
    before = deepcopy((dict(entry.data), dict(entry.options)))
    manager = hass.config_entries.options
    root = await manager.async_init(entry.entry_id)
    form = await manager.async_configure(root["flow_id"], {"next_step_id": section})
    assert NAVIGATION not in form["data_schema"].schema
    assert BACK_STEP not in form.get("menu_options", [])
    manager.async_abort(form["flow_id"])
    assert (entry.data, entry.options) == before


async def test_hourly_confirmation_survives_reopen_but_not_timestamp_or_meter_change(
    hass,
):
    meter = registered_source(hass)
    entry = MockConfigEntry(domain=DOMAIN, data={"power_entity": "sensor.power"})
    entry.add_to_hass(hass)
    manager = hass.config_entries.options
    form = await start_grid_section(manager, entry.entry_id, "hourly_import")
    payload = {"collect_hourly_import": True, "hourly_import_entity": meter.entity_id}
    form = await manager.async_configure(form["flow_id"], payload)
    assert (
        form["errors"]["confirm_lifetime_import"]
        == "hourly_import_confirmation_required"
    )
    assert not entry.options
    await manager.async_configure(
        form["flow_id"], {**payload, "confirm_lifetime_import": True}
    )
    revision = entry.options[HOURLY_IMPORT_REVISION]
    assert entry.options[HOURLY_IMPORT_CONFIRMATION]
    form = await start_grid_section(manager, entry.entry_id, "hourly_import")
    assert "confirm_lifetime_import" not in form["data_schema"].schema
    await manager.async_configure(form["flow_id"], payload)
    assert entry.options[HOURLY_IMPORT_REVISION] == revision
    form = await start_grid_section(manager, entry.entry_id, "hourly_import")
    changed = {**payload, "hourly_import_timestamp_attribute": "reported"}
    form = await manager.async_configure(form["flow_id"], changed)
    assert "confirm_lifetime_import" in form["errors"]
    manager.async_abort(form["flow_id"])
    assert entry.options[HOURLY_IMPORT_REVISION] == revision
    form = await start_grid_section(manager, entry.entry_id, "hourly_import")
    replace_meter(hass, meter)
    form = await manager.async_configure(form["flow_id"], payload)
    assert "confirm_lifetime_import" in form["errors"]
    await manager.async_configure(
        form["flow_id"], {**payload, "confirm_lifetime_import": True}
    )
    assert entry.options[HOURLY_IMPORT_REVISION] == revision + 1
    form = await start_grid_section(manager, entry.entry_id, "hourly_import")
    await manager.async_configure(form["flow_id"], {"collect_hourly_import": False})
    form = await start_grid_section(manager, entry.entry_id, "hourly_import")
    assert form_values(form)["confirm_lifetime_import"] is False
    form = await manager.async_configure(form["flow_id"], payload)
    assert "confirm_lifetime_import" in form["errors"]


@pytest.mark.parametrize("during_review", [False, True])
async def test_production_reuses_saved_consent_and_requires_review_of_replaced_meter(
    hass, during_review
):
    meter = registered_source(hass, "production", "power")
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"power_entity": "sensor.power"},
        options={"production_power_entity": meter.entity_id},
    )
    entry.add_to_hass(hass)
    manager = hass.config_entries.options
    form = await start_production(manager, entry.entry_id)
    assert form_values(form)["confirm_flow_semantics"] is False
    form = await confirm_production(manager, form, {"confirm_flow_semantics": True})
    await manager.async_configure(
        form["flow_id"],
        {
            "production_power_phase_convention": "gross_directional",
        },
    )
    before = deepcopy(dict(entry.options))
    assert before[CONF_FLOW_CONFIRMATION]
    form = await start_production(manager, entry.entry_id)
    assert "confirm_flow_semantics" not in form["data_schema"].schema
    if during_review:
        form = await confirm_production(manager, form)
        assert form["step_id"] == "flow_compatibility"
    replace_meter(hass, meter, "power")
    form = await (
        manager.async_configure(form["flow_id"], {})
        if during_review
        else confirm_production(manager, form)
    )
    assert form["step_id"] == "energy_flows"
    assert form_values(form)["confirm_flow_semantics"] is False
    assert entry.options == before
    form = await confirm_production(manager, form, {"confirm_flow_semantics": True})
    assert form_values(form)["production_power_phase_convention"] == "unknown"
    manager.async_abort(form["flow_id"])
    assert entry.options == before


async def test_production_unchanged_sources_need_no_second_confirmation(hass):
    meter = registered_source(hass, "production", "power")
    entry = MockConfigEntry(domain=DOMAIN, data={"power_entity": "sensor.power"})
    entry.add_to_hass(hass)
    manager = hass.config_entries.options
    form = await start_production(manager, entry.entry_id)
    form = await confirm_production(
        manager,
        form,
        {
            "production_power_entity": meter.entity_id,
            "confirm_flow_semantics": True,
        },
    )
    await manager.async_configure(form["flow_id"], {})
    before = deepcopy(dict(entry.options))
    form = await start_production(manager, entry.entry_id)
    form = await confirm_production(manager, form)
    assert form["step_id"] == "flow_compatibility"
    await manager.async_configure(form["flow_id"], {})
    assert entry.options == before


@pytest.mark.parametrize("enabled", [False, True])
async def test_demand_activation_requires_consent_but_price_only_changes_do_not(
    hass, enabled, freezer
):
    # The saved price starts in December 2026; later months would close its period.
    freezer.move_to("2026-12-15T12:00:00+00:00")
    saved = configured(demand_tariff_enabled=enabled)
    entry, _, form = await open_form(hass, options=saved)
    assert ("confirm_demand_source" in form["data_schema"].schema) is not enabled
    form = await submit(
        hass, form, confirm_demand_source=False, demand_price_per_kw="53"
    )
    if enabled:
        assert form["type"] == "create_entry"
        assert entry.options["demand_tariff_periods"][-1]["price_per_kw"] == "53"
    else:
        assert (
            form["errors"]["confirm_demand_source"]
            == "demand_source_confirmation_required"
        )
        assert entry.options == saved


async def test_demand_new_meter_epoch_requires_confirmation_even_before_opening(hass):
    saved = configured()
    entry, collection, form = await open_form(hass, options=saved)
    manager = hass.config_entries.options
    manager.async_abort(form["flow_id"])
    collection.history.epoch += 1
    collection._committed = replace(
        collection.committed, epoch=collection.history.epoch
    )
    form = await start_grid_section(manager, entry.entry_id, "demand_tariff")
    assert form_values(form)["confirm_demand_source"] is False
    form = await submit(hass, form, confirm_demand_source=False)
    assert "confirm_demand_source" in form["errors"]
    manager.async_abort(form["flow_id"])
    assert entry.options == saved


@pytest.mark.parametrize("kind", ["production", "hourly"])
async def test_checked_confirmation_for_replaced_open_form_is_not_reused(hass, kind):
    production = kind == "production"
    meter = registered_source(
        hass,
        "production" if production else "import",
        "power" if production else "energy",
    )
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"power_entity": "sensor.power"},
        options=(
            {"production_power_entity": meter.entity_id}
            if production
            else {
                "hourly_import_entity": meter.entity_id,
                "hourly_import_confirmed": True,
                "hourly_import_revision": 3,
            }
        ),
    )
    entry.add_to_hass(hass)
    manager = hass.config_entries.options
    form = (
        await start_production(manager, entry.entry_id)
        if production
        else await start_grid_section(manager, entry.entry_id, "hourly_import")
    )
    replace_meter(hass, meter, "power" if production else "energy")
    before = deepcopy(dict(entry.options))
    if production:
        form = await confirm_production(manager, form, {"confirm_flow_semantics": True})
        assert form["errors"]["base"] == "confirm_flow_semantics"
        key = "confirm_flow_semantics"
    else:
        form = await manager.async_configure(
            form["flow_id"],
            {
                "collect_hourly_import": True,
                "hourly_import_entity": meter.entity_id,
                "confirm_lifetime_import": True,
            },
        )
        assert (
            form["errors"]["confirm_lifetime_import"]
            == "hourly_import_confirmation_required"
        )
        key = "confirm_lifetime_import"
    assert form_values(form)[key] is False
    manager.async_abort(form["flow_id"])
    assert entry.options == before


@pytest.mark.parametrize("kind", ["production", "hourly"])
async def test_dormant_confirmation_does_not_authorize_activation(hass, kind):
    production = kind == "production"
    meter = registered_source(
        hass,
        "production" if production else "import",
        "power" if production else "energy",
    )
    field = "production_power_entity" if production else "hourly_import_entity"
    fingerprint = source_fingerprints(hass, {field: meter.entity_id})
    options = (
        {CONF_FLOW_CONFIRMATION: fingerprint}
        if production
        else {
            "hourly_import_confirmed": True,
            HOURLY_IMPORT_CONFIRMATION: {
                "sources": fingerprint,
                "timestamp_attribute": None,
            },
        }
    )
    entry = MockConfigEntry(
        domain=DOMAIN, data={"power_entity": "sensor.power"}, options=deepcopy(options)
    )
    entry.add_to_hass(hass)
    manager = hass.config_entries.options
    if production:
        form = await start_production(manager, entry.entry_id)
        form = await confirm_production(manager, form, {field: meter.entity_id})
        assert form["errors"]["base"] == "confirm_flow_semantics"
    else:
        form = await start_grid_section(manager, entry.entry_id, "hourly_import")
        form = await manager.async_configure(
            form["flow_id"],
            {
                "collect_hourly_import": True,
                field: meter.entity_id,
            },
        )
        assert "confirm_lifetime_import" in form["errors"]
    assert entry.options == options
    manager.async_abort(form["flow_id"])
