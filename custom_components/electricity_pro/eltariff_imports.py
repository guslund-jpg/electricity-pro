"""Atomic, entry-scoped imported price evidence; never read by pricing/Recorder."""

import asyncio
import json
from datetime import datetime
from pathlib import Path
from typing import Any, cast

from homeassistant.core import CoreState, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store

from .const import DOMAIN
from .eltariff import OPERATORS, VERSIONS, EltariffError
from .eltariff_prices import (
    ImportedPeriod,
    ImportedTerms,
    confirm_period,
    restore_periods,
)

_LOCKS = f"{DOMAIN}.eltariff_import_locks"


def _read_periods(path: str, key: str) -> tuple[ImportedPeriod, ...]:
    # Store's standard corruption recovery renames bad JSON and later treats it
    # as missing. Imported evidence must instead stay untouched on every retry.
    try:
        with Path(path).open("rb") as stream:
            payload = stream.read(32 * 1024 * 1024 + 1)
    except FileNotFoundError:
        return ()
    if len(payload) > 32 * 1024 * 1024:
        raise ValueError("Import history is too large")
    envelope = json.loads(payload)
    if (
        not isinstance(envelope, dict)
        or type(envelope.get("version")) is not int
        or envelope["version"] != 1
        or type(envelope.get("minor_version")) is not int
        or envelope["minor_version"] != 1
        or envelope.get("key") != key
    ):
        raise ValueError("Unsupported import Store envelope")
    periods = restore_periods(envelope["data"])
    if any(
        p.terms.operator not in OPERATORS or p.terms.api_version not in VERSIONS
        for p in periods
    ):
        raise ValueError("Unknown imported price source")
    return periods


class _ImportStore(Store[dict[str, Any]]):
    acknowledged = False

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        super().__init__(
            hass,
            1,
            f"{DOMAIN}.{entry_id}.eltariff_imports",
            atomic_writes=True,
            serialize_in_event_loop=False,
        )

    async def _async_write_data(self, data: dict[str, Any]) -> None:
        await super()._async_write_data(data)
        self.acknowledged = True


async def _finish_write(store: _ImportStore, payload: dict[str, Any]) -> None:
    """Keep the entry lock until executor I/O finishes, even if the flow is canceled."""
    task = asyncio.create_task(store.async_save(payload))
    interrupted = False
    try:
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                interrupted = True
        task.result()
    finally:
        if interrupted:
            raise asyncio.CancelledError


class EltariffImports:
    """Only explicit confirmations write; fresh readers share one per-entry lock."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self._hass = hass
        self._entry_id = entry_id
        locks = cast(dict[str, asyncio.Lock], hass.data.setdefault(_LOCKS, {}))
        self._lock = locks.setdefault(entry_id, asyncio.Lock())

    async def _load(self, store: _ImportStore) -> tuple[ImportedPeriod, ...]:
        try:
            return await self._hass.async_add_executor_job(
                _read_periods, store.path, store.key
            )
        except (
            HomeAssistantError,
            OSError,
            ValueError,
            KeyError,
            TypeError,
            ArithmeticError,
        ) as error:
            raise EltariffError("storage_invalid") from error

    async def async_periods(self) -> tuple[ImportedPeriod, ...]:
        async with self._lock:
            return await self._load(_ImportStore(self._hass, self._entry_id))

    async def async_confirm(
        self, terms: ImportedTerms, at: datetime
    ) -> tuple[tuple[ImportedPeriod, ...], bool]:
        async with self._lock:
            store = _ImportStore(self._hass, self._entry_id)
            periods = await self._load(store)
            try:
                if terms.operator not in OPERATORS or terms.api_version not in VERSIONS:
                    raise ValueError("Unsupported import source")
                updated = confirm_period(periods, terms, at)
            except (ValueError, ArithmeticError) as error:
                raise EltariffError("import_invalid") from error
            if updated == periods:
                return periods, False
            if self._hass.state in (
                CoreState.stopping,
                CoreState.final_write,
                CoreState.stopped,
            ):
                raise EltariffError("storage_failed")
            try:
                await _finish_write(
                    store, {"version": 1, "periods": [p.as_dict() for p in updated]}
                )
            except (HomeAssistantError, OSError, ValueError) as error:
                raise EltariffError("storage_failed") from error
            finally:
                store.make_read_only()
            if not store.acknowledged:
                raise EltariffError("storage_failed")
            return updated, True
