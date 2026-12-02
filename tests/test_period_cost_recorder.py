"""Exercise calendar resets and their introduction against real Recorder."""

from datetime import date, datetime, timedelta
from decimal import Decimal
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_component import DATA_INSTANCES
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.storage import Store
from pytest_homeassistant_custom_component.components.recorder.common import (
    statistics_during_period,
)

from custom_components.electricity_pro.recorder_periods import RecorderPeriodBaseline
from custom_components.electricity_pro.total_publication import total_publication_signal
from tests.test_variable_cost_recorder import (
    DECEMBER,
    compile_period,
    config_entry,
    recording_home,
    set_energy,
    set_price,
)

KEYS = (
    "energy_this_month",
    "cost_today",
    "cost_this_month",
    "total_supplier_cost_this_month",
    "total_cost_today",
    "total_cost_this_month",
)
LOCAL = ZoneInfo("Europe/Stockholm")


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations():
    """The recording helper enables integrations for each independently run core."""


async def setup_period_sensors(hass, price, energy):
    entry = config_entry()
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        entry,
        data={
            **entry.data,
            "fixed_supplier_fee_monthly": 0,
            "fixed_grid_fee_monthly": 0,
            "pricing_strategy": "market_price_plus_tariff",
            "price_included_components": ["market_energy"],
            "price_completeness": "partial",
            "supplier_markup_per_kwh": 0,
            "energy_tax_per_kwh": 0,
            "grid_fee_per_kwh": 0,
        },
    )
    hass.states.async_set("sensor.test_power", "1000", {"unit_of_measurement": "W"})
    set_price(hass, price)
    set_energy(hass, energy)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    ids = {
        k: registry.async_get_entity_id(
            "sensor", "electricity_pro", f"{entry.entry_id}_{k}"
        )
        for k in KEYS
    }
    assert all(ids.values())
    return entry, ids


async def publish(hass, ids):
    """Flush pending totals for these accounting scenarios, without polling."""
    async_dispatcher_send(hass, total_publication_signal("variable-cost-recorder"))
    for entity_id in ids.values():
        hass.data[DATA_INSTANCES]["sensor"].get_entity(entity_id).async_write_ha_state()
    await hass.async_block_till_done()


async def recorded_period(hass, ids, start):
    rows = await hass.async_add_executor_job(
        statistics_during_period,
        hass,
        start,
        start + timedelta(minutes=5),
        set(ids.values()),
        "5minute",
        None,
        {"state", "sum", "last_reset"},
    )
    return {key: rows[entity_id][-1] for key, entity_id in ids.items()}


async def seed_balance(hass, freezer, start, ids):
    await publish(hass, ids)
    freezer.move_to(start + timedelta(minutes=5))
    await compile_period(hass, start)
    freezer.move_to(start + timedelta(minutes=6))
    set_energy(hass, 1003)
    await hass.async_block_till_done()
    await publish(hass, ids)
    freezer.move_to(start + timedelta(minutes=10))
    await compile_period(hass, start + timedelta(minutes=5))
    return await recorded_period(hass, ids, start + timedelta(minutes=5))


@pytest.mark.parametrize("price", [2, -1])
async def test_real_recorder_keeps_sums_when_daily_and_monthly_values_reset(
    freezer, hass_tmp_config_dir, async_test_recorder, price
):
    start = DECEMBER - timedelta(minutes=10)
    freezer.move_to(start)
    async with recording_home(hass_tmp_config_dir, async_test_recorder) as hass:
        entry, ids = await setup_period_sensors(hass, price, 1000)
        before = await seed_balance(hass, freezer, start, ids)
        entry.runtime_data._async_daily_rollover(DECEMBER.astimezone(LOCAL))
        await hass.async_block_till_done()
        freezer.move_to(DECEMBER + timedelta(seconds=10))
        set_energy(hass, 1004)
        await hass.async_block_till_done()
        await publish(hass, ids)
        freezer.move_to(DECEMBER + timedelta(minutes=5))
        await compile_period(hass, DECEMBER)
        after = await recorded_period(hass, ids, DECEMBER)
        for key in KEYS:
            assert before[key]["last_reset"] is None
            assert after[key]["last_reset"] == DECEMBER.timestamp()
            assert after[key]["sum"] == pytest.approx(
                before[key]["sum"] + after[key]["state"]
            )
        assert after["energy_this_month"]["sum"] == 4
        # The late previous-month slice is a separate booking concern.
        assert after["cost_this_month"]["state"] != 0


@pytest.mark.parametrize("persistent_database", [True])
@pytest.mark.parametrize("price", [2, -1])
async def test_reset_baseline_survives_core_restart_across_month_boundary(
    freezer, hass_tmp_config_dir, async_test_recorder, persistent_database, price
):
    start = DECEMBER - timedelta(minutes=10)
    freezer.move_to(start)
    async with recording_home(hass_tmp_config_dir, async_test_recorder) as hass:
        entry, ids = await setup_period_sensors(hass, price, 1000)
        before = await seed_balance(hass, freezer, start, ids)
        await entry.runtime_data._async_save_statistics()
    freezer.move_to(DECEMBER + timedelta(minutes=1))
    async with recording_home(hass_tmp_config_dir, async_test_recorder) as hass:
        entry, restored_ids = await setup_period_sensors(hass, price, 1003)
        assert restored_ids == ids
        freezer.move_to(DECEMBER + timedelta(minutes=2))
        set_energy(hass, 1004)
        await hass.async_block_till_done()
        await publish(hass, ids)
        freezer.move_to(DECEMBER + timedelta(minutes=5))
        await compile_period(hass, DECEMBER)
        after = await recorded_period(hass, ids, DECEMBER)
        for key in KEYS:
            assert after[key]["last_reset"] == DECEMBER.timestamp()
            assert after[key]["sum"] == pytest.approx(
                before[key]["sum"] + after[key]["state"]
            )
        assert after["cost_this_month"]["state"] == price


@pytest.mark.parametrize("persistent_database", [True])
@pytest.mark.parametrize("older_checkpoint", [True, False])
async def test_upgrade_or_reload_midperiod_does_not_recount_existing_balance(
    freezer,
    hass_tmp_config_dir,
    async_test_recorder,
    persistent_database,
    older_checkpoint,
):
    start = DECEMBER + timedelta(hours=12)
    freezer.move_to(start)
    async with recording_home(hass_tmp_config_dir, async_test_recorder) as hass:
        entry, ids = await setup_period_sensors(hass, 2, 1000)
        before = await seed_balance(hass, freezer, start, ids)
        await entry.runtime_data._async_save_statistics()
    freezer.move_to(start + timedelta(minutes=11))
    async with recording_home(hass_tmp_config_dir, async_test_recorder) as hass:
        if older_checkpoint:
            store = Store(hass, 1, "electricity_pro.variable-cost-recorder.statistics")
            data = await store.async_load()
            data.pop("recorder_period_baseline")
            await store.async_save(data)
        entry, restored_ids = await setup_period_sensors(hass, 2, 1003)
        assert restored_ids == ids
        await publish(hass, ids)
        freezer.move_to(start + timedelta(minutes=15))
        await compile_period(hass, start + timedelta(minutes=10))
        after = await recorded_period(hass, ids, start + timedelta(minutes=10))
        for key in KEYS:
            assert after[key]["last_reset"] is None
            assert after[key]["state"] == before[key]["state"]
            assert after[key]["sum"] == before[key]["sum"]


async def test_reset_metadata_waits_for_the_matching_cost_value(
    freezer, hass_tmp_config_dir, async_test_recorder
):
    start = DECEMBER + timedelta(hours=12)
    freezer.move_to(start)
    async with recording_home(hass_tmp_config_dir, async_test_recorder) as hass:
        entry, ids = await setup_period_sensors(hass, 2, 1000)
        await seed_balance(hass, freezer, start, ids)
        next_day = DECEMBER + timedelta(days=1)
        freezer.move_to(next_day)
        entry.runtime_data._async_daily_rollover(next_day.astimezone(LOCAL))
        await publish(hass, ids)
        # The scheduled estimate still describes the last calculation's day.
        state = hass.states.get(ids["total_cost_today"])
        assert Decimal(state.state) == 6
        assert "last_reset" not in state.attributes
        set_energy(hass, 1004)
        await hass.async_block_till_done()
        await publish(hass, ids)
        state = hass.states.get(ids["total_cost_today"])
        assert Decimal(state.state) == 0
        assert datetime.fromisoformat(state.attributes["last_reset"]) == next_day
        assert "last_reset" not in hass.states.get(ids["energy_this_month"]).attributes


@pytest.mark.parametrize(
    "period,offset",
    [
        (date(2026, 3, 29), 1),
        (date(2026, 3, 30), 2),
        (date(2026, 10, 25), 2),
        (date(2026, 10, 26), 1),
    ],
)
def test_reset_uses_local_midnight_with_dst_offset(period, offset):
    baseline = RecorderPeriodBaseline(date(2026, 1, 1), LOCAL)
    reset = baseline.reset_at(period)
    assert reset.hour == 0
    assert reset.utcoffset() == timedelta(hours=offset)
    assert (
        RecorderPeriodBaseline.from_dict(baseline.as_dict(), LOCAL, period) == baseline
    )


@pytest.mark.parametrize("period", [None, date(2026, 11, 1), date(2026, 11, 30)])
def test_first_contract_period_has_no_new_reset(period):
    assert RecorderPeriodBaseline(date(2026, 11, 30), LOCAL).reset_at(period) is None


@pytest.mark.parametrize(
    "data",
    [
        None,
        {},
        {"started_on": "bad", "timezone": "Europe/Stockholm"},
        {"started_on": "2027-01-01", "timezone": "Europe/Stockholm"},
        {"started_on": "2026-11-30", "timezone": "UTC"},
    ],
)
async def test_invalid_or_changed_timezone_baseline_defers_activation(
    hass, freezer, data, caplog
):
    from custom_components.electricity_pro.coordinator import ElectricityProCoordinator

    freezer.move_to(DECEMBER)
    await hass.config.async_set_time_zone("Europe/Stockholm")
    coordinator = ElectricityProCoordinator(hass, config_entry())
    with patch.object(
        coordinator._store,
        "async_load",
        return_value={"recorder_period_baseline": data},
    ):
        await coordinator._async_restore_statistics()
    assert coordinator.recorder_period_baseline.started_on == date(2026, 12, 1)
    assert "Ignoring invalid Recorder period baseline" in caplog.text
