"""Pure quarter/hour contracts; no runtime activation or storage I/O."""

from copy import deepcopy
from datetime import UTC, datetime, timedelta
from decimal import Decimal
import json
from zoneinfo import ZoneInfo

import pytest

from custom_components.electricity_pro.hourly_import import (
    HourlyImportCalculator,
    ImportReading,
)
from custom_components.electricity_pro.quarter_hour_import import (
    QuarterHourImportBlock,
    QuarterHourImportCalculator,
)

START = datetime(2026, 12, 1, 10, tzinfo=UTC)


def reading(seconds, value, *, source="p1ib", epoch=0, unit="kWh"):
    return ImportReading.from_value(
        source,
        START + timedelta(seconds=seconds),
        Decimal(value),
        unit,
        meter_epoch=epoch,
    )


def calculator():
    return QuarterHourImportCalculator(started_at=START - timedelta(minutes=2))


def restore(value, seconds):
    return QuarterHourImportCalculator.from_dict(
        json.loads(json.dumps(value.as_dict())),
        started_at=START + timedelta(seconds=seconds),
    )


@pytest.mark.parametrize("unit", ["Wh", "kWh"])
def test_same_register_reports_preserve_hour_and_show_quarter_peak(unit):
    hours = HourlyImportCalculator(started_at=START - timedelta(seconds=1))
    quarters = calculator()
    emitted = []
    for seconds, value in [(0, 100), (900, 101), (1800, 101), (2700, 101), (3600, 101)]:
        report = reading(seconds, value * (1000 if unit == "Wh" else 1), unit=unit)
        hour = hours.observe(report)
        if block := quarters.observe(report):
            emitted.append(block)
    assert hour is not None and hour.mean_kw == hour.imported_kwh == 1
    assert all(type(block) is QuarterHourImportBlock for block in emitted)
    assert [block.imported_kwh for block in emitted] == [1, 0, 0, 0]
    assert [block.mean_kw for block in emitted] == [4, 0, 0, 0]
    assert sum(block.imported_kwh for block in emitted) == hour.imported_kwh
    assert [block.start.minute for block in emitted] == [0, 15, 30, 45]


def test_quarter_mean_keeps_decimal_precision_without_currency_rounding():
    quarters = calculator()
    quarters.observe(reading(0, "100"))
    block = quarters.observe(reading(900, "100.1234567890123456789"))
    assert block is not None
    assert block.imported_kwh == Decimal("0.1234567890123456789")
    assert block.mean_kw == Decimal("0.4938271560493827156")


def test_both_quarter_boundaries_can_use_short_bracketing_reports():
    quarters = calculator()
    for seconds, value in [(-30, "100"), (30, "100.06"), (870, "100.9")]:
        assert quarters.observe(reading(seconds, value)) is None
    block = quarters.observe(reading(930, "100.96"))
    assert block is not None and block.imported_kwh == Decimal("0.90")
    assert block.mean_kw == Decimal("3.60")
    assert block.start == START and block.end == START + timedelta(minutes=15)
    assert block.start_interpolated and block.end_interpolated


@pytest.mark.parametrize("extra_microsecond", [0, 1])
def test_quarters_keep_the_sixty_second_interpolation_limit(extra_microsecond):
    quarters = calculator()
    quarters.observe(reading(-30, "100"))
    quarters.observe(
        ImportReading(
            "p1ib",
            START + timedelta(seconds=30, microseconds=extra_microsecond),
            Decimal("100.06"),
        )
    )
    block = quarters.observe(reading(900, "101"))
    if extra_microsecond:
        assert block is None
    else:
        assert block is not None and block.imported_kwh == Decimal("0.97")


def test_missing_quarters_do_not_discard_an_independently_known_hour():
    quarters = calculator()
    hours = HourlyImportCalculator(started_at=START - timedelta(seconds=1))
    for seconds, value in [(0, 100), (1200, 101), (1800, 101), (3600, 102)]:
        report = reading(seconds, value)
        assert quarters.observe(report) is None
        hour = hours.observe(report)
    assert hour is not None and hour.imported_kwh == 2
    assert quarters.reason == "waiting_for_quarter"


def test_a_known_quarter_is_kept_despite_a_gap_inside_the_quarter():
    quarters = calculator()
    quarters.observe(reading(0, 100))
    quarters.observe(reading(100, 101))
    block = quarters.observe(reading(900, 102))
    assert block is not None and block.imported_kwh == 2


def test_mid_quarter_start_has_no_partial_block_or_zero_filled_gap():
    quarters = calculator()
    quarters.observe(reading(300, 100))
    assert quarters.observe(reading(900, 101)) is None
    block = quarters.observe(reading(1800, 103))
    assert block is not None and block.start == START + timedelta(minutes=15)
    assert block.imported_kwh == 2


def test_repeated_fresh_zero_increments_are_known_zero():
    quarters = calculator()
    quarters.observe(reading(0, 100))
    block = quarters.observe(reading(900, 100))
    assert block is not None and block.imported_kwh == block.mean_kw == 0
    assert quarters.reason == "quarter_closed"


def test_duplicate_and_out_of_order_reports_do_not_change_checkpoint_or_scope():
    quarters = calculator()
    quarters.observe(reading(0, 100))
    quarters.observe(reading(450, 101))
    before = quarters.as_dict()
    assert quarters.observe(reading(450, 101000, unit="Wh")) is None
    assert quarters.reason == "duplicate" and quarters.as_dict() == before
    assert quarters.observe(reading(449, 900, source="other")) is None
    assert quarters.reason == "out_of_order" and quarters.as_dict() == before
    block = quarters.observe(reading(900, 102))
    assert block is not None and block.imported_kwh == 2
    assert quarters.observe(reading(900, 102)) is None


def test_conflicting_timestamp_invalidates_the_pending_quarter():
    quarters = calculator()
    quarters.observe(reading(0, 100))
    quarters.observe(reading(450, 101))
    assert quarters.observe(reading(450, 102)) is None
    assert quarters.reason == "conflicting_timestamp"
    assert quarters.observe(reading(900, 103)) is None
    block = quarters.observe(reading(1800, 104))
    assert block is not None and block.imported_kwh == 1


def test_dip_high_water_and_restart_cannot_manufacture_quarter_import():
    quarters = calculator()
    for seconds, value in [(0, 100), (450, 101), (600, 1)]:
        assert quarters.observe(reading(seconds, value)) is None
    assert quarters.reason == "backward_reading"
    quarters = restore(quarters, 610)
    quarters.observe(reading(650, 101))
    assert quarters.observe(reading(900, 102)) is None
    block = quarters.observe(reading(1800, 103))
    assert block is not None and block.imported_kwh == 1


@pytest.mark.parametrize(("source", "epoch"), [("pulse", 0), ("p1ib", 1)])
def test_source_and_epoch_changes_never_join_different_registers(source, epoch):
    quarters = calculator()
    quarters.observe(reading(0, 100))
    quarters.observe(reading(450, 1, source=source, epoch=epoch))
    assert quarters.observe(reading(900, 2, source=source, epoch=epoch)) is None
    block = quarters.observe(reading(1800, 5, source=source, epoch=epoch))
    assert block is not None
    assert (block.source, block.meter_epoch, block.imported_kwh) == (source, epoch, 3)


def test_json_restart_keeps_pending_quarter_and_rejects_cached_startup_reading():
    quarters = calculator()
    quarters.observe(reading(0, 100))
    quarters.observe(reading(450, 101))
    quarters = restore(quarters, 500)
    before = quarters.as_dict()
    for seconds in (450, 500):
        assert quarters.observe(reading(seconds, 999)) is None
        assert quarters.as_dict() == before
    block = quarters.observe(reading(900, 102))
    assert block is not None and block.imported_kwh == 2


def test_restart_after_closed_quarter_does_not_emit_it_again():
    quarters = calculator()
    quarters.observe(reading(0, 100))
    first = quarters.observe(reading(900, 101))
    quarters = restore(quarters, 1000)
    assert quarters.observe(reading(900, 101)) is None
    next_block = quarters.observe(reading(1800, 103))
    assert first is not None and next_block is not None
    assert next_block.start == first.end
    assert first.imported_kwh + next_block.imported_kwh == 3


def test_crash_across_missing_boundary_never_splits_the_register_delta():
    quarters = calculator()
    quarters.observe(reading(0, 100))
    quarters.observe(reading(890, 101))
    quarters = restore(quarters, 930)
    assert quarters.observe(reading(970, 102)) is None
    assert quarters.reason == "boundary_gap"
    assert quarters.observe(reading(1800, 103)) is None
    block = quarters.observe(reading(2700, 104))
    assert block is not None and block.start == START + timedelta(minutes=30)
    assert block.imported_kwh == 1


def test_interpolated_quarter_boundary_survives_json_restart():
    quarters = calculator()
    quarters.observe(reading(-10, "100"))
    quarters.observe(reading(10, "100.02"))
    quarters = restore(quarters, 20)
    block = quarters.observe(reading(900, "101.01"))
    assert block is not None and block.imported_kwh == 1
    assert block.start_interpolated and not block.end_interpolated


@pytest.mark.parametrize(
    ("start", "end"),
    [
        ("2026-03-29T01:45:00+01:00", "2026-03-29T03:00:00+02:00"),
        ("2026-10-25T02:45:00+02:00", "2026-10-25T02:00:00+01:00"),
        ("2026-11-30T23:45:00+01:00", "2026-12-01T00:00:00+01:00"),
        ("2026-12-31T23:45:00+01:00", "2027-01-01T00:00:00+01:00"),
    ],
)
def test_clock_changes_month_and_year_end_keep_distinct_utc_quarters(start, end):
    begin, until = datetime.fromisoformat(start), datetime.fromisoformat(end)
    quarters = QuarterHourImportCalculator(started_at=begin - timedelta(seconds=1))
    quarters.observe(ImportReading("reader", begin, Decimal(100)))
    block = quarters.observe(ImportReading("reader", until, Decimal(101)))
    assert block is not None and block.mean_kw == 4
    assert block.start.tzinfo == block.end.tzinfo == UTC
    assert block.end - block.start == timedelta(minutes=15)


@pytest.mark.parametrize(("day", "expected"), [("2026-03-29", 92), ("2026-10-25", 100)])
def test_local_clock_change_days_have_92_or_100_real_quarters(day, expected):
    zone = ZoneInfo("Europe/Stockholm")
    start = datetime.fromisoformat(day).replace(tzinfo=zone).astimezone(UTC)
    quarters = QuarterHourImportCalculator(started_at=start - timedelta(seconds=1))
    quarters.observe(ImportReading("reader", start, Decimal(0)))
    blocks = [
        quarters.observe(
            ImportReading("reader", start + timedelta(minutes=15 * n), Decimal(n))
        )
        for n in range(1, expected + 1)
    ]
    assert all(block is not None for block in blocks)
    assert len({block.start for block in blocks}) == expected
    assert blocks[-1].end.astimezone(zone).hour == 0
    assert blocks[-1].end.astimezone(zone).date() == datetime.fromisoformat(
        day
    ).date() + timedelta(days=1)


def test_long_downtime_produces_no_unbounded_iteration_or_synthetic_zero_quarters():
    quarters = calculator()
    quarters.observe(reading(0, 100))
    seconds = 3650 * 24 * 3600
    assert quarters.observe(reading(seconds, 200)) is None
    block = quarters.observe(reading(seconds + 900, 201))
    assert block is not None and block.imported_kwh == 1
    assert len(json.dumps(quarters.as_dict())) < 1000


@pytest.mark.parametrize("marker", [None, 60, True, "15"])
def test_quarter_checkpoint_requires_an_explicit_15_minute_identity(marker):
    quarters = calculator()
    state = quarters.as_dict()
    if marker is None:
        state.pop("interval_minutes")
    else:
        state["interval_minutes"] = marker
    with pytest.raises(ValueError):
        QuarterHourImportCalculator.from_dict(state, started_at=START)


@pytest.mark.parametrize("version", [2, True])
def test_unsupported_quarter_checkpoint_versions_are_rejected(version):
    state = calculator().as_dict()
    state["version"] = version
    with pytest.raises(ValueError):
        QuarterHourImportCalculator.from_dict(state, started_at=START)


def test_hour_v1_shape_is_preserved_and_quarter_checkpoints_cannot_be_confused():
    hours = HourlyImportCalculator(started_at=START - timedelta(seconds=1))
    hours.observe(reading(0, 100))
    row = {
        "source": "p1ib",
        "meter_epoch": 0,
        "at": START.isoformat(),
        "meter_kwh": "100",
    }
    expected = {
        "version": 1,
        "previous": row,
        "latest": row,
        "boundary": {
            "at": START.isoformat(),
            "meter_kwh": "100",
            "interpolated": False,
        },
    }
    assert hours.as_dict() == expected
    assert (
        HourlyImportCalculator.from_dict(expected, started_at=START).as_dict()
        == expected
    )
    quarters = calculator()
    with pytest.raises(ValueError):
        QuarterHourImportCalculator.from_dict(hours.as_dict(), started_at=START)
    with pytest.raises(ValueError):
        HourlyImportCalculator.from_dict(quarters.as_dict(), started_at=START)


def test_invalid_quarter_boundary_is_rejected_after_json_restore():
    quarters = calculator()
    quarters.observe(reading(0, 100))
    state = deepcopy(quarters.as_dict())
    state["boundary"]["at"] = (START + timedelta(minutes=1)).isoformat()
    with pytest.raises(ValueError):
        QuarterHourImportCalculator.from_dict(state, started_at=START)
