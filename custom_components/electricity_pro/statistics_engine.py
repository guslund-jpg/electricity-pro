"""Foundation for statistics derived from cumulative measurements."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum

from .history_storage import stored_decimal, stored_string

# A lower reading is a new counting period only when it drops by more than 10%.
# Smaller decreases are source corrections. Home Assistant's Recorder uses the
# same limit for increasing totals.
_RESET_RATIO = Decimal("0.9")


class CalendarPeriod(StrEnum):
    """Supported calendar periods."""

    DAY = "day"
    MONTH = "month"

    def start(self, now: datetime) -> date:
        """Return the local start date for this period."""
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("period calculation requires a timezone-aware datetime")

        if self is CalendarPeriod.DAY:
            return now.date()

        return now.date().replace(day=1)


@dataclass(frozen=True, slots=True)
class StatisticsSnapshot:
    """Persisted state for one cumulative statistic."""

    period_start: date
    last_value: Decimal
    value: Decimal

    def as_dict(self) -> dict[str, str]:
        """Return a storage-safe representation of the snapshot."""
        return {
            "period_start": self.period_start.isoformat(),
            "last_value": str(self.last_value),
            "value": str(self.value),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> StatisticsSnapshot:
        """Restore a snapshot from storage."""
        try:
            period_start = date.fromisoformat(stored_string(data["period_start"]))
            last_value = stored_decimal(data["last_value"])
            value = stored_decimal(data["value"])
        except (InvalidOperation, TypeError, ValueError, KeyError) as err:
            raise ValueError("invalid statistics snapshot") from err

        if (
            not last_value.is_finite()
            or not value.is_finite()
            or last_value < 0
            or value < 0
        ):
            raise ValueError("invalid statistics snapshot")

        return cls(
            period_start=period_start,
            last_value=last_value,
            value=value,
        )


@dataclass(frozen=True, slots=True)
class DailyPeakSnapshot:
    """Persisted state for the highest observed power in one local day."""

    period_start: date
    peak_power_w: Decimal
    peak_time: datetime

    def as_dict(self) -> dict[str, str]:
        """Return a storage-safe representation of the snapshot."""
        return {
            "period_start": self.period_start.isoformat(),
            "peak_power_w": str(self.peak_power_w),
            "peak_time": self.peak_time.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> DailyPeakSnapshot:
        """Restore a snapshot from storage."""
        try:
            period_start = date.fromisoformat(stored_string(data["period_start"]))
            peak_power_w = stored_decimal(data["peak_power_w"])
            peak_time = datetime.fromisoformat(stored_string(data["peak_time"]))
        except (InvalidOperation, TypeError, ValueError, KeyError) as err:
            raise ValueError("invalid daily peak snapshot") from err

        if (
            not peak_power_w.is_finite()
            or peak_power_w < 0
            or peak_time.tzinfo is None
            or peak_time.utcoffset() is None
            or peak_time.date() != period_start
        ):
            raise ValueError("invalid daily peak snapshot")

        return cls(period_start, peak_power_w, peak_time)


class DailyPeakStatistic:
    """Track the highest valid power measurement observed in a local day."""

    def __init__(self, snapshot: DailyPeakSnapshot | None = None) -> None:
        """Initialize the statistic, optionally from persisted state."""
        self._snapshot = snapshot

    @property
    def snapshot(self) -> DailyPeakSnapshot | None:
        """Return the current persistable state."""
        return self._snapshot

    def clear(self) -> bool:
        """Clear the current snapshot and report whether it changed."""
        if self._snapshot is None:
            return False
        self._snapshot = None
        return True

    def update(self, measurement: Decimal, now: datetime) -> bool:
        """Apply a power measurement and report whether the peak changed."""
        if not measurement.is_finite() or measurement < 0:
            raise ValueError("measurement must be a non-negative finite value")
        period_start = CalendarPeriod.DAY.start(now)
        previous = self._snapshot
        if (
            previous is not None
            and previous.period_start == period_start
            and measurement <= previous.peak_power_w
        ):
            return False

        self._snapshot = DailyPeakSnapshot(period_start, measurement, now)
        return True


class CumulativeStatistic:
    """Accumulate deltas from a non-negative cumulative measurement."""

    def __init__(
        self,
        period: CalendarPeriod,
        snapshot: StatisticsSnapshot | None = None,
    ) -> None:
        """Initialize the statistic, optionally from persisted state."""
        self._period = period
        self._snapshot = snapshot

    @property
    def snapshot(self) -> StatisticsSnapshot | None:
        """Return the current persistable state."""
        return self._snapshot

    @property
    def value(self) -> Decimal | None:
        """Return the accumulated value for the current period."""
        if self._snapshot is None:
            return None
        return self._snapshot.value

    def update(
        self, measurement: Decimal, now: datetime, *, may_decrease: bool = False
    ) -> Decimal:
        """Apply a cumulative measurement and return the period value.

        A small decrease is a correction, not a reset. By default the highest
        reading is kept, so its recovery is not counted again. Set may_decrease
        for costs, which can fall when prices are negative.
        """
        if not measurement.is_finite() or measurement < 0:
            raise ValueError("measurement must be a non-negative finite value")

        period_start = self._period.start(now)
        previous = self._snapshot

        if previous is None:
            value = Decimal(0)
        else:
            if measurement < previous.last_value * _RESET_RATIO:
                delta = measurement
            else:
                if not may_decrease:
                    measurement = max(measurement, previous.last_value)
                delta = measurement - previous.last_value
            carried = (
                previous.value if previous.period_start == period_start else Decimal(0)
            )
            value = max(carried + delta, Decimal(0))

        self._snapshot = StatisticsSnapshot(
            period_start=period_start,
            last_value=measurement,
            value=value,
        )
        return value


class DailyConsumptionFromTotal:
    """Derive one local day's consumption from a lifetime cumulative meter."""

    def __init__(self, snapshot: StatisticsSnapshot | None = None) -> None:
        """Initialize the statistic, optionally from persisted state."""
        self._snapshot = snapshot
        self._source_reset_detected = False

    @property
    def snapshot(self) -> StatisticsSnapshot | None:
        """Return the current persistable state."""
        return self._snapshot

    @property
    def source_reset_detected(self) -> bool:
        """Return whether the most recent update detected a decreasing meter."""
        return self._source_reset_detected

    def reset(self, measurement: Decimal | None, now: datetime) -> None:
        """Start a new local day from the latest available meter reading."""
        if measurement is not None:
            self._validate_measurement(measurement)
        rejected = self._snapshot is not None and (
            measurement is None or measurement < self._snapshot.last_value
        )
        if self._snapshot is not None and (
            measurement is None or measurement < self._snapshot.last_value
        ):
            measurement = self._snapshot.last_value
        if measurement is None:
            self._snapshot = None
            self._source_reset_detected = False
            return
        self._validate_measurement(measurement)
        self._snapshot = StatisticsSnapshot(
            period_start=CalendarPeriod.DAY.start(now),
            last_value=measurement,
            value=Decimal(0),
        )
        self._source_reset_detected = rejected

    def confirm_meter_reset(self, measurement: Decimal, now: datetime) -> None:
        """Explicitly accept a replacement meter without changing known energy."""
        self._validate_measurement(measurement)
        previous = self._snapshot
        period = CalendarPeriod.DAY.start(now)
        self._snapshot = StatisticsSnapshot(
            period_start=period,
            last_value=measurement,
            value=previous.value
            if previous and previous.period_start == period
            else Decimal(0),
        )
        self._source_reset_detected = False

    def update(self, measurement: Decimal, now: datetime) -> Decimal:
        """Apply a lifetime meter reading and return consumption for today."""
        self._validate_measurement(measurement)
        period_start = CalendarPeriod.DAY.start(now)
        previous = self._snapshot

        if previous is None or previous.period_start != period_start:
            value = Decimal(0)
            self._source_reset_detected = (
                previous is not None and measurement < previous.last_value
            )
        elif measurement < previous.last_value:
            value = previous.value
            self._source_reset_detected = True
        else:
            value = previous.value + measurement - previous.last_value
            self._source_reset_detected = False

        self._snapshot = StatisticsSnapshot(
            period_start=period_start,
            last_value=max(measurement, previous.last_value)
            if previous
            else measurement,
            value=value,
        )
        return value

    @staticmethod
    def _validate_measurement(measurement: Decimal) -> None:
        """Reject invalid cumulative meter readings."""
        if not measurement.is_finite() or measurement < 0:
            raise ValueError("measurement must be a non-negative finite value")
