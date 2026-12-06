"""Read the existing demand estimate without flushing, booking or publishing."""

from typing import Any

from homeassistant.util import dt as dt_util

from .demand_tariff import (
    DEMAND_ENABLED,
    DemandResult,
    DemandScope,
    calculate_demand,
    demand_settings,
    tariff_month,
)
from .hourly_import_history import CommittedImportSnapshot
from .hourly_import_storage import HourlyImportCollection


def ready_snapshot(
    collection: HourlyImportCollection | None,
) -> CommittedImportSnapshot | None:
    if collection is None or collection.committed is None or collection.history is None:
        return None
    committed = collection.committed
    history = collection.history
    if (committed.binding, committed.epoch) != (history.binding, history.epoch):
        return None
    return committed


def demand_preview(
    collection: HourlyImportCollection | None,
    values: dict[str, Any],
) -> DemandResult:
    now = dt_util.utcnow()
    if values.get(DEMAND_ENABLED) is not True:
        return DemandResult(tariff_month(now), "disabled")
    if collection is not None and collection.paused:
        return DemandResult(tariff_month(now), "storage_paused")
    snapshot = ready_snapshot(collection)
    if snapshot is None:
        return DemandResult(tariff_month(now), "source_not_ready")
    try:
        scope, periods = demand_settings(values)
        if scope != DemandScope(snapshot.binding.source, snapshot.epoch):
            return DemandResult(tariff_month(now), "source_changed")
        return calculate_demand(snapshot.blocks, scope, periods, now)
    except KeyError, ValueError, TypeError, ArithmeticError:
        return DemandResult(tariff_month(now), "invalid_settings")
