"""Reconcile dated bookings, monthly archives and Recorder through midnight."""

from datetime import timedelta
from decimal import Decimal as D
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from homeassistant.util.file import WriteError
from homeassistant.helpers.storage import Store
from pytest_homeassistant_custom_component.components.recorder.common import (
    statistics_during_period,
)

from custom_components.electricity_pro.cost_ledger import CostLedger
from custom_components.electricity_pro.monthly_cost_archive import (
    MonthlyVariableCostArchive,
)
from custom_components.electricity_pro.pricing import (
    EffectivePriceBreakdown,
    VariableCostComponent,
)
from tests.test_variable_cost_recorder import (
    DECEMBER,
    NOVEMBER,
    compile_period,
    config_entry,
    recording_home,
    set_energy,
    set_price,
)

COMPONENTS = {
    VariableCostComponent.MARKET_ENERGY: "sensor.electricity_pro_spot_energy_cost_this_month",
    VariableCostComponent.SUPPLIER_MARKUP: "sensor.electricity_pro_supplier_markup_cost_this_month",
    VariableCostComponent.ENERGY_TAX: "sensor.electricity_pro_energy_tax_cost_this_month",
    VariableCostComponent.VARIABLE_GRID_FEE: "sensor.electricity_pro_variable_grid_cost_this_month",
}
LOCAL = ZoneInfo("Europe/Stockholm")


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations():
    """The recording helper enables integrations separately on each core."""


async def setup_components(hass, price, energy):
    entry = config_entry()
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        entry,
        data={
            **entry.data,
            "pricing_strategy": "market_price_plus_tariff",
            "price_included_components": ["market_energy"],
            "price_completeness": "partial",
            "supplier_markup_per_kwh": 0.1,
            "energy_tax_per_kwh": 0.45,
            "grid_fee_per_kwh": 0.125,
        },
    )
    hass.states.async_set("sensor.test_power", "1000", {"unit_of_measurement": "W"})
    set_price(hass, price)
    set_energy(hass, energy)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry.runtime_data


async def flush_components(hass, coordinator):
    """Acknowledge closing and new snapshots in order, independently of timers."""
    history = coordinator._variable_cost_history
    for _ in range(len(history.as_list()) + 1):
        if not history.dirty:
            break
        await coordinator._async_save_statistics()
        await hass.async_block_till_done()
    assert not history.dirty


async def component_statistics(hass, start):
    return await hass.async_add_executor_job(
        statistics_during_period,
        hass,
        start,
        start + timedelta(minutes=5),
        set(COMPONENTS.values()),
        "5minute",
        None,
        {"state", "sum", "last_reset"},
    )


@pytest.mark.parametrize("price", [2, 0, -1])
@pytest.mark.parametrize("failed_write", [False, True])
async def test_real_recorder_reconciles_every_component_after_late_split(
    freezer, hass_tmp_config_dir, async_test_recorder, price, failed_write
):
    start = DECEMBER - timedelta(minutes=5)
    freezer.move_to(start)
    async with recording_home(hass_tmp_config_dir, async_test_recorder) as hass:
        coordinator = await setup_components(hass, price, 100)
        await flush_components(hass, coordinator)
        freezer.move_to(DECEMBER - timedelta(minutes=2))
        set_energy(hass, 101)
        await hass.async_block_till_done()
        await flush_components(hass, coordinator)
        freezer.move_to(DECEMBER)
        await compile_period(hass, start)
        coordinator._async_daily_rollover(DECEMBER.astimezone(LOCAL))
        await flush_components(hass, coordinator)
        assert all(
            hass.states.get(e).attributes["last_reset"] == NOVEMBER.isoformat()
            for e in COMPONENTS.values()
        )

        freezer.move_to(DECEMBER + timedelta(minutes=1))
        set_energy(hass, 102)
        await hass.async_block_till_done()
        archive = coordinator.monthly_variable_cost_history
        assert [m.month.isoformat() for m in archive] == ["2026-11-01", "2026-12-01"]
        if failed_write:
            with patch.object(
                coordinator._store, "_write_prepared_data", side_effect=WriteError
            ):
                await coordinator._async_save_statistics()
            assert all(
                hass.states.get(e).attributes["last_reset"] == NOVEMBER.isoformat()
                for e in COMPONENTS.values()
            )
        await flush_components(hass, coordinator)
        checkpoint = coordinator._variable_cost_history.as_list()
        # A duplicate source report must produce neither a second booking nor a reset.
        hass.states.async_set(
            "sensor.test_energy",
            "102",
            {"unit_of_measurement": "kWh"},
            force_update=True,
        )
        await hass.async_block_till_done()
        await flush_components(hass, coordinator)
        assert coordinator.monthly_variable_cost_history == archive
        assert coordinator._variable_cost_history.as_list() == checkpoint
        freezer.move_to(DECEMBER + timedelta(minutes=5))
        await compile_period(hass, DECEMBER)
        rows = await component_statistics(hass, DECEMBER)
        for component, entity_id in COMPONENTS.items():
            recorded = rows[entity_id][-1]
            closed = dict(archive[0].components)[component]
            current = dict(archive[1].components)[component]
            assert recorded["state"] == pytest.approx(float(current))
            assert recorded["sum"] == pytest.approx(float(closed + current))
            assert recorded["last_reset"] == DECEMBER.timestamp()


@pytest.mark.parametrize("persistent_database", [True])
async def test_restart_replays_pending_closing_then_new_period_without_duplicates(
    freezer, hass_tmp_config_dir, async_test_recorder, persistent_database
):
    start = DECEMBER - timedelta(minutes=5)
    freezer.move_to(start)
    async with recording_home(hass_tmp_config_dir, async_test_recorder) as hass:
        coordinator = await setup_components(hass, -1, 100)
        await flush_components(hass, coordinator)
        freezer.move_to(DECEMBER - timedelta(minutes=2))
        set_energy(hass, 101)
        await hass.async_block_till_done()
        await flush_components(hass, coordinator)
        freezer.move_to(DECEMBER)
        await compile_period(hass, start)
        coordinator._async_daily_rollover(DECEMBER.astimezone(LOCAL))
        freezer.move_to(DECEMBER + timedelta(minutes=1))
        set_energy(hass, 102)
        await hass.async_block_till_done()
        # Persist both snapshots, acknowledge only the closing month, then
        # stop without the next write. The saved queue still contains both.
        with patch.object(coordinator, "_schedule_statistics_save"):
            await coordinator._async_save_statistics()
        assert coordinator.recorded_variable_costs.last_reset == NOVEMBER
        archive = coordinator.monthly_variable_cost_history
        stored = await Store(hass, 1, coordinator._store.key).async_load()
        assert len(stored["variable_cost_statistics"]) == 2
        with patch.object(coordinator._store, "async_save"):
            await hass.config_entries.async_unload(coordinator._entry.entry_id)

    freezer.move_to(DECEMBER + timedelta(minutes=2))
    async with recording_home(hass_tmp_config_dir, async_test_recorder) as hass:
        coordinator = await setup_components(hass, -1, 102)
        await flush_components(hass, coordinator)
        assert coordinator.monthly_variable_cost_history == archive
        freezer.move_to(DECEMBER + timedelta(minutes=5))
        await compile_period(hass, DECEMBER)
        rows = await component_statistics(hass, DECEMBER)
        for component, entity_id in COMPONENTS.items():
            expected = sum(dict(m.components)[component] for m in archive)
            assert rows[entity_id][-1]["sum"] == pytest.approx(float(expected))
            assert rows[entity_id][-1]["last_reset"] == DECEMBER.timestamp()


@pytest.mark.parametrize("rate", [D(2), D(0), D(-1)])
def test_ledger_emits_exactly_the_bookings_added_to_both_archive_months(rate):
    ledger = CostLedger()
    archive = MonthlyVariableCostArchive()
    price = EffectivePriceBreakdown(
        rate, ((VariableCostComponent.MARKET_ENERGY, rate),)
    )
    before = (DECEMBER - timedelta(seconds=30)).astimezone(LOCAL)
    after = (DECEMBER + timedelta(seconds=30)).astimezone(LOCAL)
    assert (
        ledger.update(
            before,
            D(100),
            rate,
            rate,
            "SEK",
            lifetime=True,
            breakdown=price,
            monthly_archive=archive,
        )
        == ()
    )
    assert ledger.pending_interval_start(DECEMBER.astimezone(LOCAL)) == before
    bookings = ledger.update(
        after,
        D(102),
        rate,
        rate,
        "SEK",
        lifetime=True,
        breakdown=price,
        monthly_archive=archive,
    )
    assert len(bookings) == len(archive.months) == 2
    for booking, month in zip(bookings, archive.months, strict=True):
        assert (booking.energy, booking.amounts) == (month.priced_kwh, month.components)
        assert booking.currency == month.currency
        assert (booking.start, booking.stop) == (month.started_at, month.covered_until)
    assert sum(b.energy for b in bookings) == 2
    assert (
        ledger.update(
            after,
            D(102),
            rate,
            rate,
            "SEK",
            lifetime=True,
            breakdown=price,
            monthly_archive=archive,
        )
        == ()
    )


def test_open_interval_wait_is_bounded_and_not_restored_after_restart():
    ledger = CostLedger()
    start = (DECEMBER - timedelta(seconds=30)).astimezone(LOCAL)
    ledger.update(start, D(100), D(2), D(2), "SEK", lifetime=True)
    assert ledger.pending_interval_start(start + timedelta(seconds=900)) == start
    assert (
        ledger.pending_interval_start(start + timedelta(seconds=900, microseconds=1))
        is None
    )
    assert ledger.pending_interval_start(start - timedelta(seconds=1)) is None
    assert CostLedger.from_dict(ledger.as_dict()).pending_interval_start(start) is None
    ledger.update(start, None, D(2), D(2), "SEK", lifetime=True)
    assert ledger.pending_interval_start(start) is None


def test_history_advances_without_fabricated_cost_after_open_interval_expires():
    from custom_components.electricity_pro.variable_cost_statistics import (
        VariableCostHistory,
    )

    ledger = CostLedger()
    history = VariableCostHistory()
    start = (DECEMBER - timedelta(seconds=30)).astimezone(LOCAL)
    price = EffectivePriceBreakdown(
        D(2), ((VariableCostComponent.MARKET_ENERGY, D(2)),)
    )
    for instant in (start, DECEMBER.astimezone(LOCAL)):
        bookings = ledger.update(
            instant, D(100), D(2), D(2), "SEK", lifetime=True, breakdown=price
        )
        history.update(
            instant,
            "SEK",
            price,
            bookings,
            pending_since=ledger.pending_interval_start(instant),
        )
    assert history.checkpoint.last_reset == NOVEMBER
    assert dict(history.checkpoint.amounts) == {VariableCostComponent.MARKET_ENERGY: 0}
    history.confirm(history.checkpoint)
    expired = start + timedelta(seconds=901)
    bookings = ledger.update(
        expired, D(100), D(2), D(2), "SEK", lifetime=True, breakdown=price
    )
    history.update(
        expired,
        "SEK",
        price,
        bookings,
        pending_since=ledger.pending_interval_start(expired),
    )
    assert bookings == ()
    assert history.checkpoint.last_reset == DECEMBER
    assert dict(history.checkpoint.amounts) == {VariableCostComponent.MARKET_ENERGY: 0}
