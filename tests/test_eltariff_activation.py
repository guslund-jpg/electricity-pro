"""Atomic grid-source changes exercised through real HA checkpoints and flows."""

import asyncio
from copy import deepcopy
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal as D
import json
from pathlib import Path
from unittest.mock import patch

import pytest
from homeassistant.core import CoreState
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.file import WriteError
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.electricity_pro.eltariff import EltariffError
from custom_components.electricity_pro.eltariff_imports import EltariffImports
from custom_components.electricity_pro.grid_prices import GridPrices
from custom_components.electricity_pro.pricing import PriceCompleteness
from tests.flow_helpers import grid_advanced
from tests.flow_helpers import form_values
from tests.test_grid_prices import annual_tariff, local, tariff, ZONE


@pytest.fixture
def hass_storage():
    yield {}


@pytest.fixture
def hass_config_dir(hass_tmp_config_dir):
    return hass_tmp_config_dir


async def setup(hass, setup_electricity_pro, freezer, *, complete=False, fixed=310):
    await hass.config.async_set_time_zone(str(ZONE))
    freezer.move_to(local(15, 12))
    entry = await setup_electricity_pro(
        energy_value="100",
        energy_source_type="lifetime",
        price_value="1.25",
        price_completeness=PriceCompleteness.COMPLETE
        if complete
        else PriceCompleteness.PARTIAL,
        grid_fee_per_kwh=0.1,
        energy_tax_per_kwh=0.2,
        supplier_markup_per_kwh=0,
        fixed_supplier_fee_monthly=0,
        fixed_grid_fee_monthly=fixed,
    )
    await EltariffImports(hass, entry.entry_id).async_confirm(
        tariff(), dt_util.utcnow()
    )
    return entry


async def meter(hass, freezer, at, amount):
    freezer.move_to(at)
    hass.states.async_set(
        "sensor.test_energy", str(amount), {"unit_of_measurement": "kWh"}
    )
    await hass.async_block_till_done()


async def test_activation_replaces_manual_rates_once_and_does_not_reprice_open_delta(
    hass, setup_electricity_pro, freezer
):
    entry = await setup(hass, setup_electricity_pro, freezer)
    runtime = entry.runtime_data
    await meter(hass, freezer, local(15, 12) + timedelta(minutes=1), 101)
    assert runtime.data.results.household_variable_month == D("1.55")
    before_settings = deepcopy((dict(entry.data), dict(entry.options)))
    freezer.move_to(local(15, 12) + timedelta(minutes=2))
    await runtime.async_activate_eltariff(0)
    assert (entry.data, entry.options) == before_settings
    assert runtime.data.context.grid_fee_per_kwh == D(".23")
    assert runtime.data.context.energy_tax_per_kwh == D(".45")
    assert runtime.data.results.current_effective_price == D("1.93")
    assert runtime.data.results.current_cost_rate == D("1.234") * D("1.93")
    await meter(hass, freezer, local(15, 12) + timedelta(minutes=3), 103)
    assert runtime.data.results.household_variable_month == D("1.55") + D("1.55") + D(
        "1.93"
    )
    assert runtime.data.results.household_fixed_grid_month.quantize(D(".01")) == D(
        "145.03"
    )
    saved = await Store(hass, 1, runtime._store.key).async_load()
    assert saved["grid_prices"]["revision"] == 1
    assert D(saved["local_costs"]["monthly_effective"]) == D("1.55")
    assert runtime.data.results.household_missing_fees == ()


@pytest.mark.parametrize("complete", [False, True])
async def test_reload_preserves_bookings_and_selected_rates_even_after_new_import(
    hass, setup_electricity_pro, freezer, complete
):
    entry = await setup(hass, setup_electricity_pro, freezer, complete=complete)
    await entry.runtime_data.async_activate_eltariff(0)
    await meter(hass, freezer, local(15, 12) + timedelta(minutes=1), 101)
    before = entry.runtime_data.data.results
    assert before.household_variable_month == (D("1.25") if complete else D("1.93"))
    selected = entry.runtime_data.grid_prices
    await EltariffImports(hass, entry.entry_id).async_confirm(
        tariff("930"), dt_util.utcnow()
    )
    assert entry.runtime_data.grid_prices == selected
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    runtime = entry.runtime_data
    assert runtime.grid_prices == selected
    assert (
        runtime.data.results.household_variable_month == before.household_variable_month
    )
    assert (
        runtime.data.results.household_fixed_grid_month
        == before.household_fixed_grid_month
    )
    with patch.object(
        runtime._store, "async_save", wraps=runtime._store.async_save
    ) as save:
        await runtime.async_activate_eltariff(0)
        save.assert_not_called()
    await runtime.async_activate_eltariff(1)
    assert runtime.grid_prices.selected.gross_amounts()["fixed"] == D(930)


async def test_annual_price_changes_and_reload_preserve_booked_costs(
    hass, setup_electricity_pro, freezer
):
    entry = await setup(hass, setup_electricity_pro, freezer)
    runtime = entry.runtime_data
    at = local(15, 12) + timedelta(minutes=1)
    await meter(hass, freezer, at, 101)
    before = runtime._read().results
    identities = {s.entity_id for s in hass.states.async_all("sensor")}
    settings = deepcopy((dict(entry.data), dict(entry.options)))
    await EltariffImports(hass, entry.entry_id).async_confirm(annual_tariff(), at)
    await runtime.async_activate_eltariff(1)
    assert (
        runtime.data.results.household_variable_month == before.household_variable_month
    )
    assert (
        runtime.data.results.household_fixed_grid_month
        == before.household_fixed_grid_month
    )
    old_fee = before.household_fixed_grid_month
    freezer.move_to(at + timedelta(days=1))
    before_change = runtime._read().results
    assert (before_change.household_fixed_grid_month - old_fee).quantize(
        D(".00000001")
    ) == (D(2460) / 365).quantize(D(".00000001"))
    await runtime.async_change_grid_prices(annual_tariff("3650"))
    assert (
        runtime.data.results.household_fixed_grid_month
        == before_change.household_fixed_grid_month
    )
    # Re-establish the source after the deliberate day-long measurement gap.
    await meter(hass, freezer, at + timedelta(days=1), 102)
    await meter(hass, freezer, at + timedelta(days=1, minutes=1), 103)
    booked = runtime.data.results
    assert booked.household_variable_month == D("1.55") + D("1.93")
    periods = runtime.grid_prices
    await runtime._async_save_statistics()
    stored = json.loads(Path(runtime._store.path).read_text())["data"]
    assert stored["grid_prices"]["version"] == 2
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    restored = entry.runtime_data
    assert restored.grid_prices == periods
    assert (
        restored.data.results.household_variable_month
        == booked.household_variable_month
    )
    assert (
        restored.data.results.household_fixed_grid_month
        == booked.household_fixed_grid_month
    )
    assert restored._statistics_data()["local_costs"] == stored["local_costs"]
    assert (entry.data, entry.options) == settings
    assert {s.entity_id for s in hass.states.async_all("sensor")} == identities
    with patch.object(
        restored._store, "async_save", wraps=restored._store.async_save
    ) as save:
        await restored.async_change_grid_prices(annual_tariff("3650"))
        save.assert_not_called()


async def test_fresh_core_restores_annual_selection_and_real_accounting_checkpoint(
    hass, hass_tmp_config_dir, setup_electricity_pro, freezer
):
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.electricity_pro.coordinator import ElectricityProCoordinator
    from tests.test_eltariff_imports import core

    entry = await setup(hass, setup_electricity_pro, freezer)
    runtime = entry.runtime_data
    await meter(hass, freezer, local(15, 12) + timedelta(minutes=1), 101)
    await runtime.async_change_grid_prices(annual_tariff())
    await meter(hass, freezer, local(15, 12) + timedelta(minutes=2), 102)
    before = runtime.data.results
    selected = runtime.grid_prices
    states = [
        s for s in hass.states.async_all() if s.entity_id.startswith("sensor.test_")
    ]
    key = runtime._store.key
    await runtime._async_save_statistics()
    checkpoint = json.loads(Path(runtime._store.path).read_text())["data"]
    assert before.household_variable_month == D("1.55") + D("1.93")
    assert await hass.config_entries.async_unload(entry.entry_id)
    async with core(hass_tmp_config_dir) as restarted:
        await restarted.config.async_set_time_zone(str(ZONE))
        fresh_entry = MockConfigEntry(
            domain=entry.domain,
            entry_id=entry.entry_id,
            data=dict(entry.data),
            options=dict(entry.options),
        )
        fresh_entry.add_to_hass(restarted)
        for state in states:
            restarted.states.async_set(
                state.entity_id, state.state, dict(state.attributes)
            )
        fresh = ElectricityProCoordinator(restarted, fresh_entry)
        await fresh.async_start()
        assert fresh.grid_prices == selected
        assert (
            fresh.data.results.household_variable_month
            == before.household_variable_month
        )
        assert (
            fresh.data.results.household_fixed_grid_month
            == before.household_fixed_grid_month
        )
        assert fresh._statistics_data()["local_costs"] == checkpoint["local_costs"]
        saved = await Store(restarted, 1, key).async_load()
        assert saved["grid_prices"] == selected.as_dict()
        with patch.object(
            fresh._store, "async_save", wraps=fresh._store.async_save
        ) as save:
            await fresh.async_change_grid_prices(annual_tariff())
            save.assert_not_called()


async def test_expiry_splits_last_meter_delta_and_month_rollover_keeps_gap(
    hass, setup_electricity_pro, freezer
):
    entry = await setup(hass, setup_electricity_pro, freezer)
    # Synthetic expiry at the next local midnight.
    source = tariff(end=local(16).date())
    await meter(hass, freezer, local(15, 23) + timedelta(minutes=55), 101)
    await entry.runtime_data.async_change_grid_prices(source)
    await meter(hass, freezer, local(16) + timedelta(minutes=5), 103)
    assert entry.runtime_data.data.results.household_variable_month == D("1.93")
    assert entry.runtime_data.data.results.current_effective_price is None
    assert (
        "complete_variable_price"
        in entry.runtime_data.data.results.household_missing_fees
    )
    assert "fixed_grid_fee" in entry.runtime_data.data.results.household_missing_fees
    freezer.move_to(local(1, month=1, year=2027))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    current = entry.runtime_data._read()
    assert current.results.household_variable_month == 0
    assert current.results.household_fixed_grid_month is None
    assert current.results.household_missing_fees
    assert entry.runtime_data.grid_prices.selected == source


async def test_return_to_manual_and_later_grid_edit_preserve_fixed_and_variable_history(
    hass, setup_electricity_pro, freezer
):
    entry = await setup(hass, setup_electricity_pro, freezer)
    await entry.runtime_data.async_activate_eltariff(0)
    await meter(hass, freezer, local(15, 12) + timedelta(minutes=1), 101)
    freezer.move_to(local(20))
    await entry.runtime_data.async_activate_eltariff(None)
    assert entry.runtime_data.data.context.grid_fee_per_kwh == D(".1")
    assert entry.runtime_data.data.results.household_fixed_grid_month == D(145 + 90)
    assert entry.runtime_data.data.results.household_variable_month == D("1.93")
    freezer.move_to(local(22))
    await entry.runtime_data.async_change_grid_prices(
        None, manual_fixed=D(930), manual_override=True
    )
    hass.config_entries.async_update_entry(
        entry,
        options={
            **entry.options,
            "fixed_grid_fee_monthly": 930,
            "grid_fee_per_kwh": 0.7,
        },
    )
    await hass.async_block_till_done()
    assert entry.runtime_data.data.results.household_variable_month == D("1.93")
    assert entry.runtime_data.data.results.household_fixed_grid_month == D(255)
    await meter(hass, freezer, local(22) + timedelta(minutes=1), 101)
    await meter(hass, freezer, local(22) + timedelta(minutes=2), 102)
    assert entry.runtime_data.data.results.household_variable_month == D("1.93") + D(
        "2.15"
    )


async def test_failed_write_preserves_previous_selection_and_disk_checkpoint(
    hass, setup_electricity_pro, freezer
):
    entry = await setup(hass, setup_electricity_pro, freezer)
    runtime = entry.runtime_data
    await runtime._async_save_statistics()
    path = Path(runtime._store.path)
    before = path.read_bytes()
    with (
        patch.object(
            runtime._store, "_write_prepared_data", side_effect=WriteError("disk full")
        ),
        pytest.raises(EltariffError, match="storage_failed"),
    ):
        await runtime.async_activate_eltariff(0)
    assert runtime.grid_prices == GridPrices(str(ZONE))
    assert runtime.data.context.grid_fee_per_kwh == D(".1")
    assert path.read_bytes() == before
    await runtime.async_activate_eltariff(0)
    assert runtime.grid_prices.revision == 1


async def test_held_write_freezes_publication_and_cancellation_until_acknowledged(
    hass, setup_electricity_pro, freezer
):
    entry = await setup(hass, setup_electricity_pro, freezer)
    runtime = entry.runtime_data
    entered, release = asyncio.Event(), asyncio.Event()
    original = runtime._store._async_write_data

    async def held(data):
        if data.get("data", {}).get("grid_prices", {}).get("revision") == 1:
            entered.set()
            await release.wait()
        await original(data)

    with patch.object(runtime._store, "_async_write_data", side_effect=held):
        task = asyncio.create_task(runtime.async_activate_eltariff(0))
        try:
            await asyncio.wait_for(entered.wait(), 3)
            assert runtime.grid_prices.selected is None
            assert runtime._read().context.grid_fee_per_kwh == D(".1")
            task.cancel()
            await asyncio.sleep(0)
            assert not task.done()
            runtime._async_daily_rollover(dt_util.now())
            runtime._schedule_statistics_save(immediate=True)
        finally:
            release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert runtime.grid_prices.selected == tariff()
    assert runtime.data.context.grid_fee_per_kwh == D(".23")
    payload = json.loads(Path(runtime._store.path).read_text())["data"]
    assert payload["grid_prices"] == runtime.grid_prices.as_dict()
    stale = deepcopy(payload)
    stale.pop("grid_prices")
    await runtime._store.async_save(stale)
    assert (
        json.loads(Path(runtime._store.path).read_text())["data"]["grid_prices"]
        == runtime.grid_prices.as_dict()
    )


@pytest.mark.parametrize("fault", ["zone", "currency", "expired", "index", "stopping"])
async def test_invalid_activation_does_not_write_or_replace_manual_source(
    hass, setup_electricity_pro, freezer, fault
):
    entry = await setup(hass, setup_electricity_pro, freezer)
    runtime = entry.runtime_data
    source = tariff()
    if fault == "zone":
        source = replace(source, timezone="Europe/Helsinki")
    if fault == "currency":
        hass.states.async_set(
            "sensor.test_price", "1", {"unit_of_measurement": "EUR/kWh"}
        )
    if fault == "expired":
        freezer.move_to(local(1, month=1, year=2027))
    if fault == "stopping":
        hass.set_state(CoreState.stopping)
    with patch.object(
        runtime._store, "async_save", wraps=runtime._store.async_save
    ) as save:
        with pytest.raises(EltariffError):
            if fault == "index":
                await runtime.async_activate_eltariff(99)
            else:
                await runtime.async_change_grid_prices(source)
        save.assert_not_called()
    hass.set_state(CoreState.running)
    assert runtime.grid_prices.selected is None


async def open_activation(hass, entry, source):
    manager = hass.config_entries.options
    result = await manager.async_init(entry.entry_id)
    result = await manager.async_configure(
        result["flow_id"], {"next_step_id": "grid_settings"}
    )
    result = await grid_advanced(manager, result)
    result = await manager.async_configure(
        result["flow_id"], {"next_step_id": "eltariff_use"}
    )
    result = await manager.async_configure(result["flow_id"], {"source": source})
    return manager, result


async def test_flow_explicit_confirmation_and_return_manual_keep_settings(
    hass, setup_electricity_pro, freezer
):
    entry = await setup(hass, setup_electricity_pro, freezer)
    before = deepcopy((dict(entry.data), dict(entry.options)))
    manager, result = await open_activation(hass, entry, "0")
    fields = form_values(result)
    assert fields["confirm"] is False
    assert (
        fields["selected_transfer"] == "0.23"
        and fields["manual_grid_fee_per_kwh"] == "0.1"
    )
    result = await manager.async_configure(result["flow_id"], {"confirm": False})
    assert entry.runtime_data.grid_prices.selected is None
    manager.async_abort(result["flow_id"])
    manager, result = await open_activation(hass, entry, "0")
    result = await manager.async_configure(
        result["flow_id"], {"confirm": True, "selected_transfer": "0"}
    )
    assert result["step_id"].startswith("grid_choice")
    assert entry.runtime_data.grid_prices.selected == tariff()
    manager.async_abort(result["flow_id"])
    freezer.move_to(local(16))
    manager, result = await open_activation(hass, entry, "manual")
    result = await manager.async_configure(result["flow_id"], {"confirm": True})
    assert result["step_id"].startswith("grid_choice")
    assert entry.runtime_data.grid_prices.selected is None
    assert (entry.data, entry.options) == before
    manager.async_abort(result["flow_id"])


async def test_two_price_changes_inside_meter_interval_keep_exact_components(
    hass, setup_electricity_pro, freezer
):
    entry = await setup(hass, setup_electricity_pro, freezer)
    runtime = entry.runtime_data
    await runtime.async_activate_eltariff(0)
    freezer.move_to(local(15, 12) + timedelta(minutes=1))
    next_terms = tariff("930")
    next_terms = replace(
        next_terms,
        components=tuple(
            replace(c, gross=D(".5"), net=D(".4"))
            if c.role == "transfer"
            else replace(c, gross=D(".8"), net=D(".64"))
            if c.role == "tax"
            else c
            for c in next_terms.components
        ),
    )
    await EltariffImports(hass, entry.entry_id).async_confirm(
        next_terms, dt_util.utcnow()
    )
    await runtime.async_activate_eltariff(1)
    await meter(hass, freezer, local(15, 12) + timedelta(minutes=2), 102)
    assert runtime.data.results.household_variable_month == D("1.93") + D("2.55")
    parts = dict(runtime.data.results.household_variable_breakdown_month.components)
    assert sum(parts.values()) == D("4.48")
    assert runtime.data.results.household_fixed_grid_month.quantize(D(".0001")) == D(
        "145.0347"
    )
    await runtime.async_activate_eltariff(None)
    assert runtime.data.results.household_variable_month == D("4.48")


async def test_manual_form_can_edit_dormant_rates_and_periodize_after_return(
    hass, setup_electricity_pro, freezer
):
    from tests.flow_helpers import start_grid, confirm_grid

    entry = await setup(hass, setup_electricity_pro, freezer)
    await entry.runtime_data.async_activate_eltariff(0)
    manager = hass.config_entries.options
    result = await start_grid(manager, entry.entry_id)
    result = await confirm_grid(
        manager, result, {"fixed_grid_fee_monthly": 930, "grid_fee_per_kwh": 0.7}
    )
    await hass.async_block_till_done()
    assert result["type"].value == "create_entry"
    assert entry.runtime_data.grid_prices.selected == tariff()
    assert entry.runtime_data.data.context.fixed_grid_fee_this_month == D(620)
    assert entry.options["fixed_grid_fee_monthly"] == 930
    freezer.move_to(local(16))
    await entry.runtime_data.async_activate_eltariff(None)
    assert entry.runtime_data.data.context.fixed_grid_fee_this_month == D(930)
    freezer.move_to(local(17))
    result = await start_grid(manager, entry.entry_id)
    result = await confirm_grid(manager, result, {"fixed_grid_fee_monthly": 310})
    await hass.async_block_till_done()
    assert result["type"].value == "create_entry"
    # 14.5 days at 10, half a day at 20, one day at 30; no repricing.
    assert entry.runtime_data.data.results.household_fixed_grid_month == D(185)
    assert entry.runtime_data.data.context.fixed_grid_fee_this_month == D(310)


async def test_flow_validation_and_write_failure_leave_confirmation_pending(
    hass, setup_electricity_pro, freezer
):
    entry = await setup(hass, setup_electricity_pro, freezer)
    manager, result = await open_activation(hass, entry, "0")
    with patch.object(
        entry.runtime_data._store,
        "_write_prepared_data",
        side_effect=WriteError("disk full"),
    ):
        result = await manager.async_configure(result["flow_id"], {"confirm": True})
    assert result["step_id"] == "eltariff_activate"
    assert result["errors"] == {"base": "eltariff_storage_failed"}
    assert form_values(result)["confirm"] is False
    assert entry.runtime_data.grid_prices.selected is None
    result = await manager.async_configure(result["flow_id"], {"confirm": True})
    assert result["step_id"].startswith("grid_choice")
    manager.async_abort(result["flow_id"])


async def test_corrupt_grid_section_cannot_be_overwritten_by_restore(
    hass, setup_electricity_pro, freezer
):
    from custom_components.electricity_pro.coordinator import ElectricityProCoordinator

    entry = await setup(hass, setup_electricity_pro, freezer)
    await entry.runtime_data.async_activate_eltariff(0)
    checkpoint = deepcopy(entry.runtime_data._statistics_data())
    checkpoint["grid_prices"]["version"] = 999
    original = entry.runtime_data
    fresh = ElectricityProCoordinator(hass, entry)
    with (
        patch.object(fresh._store, "async_load", return_value=checkpoint),
        patch.object(fresh._store, "async_save") as save,
        pytest.raises(ValueError),
    ):
        await fresh.async_start()
    save.assert_not_called()
    assert original.grid_prices.selected == tariff()


async def test_currency_change_does_not_add_sek_fees_to_foreign_price(
    hass, setup_electricity_pro, freezer
):
    entry = await setup(hass, setup_electricity_pro, freezer)
    await entry.runtime_data.async_activate_eltariff(0)
    hass.states.async_set("sensor.test_price", "1", {"unit_of_measurement": "EUR/kWh"})
    await hass.async_block_till_done()
    assert entry.runtime_data.data.context.energy_tax_per_kwh is None
    assert entry.runtime_data.data.results.current_effective_price is None
    assert entry.runtime_data.data.results.household_cost_this_month is None


async def test_live_meter_delta_and_fixed_fee_across_nonzero_month_rollover(
    hass, setup_electricity_pro, freezer
):
    entry = await setup(hass, setup_electricity_pro, freezer)
    source = tariff()
    end = local(1, month=1, year=2028).date()
    source = replace(
        source,
        valid_until=end,
        tariff_until=end,
        components=tuple(replace(c, valid_until=end) for c in source.components),
    )
    await meter(hass, freezer, local(31, 23) + timedelta(minutes=55), 101)
    await entry.runtime_data.async_change_grid_prices(source)
    await meter(hass, freezer, local(1, month=1, year=2027) + timedelta(minutes=5), 103)
    results = entry.runtime_data.data.results
    assert results.household_variable_month == D("1.93")
    assert results.household_fixed_grid_month.quantize(D(".01")) == D(".07")
    assert results.household_missing_fees == ()
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.data.results.household_variable_month == D("1.93")
    assert (
        entry.runtime_data.data.results.household_fixed_grid_month
        == results.household_fixed_grid_month
    )


async def test_slow_activation_crossing_expiry_prices_only_the_valid_slice(
    hass, setup_electricity_pro, freezer
):
    entry = await setup(hass, setup_electricity_pro, freezer)
    runtime = entry.runtime_data
    await meter(hass, freezer, local(15, 23) + timedelta(minutes=59), 101)
    source = tariff(end=local(16).date())
    entered, release = asyncio.Event(), asyncio.Event()
    original = runtime._store._async_write_data

    async def hold(data):
        if data.get("data", {}).get("grid_prices", {}).get("revision") == 1:
            entered.set()
            await release.wait()
        await original(data)

    with patch.object(runtime._store, "_async_write_data", side_effect=hold):
        task = asyncio.create_task(runtime.async_change_grid_prices(source))
        try:
            await entered.wait()
            freezer.move_to(local(16) + timedelta(minutes=1))
            hass.states.async_set(
                "sensor.test_energy", "103", {"unit_of_measurement": "kWh"}
            )
            runtime._async_daily_rollover(local(16))
        finally:
            release.set()
        await task
    assert runtime.data.results.household_variable_month == D("1.93")
    assert runtime.data.results.household_priced_energy_month == D(1)
    assert "complete_variable_price" in runtime.data.results.household_missing_fees


async def test_concurrent_duplicate_activation_uses_one_checkpoint_write(
    hass, setup_electricity_pro, freezer
):
    entry = await setup(hass, setup_electricity_pro, freezer)
    runtime = entry.runtime_data
    await runtime._async_save_statistics()
    with patch.object(
        runtime._store, "async_save", wraps=runtime._store.async_save
    ) as save:
        await asyncio.gather(
            runtime.async_activate_eltariff(0), runtime.async_activate_eltariff(0)
        )
        assert save.call_count == 1
    assert runtime.grid_prices.revision == 1
    assert len(runtime.grid_prices.periods) == 2


async def test_expired_import_does_not_remove_charges_already_in_complete_base_price(
    hass, setup_electricity_pro, freezer
):
    entry = await setup(hass, setup_electricity_pro, freezer, complete=True)
    await meter(hass, freezer, local(15, 23) + timedelta(minutes=55), 101)
    await entry.runtime_data.async_change_grid_prices(tariff(end=local(16).date()))
    await meter(hass, freezer, local(16) + timedelta(minutes=5), 103)
    assert entry.runtime_data.data.results.household_variable_month == D("2.50")
    assert (
        "complete_variable_price"
        not in entry.runtime_data.data.results.household_missing_fees
    )
    assert "fixed_grid_fee" in entry.runtime_data.data.results.household_missing_fees
