"""Tests for the statistics foundation."""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from custom_components.electricity_pro.statistics_engine import (
    CalendarPeriod,
    CumulativeStatistic,
    DailyConsumptionFromTotal,
    DailyPeakSnapshot,
    DailyPeakStatistic,
    StatisticsSnapshot,
)


def dt(year: int, month: int, day: int) -> datetime:
    """Create a timezone-aware datetime for tests."""
    return datetime(year, month, day, 12, tzinfo=UTC)


@pytest.mark.parametrize(
    ("period", "now", "expected"),
    [
        (CalendarPeriod.DAY, dt(2026, 8, 3), date(2026, 8, 3)),
        (CalendarPeriod.MONTH, dt(2026, 8, 3), date(2026, 8, 1)),
    ],
)
def test_calendar_period_start(
    period: CalendarPeriod,
    now: datetime,
    expected: date,
) -> None:
    """Test local calendar-period boundaries."""
    assert period.start(now) == expected


def test_calendar_period_requires_timezone() -> None:
    """Reject timezone-naive period calculations."""
    with pytest.raises(ValueError, match="timezone-aware"):
        CalendarPeriod.MONTH.start(datetime(2026, 8, 3))


def test_snapshot_round_trip() -> None:
    """Test lossless snapshot serialization for persistence."""
    snapshot = StatisticsSnapshot(
        period_start=date(2026, 8, 1),
        last_value=Decimal("1234.567"),
        value=Decimal("45.678"),
    )

    assert StatisticsSnapshot.from_dict(snapshot.as_dict()) == snapshot


@pytest.mark.parametrize(
    "data",
    [
        {},
        {"period_start": "not-a-date", "last_value": "1", "value": "1"},
        {"period_start": "2026-08-01", "last_value": "NaN", "value": "1"},
        {"period_start": "2026-08-01", "last_value": "1", "value": "-1"},
    ],
)
def test_snapshot_rejects_invalid_storage(data: dict[str, str]) -> None:
    """Test that corrupt persisted snapshots are rejected."""
    with pytest.raises(ValueError, match="invalid statistics snapshot"):
        StatisticsSnapshot.from_dict(data)


def test_cumulative_statistic_accumulates_measurement_deltas() -> None:
    """Test accumulation from a cumulative source meter."""
    statistic = CumulativeStatistic(CalendarPeriod.MONTH)

    assert statistic.update(Decimal("100"), dt(2026, 8, 1)) == Decimal(0)
    assert statistic.update(Decimal("102.5"), dt(2026, 8, 2)) == Decimal("2.5")
    assert statistic.update(Decimal("109"), dt(2026, 8, 31)) == Decimal(9)


def test_cumulative_statistic_resets_at_new_period() -> None:
    """Test that the accumulated value resets at a month boundary."""
    statistic = CumulativeStatistic(CalendarPeriod.MONTH)
    statistic.update(Decimal("100"), dt(2026, 8, 1))
    statistic.update(Decimal("109"), dt(2026, 8, 31))

    assert statistic.update(Decimal("110"), dt(2026, 9, 1)) == Decimal(1)
    assert statistic.snapshot == StatisticsSnapshot(
        period_start=date(2026, 9, 1),
        last_value=Decimal("110"),
        value=Decimal(1),
    )


def test_cumulative_statistic_handles_source_reset() -> None:
    """Test a cumulative meter resetting within the current period."""
    statistic = CumulativeStatistic(CalendarPeriod.MONTH)
    statistic.update(Decimal("100"), dt(2026, 8, 1))
    statistic.update(Decimal("109"), dt(2026, 8, 15))

    assert statistic.update(Decimal("2"), dt(2026, 8, 16)) == Decimal(11)


def _accumulate(values: tuple[str, ...], *, may_decrease: bool = False) -> Decimal:
    """Apply same-day readings and return the increase after the first one."""
    statistic = CumulativeStatistic(CalendarPeriod.MONTH)
    for value in values:
        statistic.update(Decimal(value), dt(2026, 12, 23), may_decrease=may_decrease)
    assert statistic.value is not None
    return statistic.value


@pytest.mark.parametrize(
    ("readings", "expected"),
    [
        (("19.193", "19.191", "19.193", "19.198"), "0.005"),
        (("44.265", "44.258", "44.265", "44.278"), "0.013"),
        (("19.193", "19.191"), "0"),
        (("19.193", "19.191", "19.189", "19.192", "19.200"), "0.007"),
    ],
)
def test_small_energy_decrease_is_not_a_reset(
    readings: tuple[str, ...], expected: str
) -> None:
    """Test recorded source corrections and their recovery (#614)."""
    assert _accumulate(readings) == Decimal(expected)


@pytest.mark.parametrize(
    ("readings", "expected"),
    [
        (("32.10", "32.167493", "32.160000", "32.167493", "32.175019"), "0.075019"),
        (("10.00", "10.50", "10.20", "10.40"), "0.40"),
        (("10.00", "11.00", "10.50"), "0.50"),
        # A saved total cannot be negative.
        (("10.00", "9.90"), "0"),
    ],
)
def test_small_cost_decrease_follows_the_source(
    readings: tuple[str, ...], expected: str
) -> None:
    """Test corrections and genuine reductions from negative prices (#614)."""
    assert _accumulate(readings, may_decrease=True) == Decimal(expected)


@pytest.mark.parametrize("may_decrease", [False, True])
def test_daily_rollover_after_small_decrease(may_decrease: bool) -> None:
    """Test that the next day still counts in full after a correction."""
    statistic = CumulativeStatistic(CalendarPeriod.MONTH)
    for day, value in ((23, "19"), (23, "20"), (23, "19.99"), (23, "20"), (24, "0.3")):
        statistic.update(Decimal(value), dt(2026, 12, day), may_decrease=may_decrease)

    assert statistic.value == Decimal("1.3")


@pytest.mark.parametrize("may_decrease", [False, True])
def test_small_decrease_at_month_start_adds_nothing(may_decrease: bool) -> None:
    """Test a correction of yesterday's reading just after a month boundary."""
    statistic = CumulativeStatistic(CalendarPeriod.MONTH)
    statistic.update(Decimal(20), dt(2026, 12, 31), may_decrease=may_decrease)

    now = dt(2027, 1, 1)
    corrected = statistic.update(Decimal("19.99"), now, may_decrease=may_decrease)
    assert corrected == Decimal(0)
    assert statistic.snapshot is not None
    assert StatisticsSnapshot.from_dict(statistic.snapshot.as_dict())
    rolled_over = statistic.update(Decimal("0.2"), now, may_decrease=may_decrease)
    assert rolled_over == Decimal("0.2")


def test_small_decrease_is_not_a_reset_after_restart() -> None:
    """Test that the highest reading survives a restart during a correction."""
    statistic = CumulativeStatistic(CalendarPeriod.MONTH)
    for value in ("19", "20", "19.99"):
        statistic.update(Decimal(value), dt(2026, 12, 23))
    assert statistic.snapshot is not None

    restored = CumulativeStatistic(
        CalendarPeriod.MONTH,
        StatisticsSnapshot.from_dict(statistic.snapshot.as_dict()),
    )
    assert restored.update(Decimal("20.1"), dt(2026, 12, 23)) == Decimal("1.1")


@pytest.mark.parametrize(
    ("reading", "expected"),
    [("90", "0"), ("89.999", "89.999")],
)
def test_reset_threshold_is_ten_percent(reading: str, expected: str) -> None:
    """Test the boundary between a correction and a new counting period."""
    assert _accumulate(("100", reading)) == Decimal(expected)


def test_cumulative_statistic_restores_snapshot() -> None:
    """Test continuing accumulation after a restart."""
    snapshot = StatisticsSnapshot(
        period_start=date(2026, 8, 1),
        last_value=Decimal("105"),
        value=Decimal(5),
    )
    statistic = CumulativeStatistic(CalendarPeriod.MONTH, snapshot)

    assert statistic.value == Decimal(5)
    assert statistic.update(Decimal("108"), dt(2026, 8, 20)) == Decimal(8)


@pytest.mark.parametrize("measurement", [Decimal("-1"), Decimal("NaN")])
def test_cumulative_statistic_rejects_invalid_measurement(
    measurement: Decimal,
) -> None:
    """Test validation of cumulative source measurements."""
    statistic = CumulativeStatistic(CalendarPeriod.MONTH)

    with pytest.raises(ValueError, match="non-negative finite"):
        statistic.update(measurement, dt(2026, 8, 1))


def test_daily_consumption_from_total_accumulates_lifetime_meter_deltas() -> None:
    """Derive today's consumption without exposing the lifetime total."""
    statistic = DailyConsumptionFromTotal()

    assert statistic.update(Decimal("1200"), dt(2026, 8, 3)) == Decimal(0)
    assert statistic.update(Decimal("1201.25"), dt(2026, 8, 3)) == Decimal("1.25")
    assert statistic.update(Decimal("1202"), dt(2026, 8, 3)) == Decimal(2)


def test_daily_consumption_from_total_starts_new_day_at_zero() -> None:
    """Do not assign an unobserved overnight delta to the new day."""
    statistic = DailyConsumptionFromTotal()
    statistic.update(Decimal("1200"), dt(2026, 8, 3))
    statistic.update(Decimal("1202"), dt(2026, 8, 3))

    assert statistic.update(Decimal("1203"), dt(2026, 8, 4)) == Decimal(0)


def test_daily_consumption_from_total_survives_restart_and_meter_reset() -> None:
    """Restore the daily baseline and safely accept a replaced meter."""
    snapshot = StatisticsSnapshot(
        period_start=date(2026, 8, 3),
        last_value=Decimal("1201"),
        value=Decimal(1),
    )
    statistic = DailyConsumptionFromTotal(snapshot)

    assert statistic.update(Decimal("1202"), dt(2026, 8, 3)) == Decimal(2)
    assert statistic.update(Decimal("0.5"), dt(2026, 8, 3)) == Decimal(2)
    assert statistic.source_reset_detected
    assert statistic.update(Decimal("0.75"), dt(2026, 8, 3)) == Decimal(2)
    statistic.confirm_meter_reset(Decimal("0.75"), dt(2026, 8, 3))
    assert statistic.update(Decimal("1"), dt(2026, 8, 3)) == Decimal("2.25")
    assert not statistic.source_reset_detected


def test_lifetime_dips_do_not_count_recovery_after_restart_or_midnight():
    statistic = DailyConsumptionFromTotal()
    now = dt(2026, 8, 3)
    statistic.update(Decimal("54705"), now)
    for reading in ("54701", "54702", "54701", "54705"):
        assert statistic.update(Decimal(reading), now) == 0
    assert statistic.update(Decimal("54706"), now) == 1
    statistic.update(Decimal("54701"), now)
    statistic = DailyConsumptionFromTotal(statistic.snapshot)
    tomorrow = dt(2026, 8, 4)
    statistic.reset(Decimal("54701"), tomorrow)
    assert statistic.update(Decimal("54706"), tomorrow) == 0
    assert statistic.update(Decimal("54707"), tomorrow) == 1


def test_lifetime_unavailable_at_midnight_keeps_trusted_baseline():
    statistic = DailyConsumptionFromTotal()
    statistic.update(Decimal(100), dt(2026, 8, 3))
    statistic.reset(None, dt(2026, 8, 4))
    assert statistic.update(Decimal(90), dt(2026, 8, 4)) == 0
    assert statistic.update(Decimal(101), dt(2026, 8, 4)) == 1


def test_daily_consumption_from_total_can_reset_at_midnight() -> None:
    """A scheduled local-midnight reset retains only the new baseline."""
    statistic = DailyConsumptionFromTotal()
    statistic.update(Decimal("1200"), dt(2026, 8, 3))
    midnight = datetime(2026, 8, 4, tzinfo=UTC)

    statistic.reset(Decimal("1202"), midnight)

    assert statistic.snapshot == StatisticsSnapshot(
        period_start=date(2026, 8, 4),
        last_value=Decimal("1202"),
        value=Decimal(0),
    )


def test_daily_peak_tracks_highest_measurement_and_earliest_tie() -> None:
    """Track only a strictly higher measurement during the local day."""
    statistic = DailyPeakStatistic()
    first = dt(2026, 8, 3)
    later = first.replace(hour=13)

    assert statistic.update(Decimal("1000"), first)
    assert not statistic.update(Decimal("900"), later)
    assert not statistic.update(Decimal("1000"), later)
    assert statistic.snapshot == DailyPeakSnapshot(
        date(2026, 8, 3), Decimal("1000"), first
    )


def test_daily_peak_starts_new_local_day() -> None:
    """Replace the old peak with the first valid sample of a new day."""
    statistic = DailyPeakStatistic()
    statistic.update(Decimal("4000"), dt(2026, 8, 3))
    next_day = dt(2026, 8, 4)

    assert statistic.update(Decimal("300"), next_day)
    assert statistic.snapshot == DailyPeakSnapshot(
        date(2026, 8, 4), Decimal("300"), next_day
    )


def test_daily_peak_snapshot_round_trip() -> None:
    """Persist and restore an aware peak timestamp losslessly."""
    snapshot = DailyPeakSnapshot(date(2026, 8, 3), Decimal("1234.5"), dt(2026, 8, 3))
    assert DailyPeakSnapshot.from_dict(snapshot.as_dict()) == snapshot


@pytest.mark.parametrize(
    "data",
    [
        {},
        {
            "period_start": "2026-08-03",
            "peak_power_w": "NaN",
            "peak_time": "2026-08-03T12:00:00+00:00",
        },
        {
            "period_start": "2026-08-03",
            "peak_power_w": "1",
            "peak_time": "2026-08-04T12:00:00+00:00",
        },
        {
            "period_start": "2026-08-03",
            "peak_power_w": "1",
            "peak_time": "2026-08-03T12:00:00",
        },
    ],
)
def test_daily_peak_snapshot_rejects_invalid_storage(data: dict[str, str]) -> None:
    """Reject corrupt, naive, and mismatched persisted peak snapshots."""
    with pytest.raises(ValueError, match="invalid daily peak snapshot"):
        DailyPeakSnapshot.from_dict(data)
