"""Demand display uses committed hours without writing or booking observations."""

from copy import deepcopy
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from homeassistant.core import callback
from homeassistant.helpers.dispatcher import (
    async_dispatcher_connect,
    async_dispatcher_send,
)
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed_exact,
)

from custom_components.electricity_pro.const import DOMAIN
from custom_components.electricity_pro.demand_publication import (
    DemandEstimatePublication,
)
from custom_components.electricity_pro.demand_preview import demand_preview
from custom_components.electricity_pro.demand_tariff import (
    DEMAND_ENABLED,
    DEMAND_PERIODS,
    DEMAND_SCOPE,
)
from custom_components.electricity_pro.hourly_import_history import (
    CommittedImportSnapshot,
)
from tests.test_demand_tariff import NOW, PRICE, hour
from tests.test_demand_tariff_config import configured, selected_collection


@pytest.fixture(autouse=True)
def clock(freezer):
    freezer.move_to(NOW)


def publish(hass, values=None):
    collection = selected_collection(hass, "demand-view")
    view = DemandEstimatePublication(
        hass, "demand-view", collection, configured() if values is None else values
    )
    view.start()
    return collection, view


@pytest.mark.parametrize(
    "change",
    [
        "known",
        "zero",
        "no_price",
        "few_days",
        "source",
        "paused",
        "disabled",
        "invalid",
    ],
)
async def test_display_matches_existing_dialog_and_keeps_unknown_separate_from_zero(
    hass, change
):
    values = configured()
    collection = selected_collection(hass, "demand-view")
    if change == "zero":
        values[DEMAND_PERIODS] = [replace(PRICE, price_per_kw=Decimal(0)).as_dict()]
    elif change == "no_price":
        values[DEMAND_PERIODS] = []
    elif change == "few_days":
        collection._committed = replace(
            collection.committed, blocks=collection.committed.blocks[:2]
        )
    elif change == "source":
        values[DEMAND_SCOPE] = {"source": "other", "meter_epoch": 2}
    elif change == "paused":
        collection.paused = True
    elif change == "disabled":
        values[DEMAND_ENABLED] = False
    elif change == "invalid":
        values[DEMAND_PERIODS] = None
    view = DemandEstimatePublication(hass, "demand-view", collection, values)
    assert view.result == demand_preview(collection, values)
    expected = {
        "known": "partial",
        "zero": "partial",
        "no_price": "no_price",
        "few_days": "insufficient_days",
        "source": "source_changed",
        "paused": "storage_paused",
        "disabled": "disabled",
        "invalid": "invalid_settings",
    }
    assert view.result.status == expected[change]
    assert view.result.displayed_amount == (
        "343.00" if change == "known" else "0.00" if change == "zero" else None
    )
    assert view.attributes["included_in_cost_totals"] is False


async def test_publication_ignores_working_hours_failed_writes_and_unchanged_checkpoints(
    hass,
):
    collection, view = publish(hass)
    notifications = []

    @callback
    def received():
        notifications.append(view.result)

    cancel = async_dispatcher_connect(hass, view.signal, received)
    initial = collection.history.as_dict()
    try:
        for _ in range(120):
            async_dispatcher_send(hass, collection.changed_signal)
        await hass.async_block_till_done()
        assert not notifications
        assert collection.history.as_dict() == initial
        collection.history.append(hour(4, 99))
        collection.history.revision += 1
        # A prospective write has not been acknowledged by Store.
        collection._writing = CommittedImportSnapshot(
            collection.history.binding,
            collection.history.epoch,
            collection.history.revision,
            collection.history.blocks,
        )
        with patch.object(collection, "async_flush") as flush:
            view.refresh()
            assert view.result.displayed_amount == "343.00"
            flush.assert_not_called()
        collection._saved({"revision": collection.history.revision})
        await hass.async_block_till_done()
        assert len(notifications) == 1
        assert view.result.mean_kw == 38
        assert view.result.displayed_amount == "1862.00"
        attrs = view.attributes
        attrs["peaks"].clear()
        assert len(view.attributes["peaks"]) == 3
    finally:
        cancel()
        view.stop()


async def test_source_change_and_storage_pause_invalidate_promptly(hass):
    collection, view = publish(hass)
    try:
        collection.history.epoch += 1
        async_dispatcher_send(hass, collection.changed_signal)
        await hass.async_block_till_done()
        assert view.result.status == "source_not_ready"
        assert view.result.gross_amount is None
        collection._pause("test pause")
        await hass.async_block_till_done()
        assert view.result.status == "storage_paused"
    finally:
        view.stop()


async def test_unrepresentable_price_keeps_the_existing_invalid_status(hass):
    values = configured()
    values[DEMAND_PERIODS] = [
        replace(PRICE, price_per_kw=Decimal("9e999999"), vat_included=False).as_dict()
    ]
    collection, view = publish(hass, values)
    try:
        assert view.result.status == "invalid_settings"
        assert view.result.gross_amount is None
        assert view.attributes["gross_price_per_kw"] is None
    finally:
        view.stop()


async def test_hour_and_month_ticks_refresh_coverage_and_never_reuse_previous_amount(
    hass, freezer
):
    collection, view = publish(hass)
    initial = view.result.expected_hours
    try:
        freezer.move_to(NOW + timedelta(hours=1))
        async_fire_time_changed_exact(hass, dt_util.utcnow())
        await hass.async_block_till_done()
        assert view.result.expected_hours == initial + 1
        assert view.result.displayed_amount == "343.00"
        freezer.move_to("2026-12-31T23:00:00+00:00")
        async_fire_time_changed_exact(hass, dt_util.utcnow())
        await hass.async_block_till_done()
        assert view.attributes["month"] == "2027-01"
        assert view.result.status == "insufficient_days"
        assert view.result.gross_amount is None
        view.stop()
        before = view.result
        collection.paused = True
        async_dispatcher_send(hass, collection.changed_signal)
        await hass.async_block_till_done()
        assert view.result == before
    finally:
        view.stop()


async def setup_display(hass):
    hass.states.async_set("sensor.power", "1000", {"unit_of_measurement": "W"})
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Electricity Pro",
        data={"power_entity": "sensor.power", **configured()},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    prepared = selected_collection(hass, entry.entry_id)
    for key in ("_history", "_committed", "saved_revision"):
        setattr(coordinator.hourly_import, key, getattr(prepared, key))
    async_dispatcher_send(hass, coordinator.hourly_import.changed_signal)
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    ids = {
        key: registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_{key}")
        for key in ("demand_charge_estimate_this_month", "demand_charge_status")
    }
    return entry, ids


async def test_real_entities_keep_totals_storage_and_identity_across_reload(hass):
    entry, ids = await setup_display(hass)
    coordinator = entry.runtime_data
    state = hass.states.get(ids["demand_charge_estimate_this_month"])
    assert state.state == "343.00"
    assert state.attributes["unit_of_measurement"] == "SEK"
    assert state.attributes["device_class"] == "monetary"
    assert "state_class" not in state.attributes
    assert (
        hass.states.get(ids["demand_charge_status"]).attributes["device_class"]
        == "enum"
    )
    saved = deepcopy(coordinator._statistics_data_for_save())
    history = coordinator.hourly_import.history.as_dict()
    options = deepcopy(dict(entry.options))
    data = deepcopy(dict(entry.data))
    for _ in range(5):
        coordinator.demand_estimate.refresh()
    assert coordinator._statistics_data_for_save() == saved
    assert coordinator.hourly_import.history.as_dict() == history
    assert dict(entry.data) == data and dict(entry.options) == options
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    assert {
        key: registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_{key}")
        for key in ids
    } == ids
    # No collection was persisted by displaying the injected test snapshot.
    assert (
        hass.states.get(ids["demand_charge_estimate_this_month"]).state == "unavailable"
    )
    assert hass.states.get(ids["demand_charge_status"]).state == "source_not_ready"


async def test_disabling_estimate_keeps_entity_ids_and_user_registry_choice(hass):
    entry, ids = await setup_display(hass)
    registry = er.async_get(hass)
    money = ids["demand_charge_estimate_this_month"]
    registry.async_update_entity(money, disabled_by=er.RegistryEntryDisabler.USER)
    hass.config_entries.async_update_entry(entry, options={DEMAND_ENABLED: False})
    await hass.async_block_till_done()
    assert hass.states.get(ids["demand_charge_status"]).state == "disabled"
    assert registry.async_get(money).disabled_by is er.RegistryEntryDisabler.USER
    hass.config_entries.async_update_entry(entry, options={DEMAND_ENABLED: True})
    await hass.async_block_till_done()
    assert registry.async_get(money).disabled_by is er.RegistryEntryDisabler.USER
    assert (
        registry.async_get_entity_id(
            "sensor", DOMAIN, f"{entry.entry_id}_demand_charge_status"
        )
        == ids["demand_charge_status"]
    )
