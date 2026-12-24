"""Pure planning of a flexible load before a deadline. See ADR-0017 and ADR-0018."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, tzinfo
from decimal import Decimal
from enum import StrEnum
from typing import TypedDict

from .exceptions import ActionValidationError
from .forecast import ForecastInterval
from .forecast_insights import GridFeeAt, scheduling_price_series
from .pricing import PricingMetadata

PLANNING_STEP = timedelta(minutes=15)
MAX_LOAD_DURATION = timedelta(hours=24)
MAX_LOAD_PERIODS = 2
# Limits switching: the shortest running period, and pause, of a divided run.
MIN_SPLIT_LENGTH = timedelta(hours=1)
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)

TariffChangeTimes = Callable[[datetime, datetime], tuple[datetime, ...]]


class LoadPlanStatus(StrEnum):
    """Explain whether a start time could be recommended."""

    PLANNED = "planned"
    WAITING_FOR_PRICES = "waiting_for_prices"
    NOT_ENOUGH_TIME = "not_enough_time"


@dataclass(frozen=True, slots=True)
class LoadPeriod:
    """One continuous running period of a plan."""

    start: datetime
    end: datetime
    average_scheduling_price: Decimal


@dataclass(frozen=True, slots=True)
class LoadPlan:
    """One plan; prices and their scope are absent when they are not known.

    A divided plan has a pause between start and end. Its average covers only
    the running periods.
    """

    status: LoadPlanStatus
    latest_start: datetime
    start: datetime | None = None
    end: datetime | None = None
    average_scheduling_price: Decimal | None = None
    latest_start_average_price: Decimal | None = None
    prices_until: datetime | None = None
    currency: str | None = None
    area: str | None = None
    pricing_metadata: PricingMetadata | None = None
    periods: tuple[LoadPeriod, ...] = ()
    continuous_average_price: Decimal | None = None


class LoadPeriodResponse(TypedDict):
    """One running period in the public action response."""

    start: str
    end: str
    average_scheduling_price: float


class LoadPlanResponse(TypedDict):
    """Stable public action response, with ISO timestamps and numeric prices."""

    status: str
    start: str | None
    end: str | None
    latest_start: str
    average_scheduling_price: float | None
    latest_start_average_price: float | None
    prices_until: str | None
    currency: str | None
    area: str | None
    price_components: list[str] | None
    vat_treatment: str | None
    price_completeness: str | None
    periods: list[LoadPeriodResponse]
    continuous_average_price: float | None


def plan_flexible_load(
    intervals: list[ForecastInterval],
    *,
    now: datetime,
    duration: timedelta,
    deadline: datetime,
    earliest_start: datetime | None = None,
    grid_fee_per_kwh: Decimal | None = None,
    grid_fee_at: GridFeeAt | None = None,
    grid_fee_change_times: TariffChangeTimes | None = None,
    energy_tax_per_kwh: Decimal | None = None,
    energy_tax_at: GridFeeAt | None = None,
    supplier_markup_per_kwh: Decimal | None = None,
    max_periods: int = 1,
) -> LoadPlan:
    """Return the cheapest running time that finishes by the deadline.

    The run is continuous unless max_periods allows one pause and that is
    cheaper. Periods start on UTC quarter-hours and use elapsed time. The
    earliest of equally cheap plans wins. A start is only recommended when comparable
    prices cover everything from the earliest start to the deadline.
    """
    _validate_request(now, duration, deadline, earliest_start)
    if not 1 <= max_periods <= MAX_LOAD_PERIODS:
        raise ValueError("A load can be planned in one or two periods")
    first_start = _round_up(max(now, earliest_start or now))
    finish_by = _round_down(deadline)
    latest_start = finish_by - duration
    if first_start > latest_start:
        return LoadPlan(LoadPlanStatus.NOT_ENOUGH_TIME, latest_start)

    steps = (finish_by - first_start) // PLANNING_STEP
    marks = [first_start + PLANNING_STEP * step for step in range(steps + 1)]
    tariff_changes = (
        grid_fee_change_times(first_start, finish_by) if grid_fee_change_times else ()
    )
    series = scheduling_price_series(
        intervals,
        start=first_start,
        end=finish_by,
        boundaries=(*marks, *tariff_changes),
        grid_fee_per_kwh=grid_fee_per_kwh,
        grid_fee_at=grid_fee_at,
        energy_tax_per_kwh=energy_tax_per_kwh,
        energy_tax_at=energy_tax_at,
        supplier_markup_per_kwh=supplier_markup_per_kwh,
    )
    if series is None:
        return LoadPlan(LoadPlanStatus.WAITING_FOR_PRICES, latest_start)
    if not series.complete:
        return LoadPlan(
            LoadPlanStatus.WAITING_FOR_PRICES,
            latest_start,
            prices_until=series.segments[-1].end,
            currency=series.currency,
            area=series.area,
            pricing_metadata=series.pricing_metadata,
        )

    # Price multiplied by elapsed seconds, which keeps equal periods exactly equal.
    cost_until = {first_start: Decimal(0)}
    cost = Decimal(0)
    for segment in series.segments:
        cost += segment.price * _seconds(segment.end - segment.start)
        cost_until[segment.end] = cost

    def period_cost(start: datetime, length: timedelta = duration) -> Decimal:
        return cost_until[start + length] - cost_until[start]

    start = min(
        (mark for mark in marks if mark <= latest_start),
        key=lambda mark: (period_cost(mark), mark),
    )
    continuous_cost = period_cost(start)
    runs = [(start, duration)]
    if max_periods > 1:
        divided = _cheapest_divided_run(marks, duration, period_cost)
        if divided and sum(period_cost(*run) for run in divided) < continuous_cost:
            runs = divided
    periods = tuple(
        LoadPeriod(at, at + length, period_cost(at, length) / _seconds(length))
        for at, length in runs
    )
    cost = sum((period_cost(*run) for run in runs), Decimal(0))
    return LoadPlan(
        LoadPlanStatus.PLANNED,
        latest_start,
        start=periods[0].start,
        end=periods[-1].end,
        average_scheduling_price=cost / _seconds(duration),
        latest_start_average_price=period_cost(latest_start) / _seconds(duration),
        prices_until=finish_by,
        currency=series.currency,
        area=series.area,
        pricing_metadata=series.pricing_metadata,
        periods=periods,
        continuous_average_price=continuous_cost / _seconds(duration),
    )


def _cheapest_divided_run(
    marks: list[datetime],
    duration: timedelta,
    period_cost: Callable[[datetime, timedelta], Decimal],
) -> list[tuple[datetime, timedelta]] | None:
    """Return the cheapest two (start, length) runs, or None when none fit.

    Equal costs choose the earliest start, then the earliest second start, then
    the longest first run.
    """
    best: tuple[Decimal, datetime, datetime, timedelta] | None = None
    first_length = duration - MIN_SPLIT_LENGTH
    while first_length >= MIN_SPLIT_LENGTH:
        second_length = duration - first_length
        offset = (first_length + MIN_SPLIT_LENGTH) // PLANNING_STEP
        last_start = marks[-1] - second_length
        cheapest_first: tuple[Decimal, datetime] | None = None
        # Each step adds one possible first start, so keep the best one so far.
        for first_start, second_start in zip(marks, marks[offset:], strict=False):
            if second_start > last_start:
                break
            candidate = (period_cost(first_start, first_length), first_start)
            if cheapest_first is None or candidate < cheapest_first:
                cheapest_first = candidate
            first_cost, start = cheapest_first
            total = first_cost + period_cost(second_start, second_length)
            # Lengths fall, so an equal later candidate never replaces a longer one.
            if best is None or (total, start, second_start) < best[:3]:
                best = (total, start, second_start, first_length)
        first_length -= PLANNING_STEP
    if best is None:
        return None
    _, start, second_start, length = best
    return [(start, length), (second_start, duration - length)]


def serialize_load_plan(plan: LoadPlan, timezone: tzinfo) -> LoadPlanResponse:
    """Serialize one plan with times in the given time zone."""

    def local(value: datetime | None) -> str | None:
        return None if value is None else value.astimezone(timezone).isoformat()

    def number(value: Decimal | None) -> float | None:
        return None if value is None else float(value)

    metadata = plan.pricing_metadata
    return {
        "status": plan.status.value,
        "start": local(plan.start),
        "end": local(plan.end),
        "latest_start": plan.latest_start.astimezone(timezone).isoformat(),
        "average_scheduling_price": number(plan.average_scheduling_price),
        "latest_start_average_price": number(plan.latest_start_average_price),
        "prices_until": local(plan.prices_until),
        "currency": plan.currency,
        "area": plan.area,
        "price_components": (
            None
            if metadata is None
            else sorted(component.value for component in metadata.scope.included)
        ),
        "vat_treatment": None if metadata is None else metadata.scope.vat.value,
        "price_completeness": (
            None if metadata is None else metadata.completeness.value
        ),
        "periods": [
            {
                "start": period.start.astimezone(timezone).isoformat(),
                "end": period.end.astimezone(timezone).isoformat(),
                "average_scheduling_price": float(period.average_scheduling_price),
            }
            for period in plan.periods
        ],
        "continuous_average_price": number(plan.continuous_average_price),
    }


def _validate_request(
    now: datetime,
    duration: timedelta,
    deadline: datetime,
    earliest_start: datetime | None,
) -> None:
    """Reject requests that cannot describe a valid plan."""
    for value in (now, deadline, earliest_start):
        if value is not None and value.utcoffset() is None:
            raise ValueError("Load planning requires timezone-aware times")
    if (
        not PLANNING_STEP <= duration <= MAX_LOAD_DURATION
        or duration % PLANNING_STEP != timedelta(0)
    ):
        raise ActionValidationError(
            "The duration must be 15 minutes to 24 hours, in steps of 15 minutes",
            translation_key="load_duration_invalid",
        )
    if deadline <= now:
        raise ActionValidationError(
            "The deadline must be in the future",
            translation_key="load_deadline_passed",
        )
    if earliest_start is not None and earliest_start >= deadline:
        raise ActionValidationError(
            "The earliest start must be before the deadline",
            translation_key="load_earliest_start_invalid",
        )


def _round_down(value: datetime) -> datetime:
    """Return the UTC quarter-hour at or before an instant."""
    utc = value.astimezone(UTC)
    return utc - (utc - _EPOCH) % PLANNING_STEP


def _round_up(value: datetime) -> datetime:
    """Return the UTC quarter-hour at or after an instant."""
    floor = _round_down(value)
    return floor if floor == value.astimezone(UTC) else floor + PLANNING_STEP


def _seconds(value: timedelta) -> Decimal:
    """Return exact elapsed seconds."""
    return Decimal(value // timedelta(microseconds=1)) / Decimal(1_000_000)
