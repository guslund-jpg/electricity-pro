"""Explicit grid-price selections and calendar accrual, independent of HA I/O."""

from calendar import isleap, monthrange
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from itertools import pairwise
from typing import Any
from zoneinfo import ZoneInfo

from .saved_grid_prices import ImportedTerms, SAVED_GRID_OPERATORS, SAVED_API_VERSIONS
from .history_storage import stored_decimal, stored_record, stored_string
from .household_cost import AccruedFixedFees, accrued_fixed_fees


class GridPriceError(ValueError):
    """A saved-price/manual transition could not be completed safely."""


def _instant(value: object) -> datetime:
    at = datetime.fromisoformat(stored_string(value))
    if at.utcoffset() is None:
        raise ValueError("Grid price times require an offset")
    return at.astimezone(UTC)


def _month_position(at: datetime) -> Decimal:
    midnight = datetime.combine(at.date(), time.min, at.tzinfo)
    tomorrow = datetime.combine(at.date() + timedelta(days=1), time.min, at.tzinfo)
    return Decimal(at.day - 1) + Decimal(
        str(at.timestamp() - midnight.timestamp())
    ) / Decimal(str(tomorrow.timestamp() - midnight.timestamp()))


@dataclass(frozen=True, slots=True)
class GridPeriod:
    start: datetime
    terms: ImportedTerms | None
    manual_fixed: Decimal | None
    fixed_accrual_version: int = 1

    def __post_init__(self) -> None:
        if (
            type(self.fixed_accrual_version) is not int
            or self.fixed_accrual_version not in (1, 2)
            or (self.fixed_accrual_version == 2 and self.terms is None)
        ):
            raise ValueError("Invalid fixed grid accrual version")

    def daily_fee(self, local: datetime, monthly: Decimal) -> Decimal:
        """Keep old segments monthly; new imports retain each source period."""
        month_days = Decimal(monthrange(local.year, local.month)[1])
        if self.fixed_accrual_version == 1 or self.terms is None:
            return monthly / month_days
        year_days = Decimal(366 if isleap(local.year) else 365)
        amounts = {"P1Y": Decimal(0), "P1M": Decimal(0)}
        for component in self.terms.components:
            if component.role == "fixed":
                amounts[component.unit] += component.gross
        # Sum like units before division to retain the old monthly precision.
        return amounts["P1Y"] / year_days + amounts["P1M"] / month_days

    def as_dict(self) -> dict[str, Any]:
        return {
            "start": self.start.isoformat(),
            "terms": self.terms.as_dict() if self.terms is not None else None,
            "manual_fixed": str(self.manual_fixed)
            if self.manual_fixed is not None
            else None,
            **(
                {"fixed_accrual_version": self.fixed_accrual_version}
                if self.fixed_accrual_version != 1
                else {}
            ),
        }

    @classmethod
    def from_dict(cls, value: object) -> GridPeriod:
        row = stored_record(value)
        fee = (
            stored_decimal(row["manual_fixed"])
            if row["manual_fixed"] is not None
            else None
        )
        if fee is not None and (not fee.is_finite() or fee < 0):
            raise ValueError("Invalid fixed grid fee")
        version = row.get("fixed_accrual_version", 1)
        if type(version) is not int:
            raise ValueError("Invalid fixed grid accrual version")
        return cls(
            _instant(row["start"]),
            ImportedTerms.from_dict(row["terms"]) if row["terms"] is not None else None,
            fee,
            version,
        )


@dataclass(frozen=True, slots=True)
class GridPrices:
    """Keep detached selections; saving new import evidence cannot change these."""

    timezone: str
    revision: int = 0
    periods: tuple[GridPeriod, ...] = ()

    @property
    def selected(self) -> ImportedTerms | None:
        return self.periods[-1].terms if self.periods else None

    def period_at(self, at: datetime) -> GridPeriod | None:
        return next(
            (p for p in reversed(self.periods) if p.start <= at.astimezone(UTC)), None
        )

    def amount_at(
        self, role: str, at: datetime, manual: Decimal | None
    ) -> Decimal | None:
        period = self.period_at(at)
        if period is None or period.terms is None:
            return manual
        terms = period.terms
        if (
            not terms.boundary(terms.valid_from)
            <= at.astimezone(UTC)
            < terms.boundary(terms.valid_until)
        ):
            return None
        return terms.gross_amounts()[role]

    def covers(self, start: datetime, end: datetime) -> bool:
        """Reject forecast intervals that reach a missing imported-price segment."""
        points = (
            start.astimezone(UTC),
            *self.boundaries(start, end),
            end.astimezone(UTC),
        )
        return all(
            (period := self.period_at(left)) is None
            or period.terms is None
            or period.terms.boundary(period.terms.valid_from)
            <= left
            < right
            <= period.terms.boundary(period.terms.valid_until)
            for left, right in pairwise(points)
        )

    def boundaries(self, start: datetime, end: datetime) -> tuple[datetime, ...]:
        points = {p.start for p in self.periods}
        points.update(
            p.terms.boundary(p.terms.valid_until)
            for p in self.periods
            if p.terms is not None
        )
        return tuple(
            sorted(p for p in points if start.astimezone(UTC) < p < end.astimezone(UTC))
        )

    def change(
        self, at: datetime, terms: ImportedTerms | None, manual_fixed: Decimal | None
    ) -> GridPrices:
        """Start at consent, preserving the old calendar accrual and unknown gaps."""
        if at.utcoffset() is None:
            raise ValueError("Grid price times require an offset")
        if manual_fixed is not None and (
            not manual_fixed.is_finite() or manual_fixed < 0
        ):
            raise ValueError("Invalid manual fixed grid fee")
        at = at.astimezone(UTC)
        if terms is not None and (
            terms.timezone != self.timezone
            or terms.operator not in SAVED_GRID_OPERATORS
            or terms.api_version not in SAVED_API_VERSIONS
            or terms.fetched_at > at
            or not terms.boundary(terms.valid_from)
            <= at
            < terms.boundary(terms.valid_until)
        ):
            raise ValueError("Unsupported timezone or expired imported prices")
        if self.periods and at < self.periods[-1].start:
            raise ValueError("Grid price changes cannot go backwards")
        if not self.periods and terms is None:
            return self
        accrual_version = 2 if terms is not None else 1
        if (
            self.periods
            and self.selected == terms
            and self.periods[-1].fixed_accrual_version == accrual_version
            and (terms is not None or self.periods[-1].manual_fixed == manual_fixed)
        ):
            return self
        periods = self.periods
        if not periods:
            local = at.astimezone(ZoneInfo(self.timezone))
            beginning = datetime.combine(
                local.date().replace(day=1), time.min, local.tzinfo
            ).astimezone(UTC)
            periods = (GridPeriod(beginning, None, manual_fixed),)
        if periods[-1].start == at:
            periods = periods[:-1]
        if len(periods) >= 120:
            raise ValueError("Too many grid price changes")
        return GridPrices(
            self.timezone,
            self.revision + 1,
            (*periods, GridPeriod(at, terms, manual_fixed, accrual_version)),
        )

    def fixed_fees(
        self, now: datetime, supplier: Decimal | None, manual: Decimal | None
    ) -> AccruedFixedFees:
        if not self.periods:
            return accrued_fixed_fees(now, supplier, manual)
        local = now.astimezone(ZoneInfo(self.timezone))
        month_start = datetime.combine(
            local.date().replace(day=1), time.min, local.tzinfo
        )
        day_start = datetime.combine(local.date(), time.min, local.tzinfo).astimezone(
            UTC
        )
        start, stop = month_start.astimezone(UTC), local.astimezone(UTC)
        today = month = Decimal(0)
        known = missing = False
        points = sorted({start, stop, day_start, *self.boundaries(start, stop)})
        for left, right in pairwise(points):
            if left == right:
                continue
            period = self.period_at(left)
            fee = self.amount_at("fixed", left, period.manual_fixed if period else None)
            if fee is None:
                missing = True
                continue
            known = True
            # Calendar-day position is continuous across 23/24/25-hour local days.
            amount = (
                period.daily_fee(local, fee)
                if period is not None
                else fee / Decimal(monthrange(local.year, local.month)[1])
            ) * (
                _month_position(right.astimezone(local.tzinfo))
                - _month_position(left.astimezone(local.tzinfo))
            )
            month += amount
            if left >= day_start:
                today += amount
        current = self.period_at(local)
        missing |= (
            self.amount_at("fixed", local, current.manual_fixed if current else None)
            is None
        )
        base = accrued_fixed_fees(local, supplier, None)
        return AccruedFixedFees(
            base.today + today,
            base.month + month,
            base.supplier_month,
            month if known or not missing else None,
            tuple(k for k in base.missing if k != "fixed_grid_fee")
            + (("fixed_grid_fee",) if missing else ()),
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            # An old reader must reject source-period accrual, not reprice it.
            "version": 2
            if any(p.fixed_accrual_version == 2 for p in self.periods)
            else 1,
            "timezone": self.timezone,
            "revision": self.revision,
            "periods": [p.as_dict() for p in self.periods],
        }

    @classmethod
    def from_dict(cls, value: object, timezone: str) -> GridPrices:
        row = stored_record(value)
        if (
            type(row.get("version")) is not int
            or row["version"] not in (1, 2)
            or row["timezone"] != timezone
        ):
            raise ValueError("Invalid grid price checkpoint")
        revision, raw = row["revision"], row["periods"]
        if (
            type(revision) is not int
            or revision < 0
            or not isinstance(raw, list)
            or len(raw) > 120
        ):
            raise ValueError("Invalid grid price periods")
        periods = tuple(GridPeriod.from_dict(p) for p in raw)
        if (
            any(a.start >= b.start for a, b in pairwise(periods))
            or (
                row["version"] == 1
                and any(p.fixed_accrual_version != 1 for p in periods)
            )
            or any(
                p.terms is not None
                and (
                    p.terms.timezone != timezone
                    or p.terms.operator not in SAVED_GRID_OPERATORS
                    or p.terms.api_version not in SAVED_API_VERSIONS
                    or p.terms.fetched_at > p.start
                    or not p.terms.boundary(p.terms.valid_from)
                    <= p.start
                    < p.terms.boundary(p.terms.valid_until)
                )
                for p in periods
            )
            or bool(periods) != bool(revision)
        ):
            raise ValueError("Invalid grid price sequence")
        return cls(timezone, revision, periods)
