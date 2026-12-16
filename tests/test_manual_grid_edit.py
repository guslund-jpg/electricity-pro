"""Direct manual drafts replace an API source only after acknowledged saving."""

import asyncio
from copy import deepcopy
from datetime import timedelta
from decimal import Decimal as D
import json
from pathlib import Path
from unittest.mock import patch

import pytest
from homeassistant.core import CoreState
from homeassistant.util import dt as dt_util
from homeassistant.util.file import WriteError

from tests.flow_helpers import choose_grid_action, confirm_grid, form_values

from custom_components.electricity_pro.grid_config import GRID_KEYS
from custom_components.electricity_pro.grid_prices import GridPriceError
from custom_components.electricity_pro.saved_grid_prices import ImportedTerms
from tests.test_saved_grid_runtime import (
    setup,
    meter,
    hass_storage as hass_storage,
    hass_config_dir as hass_config_dir,
)
from tests.test_grid_prices import local, tariff


async def active_draft(hass, setup_electricity_pro, freezer):
    entry = await setup(hass, setup_electricity_pro, freezer)
    await entry.runtime_data.async_change_grid_prices(
        ImportedTerms.from_dict(tariff().as_dict())
    )
    await meter(hass, freezer, local(15, 12) + timedelta(minutes=1), 101)
    await entry.runtime_data._async_save_statistics()
    manager = hass.config_entries.options
    result = await manager.async_init(entry.entry_id)
    result = await manager.async_configure(
        result["flow_id"], {"next_step_id": "grid_settings"}
    )
    result = await choose_grid_action(manager, result, "manual")
    assert result["step_id"] == "grid"
    return entry, manager, result


@pytest.mark.parametrize("stage", ["open", "mode", "invalid"])
async def test_cancel_manual_draft_retains_api_settings_and_durable_accounts(
    hass, setup_electricity_pro, freezer, stage
):
    entry, manager, result = await active_draft(hass, setup_electricity_pro, freezer)
    runtime = entry.runtime_data
    before = deepcopy((dict(entry.data), dict(entry.options)))
    prices = runtime.grid_prices.as_dict()
    path = Path(runtime._store.path)
    checkpoint = path.read_bytes()
    fields = result["data_schema"].schema
    for key in fields:
        if key.schema in {"fixed_grid_fee_monthly", "grid_fee_per_kwh"}:
            assert not fields[key].config.get("read_only")
    if stage != "open":
        result = await manager.async_configure(
            result["flow_id"], {**form_values(result), "grid_mode": "time_of_use"}
        )
        assert result["step_id"] == "grid"
    if stage == "invalid":
        result = await confirm_grid(
            manager,
            result,
            {
                "grid_fee_high_per_kwh": 0.9,
                "grid_fee_high_start": "06:00",
                "grid_fee_high_end": "06:00",
            },
        )
        assert result["errors"] == {"base": "invalid_grid_tariff"}
    manager.async_abort(result["flow_id"])
    await hass.async_block_till_done()
    assert (entry.data, entry.options) == before
    assert runtime.grid_prices.as_dict() == prices
    assert path.read_bytes() == checkpoint


@pytest.mark.parametrize("mode", ["constant", "time_of_use"])
async def test_save_manual_fees_changes_source_once_and_keeps_booking_and_reload(
    hass, setup_electricity_pro, freezer, mode
):
    entry, manager, result = await active_draft(hass, setup_electricity_pro, freezer)
    runtime = entry.runtime_data
    before = deepcopy(runtime._statistics_data())
    settings = deepcopy((dict(entry.data), dict(entry.options)))
    ids = {s.entity_id for s in hass.states.async_all()}
    values = {
        "grid_mode": mode,
        "fixed_grid_fee_monthly": 930,
        "grid_fee_per_kwh": 0.7,
        "energy_tax_per_kwh": 0.3,
    }
    if mode == "time_of_use":
        values["grid_fee_high_per_kwh"] = 0.9
    at = local(15, 12) + timedelta(minutes=2)
    await meter(hass, freezer, at, 101)
    result = await confirm_grid(manager, result, values)
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
    runtime = entry.runtime_data
    prices = runtime.grid_prices.as_dict()
    assert prices["periods"][:-1] == before["grid_prices"]["periods"]
    assert prices["revision"] == before["grid_prices"]["revision"] + 1
    assert prices["periods"][-1]["terms"] is None
    assert D(prices["periods"][-1]["manual_fixed"]) == 930
    assert prices["periods"][-1]["start"] == at.astimezone(dt_util.UTC).isoformat()
    after = runtime._statistics_data()
    assert after["local_costs"] == before["local_costs"]
    assert (
        after["monthly_variable_cost_archive"]
        == before["monthly_variable_cost_archive"]
    )
    assert entry.data == settings[0]
    assert {k: v for k, v in entry.options.items() if k not in GRID_KEYS} == {
        k: v for k, v in settings[1].items() if k not in GRID_KEYS
    }
    assert {s.entity_id for s in hass.states.async_all()} == ids
    expected = D("2.45") if mode == "time_of_use" else D("2.25")
    assert runtime.data.results.current_effective_price == expected
    await meter(hass, freezer, at + timedelta(minutes=1), 102)
    assert runtime.data.results.household_variable_month == D("1.93") + expected
    booked = runtime.data.results.household_variable_month
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.grid_prices.as_dict() == prices
    assert entry.runtime_data.data.results.household_variable_month == booked
    stored = json.loads(Path(entry.runtime_data._store.path).read_text())["data"]
    assert set(stored) == set(before)
    assert stored["grid_prices"] == prices


@pytest.mark.parametrize("cleared", [False, True])
async def test_save_manual_zero_and_unknown_are_distinct(
    hass, setup_electricity_pro, freezer, cleared
):
    entry, manager, result = await active_draft(hass, setup_electricity_pro, freezer)
    old = entry.runtime_data.grid_prices.as_dict()
    value = None if cleared else 0
    result = await confirm_grid(
        manager,
        result,
        {
            "grid_mode": "unconfigured" if cleared else "constant",
            "grid_fee_per_kwh": value,
            "energy_tax_per_kwh": value,
            "fixed_grid_fee_monthly": value,
        },
    )
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
    runtime = entry.runtime_data
    assert runtime.grid_prices.selected is None
    assert runtime.grid_prices.revision == old["revision"] + 1
    assert runtime.grid_prices.periods[-1].manual_fixed == (None if cleared else 0)
    for key in ("grid_fee_per_kwh", "energy_tax_per_kwh", "fixed_grid_fee_monthly"):
        assert entry.options[key] == value
    assert runtime.data.context.grid_fee_per_kwh == (None if cleared else 0)
    assert runtime.data.context.energy_tax_per_kwh == (None if cleared else 0)
    assert (
        "complete_variable_price" in runtime.data.results.household_missing_fees
    ) is cleared
    assert runtime.data.results.household_variable_month == D("1.93")


async def test_manual_write_failure_keeps_api_and_draft_then_retry_saves_once(
    hass, setup_electricity_pro, freezer
):
    entry, manager, result = await active_draft(hass, setup_electricity_pro, freezer)
    runtime = entry.runtime_data
    before = deepcopy((dict(entry.data), dict(entry.options)))
    prices = runtime.grid_prices.as_dict()
    path = Path(runtime._store.path)
    checkpoint = path.read_bytes()
    with patch.object(
        runtime._store, "_write_prepared_data", side_effect=WriteError("disk full")
    ):
        result = await confirm_grid(
            manager, result, {"grid_fee_per_kwh": 0.7, "fixed_grid_fee_monthly": 930}
        )
    assert result["step_id"] == "grid"
    assert result["errors"] == {"base": "grid_prices_storage_failed"}
    assert form_values(result)["grid_fee_per_kwh"] == 0.7
    assert (entry.data, entry.options) == before
    assert runtime.grid_prices.as_dict() == prices
    assert path.read_bytes() == checkpoint
    result = await confirm_grid(manager, result)
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
    assert entry.runtime_data.grid_prices.selected is None
    assert entry.runtime_data.grid_prices.revision == prices["revision"] + 1
    assert entry.options["grid_fee_per_kwh"] == 0.7


async def test_manual_settings_and_source_wait_for_ack_even_when_save_is_cancelled(
    hass, setup_electricity_pro, freezer
):
    entry, manager, result = await active_draft(hass, setup_electricity_pro, freezer)
    runtime = entry.runtime_data
    old = deepcopy((dict(entry.data), dict(entry.options)))
    prices = runtime.grid_prices.as_dict()
    entered, release = asyncio.Event(), asyncio.Event()
    original = runtime._store._async_write_data

    async def hold(data):
        entered.set()
        await release.wait()
        await original(data)

    with patch.object(runtime._store, "_async_write_data", side_effect=hold):
        task = asyncio.create_task(
            confirm_grid(
                manager,
                result,
                {"grid_fee_per_kwh": 0.7, "fixed_grid_fee_monthly": 930},
            )
        )
        try:
            await asyncio.wait_for(entered.wait(), 3)
            assert (entry.data, entry.options) == old
            assert runtime.grid_prices.as_dict() == prices
            assert runtime._read().results.current_effective_price == D("1.93")
            task.cancel()
            await asyncio.sleep(0)
            assert not task.done()
        finally:
            release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
    await hass.async_block_till_done()
    assert entry.options["fixed_grid_fee_monthly"] == 930
    assert entry.options["grid_fee_per_kwh"] == 0.7
    assert entry.runtime_data.grid_prices.selected is None
    assert entry.runtime_data.grid_prices.revision == prices["revision"] + 1
    stored = json.loads(Path(entry.runtime_data._store.path).read_text())["data"]
    assert stored["grid_prices"] == entry.runtime_data.grid_prices.as_dict()
    assert entry.runtime_data.data.results.current_effective_price == D("2.15")


@pytest.mark.parametrize("outcome", ["save", "cancel", "shutdown", "replaced"])
async def test_manual_schedule_prepares_its_workday_calendar_without_switching_early(
    hass, setup_electricity_pro, freezer, outcome
):
    entry, manager, result = await active_draft(hass, setup_electricity_pro, freezer)
    runtime = entry.runtime_data
    old = deepcopy((dict(entry.data), dict(entry.options)))
    prices = runtime.grid_prices.as_dict()
    hass.states.async_set("binary_sensor.new_calendar", "off")
    entered, release = asyncio.Event(), asyncio.Event()

    async def calendar(*args, **kwargs):
        assert kwargs["entity_id"] == "binary_sensor.new_calendar"
        entered.set()
        await release.wait()
        return frozenset({local(15).date()})

    with patch(
        "custom_components.electricity_pro.coordinator.async_get_non_working_dates",
        side_effect=calendar,
    ):
        task = asyncio.create_task(
            confirm_grid(
                manager,
                result,
                {
                    "grid_mode": "time_of_use",
                    "grid_fee_per_kwh": 0.7,
                    "grid_fee_high_per_kwh": 0.9,
                    "energy_tax_per_kwh": 0.3,
                    "grid_fee_workday_entity": "binary_sensor.new_calendar",
                },
            )
        )
        try:
            await asyncio.wait_for(entered.wait(), 3)
            assert (entry.data, entry.options) == old
            assert runtime.grid_prices.as_dict() == prices
            assert runtime._read().results.current_effective_price == D("1.93")
            if outcome == "cancel":
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
            elif outcome == "shutdown":
                with patch.object(hass, "state", CoreState.stopping):
                    release.set()
                    failed = await task
                    assert failed["errors"] == {"base": "grid_prices_storage_failed"}
            elif outcome == "replaced":
                with patch.object(entry, "runtime_data", object()):
                    release.set()
                    failed = await task
                    assert failed["errors"] == {"base": "grid_prices_not_loaded"}
        finally:
            release.set()
        if outcome == "save":
            assert (await task)["type"] == "create_entry"
            await hass.async_block_till_done()
            assert (
                entry.options["grid_fee_workday_entity"] == "binary_sensor.new_calendar"
            )
            assert entry.runtime_data.grid_prices.selected is None
            assert entry.runtime_data.data.results.current_effective_price == D("2.25")
    if outcome != "save":
        assert (entry.data, entry.options) == old
        assert runtime.grid_prices.as_dict() == prices
        manager.async_abort(result["flow_id"])


@pytest.mark.parametrize("invalid", ["incomplete", "negative", "imported"])
async def test_manual_transition_rejects_invalid_internal_payload_without_writing(
    hass, setup_electricity_pro, freezer, invalid
):
    entry, manager, result = await active_draft(hass, setup_electricity_pro, freezer)
    runtime = entry.runtime_data
    before = deepcopy((dict(entry.data), dict(entry.options)))
    prices = runtime.grid_prices.as_dict()
    checkpoint = Path(runtime._store.path).read_bytes()
    values = {**dict.fromkeys(GRID_KEYS), "grid_fee_per_kwh": 0.7}
    if invalid == "incomplete":
        values.pop("energy_tax_per_kwh")
    elif invalid == "negative":
        values["grid_fee_per_kwh"] = -1
    with pytest.raises(GridPriceError, match="activation_invalid"):
        await runtime.async_change_grid_prices(
            runtime.grid_prices.selected if invalid == "imported" else None,
            manual_settings=values,
        )
    assert (entry.data, entry.options) == before
    assert runtime.grid_prices.as_dict() == prices
    assert Path(runtime._store.path).read_bytes() == checkpoint
    manager.async_abort(result["flow_id"])


async def test_back_from_manual_editor_keeps_api_and_discards_unsaved_branch(
    hass, setup_electricity_pro, freezer
):
    from custom_components.electricity_pro.flow_navigation import NAVIGATION

    entry, manager, editor = await active_draft(hass, setup_electricity_pro, freezer)
    runtime = entry.runtime_data
    before = deepcopy((dict(entry.data), dict(entry.options), runtime.grid_prices))
    assert editor["step_id"] == "grid"
    with (
        patch.object(runtime, "async_change_grid_prices") as change,
        patch("homeassistant.helpers.storage.Store.async_save") as save,
    ):
        choice = await manager.async_configure(
            editor["flow_id"],
            {NAVIGATION: "back", "grid_fee_per_kwh": "bad", "confirm": True},
        )
    assert choice["step_id"].startswith("grid_choice")
    assert (entry.data, entry.options, runtime.grid_prices) == before
    change.assert_not_called()
    save.assert_not_called()
    editor = await choose_grid_action(manager, choice, "manual")
    assert form_values(editor)["grid_fee_per_kwh"] != "bad"
    manager.async_abort(editor["flow_id"])
