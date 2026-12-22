"""Real atomic HA Store files, write budgets and restart boundaries."""

import asyncio
from copy import deepcopy
from contextlib import asynccontextmanager
from datetime import timedelta
from decimal import Decimal
import json
from pathlib import Path
from unittest.mock import patch

import pytest
from homeassistant.const import (
    EVENT_HOMEASSISTANT_FINAL_WRITE,
    EVENT_HOMEASSISTANT_STOP,
)
from homeassistant.core import callback
from homeassistant.helpers import frame, storage
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    async_fire_time_changed_exact,
    async_test_home_assistant,
)

from custom_components.electricity_pro.hourly_import_settings import (
    HOURLY_IMPORT_ENTITY,
    HOURLY_IMPORT_CONFIRMED,
    HOURLY_IMPORT_REVISION,
)
from custom_components.electricity_pro.hourly_import_storage import (
    HourlyImportCollection,
)
from tests.test_hourly_import_source import START, ENTITY
from custom_components.electricity_pro.hourly_import import HourlyImportBlock
from custom_components.electricity_pro.hourly_import_history import (
    ImportBlockRecord,
    MAX_BLOCKS,
)
from custom_components.electricity_pro.demand_tariff import (
    DEMAND_ENABLED,
    DEMAND_PERIODS,
    DEMAND_SCOPE,
    DemandScope,
    DemandTariffPeriod,
)
from custom_components.electricity_pro.demand_tariff_config import demand_preview
from custom_components.electricity_pro.demand_publication import (
    DemandEstimatePublication,
)

SETTINGS = {
    HOURLY_IMPORT_ENTITY: ENTITY,
    HOURLY_IMPORT_CONFIRMED: True,
    HOURLY_IMPORT_REVISION: 1,
}
KEY = "electricity_pro.hourly-test.hourly_import"


@pytest.fixture
def hass_storage():
    """Use actual temporary Store files instead of the harness's in-memory mock."""
    yield {}


@asynccontextmanager
async def real_core(config_dir):
    async with async_test_home_assistant(config_dir=config_dir) as hass:
        frame.async_setup(hass)
        try:
            yield hass
        finally:
            await hass.async_stop(force=True)


@pytest.fixture
def hass_config_dir(hass_tmp_config_dir):
    return hass_tmp_config_dir


@pytest.fixture(autouse=True)
async def clock(freezer, monkeypatch):
    freezer.move_to(START - timedelta(seconds=2))
    loop = asyncio.get_running_loop()
    initial = loop.time()
    epoch = dt_util.utcnow()
    monkeypatch.setattr(
        loop, "time", lambda: initial + (dt_util.utcnow() - epoch).total_seconds()
    )


@pytest.fixture
def writes(monkeypatch):
    """Count completed real atomic writes and their serialized bytes."""
    rows = []
    original = storage.write_utf8_file_atomic

    def write(path, data, *args, **kwargs):
        original(path, data, *args, **kwargs)
        if str(path).endswith(".hourly_import"):
            rows.append((json.loads(data), len(data)))

    monkeypatch.setattr(storage, "write_utf8_file_atomic", write)
    return rows


async def at(hass, freezer, seconds, value=None, entity=ENTITY):
    freezer.move_to(START + timedelta(seconds=seconds))
    if value is not None:
        hass.states.async_set(
            entity,
            str(value),
            {
                "unit_of_measurement": "kWh",
                "device_class": "energy",
                "state_class": "total_increasing",
            },
        )
    async_fire_time_changed_exact(hass, dt_util.utcnow())
    await asyncio.sleep(0)
    await hass.async_block_till_done()


async def disk(hass):
    text = await hass.async_add_executor_job(
        Path(hass.config.path(".storage", KEY)).read_text
    )
    return json.loads(text)["data"]


async def start(hass, settings=None):
    collection = HourlyImportCollection(
        hass, "hourly-test", SETTINGS if settings is None else settings
    )
    await collection.async_start()
    await hass.async_block_till_done()
    return collection


async def test_default_off_creates_neither_store_nor_listener(hass, writes):
    collection = await start(hass, {})
    assert collection.source is None and collection.history is None
    await collection.async_stop()
    assert not writes


async def test_storage_read_failure_pauses_only_hour_collection(hass, writes):
    with patch.object(
        storage.Store, "async_load", side_effect=PermissionError("read denied")
    ):
        collection = await start(hass)
    assert collection.paused and collection.source is None
    await collection.async_start()
    await collection.async_stop()
    assert not writes


async def test_unchanged_reports_preserve_first_five_minute_deadline(
    hass, freezer, writes
):
    collection = await start(hass)
    assert len(writes) == 1
    try:
        await at(hass, freezer, -1, 0)
        await at(hass, freezer, 0, 0)
        assert len(writes) == 2
        baseline = len(writes)
        for seconds in range(1, 300):
            await at(hass, freezer, seconds, 0)
        assert len(writes) == baseline
        await at(hass, freezer, 301, 0)
        assert len(writes) == baseline + 1
        saved = await disk(hass)
        assert saved["calculator"]["previous"]["meter_kwh"] == "0"
        assert (
            saved["calculator"]["previous"]["at"]
            >= (START + timedelta(seconds=299)).isoformat()
        )
        assert all(size > 0 for _, size in writes)
        await at(hass, freezer, 1000)
        assert len(writes) == baseline + 1
    finally:
        await collection.async_stop()


async def test_closed_hour_and_its_checkpoint_are_written_together(
    hass, freezer, writes
):
    collection = await start(hass)
    try:
        await at(hass, freezer, -1, 100)
        await at(hass, freezer, 0, 100)
        await at(hass, freezer, 3599, 103)
        before = len(writes)
        await at(hass, freezer, 3600, 103)
        saved = await disk(hass)
        assert len(writes) == before + 1
        assert saved["blocks"][0]["imported_kwh"] == "3"
        assert (
            saved["calculator"]["boundary"]["at"]
            == (START + timedelta(hours=1)).isoformat()
        )
        assert saved["calculator"]["previous"]["meter_kwh"] == "103"
        assert not collection.dirty
        await collection.async_flush()
        assert len(writes) == before + 1
    finally:
        await collection.async_stop()


async def test_failed_atomic_replacement_keeps_old_file_and_retries_once_due(
    hass, freezer, writes
):
    collection = await start(hass)
    try:
        await at(hass, freezer, -1, 100)
        await at(hass, freezer, 0, 100)
        old = await disk(hass)
        old_count = len(writes)
        await at(hass, freezer, 1, 101)
        temporary = []

        def fail_commit(_writer, stream):
            temporary.append(json.loads(Path(stream.name).read_text())["data"])
            raise OSError("simulated replacement failure")

        with patch("homeassistant.util.file.AtomicWriter.commit", fail_commit):
            await collection.async_flush()
        assert temporary[0]["calculator"]["previous"]["meter_kwh"] == "101"
        assert await disk(hass) == old
        assert collection.saved_revision == old["revision"]
        assert collection.dirty
        assert len(writes) == old_count
        await at(hass, freezer, 300)
        assert len(writes) == old_count
        await at(hass, freezer, 302)
        assert len(writes) == old_count + 1
        assert (await disk(hass))["calculator"]["previous"]["meter_kwh"] == "101"
        assert not collection.dirty
    finally:
        await collection.async_stop()


async def test_reports_during_write_do_not_acknowledge_a_newer_revision(hass, freezer):
    collection = await start(hass)
    await at(hass, freezer, -1, 100)
    await at(hass, freezer, 0, 100)
    await at(hass, freezer, 1, 101)
    entered, release = asyncio.Event(), asyncio.Event()
    original = collection._store._async_write_data

    async def hold(data):
        entered.set()
        await release.wait()
        await original(data)

    try:
        with patch.object(collection._store, "_async_write_data", hold):
            writer = asyncio.create_task(collection.async_flush())
            await entered.wait()
            freezer.move_to(START + timedelta(seconds=2))
            hass.states.async_set(
                ENTITY,
                "102",
                {
                    "unit_of_measurement": "kWh",
                    "device_class": "energy",
                    "state_class": "total_increasing",
                },
            )
            await asyncio.sleep(0)
            release.set()
            await writer
        assert collection.dirty
        assert (await disk(hass))["calculator"]["previous"]["meter_kwh"] == "101"
        assert collection.committed.revision == (await disk(hass))["revision"]
        assert collection.committed.revision < collection.history.revision
        await collection.async_flush()
        assert not collection.dirty
        assert (await disk(hass))["calculator"]["previous"]["meter_kwh"] == "102"
        assert collection.committed.revision == collection.history.revision
    finally:
        release.set()
        await collection.async_stop()


@pytest.mark.parametrize("lifecycle", ["reload", "shutdown"])
async def test_lifecycle_flushes_and_restarts_from_disk(hass, freezer, lifecycle):
    collection = await start(hass)
    await at(hass, freezer, -1, 100)
    await at(hass, freezer, 0, 100)
    await at(hass, freezer, 1, 101)
    if lifecycle == "reload":
        await collection.async_stop()
    else:
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
        await hass.async_block_till_done()
        hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)
        await hass.async_block_till_done()
    saved = await disk(hass)
    assert saved["calculator"]["previous"]["meter_kwh"] == "101"
    restored = await start(hass)
    try:
        assert restored.history.calculator.as_dict() == saved["calculator"]
        assert not restored.dirty
        await at(hass, freezer, 2, 900)
        assert restored.history.calculator.as_dict() == saved["calculator"]
        await at(hass, freezer, 3, 101)
        await at(hass, freezer, 3599, 103)
        await at(hass, freezer, 3600, 103)
        assert (await disk(hass))["blocks"][0]["imported_kwh"] == "3"
    finally:
        await restored.async_stop()


async def test_crash_recovers_last_whole_snapshot_in_a_fresh_ha_instance(
    hass_tmp_config_dir, freezer
):
    async with real_core(hass_tmp_config_dir) as hass:
        first = await start(hass)
        await at(hass, freezer, -1, 100)
        await at(hass, freezer, 0, 100)
        saved = deepcopy(await disk(hass))
        await at(hass, freezer, 1, 101)
        # Model process loss without an unload/final flush.
        first._stopped = True
        first.source.stop()
        first._cancel_pending()
        first._shutdown()
        first._shutdown = None
    freezer.move_to(START + timedelta(seconds=10))
    async with real_core(hass_tmp_config_dir) as hass:
        restored = await start(hass)
        try:
            assert restored.history.calculator.as_dict() == saved["calculator"]
            await at(hass, freezer, 11, 900)
            await at(hass, freezer, 12, 101)
            await at(hass, freezer, 3599, 103)
            await at(hass, freezer, 3600, 103)
            assert len((await disk(hass))["blocks"]) == 1
            assert (await disk(hass))["blocks"][0]["imported_kwh"] == "3"
        finally:
            await restored.async_stop()


async def test_real_core_shutdown_performs_final_write_before_fresh_core_restore(
    hass_tmp_config_dir, freezer, caplog
):
    async with real_core(hass_tmp_config_dir) as hass:
        collection = await start(hass)
        await at(hass, freezer, -1, 100)
        await at(hass, freezer, 0, 100)
        await at(hass, freezer, 1, 101)
        assert collection.dirty
        path = Path(hass.config.path(".storage", KEY))
    saved = json.loads(await asyncio.to_thread(path.read_text))["data"]
    assert saved["calculator"]["previous"]["meter_kwh"] == "101"
    assert collection.saved_revision == saved["revision"]
    assert not collection.dirty
    freezer.move_to(START + timedelta(seconds=10))
    async with real_core(hass_tmp_config_dir) as hass:
        restored = await start(hass)
        assert restored.history.calculator.as_dict() == saved["calculator"]
    assert "Unable to remove unknown job listener" not in caplog.text


@pytest.mark.parametrize("kind", ["payload", "version", "json", "config"])
async def test_corrupt_storage_or_configuration_pauses_without_overwriting(
    hass, freezer, writes, kind
):
    collection = await start(hass)
    await collection.async_stop()
    path = Path(hass.config.path(".storage", KEY))
    text = await hass.async_add_executor_job(path.read_text)
    data = json.loads(text)
    settings = dict(SETTINGS)
    if kind == "payload":
        data["data"]["calculator"] = {"broken": True}
    elif kind == "version":
        data["version"] = 999
    elif kind == "config":
        settings[HOURLY_IMPORT_CONFIRMED] = False
    content = "{invalid json" if kind == "json" else json.dumps(data)
    await hass.async_add_executor_job(path.write_text, content)
    storage.get_internal_store_manager(hass).async_invalidate(KEY)
    count = len(writes)
    restored = await start(hass, settings)
    assert restored.paused and restored.source is None
    await at(hass, freezer, 1000, 0)
    await restored.async_stop()
    assert len(writes) == count
    if kind != "json":
        assert await hass.async_add_executor_job(path.read_text) == content


async def test_source_change_and_disable_reenable_preserve_rows_without_bridging(
    hass, freezer
):
    first = await start(hass)
    await at(hass, freezer, -1, 100)
    await at(hass, freezer, 0, 100)
    await at(hass, freezer, 3599, 103)
    await at(hass, freezer, 3600, 103)
    await first.async_stop()
    old_rows = (await disk(hass))["blocks"]
    replacement = {
        **SETTINGS,
        HOURLY_IMPORT_ENTITY: "sensor.other",
        HOURLY_IMPORT_REVISION: 2,
    }
    second = await start(hass, replacement)
    try:
        assert second.history.epoch == 1
        assert (await disk(hass))["blocks"] == old_rows
        assert second.history.calculator.as_dict()["previous"] is None
        await at(hass, freezer, 3601, 10, entity="sensor.other")
        await at(hass, freezer, 3602, 11, entity="sensor.other")
    finally:
        await second.async_stop()
    disabled = await start(hass, {})
    before = await disk(hass)
    await disabled.async_stop()
    assert await disk(hass) == before
    third = await start(hass, {**SETTINGS, HOURLY_IMPORT_REVISION: 4})
    try:
        assert third.history.epoch == 2
        assert third.history.calculator.as_dict()["previous"] is None
        assert (await disk(hass))["blocks"] == old_rows
    finally:
        await third.async_stop()


async def test_real_entry_reload_preserves_entity_ids_and_other_statistics(
    hass, freezer, setup_electricity_pro
):
    entry = await setup_electricity_pro(
        energy_value="100", energy_source_type="lifetime"
    )
    prefixes = ("sensor.electricity_pro_", "binary_sensor.electricity_pro_")
    ids = {
        state.entity_id
        for state in hass.states.async_all()
        if state.entity_id.startswith(prefixes)
    }
    hass.config_entries.async_update_entry(entry, options=dict(SETTINGS))
    await hass.async_block_till_done()
    collection = entry.runtime_data.hourly_import
    assert collection.source is not None
    await at(hass, freezer, -1, 0)
    await at(hass, freezer, 0, 0)
    await at(hass, freezer, 1, 1)
    stats = entry.runtime_data._statistics_data()
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert (
        entry.runtime_data.hourly_import.history.calculator.as_dict()["previous"][
            "meter_kwh"
        ]
        == "1"
    )
    assert {
        state.entity_id
        for state in hass.states.async_all()
        if state.entity_id.startswith(prefixes)
    } == ids
    for section in ("local_costs", "energy_this_month", "export_ledger"):
        assert entry.runtime_data._statistics_data().get(section) == stats.get(section)


async def test_full_archive_has_a_bounded_real_write_size(hass, freezer, writes):
    collection = await start(hass)
    try:
        await at(hass, freezer, -1, 100)
        await at(hass, freezer, 0, 100)
        for index in range(MAX_BLOCKS):
            start_at = START - timedelta(hours=MAX_BLOCKS - index)
            collection.history.append(
                ImportBlockRecord(
                    HourlyImportBlock(
                        ENTITY,
                        0,
                        start_at,
                        start_at + timedelta(hours=1),
                        Decimal(0),
                        False,
                        False,
                    ),
                    "ha_receipt",
                )
            )
        collection.history.revision += 1
        before = len(writes)
        await collection.async_flush()
        assert len(writes) == before + 1
        assert len((await disk(hass))["blocks"]) == MAX_BLOCKS
        assert writes[-1][1] < 1024 * 1024
        await collection.async_flush()
        assert len(writes) == before + 1
    finally:
        await collection.async_stop()


async def three_day_collection(hass, freezer):
    first = START - timedelta(days=2)
    freezer.move_to(first - timedelta(seconds=2))
    collection = await start(hass)
    counter = 100
    for day, peak in enumerate((8, 7, 6)):
        boundary = first + timedelta(days=day)
        for when in (boundary - timedelta(seconds=1), boundary):
            await at(hass, freezer, (when - START).total_seconds(), counter)
        counter += peak
        for when in (
            boundary + timedelta(hours=1, seconds=-1),
            boundary + timedelta(hours=1),
        ):
            await at(hass, freezer, (when - START).total_seconds(), counter)
    snapshot = collection.committed
    values = {
        DEMAND_ENABLED: True,
        DEMAND_SCOPE: DemandScope(snapshot.binding.source, snapshot.epoch).as_dict(),
        DEMAND_PERIODS: [
            DemandTariffPeriod(
                START.date().replace(day=1), Decimal(49), True, Decimal(25)
            ).as_dict()
        ],
    }
    return collection, values, counter


@pytest.mark.parametrize("conflict_stage", ["bind", "observe"])
async def test_live_conflict_preserves_saved_hours_and_invalidates_demand(
    hass, freezer, writes, caplog, conflict_stage
):
    collection, values, counter = await three_day_collection(hass, freezer)
    publication = DemandEstimatePublication(hass, "hourly-test", collection, values)
    published = []

    @callback
    def received():
        published.append(publication.result)

    cancel = async_dispatcher_connect(hass, publication.signal, received)
    path = Path(hass.config.path(".storage", KEY))
    try:
        publication.start()
        assert publication.result.displayed_amount == "343.00"
        assert len(publication.result.peaks) == 3
        source = collection.source
        assert source.status == "fresh"
        saved = await disk(hass)
        saved_bytes = await hass.async_add_executor_job(path.read_bytes)
        count = len(writes)
        assert len(saved["blocks"]) == 3
        assert saved["schema"] == saved["calculator"]["version"] == 1
        assert collection.saved_revision == saved["revision"]

        # A normal report leaves unsaved work and a real five-minute timer.
        await at(hass, freezer, 3601, counter + 1)
        assert collection.dirty and collection._pending is not None
        assert not collection._lock.locked()
        assert len(writes) == count
        assert not published

        # Fail only the history boundary; delivery still uses a real HA report.
        with patch.object(
            collection.history,
            conflict_stage,
            side_effect=ValueError("history conflict"),
        ):
            await at(hass, freezer, 3602, counter + 2)

        assert "Conflicting hourly import history; collection paused" in caplog.text
        assert collection.paused and collection._pending is None
        assert source.status == "stopped" and source.last_report_at is None
        assert collection.committed is None
        assert collection.dirty
        paused_history = deepcopy(collection.history.as_dict())
        assert publication.result == demand_preview(collection, values)
        assert publication.result.status == "storage_paused"
        assert publication.result.gross_amount is None
        assert publication.result.displayed_amount is None
        assert publication.result.peaks == ()
        assert publication.attributes["source_entity"] is None
        assert published == [publication.result]

        # Neither more reports, the watchdog horizon nor the old save deadline
        # may resume collection or save the newer working revision.
        for seconds, value in ((3603, 999), (3604, 0), (3902, None)):
            await at(hass, freezer, seconds, value)
        await collection.async_flush()
        # Also exercise Store's read-only protection against a late direct save.
        await collection._store.async_save(collection.history.as_dict())
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
        await hass.async_block_till_done()
        hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)
        await hass.async_block_till_done()
        await collection.async_stop()

        assert source.status == "stopped" and source.last_report_at is None
        assert collection.history.as_dict() == paused_history
        assert collection.saved_revision == saved["revision"]
        assert len(writes) == count
        assert await disk(hass) == saved
        assert await hass.async_add_executor_job(path.read_bytes) == saved_bytes
        assert publication.result.status == "storage_paused"
        assert published == [publication.result]
    finally:
        cancel()
        publication.stop()
        await collection.async_stop()


async def test_three_day_estimate_survives_real_store_restore_without_preview_writes(
    hass, freezer, writes
):
    collection, values, _ = await three_day_collection(hass, freezer)
    try:
        result = demand_preview(collection, values)
        assert result.displayed_amount == "343.00"
        assert len(result.peaks) == 3
        publication = DemandEstimatePublication(hass, "hourly-test", collection, values)
        publication.start()
        assert publication.result == result
        count = len(writes)
        for _ in range(20):
            assert demand_preview(collection, values) == result
        assert len(writes) == count
        publication.stop()
    finally:
        await collection.async_stop()
    async with real_core(hass.config.config_dir) as fresh:
        restored = await start(fresh)
        try:
            assert demand_preview(restored, values) == result
            publication = DemandEstimatePublication(
                fresh, "hourly-test", restored, values
            )
            publication.start()
            assert publication.result == result
            publication.stop()
            assert len(writes) == count
        finally:
            await restored.async_stop()
