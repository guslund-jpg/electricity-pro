"""Publish detached demand previews only on committed input/calendar changes."""

from copy import deepcopy
from datetime import datetime
from typing import Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.dispatcher import (
    async_dispatcher_connect,
    async_dispatcher_send,
)
from homeassistant.helpers.event import async_track_utc_time_change

from .const import DOMAIN
from .demand_preview import demand_preview, ready_snapshot
from .demand_tariff import (
    DEMAND_ENABLED,
    NORMAL_TIME,
    DemandResult,
    demand_settings,
    price_for_month,
)
from .hourly_import_storage import HourlyImportCollection


def _attributes(
    result: DemandResult, collection: HourlyImportCollection, values: dict[str, Any]
) -> dict[str, object]:
    snapshot = ready_snapshot(collection)
    gross_price = None
    try:
        _, periods = demand_settings(values)
        price = price_for_month(periods, result.month)
        gross_price = str(price.gross_price) if price is not None else None
    except KeyError, ValueError, TypeError, ArithmeticError:
        pass
    return {
        "month": result.month.strftime("%Y-%m"),
        "model": "three_daily_hour_peaks_fixed_utc_plus_1",
        "included_in_cost_totals": False,
        "source_entity": snapshot.binding.entity_id if snapshot is not None else None,
        "observed_days": len(result.peaks),
        "required_days": 3,
        "known_hours": result.known_hours,
        "expected_hours": result.expected_hours,
        "interpolated_hours": result.interpolated_hours,
        "mean_kw": str(result.mean_kw) if result.mean_kw is not None else None,
        "gross_price_per_kw": gross_price,
        "peaks": [
            {
                "start": row.block.start.astimezone(NORMAL_TIME).isoformat(),
                "end": row.block.end.astimezone(NORMAL_TIME).isoformat(),
                "mean_kw": str(row.block.mean_kw),
            }
            for row in result.peaks
        ],
    }


class DemandEstimatePublication:
    """Keep demand display independent of live-power and accounting updates."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry_id: str,
        collection: HourlyImportCollection,
        values: dict[str, Any],
    ) -> None:
        self._hass = hass
        self._collection = collection
        self._values = dict(values)
        self.signal = f"{DOMAIN}_{entry_id}_demand_estimate"
        self._unsubs: list[CALLBACK_TYPE] = []
        self.result = demand_preview(collection, self._values)
        self._attributes = _attributes(self.result, collection, self._values)

    @property
    def attributes(self) -> dict[str, object]:
        return deepcopy(self._attributes)

    @callback
    def start(self) -> None:
        if self._unsubs:
            return
        self.refresh()
        if self._values.get(DEMAND_ENABLED) is not True:
            return
        self._unsubs = [
            async_dispatcher_connect(
                self._hass, self._collection.changed_signal, self.refresh
            ),
            async_track_utc_time_change(self._hass, self._tick, minute=0, second=0),
        ]

    @callback
    def stop(self) -> None:
        for cancel in self._unsubs:
            cancel()
        self._unsubs.clear()

    @callback
    def _tick(self, _now: datetime) -> None:
        self.refresh()

    @callback
    def refresh(self) -> None:
        result = demand_preview(self._collection, self._values)
        attributes = _attributes(result, self._collection, self._values)
        if (result, attributes) == (self.result, self._attributes):
            return
        self.result, self._attributes = result, attributes
        async_dispatcher_send(self._hass, self.signal)
