"""Pure lifetime-import hour blocks; no HA subscriptions, storage or tariff rules.

Callers supply fresh source reports, never a new timestamp for a cached value.
Receipt-time boundaries and short linear interpolation are estimates, not a
promise of matching the grid operator's billing measurements. Completed blocks
are immutable: late reports do not revise previously emitted hours.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from .history_storage import stored_record, stored_string

_HOUR = timedelta(hours=1)
_MAX_BOUNDARY_GAP = timedelta(seconds=60)


def _utc(at: datetime) -> datetime:
    if not isinstance(at, datetime) or at.utcoffset() is None:
        raise ValueError("An aware report timestamp is required")
    return at.astimezone(UTC)


def _meter(value: Decimal) -> Decimal:
    if not isinstance(value, Decimal) or not value.is_finite() or value < 0:
        raise ValueError("A finite nonnegative import register is required")
    return value


@dataclass(frozen=True, slots=True)
class ImportReading:
    """One validated active-import lifetime register, scoped to a meter epoch."""

    source: str
    at: datetime
    meter_kwh: Decimal
    meter_epoch: int = 0

    def __post_init__(self) -> None:
        if not isinstance(self.source, str) or not self.source.strip():
            raise ValueError("An import source identity is required")
        if type(self.meter_epoch) is not int or self.meter_epoch < 0:
            raise ValueError("A nonnegative integer meter epoch is required")
        object.__setattr__(self, "at", _utc(self.at))
        _meter(self.meter_kwh)

    @classmethod
    def from_value(
        cls,
        source: str,
        at: datetime,
        value: Decimal,
        unit: str,
        *,
        meter_epoch: int = 0,
    ) -> ImportReading:
        """Normalize Wh/kWh without depending on the reader or its transport."""
        if unit not in {"Wh", "kWh"}:
            raise ValueError("Import energy must be in Wh or kWh")
        value = _meter(value)
        return cls(
            source,
            at,
            value / 1000 if unit == "Wh" else value,
            meter_epoch,
        )

    @property
    def scope(self) -> tuple[str, int]:
        return self.source, self.meter_epoch


@dataclass(frozen=True, slots=True)
class HourlyImportBlock:
    """A closed UTC hour with observed or interpolated register boundaries."""

    source: str
    meter_epoch: int
    start: datetime
    end: datetime
    imported_kwh: Decimal
    start_interpolated: bool
    end_interpolated: bool

    @property
    def mean_kw(self) -> Decimal:
        """Each emitted block lasts exactly one elapsed hour."""
        return self.imported_kwh


@dataclass(frozen=True, slots=True)
class _Boundary:
    at: datetime
    meter_kwh: Decimal
    interpolated: bool


def _dump_reading(reading: ImportReading | None) -> dict[str, object] | None:
    if reading is None:
        return None
    return {
        "source": reading.source,
        "meter_epoch": reading.meter_epoch,
        "at": reading.at.isoformat(),
        "meter_kwh": str(reading.meter_kwh),
    }


def _load_reading(value: object) -> ImportReading | None:
    if value is None:
        return None
    data = stored_record(value)
    epoch = data["meter_epoch"]
    if type(epoch) is not int:
        raise ValueError("An integer meter epoch is required")
    return ImportReading(
        stored_string(data["source"]),
        datetime.fromisoformat(stored_string(data["at"])),
        Decimal(stored_string(data["meter_kwh"])),
        epoch,
    )


class HourlyImportCalculator:
    """Consume ordered reports with constant-size, restartable calculation state.

    Missing hours are absent, never zero-filled. The caller owns any block
    archive and commits each block together with its resulting checkpoint.
    A source/epoch/start key identifies a block for idempotent downstream storage.
    """

    def __init__(self, *, started_at: datetime) -> None:
        self._started_at = _utc(started_at)
        self._previous: ImportReading | None = None
        self._latest: ImportReading | None = None
        self._boundary: _Boundary | None = None
        self.reason = "waiting_for_baseline"

    def observe(self, reading: ImportReading) -> HourlyImportBlock | None:
        """Emit at most one hour; time gaps never require unbounded iteration."""
        if reading.at <= self._started_at:
            self.reason = "waiting_for_fresh_report"
            return None
        if self._latest is not None and reading.at <= self._latest.at:
            if reading == self._latest:
                self.reason = "duplicate"
            elif reading.at == self._latest.at:
                self._boundary = None
                self.reason = "conflicting_timestamp"
            else:
                self.reason = "out_of_order"
            return None

        self._latest = reading
        previous = self._previous
        if previous is None or reading.scope != previous.scope:
            self._previous = reading
            self._boundary = (
                _Boundary(reading.at, reading.meter_kwh, False)
                if reading.at == reading.at.replace(minute=0, second=0, microsecond=0)
                else None
            )
            self.reason = "baseline" if previous is None else "source_changed"
            return None
        if reading.meter_kwh < previous.meter_kwh:
            # Keep the high-water reading: a temporary dip and recovery must not
            # create an artificial import spike. A real replacement needs an epoch.
            self._boundary = None
            self.reason = "backward_reading"
            return None

        self._previous = reading
        hour = reading.at.replace(minute=0, second=0, microsecond=0)
        if hour <= previous.at:
            self.reason = "observed"
            return None

        boundary = self._boundary_for(previous, reading, hour)
        old_boundary, self._boundary = self._boundary, boundary
        if boundary is None:
            self.reason = "boundary_gap"
            return None
        if old_boundary is None or old_boundary.at + _HOUR != hour:
            self.reason = "waiting_for_hour"
            return None
        self.reason = "hour_closed"
        return HourlyImportBlock(
            reading.source,
            reading.meter_epoch,
            old_boundary.at,
            hour,
            boundary.meter_kwh - old_boundary.meter_kwh,
            old_boundary.interpolated,
            boundary.interpolated,
        )

    @staticmethod
    def _boundary_for(
        previous: ImportReading, reading: ImportReading, hour: datetime
    ) -> _Boundary | None:
        if reading.at == hour:
            return _Boundary(hour, reading.meter_kwh, False)
        span = reading.at - previous.at
        if span > _MAX_BOUNDARY_GAP:
            return None
        # Integer microseconds avoid rounding elapsed seconds through float.
        elapsed_us = (hour - previous.at) // timedelta(microseconds=1)
        span_us = span // timedelta(microseconds=1)
        value = previous.meter_kwh + (
            (reading.meter_kwh - previous.meter_kwh) * elapsed_us / span_us
        )
        return _Boundary(hour, value, True)

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-safe checkpoint, without writing or storing any archive."""
        boundary = self._boundary
        return {
            "version": 1,
            "previous": _dump_reading(self._previous),
            "latest": _dump_reading(self._latest),
            "boundary": (
                {
                    "at": boundary.at.isoformat(),
                    "meter_kwh": str(boundary.meter_kwh),
                    "interpolated": boundary.interpolated,
                }
                if boundary is not None
                else None
            ),
        }

    @classmethod
    def from_dict(
        cls, value: Mapping[str, object], *, started_at: datetime
    ) -> HourlyImportCalculator:
        """Restore validated state; a new report after startup is still required."""
        result = cls(started_at=started_at)
        if type(value["version"]) is not int or value["version"] != 1:
            raise ValueError("Unsupported hourly-import state version")
        result._previous = previous = _load_reading(value["previous"])
        result._latest = latest = _load_reading(value["latest"])
        if (previous is None) != (latest is None) or (
            previous is not None
            and latest is not None
            and (
                previous.scope != latest.scope
                or previous.at > latest.at
                or latest.at > result._started_at
                or (previous.at == latest.at and previous != latest)
                or (previous != latest and latest.meter_kwh >= previous.meter_kwh)
            )
        ):
            raise ValueError("Inconsistent hourly-import readings")
        if value["boundary"] is not None:
            data = stored_record(value["boundary"])
            at = _utc(datetime.fromisoformat(stored_string(data["at"])))
            meter = _meter(Decimal(stored_string(data["meter_kwh"])))
            interpolated = data["interpolated"]
            if (
                previous is None
                or latest != previous
                or at != previous.at.replace(minute=0, second=0, microsecond=0)
                or meter > previous.meter_kwh
                or type(interpolated) is not bool
                or (at == previous.at and (interpolated or meter != previous.meter_kwh))
            ):
                raise ValueError("Inconsistent hourly-import boundary")
            result._boundary = _Boundary(at, meter, interpolated)
        return result
