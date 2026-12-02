"""Verify automatic buffered totals against real SQLite history/statistics."""

import asyncio
import json
from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select
from homeassistant.components.recorder.db_schema import (
    StateAttributes,
    States,
    StatesMeta,
)
from homeassistant.helpers.recorder import get_instance
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
    statistics_during_period,
)

from tests.test_period_cost_recorder import recorded_period, setup_period_sensors
from tests.test_total_publication import START, TOTALS, source_energy, tick
from tests.test_variable_cost_recorder import DECEMBER, compile_period, recording_home


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations():
    """The recording helper enables integrations separately on each core."""


@pytest.fixture
async def recorder_clock(freezer, monkeypatch):
    """Move wall and event-loop time together for the actual HA timers."""
    freezer.move_to(START)
    loop = asyncio.get_running_loop()
    loop_start = loop.time()
    monkeypatch.setattr(
        loop, "time", lambda: loop_start + (dt_util.utcnow() - START).total_seconds()
    )


def state_history(hass, entity_ids):
    with get_instance(hass).get_session() as session:
        rows = session.execute(
            select(StatesMeta.entity_id, States.state, StateAttributes.shared_attrs)
            .select_from(StatesMeta)
            .join(States, States.metadata_id == StatesMeta.metadata_id)
            .join(
                StateAttributes, StateAttributes.attributes_id == States.attributes_id
            )
            .where(StatesMeta.entity_id.in_(entity_ids))
            .order_by(States.state_id)
        ).all()
        return [(entity, value, json.loads(attrs)) for entity, value, attrs in rows]


async def history(hass, ids):
    await async_wait_recording_done(hass)
    return await hass.async_add_executor_job(state_history, hass, ids)


@pytest.mark.parametrize("price", [2, 0, -1])
async def test_real_history_coalesces_bursts_and_keeps_signed_statistics(
    freezer, hass_tmp_config_dir, async_test_recorder, recorder_clock, price
):
    async with recording_home(hass_tmp_config_dir, async_test_recorder) as hass:
        entry, ids = await setup_period_sensors(hass, price, 1000)
        for i in range(1, 121):
            at = START + timedelta(seconds=i)
            freezer.move_to(at)
            await source_energy(hass, Decimal(1000) + Decimal(i) / 1000)
            await tick(hass, freezer, at)
        for i in range(121, 131):
            freezer.move_to(START + timedelta(seconds=i))
            await source_energy(hass, "1000.120", force_update=True)
        await tick(hass, freezer, START + timedelta(minutes=5))
        rows = await history(hass, set(TOTALS.values()) | {"sensor.test_energy"})
        for key, entity in TOTALS.items():
            values = [value for e, value, _ in rows if e == entity]
            if price == 0 and key not in {"current_energy", "energy_this_month"}:
                # Changing coverage is retained even when the amount stays zero.
                assert len(values) <= 3
            else:
                assert len(values) == 3
            expected = Decimal("0.120") * (
                1 if key in {"current_energy", "energy_this_month"} else price
            )
            assert Decimal(values[-1]) == expected
        assert sum(e == "sensor.test_energy" for e, _, _ in rows) >= 121
        assert entry.runtime_data.data.results.current_energy == Decimal("0.120")
        await compile_period(hass, START)
        stats = await recorded_period(hass, ids, START)
        for key, stat in stats.items():
            expected = Decimal("0.120") * (1 if key == "energy_this_month" else price)
            assert stat["sum"] == pytest.approx(float(expected))
        for minute in range(10, 61, 5):
            await tick(hass, freezer, START + timedelta(minutes=minute))
            await compile_period(hass, START + timedelta(minutes=minute - 5))
        hourly = await hass.async_add_executor_job(
            statistics_during_period,
            hass,
            START,
            START + timedelta(hours=1),
            set(ids.values()),
            "hour",
            None,
            {"state", "sum"},
        )
        for key, entity in ids.items():
            expected = Decimal("0.120") * (1 if key == "energy_this_month" else price)
            assert hourly[entity][-1]["sum"] == pytest.approx(float(expected))


@pytest.mark.parametrize("month_boundary", [False, True])
@pytest.mark.parametrize("price", [2, -1])
async def test_automatic_cycle_flush_keeps_closing_value_before_reset(
    freezer,
    hass_tmp_config_dir,
    async_test_recorder,
    recorder_clock,
    month_boundary,
    price,
):
    boundary = DECEMBER if month_boundary else DECEMBER + timedelta(days=2)
    start = boundary - timedelta(minutes=5)
    freezer.move_to(start)
    async with recording_home(hass_tmp_config_dir, async_test_recorder) as hass:
        _, ids = await setup_period_sensors(hass, price, 1000)
        for seconds, value in ((45, "1000.5"), (15, "1001")):
            freezer.move_to(boundary - timedelta(seconds=seconds))
            await source_energy(hass, value)
        await tick(hass, freezer, boundary + timedelta(seconds=1))
        freezer.move_to(boundary + timedelta(seconds=10))
        await source_energy(hass, "1001.1")
        for minute in range(1, 6):
            await tick(hass, freezer, boundary + timedelta(minutes=minute, seconds=1))
        rows = await history(hass, set(TOTALS.values()))
        for key in ("current_energy", "cost_today"):
            values = [
                Decimal(value) for entity, value, _ in rows if entity == TOTALS[key]
            ]
            closing = Decimal(1 if key == "current_energy" else price)
            assert values[:3] == [0, closing, 0]
        if month_boundary:
            monthly = [
                (value, attrs)
                for entity, value, attrs in rows
                if entity == ids["cost_this_month"]
            ]
            assert Decimal(monthly[1][0]) == price
            assert monthly[1][1].get("last_reset") is None
            assert datetime.fromisoformat(monthly[2][1]["last_reset"]) == boundary
        await compile_period(hass, start)
        await compile_period(hass, boundary)
        stats = await recorded_period(hass, ids, boundary)
        assert stats["cost_today"]["sum"] == pytest.approx(price * 1.04)
        assert stats["energy_this_month"]["sum"] == pytest.approx(1.1)
        assert stats["cost_this_month"]["sum"] == pytest.approx(
            price * (1.04 if month_boundary else 1.1)
        )


@pytest.mark.parametrize("persistent_database", [True])
async def test_actual_core_restart_flushes_pending_totals_without_recounting(
    freezer,
    hass_tmp_config_dir,
    async_test_recorder,
    recorder_clock,
    persistent_database,
):
    async with recording_home(hass_tmp_config_dir, async_test_recorder) as hass:
        _, ids = await setup_period_sensors(hass, 2, 1000)
        freezer.move_to(START + timedelta(seconds=20))
        await source_energy(hass, "1000.2")
        assert Decimal(hass.states.get(ids["cost_today"]).state) == 0
    freezer.move_to(START + timedelta(seconds=30))
    async with recording_home(hass_tmp_config_dir, async_test_recorder) as hass:
        _, restored = await setup_period_sensors(hass, 2, "1000.2")
        assert restored == ids
        assert Decimal(hass.states.get(ids["cost_today"]).state) == Decimal("0.4")
        freezer.move_to(START + timedelta(seconds=40))
        await source_energy(hass, "1000.3")
        for seconds in range(90, 301, 60):
            await tick(hass, freezer, START + timedelta(seconds=seconds))
        await tick(hass, freezer, START + timedelta(minutes=5, seconds=1))
        rows = await history(hass, {ids["cost_today"]})
        values = [Decimal(value) for _, value, _ in rows if value != "unavailable"]
        assert values == [0, Decimal("0.4"), Decimal("0.4"), Decimal("0.6")]
        await compile_period(hass, START)
        stats = await recorded_period(hass, ids, START)
        assert stats["cost_today"]["sum"] == pytest.approx(0.6)
        assert stats["energy_this_month"]["sum"] == pytest.approx(0.3)


async def test_actual_statistics_preserve_pending_energy_across_source_gap(
    freezer, hass_tmp_config_dir, async_test_recorder, recorder_clock
):
    async with recording_home(hass_tmp_config_dir, async_test_recorder) as hass:
        _, ids = await setup_period_sensors(hass, 2, 1000)
        for seconds, value in (
            (10, "1000.1"),
            (20, "unavailable"),
            (30, "1000.2"),
            (40, "1000.3"),
        ):
            freezer.move_to(START + timedelta(seconds=seconds))
            await source_energy(hass, value)
        for minute in range(1, 6):
            await tick(hass, freezer, START + timedelta(minutes=minute))
        rows = await history(hass, {TOTALS["current_energy"]})
        values = [value for _, value, _ in rows]
        assert values == ["0", "0.1", "unavailable", "0.2", "0.3"]
        await compile_period(hass, START)
        stats = await recorded_period(hass, ids, START)
        assert stats["energy_this_month"]["sum"] == pytest.approx(0.3)
        assert stats["cost_today"]["sum"] == pytest.approx(0.4)
