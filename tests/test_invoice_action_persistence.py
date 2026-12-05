"""Read-only action against restored HA Stores and actual Recorder writes."""

from collections import Counter
from copy import deepcopy
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import pytest
from homeassistant import loader
from homeassistant.core import callback, SupportsResponse
from homeassistant.helpers import storage
from homeassistant.helpers.recorder import get_instance
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)
from sqlalchemy import event

from custom_components.electricity_pro.const import DOMAIN
from custom_components.electricity_pro.hourly_import import ImportReading
from custom_components.electricity_pro.hourly_import_history import HourlyImportHistory
from tests.test_eltariff_imports import core
from tests.test_grid_invoice_input import BINDING, SCOPE, START
from tests.test_grid_prices import ZONE
from tests.test_invoice_action import setup, call, request


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(recorder_db_url, enable_custom_integrations):
    """Prepare Recorder before the integration-enabling fixture creates HA."""


@pytest.fixture
def hass_storage():
    """Use actual local Store files for the lifecycle test."""
    yield {}


@pytest.fixture
def hass_config_dir(hass_tmp_config_dir):
    return hass_tmp_config_dir


async def test_real_store_reload_and_fresh_core_keep_invoice_input_and_bookkeeping(
    hass, freezer, setup_electricity_pro, hass_tmp_config_dir
):
    await hass.config.async_set_time_zone(str(ZONE))
    entry = await setup(freezer, setup_electricity_pro)
    runtime = entry.runtime_data
    await runtime._async_save_statistics()
    opening = START - timedelta(seconds=30)
    history = HourlyImportHistory(BINDING, started_at=opening)
    history.observe(ImportReading(SCOPE[0], opening, Decimal(99)))
    for i in range(3):
        history.observe(
            ImportReading(SCOPE[0], START + timedelta(hours=i), Decimal(100 + i))
        )
    hourly_key = f"{DOMAIN}.{entry.entry_id}.hourly_import"
    await storage.Store(hass, 1, hourly_key, atomic_writes=True).async_save(
        history.as_dict()
    )
    hass.states.async_set(
        SCOPE[0],
        "102",
        {
            "unit_of_measurement": "kWh",
            "device_class": "energy",
            "state_class": "total_increasing",
        },
    )
    hass.config_entries.async_update_entry(
        entry,
        options={
            **entry.options,
            "hourly_import_entity": SCOPE[0],
            "hourly_import_confirmed": True,
            "hourly_import_revision": 1,
        },
    )
    await hass.async_block_till_done()
    assert entry.runtime_data is not runtime
    expected = await call(hass, entry, request())
    assert expected["complete"], (
        expected["measurement_status"],
        expected["prepared"]["rows"],
        expected["grid_prices"],
    )
    assert expected["prepared"]["rows"][0]["measurement"]["known_hours"] == 2
    accounts = deepcopy(entry.runtime_data._statistics_data()["local_costs"])
    paths = [
        Path(hass.config.path(".storage", hourly_key)),
        Path(entry.runtime_data._store.path),
    ]
    files = [p.read_bytes() for p in paths]
    with (
        patch.object(storage.Store, "async_save") as save,
        patch.object(storage.Store, "async_delay_save") as delay,
    ):
        assert await call(hass, entry, request()) == expected
        save.assert_not_called()
        delay.assert_not_called()
    assert [p.read_bytes() for p in paths] == files
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert await call(hass, entry, request()) == expected
    source_states = [
        s
        for s in hass.states.async_all()
        if s.entity_id.startswith("sensor.test_") or s.entity_id == SCOPE[0]
    ]
    assert await hass.config_entries.async_unload(entry.entry_id)
    async with core(hass_tmp_config_dir) as restarted:
        restarted.data.pop(loader.DATA_CUSTOM_COMPONENTS, None)
        await restarted.config.async_set_time_zone(str(ZONE))
        fresh_entry = MockConfigEntry(
            domain=DOMAIN,
            entry_id=entry.entry_id,
            data=dict(entry.data),
            options=dict(entry.options),
        )
        fresh_entry.add_to_hass(restarted)
        for state in source_states:
            restarted.states.async_set(
                state.entity_id, state.state, dict(state.attributes)
            )
        assert await restarted.config_entries.async_setup(fresh_entry.entry_id)
        await restarted.async_block_till_done()
        before = deepcopy(fresh_entry.runtime_data._statistics_data()["local_costs"])
        with (
            patch.object(storage.Store, "async_save") as save,
            patch.object(storage.Store, "async_delay_save") as delay,
        ):
            assert await call(restarted, fresh_entry, request()) == expected
            save.assert_not_called()
            delay.assert_not_called()
        assert (
            fresh_entry.runtime_data._statistics_data()["local_costs"]
            == before
            == accounts
        )
        assert await restarted.config_entries.async_unload(fresh_entry.entry_id)


async def test_repeated_invoice_actions_add_no_recorder_dml_or_change_history(
    async_test_recorder, hass, freezer, setup_electricity_pro
):
    freezer.move_to(START + timedelta(hours=2))
    async with async_test_recorder(hass):
        entry = await setup(freezer, setup_electricity_pro)
        await hass.async_block_till_done()
        await async_wait_recording_done(hass)
        writes = Counter()

        def executed(_conn, _cursor, statement, _parameters, _context, _many):
            sql = statement.lstrip().upper()
            if sql.startswith(("INSERT ", "UPDATE ", "DELETE ")):
                words = sql.split()
                writes[(words[0], words[1] if words[0] == "UPDATE" else words[2])] += 1

        @callback
        def control(_call):
            return {"status": "control"}

        hass.services.async_register(
            DOMAIN, "invoice_control", control, supports_response=SupportsResponse.ONLY
        )
        # Warm the normal HA call-service metadata for both action payloads.
        await hass.services.async_call(
            DOMAIN, "invoice_control", {}, blocking=True, return_response=True
        )
        await call(hass, entry)
        await call(hass, entry, request())
        await async_wait_recording_done(hass)
        engine = get_instance(hass).engine
        event.listen(engine, "before_cursor_execute", executed)
        try:
            hass.states.async_set("sensor.recorder_control", "1")
            await async_wait_recording_done(hass)
            assert writes[("INSERT", "STATES")] > 0
            writes.clear()
            for _ in range(4):
                await hass.services.async_call(
                    DOMAIN, "invoice_control", {}, blocking=True, return_response=True
                )
            await async_wait_recording_done(hass)
            control_writes = dict(writes)
            writes.clear()
            before = deepcopy(entry.runtime_data._statistics_data())
            states = hass.states.async_all()
            for _ in range(2):
                await call(hass, entry)
                assert (await call(hass, entry, request()))["complete"]
            await async_wait_recording_done(hass)
            assert dict(writes) == control_writes == {("INSERT", "EVENTS"): 4}
            assert entry.runtime_data._statistics_data() == before
            assert hass.states.async_all() == states
        finally:
            event.remove(engine, "before_cursor_execute", executed)
