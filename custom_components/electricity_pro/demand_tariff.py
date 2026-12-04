"""Monthly three-day demand peaks from persisted import hours; no HA or I/O."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import Decimal
from itertools import pairwise
import re
from typing import Any

from .cost_display import cost_display
from .history_storage import stored_list, stored_record, stored_string
from .hourly_import_history import ImportBlockRecord

NORMAL_TIME = timezone(timedelta(hours=1))
DEMAND_ENABLED = "demand_tariff_enabled"
DEMAND_PERIODS = "demand_tariff_periods"
DEMAND_SCOPE = "demand_tariff_scope"
DEMAND_STATUSES = (
    "disabled",
    "source_not_ready",
    "source_changed",
    "storage_paused",
    "invalid_settings",
    "no_price",
    "insufficient_days",
    "partial",
    "covered_so_far",
)


def tariff_month(now: datetime) -> date:
    if now.utcoffset() is None:
        raise ValueError("An aware timestamp is required")
    return now.astimezone(NORMAL_TIME).date().replace(day=1)


def input_month(value: str) -> date:
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}", value) is None:
        raise ValueError("Use YYYY-MM")
    return date.fromisoformat(value + "-01")


@dataclass(frozen=True, slots=True)
class DemandScope:
    source: str
    meter_epoch: int

    def __post_init__(self) -> None:
        if (
            not isinstance(self.source, str)
            or not self.source.strip()
            or type(self.meter_epoch) is not int
            or self.meter_epoch < 0
        ):
            raise ValueError("Invalid demand source scope")

    def as_dict(self) -> dict[str, object]:
        return {"source": self.source, "meter_epoch": self.meter_epoch}

    @classmethod
    def from_dict(cls, value: object) -> DemandScope:
        data = stored_record(value)
        epoch = data["meter_epoch"]
        if type(epoch) is not int:
            raise ValueError("An integer meter epoch is required")
        return cls(stored_string(data["source"]), epoch)


@dataclass(frozen=True, slots=True)
class DemandTariffPeriod:
    valid_from: date
    price_per_kw: Decimal
    vat_included: bool
    vat_rate: Decimal

    def __post_init__(self) -> None:
        if (
            not isinstance(self.valid_from, date)
            or isinstance(self.valid_from, datetime)
            or self.valid_from.day != 1
            or not isinstance(self.price_per_kw, Decimal)
            or not self.price_per_kw.is_finite()
            or self.price_per_kw < 0
            or type(self.vat_included) is not bool
            or not isinstance(self.vat_rate, Decimal)
            or not self.vat_rate.is_finite()
            or not 0 <= self.vat_rate <= 100
        ):
            raise ValueError("Invalid monthly demand price/VAT period")

    @property
    def gross_price(self) -> Decimal:
        return (
            self.price_per_kw
            if self.vat_included
            else self.price_per_kw * (1 + self.vat_rate / 100)
        )

    def as_dict(self) -> dict[str, object]:
        return {
            "valid_from": self.valid_from.isoformat(),
            "price_per_kw": str(self.price_per_kw),
            "vat_included": self.vat_included,
            "vat_rate": str(self.vat_rate),
        }

    @classmethod
    def from_dict(cls, value: object) -> DemandTariffPeriod:
        data = stored_record(value)
        included = data["vat_included"]
        if type(included) is not bool:
            raise ValueError("Explicit VAT treatment is required")
        return cls(
            date.fromisoformat(stored_string(data["valid_from"])),
            Decimal(stored_string(data["price_per_kw"])),
            included,
            Decimal(stored_string(data["vat_rate"])),
        )


def tariff_periods(value: object) -> tuple[DemandTariffPeriod, ...]:
    rows = stored_list(value)
    periods = tuple(DemandTariffPeriod.from_dict(row) for row in rows)
    if any(a.valid_from >= b.valid_from for a, b in pairwise(periods)):
        raise ValueError("Demand price periods must be unique and ordered")
    return periods


def updated_tariff_periods(
    periods: Sequence[DemandTariffPeriod], new: DemandTariffPeriod, now: datetime
) -> tuple[DemandTariffPeriod, ...]:
    """Permit corrections this month, retaining all closed historical periods."""
    matching = next((p for p in periods if p.valid_from == new.valid_from), None)
    if matching == new:
        return tuple(periods)
    if new.valid_from < tariff_month(now):
        raise ValueError("Closed demand price periods cannot be changed")
    result = [p for p in periods if p.valid_from != new.valid_from]
    result.append(new)
    return tuple(sorted(result, key=lambda p: p.valid_from))


def price_for_month(
    periods: Sequence[DemandTariffPeriod], month: date
) -> DemandTariffPeriod | None:
    return next((p for p in reversed(periods) if p.valid_from <= month), None)


@dataclass(frozen=True, slots=True)
class DemandResult:
    month: date
    status: str
    peaks: tuple[ImportBlockRecord, ...] = ()
    mean_kw: Decimal | None = None
    gross_amount: Decimal | None = None
    known_hours: int = 0
    expected_hours: int = 0
    interpolated_hours: int = 0

    @property
    def displayed_amount(self) -> str | None:
        return (
            None
            if self.gross_amount is None
            else cost_display(self.gross_amount, {})["total"]
        )


def _month_bounds(month: date) -> tuple[datetime, datetime]:
    following = (
        date(month.year + 1, 1, 1)
        if month.month == 12
        else month.replace(month=month.month + 1)
    )
    return (
        datetime.combine(month, time.min, NORMAL_TIME).astimezone(UTC),
        datetime.combine(following, time.min, NORMAL_TIME).astimezone(UTC),
    )


def _eligible_hours(
    blocks: Sequence[ImportBlockRecord],
    scope: DemandScope,
    start: datetime,
    end: datetime,
    now: datetime,
) -> tuple[ImportBlockRecord, ...]:
    seen: dict[datetime, ImportBlockRecord] = {}
    for row in blocks:
        block = row.block
        if (block.source, block.meter_epoch) != (scope.source, scope.meter_epoch):
            continue
        if block.start.utcoffset() is None or block.end.utcoffset() is None:
            raise ValueError("Import hours need aware timestamps")
        at = block.start.astimezone(UTC)
        until = block.end.astimezone(UTC)
        if not start <= at < end or until > now:
            continue
        if (
            at != at.replace(minute=0, second=0, microsecond=0)
            or until != at + timedelta(hours=1)
            or not block.imported_kwh.is_finite()
            or block.imported_kwh < 0
        ):
            raise ValueError("Invalid demand hour")
        if at in seen and seen[at] != row:
            raise ValueError("Conflicting demand hour")
        seen[at] = row
    return tuple(seen.values())


def _peaks(hours: Sequence[ImportBlockRecord]) -> tuple[ImportBlockRecord, ...]:
    days: dict[date, ImportBlockRecord] = {}
    for row in hours:
        day = row.block.start.astimezone(NORMAL_TIME).date()
        previous = days.get(day)
        if previous is None or (
            row.block.mean_kw > previous.block.mean_kw
            or (
                row.block.mean_kw == previous.block.mean_kw
                and row.block.start < previous.block.start
            )
        ):
            days[day] = row
    return tuple(
        sorted(days.values(), key=lambda row: (-row.block.mean_kw, row.block.start))[:3]
    )


def calculate_demand(
    blocks: Sequence[ImportBlockRecord],
    scope: DemandScope,
    periods: Sequence[DemandTariffPeriod],
    now: datetime,
) -> DemandResult:
    """Use complete persisted hours; future/missing hours are never invented."""
    month = tariff_month(now)
    start, end = _month_bounds(month)
    now = now.astimezone(UTC)
    completed = min(end, now.replace(minute=0, second=0, microsecond=0))
    expected = int((completed - start) // timedelta(hours=1))
    hours = _eligible_hours(blocks, scope, start, end, now)
    peaks = _peaks(hours)
    mean = (
        sum((p.block.mean_kw for p in peaks), Decimal(0)) / 3
        if len(peaks) == 3
        else None
    )
    price = price_for_month(periods, month)
    amount = (
        mean * price.gross_price if mean is not None and price is not None else None
    )
    status = (
        "no_price"
        if price is None
        else "insufficient_days"
        if mean is None
        else "covered_so_far"
        if len(hours) == expected
        else "partial"
    )
    return DemandResult(
        month,
        status,
        peaks,
        mean,
        amount,
        len(hours),
        expected,
        sum(
            row.block.start_interpolated or row.block.end_interpolated for row in hours
        ),
    )


def demand_settings(
    values: Mapping[str, Any],
) -> tuple[DemandScope, tuple[DemandTariffPeriod, ...]]:
    return (
        DemandScope.from_dict(values.get(DEMAND_SCOPE)),
        tariff_periods(values.get(DEMAND_PERIODS, [])),
    )
