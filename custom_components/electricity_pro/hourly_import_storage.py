"""Optional HA hour-block collection with independent, acknowledged snapshots."""

import asyncio
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
import logging
from pathlib import Path
from typing import Any

from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .hourly_import import ImportReading
from .hourly_import_settings import HourlyImportSettings
from .hourly_import_history import (
    CommittedImportSnapshot,
    HourlyImportHistory,
    ImportBinding,
)
from .hourly_import_source import HourlyImportSource, import_source_identity

_LOGGER = logging.getLogger(__name__)
SAVE_DELAY = 300


class _HourlyStore(Store[dict[str, Any]]):
    def __init__(
        self, hass: HomeAssistant, key: str, saved: Callable[[dict[str, Any]], None]
    ) -> None:
        super().__init__(
            hass, 1, key, atomic_writes=True, serialize_in_event_loop=False
        )
        self._saved = saved

    async def _async_write_data(self, data: dict[str, Any]) -> None:
        await super()._async_write_data(data)
        # async_save can also return after a swallowed failure or deferred final
        # write. Only this hook acknowledges an actual successful file write.
        self._saved(data["data"])


class HourlyImportCollection:
    """Keep hour collection off the coordinator/Recorder publication path."""

    def __init__(
        self, hass: HomeAssistant, entry_id: str, settings: Mapping[str, Any]
    ) -> None:
        self._hass = hass
        self._values = dict(settings)
        self._key = f"{DOMAIN}.{entry_id}.hourly_import"
        self.changed_signal = f"{DOMAIN}_{entry_id}_hourly_import_snapshot"
        self._settings: HourlyImportSettings | None = None
        self._store: _HourlyStore | None = None
        self._history: HourlyImportHistory | None = None
        self._committed: CommittedImportSnapshot | None = None
        self._writing: CommittedImportSnapshot | None = None
        self._source: HourlyImportSource | None = None
        self._pending: CALLBACK_TYPE | None = None
        self._shutdown: CALLBACK_TYPE | None = None
        self._lock = asyncio.Lock()
        self._stopped = True
        self.saved_revision = 0
        self.paused = False

    @property
    def history(self) -> HourlyImportHistory | None:
        """Working state may include changes not yet confirmed on disk."""
        return self._history

    @property
    def committed(self) -> CommittedImportSnapshot | None:
        return None if self.paused else self._committed

    @property
    def source(self) -> HourlyImportSource | None:
        return self._source

    @property
    def dirty(self) -> bool:
        return (
            self._history is not None and self._history.revision > self.saved_revision
        )

    async def async_start(self) -> None:
        if not self._stopped or self.paused:
            return
        try:
            self._settings = HourlyImportSettings.from_settings(self._values)
            if self._settings is None:
                return
            self._store = _HourlyStore(self._hass, self._key, self._saved)
            existed = await self._hass.async_add_executor_job(
                Path(self._store.path).exists
            )
            data = await self._store.async_load()
            now = dt_util.utcnow()
            binding = ImportBinding(
                self._settings.entity_id,
                import_source_identity(self._hass, self._settings.entity_id),
                self._settings.timestamp_attribute,
                self._settings.revision,
            )
            if data is None:
                if existed:
                    raise ValueError("An existing import history could not be loaded")
                self._history = HourlyImportHistory(binding, started_at=now)
            else:
                self._history = HourlyImportHistory.from_dict(data, now=now)
                self.saved_revision = data["revision"]
                self._committed = CommittedImportSnapshot(
                    self._history.binding,
                    self._history.epoch,
                    self.saved_revision,
                    self._history.blocks,
                )
                self._history.bind(binding, now)
        except (
            HomeAssistantError,
            OSError,
            KeyError,
            ValueError,
            TypeError,
            ArithmeticError,
        ):
            self._pause(
                "Invalid hourly import configuration/history; collection paused"
            )
            return
        self._stopped = False
        self._source = HourlyImportSource(
            self._hass,
            self._settings.entity_id,
            self._observe,
            meter_epoch=self._history.epoch,
            timestamp_attribute=self._settings.timestamp_attribute,
        )
        self._source.start()
        self._shutdown = self._hass.bus.async_listen_once(
            EVENT_HOMEASSISTANT_STOP, self._async_shutdown
        )
        if self.dirty:
            self._schedule(immediate=True)

    def _pause(self, message: str) -> None:
        self.paused = True
        if self._store is not None:
            self._store.make_read_only()
        if self._source is not None:
            self._source.stop()
        self._cancel_pending()
        _LOGGER.warning(message)
        async_dispatcher_send(self._hass, self.changed_signal)

    @callback
    def _observe(self, reading: ImportReading) -> None:
        history = self._history
        if self._stopped or self.paused or history is None or self._settings is None:
            return
        try:
            rebound = history.bind(
                ImportBinding(
                    self._settings.entity_id,
                    reading.source,
                    self._settings.timestamp_attribute,
                    self._settings.revision,
                ),
                reading.at - timedelta(microseconds=1),
            )
            immediate = history.observe(reading) or rebound
        except ValueError:
            self._pause("Conflicting hourly import history; collection paused")
            return
        if rebound:
            async_dispatcher_send(self._hass, self.changed_signal)
        if self.dirty:
            self._schedule(immediate=immediate)

    def _cancel_pending(self) -> None:
        if self._pending is not None:
            self._pending()
            self._pending = None

    @callback
    def _schedule(self, *, immediate: bool = False) -> None:
        if self._stopped or self.paused:
            return
        if self._pending is not None and not immediate:
            return
        self._cancel_pending()
        if immediate:
            self._queue_write(dt_util.utcnow())
        else:
            self._pending = async_call_later(self._hass, SAVE_DELAY, self._queue_write)

    @callback
    def _queue_write(self, _now: datetime) -> None:
        self._pending = None
        self._hass.async_create_task(self.async_flush(), "Save hourly import snapshot")

    @callback
    def _saved(self, data: dict[str, Any]) -> None:
        self.saved_revision = max(self.saved_revision, data["revision"])
        if self._writing is not None and self._writing.revision == data["revision"]:
            self._committed = self._writing
            async_dispatcher_send(self._hass, self.changed_signal)

    async def async_flush(self) -> None:
        async with self._lock:
            if (
                self.paused
                or not self.dirty
                or self._history is None
                or self._store is None
            ):
                return
            self._cancel_pending()
            # Build detached plain data on the event loop; Store serializes and
            # writes this immutable snapshot in its executor, never live state.
            snapshot = self._history.as_dict()
            self._writing = CommittedImportSnapshot(
                self._history.binding,
                self._history.epoch,
                self._history.revision,
                self._history.blocks,
            )
            await self._store.async_save(snapshot)
            if self.dirty:
                self._schedule()

    async def _async_shutdown(self, _event: Event) -> None:
        self._shutdown = None
        await self.async_stop()

    async def async_stop(self) -> None:
        self._stopped = True
        if self._source is not None:
            self._source.stop()
        if self._shutdown is not None:
            self._shutdown()
            self._shutdown = None
        self._cancel_pending()
        await self.async_flush()
