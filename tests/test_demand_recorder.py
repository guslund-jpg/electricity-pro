"""Demand previews have sparse actual history and no long-term statistics."""

import asyncio
from datetime import timedelta

import pytest
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
    statistics_during_period,
)
from pytest_homeassistant_custom_component.common import async_fire_time_changed_exact

from custom_components.electricity_pro.demand_tariff import DEMAND_PERIODS
from tests.test_demand_tariff import NOW
from tests.test_demand_publication import setup_display
from tests.test_total_publication_recorder import state_history
from tests.test_variable_cost_recorder import recording_home, compile_period


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations():
    """The recording helper enables its own isolated HA integration loader."""


@pytest.fixture(autouse=True)
async def clock(freezer, monkeypatch):
    freezer.move_to(NOW)
    loop = asyncio.get_running_loop()
    initial = loop.time()
    monkeypatch.setattr(
        loop, "time", lambda: initial + (dt_util.utcnow() - NOW).total_seconds()
    )


async def test_real_recorder_ignores_unchanged_views_and_keeps_zero_without_statistics(
    hass_tmp_config_dir, async_test_recorder, freezer
):
    async with recording_home(hass_tmp_config_dir, async_test_recorder) as hass:
        entry, ids = await setup_display(hass)
        await async_wait_recording_done(hass)
        initial = await hass.async_add_executor_job(
            state_history, hass, set(ids.values())
        )
        collection = entry.runtime_data.hourly_import
        for i in range(120):
            freezer.move_to(NOW + timedelta(seconds=i + 1))
            hass.states.async_set(
                "sensor.power", str(1000 + i), {"unit_of_measurement": "W"}
            )
            async_dispatcher_send(hass, collection.changed_signal)
            await hass.async_block_till_done()
        await async_wait_recording_done(hass)
        assert (
            await hass.async_add_executor_job(state_history, hass, set(ids.values()))
            == initial
        )
        view = entry.runtime_data.demand_estimate
        period = view._values[DEMAND_PERIODS][0]
        view._values[DEMAND_PERIODS] = [{**period, "price_per_kw": "0"}]
        view.refresh()
        await hass.async_block_till_done()
        await async_wait_recording_done(hass)
        assert hass.states.get(ids["demand_charge_estimate_this_month"]).state == "0.00"
        after = await hass.async_add_executor_job(
            state_history, hass, set(ids.values())
        )
        assert (
            len(after) == len(initial) + 2
        )  # Changed amount and shared price metadata.
        freezer.move_to(NOW + timedelta(minutes=5))
        async_fire_time_changed_exact(hass, dt_util.utcnow())
        await compile_period(hass, NOW)
        stats = await hass.async_add_executor_job(
            statistics_during_period,
            hass,
            NOW,
            NOW + timedelta(minutes=5),
            set(ids.values()),
            "5minute",
            None,
            {"state", "sum", "mean"},
        )
        assert stats == {}
