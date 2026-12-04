"""Demand options retain unrelated settings and expose only committed estimates."""

from dataclasses import replace
from copy import deepcopy
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.electricity_pro.const import DOMAIN
from custom_components.electricity_pro.demand_tariff import (
    DEMAND_ENABLED,
    DEMAND_PERIODS,
    DEMAND_SCOPE,
    DemandScope,
    tariff_periods,
)
from custom_components.electricity_pro.demand_tariff_config import demand_preview
from custom_components.electricity_pro.hourly_import_history import (
    CommittedImportSnapshot,
    HourlyImportHistory,
    ImportBinding,
)
from custom_components.electricity_pro.hourly_import_storage import (
    HourlyImportCollection,
)
from tests.test_demand_tariff import NOW, PRICE, SCOPE, three_days, hour
from tests.flow_helpers import form_values

SUBMIT = {
    DEMAND_ENABLED: True,
    "demand_price_per_kw": "49",
    "demand_vat_included": True,
    "demand_vat_rate": "25",
    "demand_valid_from": "2026-12",
    "confirm_demand_source": True,
}


@pytest.fixture(autouse=True)
def clock(freezer):
    freezer.move_to(NOW)


def selected_collection(hass, entry_id):
    collection = HourlyImportCollection(hass, entry_id, {})
    history = HourlyImportHistory(
        ImportBinding("sensor.import", SCOPE.source, None, 1), started_at=NOW
    )
    history.epoch = SCOPE.meter_epoch
    history.revision = 10
    for row in three_days():
        history.append(row)
    collection._history = history
    collection._committed = CommittedImportSnapshot(
        history.binding, history.epoch, history.revision, history.blocks
    )
    collection.saved_revision = history.revision
    return collection


async def open_form(hass, options=None, *, source_ready=True):
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"power_entity": "sensor.power", "energy_entity": "sensor.energy"},
        options=deepcopy(options or {}),
    )
    entry.add_to_hass(hass)
    collection = (
        selected_collection(hass, entry.entry_id)
        if source_ready
        else HourlyImportCollection(hass, entry.entry_id, {})
    )
    entry.runtime_data = SimpleNamespace(hourly_import=collection)
    manager = hass.config_entries.options
    menu = await manager.async_init(entry.entry_id)
    assert "demand_tariff" in menu["menu_options"]
    result = await manager.async_configure(
        menu["flow_id"], {"next_step_id": "demand_tariff"}
    )
    return entry, collection, result


async def submit(hass, form, **changes):
    return await hass.config_entries.options.async_configure(
        form["flow_id"], {**SUBMIT, **changes}
    )


def configured(**changes):
    return {
        DEMAND_ENABLED: True,
        DEMAND_SCOPE: SCOPE.as_dict(),
        DEMAND_PERIODS: [PRICE.as_dict()],
        **changes,
    }


async def test_opt_in_and_preview_are_translated_native_fields_with_no_new_entities(
    hass,
):
    states = set(hass.states.async_entity_ids())
    entry, collection, result = await open_form(
        hass, options={"good_price_threshold": 0}
    )
    assert form_values(result)[DEMAND_ENABLED] is False
    assert form_values(result)["confirm_demand_source"] is False
    assert form_values(result)["demand_preview_status"] == "disabled"
    result = await submit(hass, result, demand_price_per_kw="49,00")
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert tariff_periods(entry.options[DEMAND_PERIODS]) == (PRICE,)
    assert entry.options[DEMAND_SCOPE] == SCOPE.as_dict()
    assert entry.options["good_price_threshold"] == 0
    assert entry.data == {
        "power_entity": "sensor.power",
        "energy_entity": "sensor.energy",
    }
    assert not any(key.startswith("demand_preview") for key in entry.options)
    assert set(hass.states.async_entity_ids()) == states
    preview = demand_preview(collection, dict(entry.options))
    assert preview.displayed_amount == "343.00"


async def test_readonly_preview_uses_saved_price_and_persisted_hours(hass):
    entry, collection, result = await open_form(hass, options=configured())
    fields = form_values(result)
    assert fields["demand_preview_status"] == "partial"
    assert fields["demand_preview_amount"] == "343.00 SEK"
    assert fields["demand_preview_mean"] == "7.000 kW"
    assert fields["demand_preview_days"] == "3 / 3"
    assert fields["demand_preview_hours"] == "4 / 97"
    assert "(UTC+01:00)" in fields["demand_preview_peaks"]
    collection.history.append(hour(4, 999))
    collection.history.revision += 1
    with patch.object(collection, "async_flush") as flush:
        for _ in range(20):
            assert demand_preview(collection, dict(entry.options)).gross_amount == 343
        flush.assert_not_called()
    result = await submit(
        hass, result, demand_price_per_kw="abc", demand_preview_amount="999999 SEK"
    )
    assert result["errors"]["demand_price_per_kw"] == "invalid_demand_price"
    assert form_values(result)["demand_preview_amount"] == "343.00 SEK"
    assert tariff_periods(entry.options[DEMAND_PERIODS]) == (PRICE,)


@pytest.mark.parametrize(
    ("key", "value", "error"),
    [
        ("demand_price_per_kw", "-1", "invalid_demand_price"),
        ("demand_price_per_kw", "NaN", "invalid_demand_price"),
        ("demand_price_per_kw", "Infinity", "invalid_demand_price"),
        ("demand_vat_rate", "101", "invalid_demand_vat"),
        ("demand_vat_rate", "NaN", "invalid_demand_vat"),
        ("demand_vat_rate", "-1", "invalid_demand_vat"),
        ("demand_valid_from", "2026-13", "invalid_demand_month"),
        ("demand_valid_from", "2026-12-01", "invalid_demand_month"),
        ("confirm_demand_source", False, "demand_source_confirmation_required"),
    ],
)
async def test_invalid_tariff_inputs_do_not_change_saved_options(
    hass, key, value, error
):
    saved = configured()
    entry, _, result = await open_form(hass, options=saved)
    result = await submit(hass, result, **{key: value})
    assert result["errors"][key] == error
    assert entry.options == saved


async def test_source_must_be_confirmed_and_committed_before_tariff_activation(hass):
    entry, _, result = await open_form(hass, source_ready=False)
    result = await submit(hass, result)
    assert result["errors"]["base"] == "demand_hourly_source_required"
    assert not entry.options


async def test_changed_source_requires_review_if_form_was_already_open(hass):
    entry, collection, result = await open_form(hass, options=configured())
    history = collection.history
    history.bind(replace(history.binding, revision=2), NOW - timedelta(seconds=1))
    collection._committed = CommittedImportSnapshot(
        history.binding, history.epoch, history.revision, history.blocks
    )
    result = await submit(hass, result)
    assert result["errors"]["base"] == "demand_source_changed"
    assert form_values(result)["confirm_demand_source"] is False
    assert entry.options[DEMAND_SCOPE] == SCOPE.as_dict()
    result = await submit(hass, result)
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert entry.options[DEMAND_SCOPE] == DemandScope(SCOPE.source, 3).as_dict()
    assert demand_preview(collection, dict(entry.options)).gross_amount is None


async def test_disabled_save_keeps_price_history_and_scope(hass):
    saved = configured(unrelated="kept")
    entry, _, result = await open_form(hass, options=saved)
    result = await submit(
        hass,
        result,
        **{
            DEMAND_ENABLED: False,
            "demand_price_per_kw": "abc",
            "confirm_demand_source": False,
        },
    )
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert entry.options == {**saved, DEMAND_ENABLED: False}


async def test_future_price_is_added_without_repricing_december(hass):
    entry, collection, result = await open_form(hass, options=configured())
    await submit(hass, result, demand_price_per_kw="53", demand_valid_from="2027-01")
    periods = tariff_periods(entry.options[DEMAND_PERIODS])
    assert len(periods) == 2 and periods[0] == PRICE
    assert demand_preview(collection, dict(entry.options)).gross_amount == 343


async def test_closed_price_period_cannot_be_replaced(hass):
    old = replace(PRICE, valid_from=PRICE.valid_from.replace(month=11))
    saved = configured(**{DEMAND_PERIODS: [old.as_dict(), PRICE.as_dict()]})
    entry, _, result = await open_form(hass, options=saved)
    result = await submit(
        hass, result, demand_price_per_kw="50", demand_valid_from="2026-11"
    )
    assert result["errors"]["demand_valid_from"] == "closed_demand_period"
    assert entry.options == saved


@pytest.mark.parametrize("kind", ["scope", "periods", "paused", "pending_binding"])
async def test_invalid_or_uncommitted_source_state_is_never_zero_filled(hass, kind):
    values = configured()
    entry, collection, _ = await open_form(hass, options=values)
    if kind == "scope":
        values[DEMAND_SCOPE] = {"source": "sensor.other", "meter_epoch": 2}
        expected = "source_changed"
    elif kind == "periods":
        values[DEMAND_PERIODS] = [{"invalid": True}]
        expected = "invalid_settings"
    elif kind == "paused":
        collection.paused = True
        expected = "storage_paused"
    else:
        collection.history.bind(replace(collection.history.binding, revision=2), NOW)
        expected = "source_not_ready"
    result = demand_preview(collection, values)
    assert result.status == expected
    assert result.gross_amount is None
    assert entry.options == configured()


async def test_corrupt_saved_periods_are_preserved_on_validation_failure(hass):
    saved = configured(**{DEMAND_PERIODS: [{"broken": True}]})
    entry, _, result = await open_form(hass, options=saved)
    result = await submit(hass, result)
    assert result["errors"]["base"] == "invalid_demand_settings"
    assert entry.options == saved


async def test_zero_and_vat_excluded_prices_can_be_saved(hass):
    entry, collection, result = await open_form(hass)
    await submit(hass, result, demand_price_per_kw="0", demand_vat_included=False)
    assert demand_preview(collection, dict(entry.options)).displayed_amount == "0.00"
