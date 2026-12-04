"""Compare adapter/control writes in real local Recorder; no deployed HA I/O."""

import asyncio
from collections import Counter
from contextlib import asynccontextmanager
from datetime import timedelta
from decimal import Decimal

import pytest
from homeassistant.helpers import frame
from homeassistant.helpers.recorder import get_instance
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_test_home_assistant
from sqlalchemy import event, select
from homeassistant.components.recorder.db_schema import States, StatesMeta
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.electricity_pro.hourly_import_source import HourlyImportSource
from custom_components.electricity_pro.hourly_import import HourlyImportCalculator
from custom_components.electricity_pro.hourly_import_storage import (
    HourlyImportCollection,
)
from tests.test_hourly_import_source import ENTITY, START
from custom_components.electricity_pro.demand_tariff_config import demand_preview
from custom_components.electricity_pro.demand_tariff import (
    DemandScope,
    DemandTariffPeriod,
    tariff_month,
)


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations():
    """The isolated cores below do not load Electricity Pro or other integrations."""


@pytest.fixture(autouse=True)
async def recorder_clock(freezer, monkeypatch):
    freezer.move_to(START)
    loop = asyncio.get_running_loop()
    initial = loop.time()
    monkeypatch.setattr(
        loop, "time", lambda: initial + (dt_util.utcnow() - START).total_seconds()
    )


@asynccontextmanager
async def recording_source(config_dir, async_test_recorder, config=None):
    async with async_test_home_assistant(config_dir=config_dir) as hass:
        frame.async_setup(hass)
        try:
            async with async_test_recorder(hass, config):
                yield hass
        finally:
            await hass.async_stop(force=True)


def recorded_source_rows(hass):
    with get_instance(hass).get_session() as session:
        return list(
            session.scalars(
                select(States.state)
                .join(StatesMeta, StatesMeta.metadata_id == States.metadata_id)
                .where(StatesMeta.entity_id == ENTITY)
                .order_by(States.state_id)
            )
        )


async def send(hass, freezer, seconds, value="0", **attributes):
    freezer.move_to(START + timedelta(seconds=seconds))
    hass.states.async_set(ENTITY, value, {"unit_of_measurement": "kWh", **attributes})
    await hass.async_block_till_done()


def count_writes(writes):
    def executed(_conn, _cursor, statement, _parameters, _context, _many):
        sql = statement.upper()
        for prefix in (
            "INSERT INTO STATES ",
            "UPDATE STATES SET",
            "INSERT INTO STATE_ATTRIBUTES ",
        ):
            if sql.startswith(prefix):
                writes[prefix] += 1

    return executed


async def test_persistent_collection_adds_no_recorder_dml(
    hass_tmp_config_dir, async_test_recorder, freezer
):
    results = []
    for enabled in (False, True):
        freezer.move_to(START)
        async with recording_source(hass_tmp_config_dir, async_test_recorder) as hass:
            await send(hass, freezer, 0)
            await async_wait_recording_done(hass)
            writes = Counter()
            executed = count_writes(writes)
            engine = get_instance(hass).engine
            event.listen(engine, "before_cursor_execute", executed)
            collection = HourlyImportCollection(
                hass,
                "recorder-test",
                {
                    "hourly_import_entity": ENTITY,
                    "hourly_import_confirmed": True,
                    "hourly_import_revision": 1,
                },
            )
            try:
                if enabled:
                    await collection.async_start()
                for seconds in range(1, 121):
                    await send(hass, freezer, seconds)
                    if enabled:
                        snapshot = collection.committed
                        if snapshot is not None:
                            result = demand_preview(
                                collection,
                                {
                                    "demand_tariff_enabled": True,
                                    "demand_tariff_scope": DemandScope(
                                        snapshot.binding.source, snapshot.epoch
                                    ).as_dict(),
                                    "demand_tariff_periods": [
                                        DemandTariffPeriod(
                                            tariff_month(START),
                                            Decimal(49),
                                            True,
                                            Decimal(25),
                                        ).as_dict()
                                    ],
                                },
                            )
                            assert result.gross_amount is None
                await async_wait_recording_done(hass)
                assert await hass.async_add_executor_job(
                    recorded_source_rows, hass
                ) == ["0"]
                await send(hass, freezer, 121, "1")
                await collection.async_stop()
                await async_wait_recording_done(hass)
                assert await hass.async_add_executor_job(
                    recorded_source_rows, hass
                ) == ["0", "1"]
                if enabled:
                    assert not collection.dirty
                    assert (
                        collection.history.calculator.as_dict()["previous"]["meter_kwh"]
                        == "1"
                    )
                results.append(dict(writes))
            finally:
                await collection.async_stop()
                event.remove(engine, "before_cursor_execute", executed)
    assert results[0] == results[1]
    assert results[0]["INSERT INTO STATES "] == 1


async def test_adapter_adds_neither_recorder_inserts_nor_updates(
    hass_tmp_config_dir, async_test_recorder, freezer
):
    results = []
    for enabled in (False, True):
        freezer.move_to(START)
        async with recording_source(hass_tmp_config_dir, async_test_recorder) as hass:
            readings = []
            adapter = HourlyImportSource(hass, ENTITY, readings.append)
            await send(hass, freezer, 0)
            await async_wait_recording_done(hass)
            writes = Counter()

            executed = count_writes(writes)
            engine = get_instance(hass).engine
            event.listen(engine, "before_cursor_execute", executed)
            try:
                if enabled:
                    adapter.start()
                for seconds in range(1, 121):
                    await send(hass, freezer, seconds)
                await async_wait_recording_done(hass)
                zero_rows = await hass.async_add_executor_job(
                    recorded_source_rows, hass
                )
                assert zero_rows == ["0"]
                # Also compare the normal writes when the register really changes.
                await send(hass, freezer, 121, "1")
                await async_wait_recording_done(hass)
                rows = await hass.async_add_executor_job(recorded_source_rows, hass)
                assert rows == ["0", "1"]
                if enabled:
                    assert len(readings) == 120
                    assert adapter.status == "fresh"
                    assert readings[0].meter_kwh == 0
                    assert readings[-1].meter_kwh == 1
                results.append(dict(writes))
            finally:
                adapter.stop()
                event.remove(engine, "before_cursor_execute", executed)
    assert results[0] == results[1]
    assert results[0]["INSERT INTO STATES "] == 1


@pytest.mark.parametrize("exclude_helper", [False, True])
async def test_timestamp_helper_requires_its_own_recorder_exclusion(
    hass_tmp_config_dir, async_test_recorder, freezer, exclude_helper
):
    config = {"exclude": {"entities": [ENTITY]}} if exclude_helper else None
    async with recording_source(
        hass_tmp_config_dir, async_test_recorder, config
    ) as hass:
        readings = []
        adapter = HourlyImportSource(
            hass, ENTITY, readings.append, timestamp_attribute="report_seen"
        )
        adapter.start()
        try:
            for seconds in range(1, 121):
                await send(
                    hass,
                    freezer,
                    seconds,
                    report_seen=(START + timedelta(seconds=seconds)).isoformat(),
                )
            await async_wait_recording_done(hass)
            rows = await hass.async_add_executor_job(recorded_source_rows, hass)
            assert rows == ([] if exclude_helper else ["0"] * 120)
            assert len(readings) == 119
            assert all(reading.meter_kwh == 0 for reading in readings)
            assert adapter.status == "fresh"
        finally:
            adapter.stop()


async def test_two_fresh_cores_resume_supplied_calculation_state_without_replay_spike(
    hass_tmp_config_dir, async_test_recorder, freezer
):
    import json

    calculator = HourlyImportCalculator(started_at=START - timedelta(minutes=1))
    freezer.move_to(START - timedelta(seconds=2))
    async with recording_source(hass_tmp_config_dir, async_test_recorder) as hass:
        adapter = HourlyImportSource(
            hass, ENTITY, lambda reading: calculator.observe(reading)
        )
        adapter.start()
        await send(hass, freezer, -1, "100")
        await send(hass, freezer, 0, "100")
        await send(hass, freezer, 30, "100.1")
        checkpoint = json.loads(json.dumps(calculator.as_dict()))
    assert adapter.status == "stopped"

    freezer.move_to(START + timedelta(seconds=70))
    calculator = HourlyImportCalculator.from_dict(
        checkpoint, started_at=dt_util.utcnow()
    )
    blocks = []

    def consume(reading):
        if block := calculator.observe(reading):
            blocks.append(block)

    async with recording_source(hass_tmp_config_dir, async_test_recorder) as hass:
        adapter = HourlyImportSource(hass, ENTITY, consume)
        adapter.start()
        try:
            await send(hass, freezer, 70, "900", restored=True)
            await send(hass, freezer, 71, "900")
            await send(hass, freezer, 72, "100.2")
            await send(hass, freezer, 3599, "103")
            await send(hass, freezer, 3600, "103")
            assert len(blocks) == 1
            assert blocks[0].start == START
            assert blocks[0].imported_kwh == 3
        finally:
            adapter.stop()
