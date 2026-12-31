"""Manual grid settings retain accounting, identities and independent state."""

from copy import deepcopy
from datetime import datetime, timedelta
from decimal import Decimal as D
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from homeassistant.helpers.storage import Store

from tests.flow_helpers import confirm_grid, form_values, start_grid

ZONE = ZoneInfo("Europe/Stockholm")


@pytest.fixture
def hass_storage():
    """Use actual atomic statistics files for the reload checks."""
    yield {}


@pytest.fixture
def hass_config_dir(hass_tmp_config_dir):
    return hass_tmp_config_dir


async def setup(hass, setup_electricity_pro, freezer):
    await hass.config.async_set_time_zone(str(ZONE))
    freezer.move_to(datetime(2026, 12, 31, 23, 58, tzinfo=ZONE))
    return await setup_electricity_pro(
        energy_value="100",
        energy_source_type="lifetime",
        price_value="1.25",
        grid_fee_per_kwh=0.23,
        energy_tax_per_kwh=0.45,
        supplier_markup_per_kwh=0,
        fixed_supplier_fee_monthly=0,
        fixed_grid_fee_monthly=205,
    )


async def meter(hass, freezer, seconds, value):
    freezer.tick(timedelta(seconds=seconds))
    hass.states.async_set(
        "sensor.test_energy", str(value), {"unit_of_measurement": "kWh"}
    )
    await hass.async_block_till_done()


async def test_manual_fee_save_cancel_and_reload_preserve_energy_and_bookings(
    hass, setup_electricity_pro, freezer
):
    entry = await setup(hass, setup_electricity_pro, freezer)
    await meter(hass, freezer, 60, 101)
    runtime = entry.runtime_data
    await runtime._async_save_statistics()
    before = deepcopy(runtime._statistics_data())
    settings = deepcopy((dict(entry.data), dict(entry.options)))
    ids = {state.entity_id for state in hass.states.async_all()}
    # An unrelated private store is neither loaded nor rewritten by fee edits.
    independent = Path(
        hass.config.path(
            ".storage", f"electricity_pro.{entry.entry_id}.eltariff_imports"
        )
    )
    await hass.async_add_executor_job(independent.write_bytes, b"dormant evidence")
    manager = hass.config_entries.options
    result = await start_grid(manager, entry.entry_id)
    result = await manager.async_configure(
        result["flow_id"], {**form_values(result), "grid_mode": "time_of_use"}
    )
    manager.async_abort(result["flow_id"])
    assert (entry.data, entry.options) == settings
    assert runtime._statistics_data() == before
    result = await start_grid(manager, entry.entry_id)
    result = await confirm_grid(manager, result)
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    runtime = entry.runtime_data
    after = runtime._statistics_data()
    for key in (
        "local_costs",
        "energy_this_month",
        "energy_today_from_total",
        "recorder_period_baseline",
        "monthly_variable_cost_archive",
    ):
        assert after[key] == before[key]
    assert runtime.data.results.current_effective_price == D("1.93")
    assert runtime.data.results.household_variable_month == D("1.93")
    assert {state.entity_id for state in hass.states.async_all()} == ids
    assert (
        await hass.async_add_executor_job(independent.read_bytes) == b"dormant evidence"
    )
    stored = await Store(hass, 1, runtime._store.key).async_load()
    assert "grid_prices" not in stored
    await meter(hass, freezer, 15, 102)
    assert runtime.data.results.household_variable_month == D("3.86")
    assert runtime.data.results.energy_this_month == D(2)


async def test_manual_fees_keep_closed_cost_month_through_year_rollover_and_reload(
    hass, setup_electricity_pro, freezer
):
    entry = await setup(hass, setup_electricity_pro, freezer)
    await meter(hass, freezer, 60, 101)
    runtime = entry.runtime_data
    before_energy = runtime.data.results.energy_this_month
    assert before_energy == D(1)
    # Cross the year boundary without reconstructing the quiet meter interval.
    await meter(hass, freezer, 61, 102)
    closed = deepcopy(runtime._statistics_data()["monthly_variable_cost_archive"])
    assert sum((D(v) for v in closed["2026-12"]["components"].values()), D(0)).quantize(
        D(".00000001")
    ) == (D("1.93") * (D(1) + D(60) / 61)).quantize(D(".00000001"))
    new_month = runtime.data.results.energy_this_month
    assert new_month == D(0)  # First register reading establishes the month baseline.
    await runtime._async_save_statistics()
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    runtime = entry.runtime_data
    assert runtime.data.results.energy_this_month == new_month
    assert runtime._statistics_data()["monthly_variable_cost_archive"] == closed
    assert runtime.data.results.current_effective_price == D("1.93")
    assert runtime.data.context.fixed_grid_fee_this_month == D(205)
    await meter(hass, freezer, 15, 103)
    assert runtime.data.results.energy_this_month == D(1)
    assert (
        runtime._statistics_data()["monthly_variable_cost_archive"]["2026-12"]
        == closed["2026-12"]
    )


async def test_four_decimal_prices_are_kept_through_save_reload_and_calculation(
    hass, setup_electricity_pro, freezer
):
    """Use the January 2027 tariff from #616 without rounding any amount."""
    entry = await setup(hass, setup_electricity_pro, freezer)
    amounts = {
        "grid_fee_per_kwh": 0.272,
        "energy_tax_per_kwh": 0.4525,
        "fixed_grid_fee_monthly": 776,
    }
    manager = hass.config_entries.options
    result = await start_grid(manager, entry.entry_id)
    result = await confirm_grid(manager, result, amounts)
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    data = entry.runtime_data.data
    assert data.context.grid_fee_per_kwh + data.context.energy_tax_per_kwh == D(
        "0.7245"
    )
    assert data.results.current_effective_price == D("1.9745")
    reopened = form_values(await start_grid(manager, entry.entry_id))
    assert {key: reopened[key] for key in amounts} == amounts
