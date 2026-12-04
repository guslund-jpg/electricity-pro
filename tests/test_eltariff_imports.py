"""Real acknowledged Store writes, concurrent confirmations and restart recovery."""

import asyncio
from contextlib import asynccontextmanager
from copy import deepcopy
from dataclasses import replace
from datetime import timedelta
import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.core import CoreState
from homeassistant.helpers import frame, storage
from pytest_homeassistant_custom_component.common import async_test_home_assistant

from custom_components.electricity_pro.eltariff import EltariffError
from custom_components.electricity_pro.eltariff_imports import (
    EltariffImports,
    _ImportStore,
)
from tests.test_eltariff_prices import NOW, terms

ENTRY = "price-test"
KEY = f"electricity_pro.{ENTRY}.eltariff_imports"


@pytest.fixture
def hass_storage():
    yield {}


@pytest.fixture
def hass_config_dir(hass_tmp_config_dir):
    return hass_tmp_config_dir


@pytest.fixture
def writes(monkeypatch):
    rows = []
    original = storage.write_utf8_file_atomic

    def write(path, data, *args, **kwargs):
        original(path, data, *args, **kwargs)
        if str(path).endswith(".eltariff_imports"):
            rows.append(json.loads(data))

    monkeypatch.setattr(storage, "write_utf8_file_atomic", write)
    return rows


async def disk(hass):
    path = Path(hass.config.path(".storage", KEY))
    return await hass.async_add_executor_job(lambda: json.loads(path.read_text()))


@asynccontextmanager
async def core(config_dir):
    async with async_test_home_assistant(config_dir=config_dir) as hass:
        frame.async_setup(hass)
        try:
            yield hass
        finally:
            await hass.async_stop(force=True)


async def test_empty_reads_create_no_file_and_duplicates_never_rewrite(hass, writes):
    store = EltariffImports(hass, ENTRY)
    assert await store.async_periods() == ()
    assert writes == []
    saved, added = await store.async_confirm(terms(), NOW)
    assert added and len(writes) == 1
    before = await disk(hass)
    replay, added = await EltariffImports(hass, ENTRY).async_confirm(
        terms(), NOW + timedelta(minutes=1)
    )
    assert not added and replay == saved and len(writes) == 1
    assert await disk(hass) == before
    assert await store.async_periods() == saved


async def test_concurrent_duplicate_confirmations_share_one_durable_write(hass, writes):
    left, right = await asyncio.gather(
        EltariffImports(hass, ENTRY).async_confirm(terms(), NOW),
        EltariffImports(hass, ENTRY).async_confirm(terms(), NOW),
    )
    assert left[0] == right[0]
    assert sorted([left[1], right[1]]) == [False, True]
    assert len(writes) == 1


async def test_reader_waits_until_pending_confirmation_is_acknowledged(hass):
    entered, release = asyncio.Event(), asyncio.Event()
    original = _ImportStore._async_write_data

    async def hold(store, data):
        entered.set()
        await release.wait()
        await original(store, data)

    with patch.object(_ImportStore, "_async_write_data", hold):
        saving = asyncio.create_task(
            EltariffImports(hass, ENTRY).async_confirm(terms(), NOW)
        )
        await entered.wait()
        reading = asyncio.create_task(EltariffImports(hass, ENTRY).async_periods())
        await asyncio.sleep(0)
        assert not reading.done() and not saving.done()
        release.set()
        saved, added = await saving
        assert added and await reading == saved


async def test_failed_atomic_replacement_keeps_old_file_and_can_retry(hass, writes):
    store = EltariffImports(hass, ENTRY)
    old, _ = await store.async_confirm(terms(), NOW)
    before = await disk(hass)
    newer = replace(terms(), product="changed")

    def fail(_writer, _stream):
        raise OSError("replacement failed")

    with (
        patch("homeassistant.util.file.AtomicWriter.commit", fail),
        pytest.raises(EltariffError, match="storage_failed"),
    ):
        await store.async_confirm(newer, NOW + timedelta(seconds=1))
    assert await disk(hass) == before and await store.async_periods() == old
    assert len(writes) == 1
    saved, added = await store.async_confirm(newer, NOW + timedelta(seconds=2))
    assert added and len(writes) == 2
    assert saved[0].end == saved[1].start


async def test_unacknowledged_save_never_reports_success(hass):
    with (
        patch.object(_ImportStore, "async_save", AsyncMock()),
        pytest.raises(EltariffError, match="storage_failed"),
    ):
        await EltariffImports(hass, ENTRY).async_confirm(terms(), NOW)
    assert await EltariffImports(hass, ENTRY).async_periods() == ()


async def test_canceled_confirmation_holds_lock_until_atomic_write_finishes(
    hass, writes
):
    entered, release = asyncio.Event(), asyncio.Event()
    original = _ImportStore._async_write_data

    async def hold(store, data):
        entered.set()
        await release.wait()
        await original(store, data)

    with patch.object(_ImportStore, "_async_write_data", hold):
        saving = asyncio.create_task(
            EltariffImports(hass, ENTRY).async_confirm(terms(), NOW)
        )
        await entered.wait()
        saving.cancel()
        reading = asyncio.create_task(EltariffImports(hass, ENTRY).async_periods())
        await asyncio.sleep(0)
        assert not reading.done() and not saving.done()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await saving
        assert len(await reading) == 1
    assert len(writes) == 1


@pytest.mark.parametrize(
    "malformed",
    [{"version": 99, "periods": []}, {"version": 1, "periods": "bad"}, None],
)
async def test_corrupt_or_unreadable_existing_data_is_never_overwritten(
    hass, writes, malformed
):
    await storage.Store(hass, 1, KEY, atomic_writes=True).async_save(malformed)
    before = await disk(hass)
    with pytest.raises(EltariffError, match="storage_invalid"):
        await EltariffImports(hass, ENTRY).async_confirm(terms(), NOW)
    assert await disk(hass) == before
    assert len(writes) == 1


@pytest.mark.parametrize(
    "state", [CoreState.stopping, CoreState.final_write, CoreState.stopped]
)
async def test_shutdown_never_defers_an_unconfirmed_import(hass, writes, state):
    hass.set_state(state)
    with pytest.raises(EltariffError, match="storage_failed"):
        await EltariffImports(hass, ENTRY).async_confirm(terms(), NOW)
    assert writes == []
    hass.set_state(CoreState.not_running)


async def test_entries_are_isolated(hass):
    await EltariffImports(hass, ENTRY).async_confirm(terms(), NOW)
    assert await EltariffImports(hass, "other").async_periods() == ()


async def test_invalid_json_stays_at_original_path_and_repeated_imports_stay_blocked(
    hass, writes
):
    path = Path(hass.config.path(".storage", KEY))

    def corrupt():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{broken")

    await hass.async_add_executor_job(corrupt)
    for _ in range(2):
        with pytest.raises(EltariffError, match="storage_invalid"):
            await EltariffImports(hass, ENTRY).async_confirm(terms(), NOW)
    assert await hass.async_add_executor_job(path.read_text) == "{broken"
    assert writes == []


async def test_fresh_core_restores_exact_periods_and_duplicate_does_not_write(
    hass_tmp_config_dir, writes
):
    async with core(hass_tmp_config_dir) as hass:
        store = EltariffImports(hass, ENTRY)
        await store.async_confirm(terms(), NOW)
        saved, _ = await store.async_confirm(
            replace(terms(), product="second"), NOW + timedelta(minutes=1)
        )
        before = deepcopy(await disk(hass))
    count = len(writes)
    async with core(hass_tmp_config_dir) as hass:
        store = EltariffImports(hass, ENTRY)
        assert await store.async_periods() == saved
        assert await disk(hass) == before
        periods, added = await store.async_confirm(
            replace(terms(), product="second"), NOW + timedelta(minutes=2)
        )
        assert not added and periods == saved
        assert periods[-1].confirmed_at == NOW + timedelta(minutes=1)
        assert len(writes) == count
