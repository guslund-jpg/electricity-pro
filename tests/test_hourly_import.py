"""Synthetic lifetime-meter contracts; no live dongle or billing verification."""

from copy import deepcopy
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
import json

import pytest

from custom_components.electricity_pro.hourly_import import (
    HourlyImportCalculator,
    ImportReading,
)

_START = datetime(2026, 11, 30, 10, tzinfo=UTC)


def _reading(seconds, value, *, source="p1ib", unit="kWh", epoch=0):
    return ImportReading.from_value(
        source,
        _START + timedelta(seconds=seconds),
        Decimal(value),
        unit,
        meter_epoch=epoch,
    )


def _calculator():
    return HourlyImportCalculator(started_at=_START - timedelta(minutes=2))


def _restore(calculator, seconds):
    return HourlyImportCalculator.from_dict(
        json.loads(json.dumps(calculator.as_dict())),
        started_at=_START + timedelta(seconds=seconds),
    )


@pytest.mark.parametrize(
    ("source", "unit", "cadence"),
    [("p1ib", "kWh", 1), ("tibber_pulse", "kWh", 5), ("other_reader", "Wh", 60)],
)
def test_reader_and_transport_independent_hour(source, unit, cadence):
    calculator = _calculator()
    blocks = []
    for seconds in range(0, 3601, cadence):
        value = Decimal(100) + Decimal("3.2") * seconds / 3600
        if unit == "Wh":
            value *= 1000
        if block := calculator.observe(
            _reading(seconds, value, source=source, unit=unit)
        ):
            blocks.append(block)
    assert len(blocks) == 1
    block = blocks[0]
    assert block.source == source
    assert block.meter_epoch == 0
    assert block.start == _START
    assert block.end == _START + timedelta(hours=1)
    assert block.imported_kwh == block.mean_kw == Decimal("3.2")
    assert not block.start_interpolated and not block.end_interpolated


def test_both_boundary_values_interpolated_without_rounding_to_cents():
    calculator = _calculator()
    for seconds, value in [(-10, "100"), (10, "100.02"), (3590, "103")]:
        assert calculator.observe(_reading(seconds, value)) is None
    block = calculator.observe(_reading(3610, "103.04"))
    assert block is not None
    assert block.imported_kwh == Decimal("3.01")
    assert block.start_interpolated and block.end_interpolated
    assert block.start == _START
    assert block.end == _START + timedelta(hours=1)


@pytest.mark.parametrize("extra_microsecond", [False, True])
def test_sixty_second_interpolation_limit(extra_microsecond):
    calculator = _calculator()
    calculator.observe(_reading(-30, "100"))
    offset = timedelta(microseconds=int(extra_microsecond))
    calculator.observe(
        ImportReading("p1ib", _START + timedelta(seconds=30) + offset, Decimal(102))
    )
    block = calculator.observe(_reading(3600, "104"))
    if extra_microsecond:
        assert block is None
    else:
        assert block is not None
        assert block.imported_kwh == 3


def test_microseconds_are_not_truncated_during_interpolation():
    calculator = _calculator()
    calculator.observe(
        ImportReading("p1ib", _START - timedelta(microseconds=1), Decimal(100))
    )
    calculator.observe(
        ImportReading("p1ib", _START + timedelta(microseconds=3), Decimal(104))
    )
    block = calculator.observe(_reading(3600, "105"))
    assert block is not None
    assert block.imported_kwh == 4


def test_internal_outage_does_not_lose_consumption_with_known_hour_boundaries():
    calculator = _calculator()
    for seconds, value in [(0, "100"), (900, "101"), (2700, "104")]:
        assert calculator.observe(_reading(seconds, value)) is None
    block = calculator.observe(_reading(3600, "105"))
    assert block is not None
    assert block.imported_kwh == 5


def test_long_gap_across_hour_boundary_stays_missing_then_recovers():
    calculator = _calculator()
    calculator.observe(_reading(0, "100"))
    calculator.observe(_reading(3590, "103"))
    assert calculator.observe(_reading(3670, "104")) is None
    assert calculator.reason == "boundary_gap"
    assert calculator.observe(_reading(7200, "106")) is None
    block = calculator.observe(_reading(10800, "109"))
    assert block is not None
    assert block.start == _START + timedelta(hours=2)
    assert block.imported_kwh == 3


def test_years_of_downtime_do_not_create_or_zero_fill_unobserved_hours():
    calculator = _calculator()
    calculator.observe(_reading(0, "100"))
    after_years = int(timedelta(days=3650).total_seconds())
    assert calculator.observe(_reading(after_years, "200")) is None
    block = calculator.observe(_reading(after_years + 3600, "201"))
    assert block is not None
    assert block.imported_kwh == 1
    assert len(json.dumps(calculator.as_dict())) < 1000


def test_mid_hour_installation_does_not_claim_first_partial_hour():
    calculator = _calculator()
    calculator.observe(_reading(1800, "100"))
    assert calculator.observe(_reading(3600, "102")) is None
    block = calculator.observe(_reading(7200, "105"))
    assert block is not None
    assert block.start == _START + timedelta(hours=1)
    assert block.imported_kwh == 3


def test_fresh_unchanged_register_produces_known_zero():
    calculator = _calculator()
    calculator.observe(_reading(0, "100"))
    for second in (900, 1800, 2700):
        calculator.observe(_reading(second, "100"))
    block = calculator.observe(_reading(3600, "100"))
    assert block is not None
    assert block.imported_kwh == block.mean_kw == 0


def test_duplicate_units_and_old_reports_cannot_double_count_or_switch_source():
    calculator = _calculator()
    calculator.observe(_reading(0, "100"))
    calculator.observe(_reading(1800, "101"))
    saved = calculator.as_dict()
    assert calculator.observe(_reading(1800, "101000", unit="Wh")) is None
    assert calculator.reason == "duplicate"
    assert calculator.as_dict() == saved
    assert calculator.observe(_reading(1700, "1000", source="old_source")) is None
    assert calculator.reason == "out_of_order"
    assert calculator.as_dict() == saved
    block = calculator.observe(_reading(3600, "103"))
    assert block is not None and block.imported_kwh == 3
    assert calculator.observe(_reading(3600, "103")) is None


def test_conflicting_current_timestamp_breaks_pending_hour():
    calculator = _calculator()
    calculator.observe(_reading(0, "100"))
    calculator.observe(_reading(1800, "101"))
    assert calculator.observe(_reading(1800, "102")) is None
    assert calculator.reason == "conflicting_timestamp"
    assert calculator.observe(_reading(3600, "103")) is None
    block = calculator.observe(_reading(7200, "106"))
    assert block is not None and block.imported_kwh == 3


def test_counter_dip_and_recovery_never_create_artificial_import():
    calculator = _calculator()
    for seconds, value in [(0, "100"), (900, "102"), (1000, "2"), (1100, "3")]:
        assert calculator.observe(_reading(seconds, value)) is None
    assert calculator.reason == "backward_reading"
    calculator = _restore(calculator, 1150)
    calculator.observe(_reading(1200, "102"))
    assert calculator.observe(_reading(3600, "105")) is None
    block = calculator.observe(_reading(7200, "108"))
    assert block is not None and block.imported_kwh == 3


@pytest.mark.parametrize(("source", "epoch"), [("different_reader", 0), ("p1ib", 1)])
def test_source_or_meter_replacement_never_mixes_registers(source, epoch):
    calculator = _calculator()
    calculator.observe(_reading(0, "100"))
    assert calculator.observe(_reading(1800, "1", source=source, epoch=epoch)) is None
    assert calculator.reason == "source_changed"
    assert calculator.observe(_reading(3600, "2", source=source, epoch=epoch)) is None
    block = calculator.observe(_reading(7200, "5", source=source, epoch=epoch))
    assert block is not None
    assert (block.source, block.meter_epoch, block.imported_kwh) == (
        source,
        epoch,
        Decimal(3),
    )


def test_restart_inside_hour_recovers_register_delta_and_rejects_restored_value():
    calculator = _calculator()
    calculator.observe(_reading(0, "100"))
    calculator.observe(_reading(1800, "102"))
    calculator = _restore(calculator, 1900)
    before = calculator.as_dict()
    for seconds in (1800, 1900):
        assert calculator.observe(_reading(seconds, "900")) is None
        assert calculator.reason == "waiting_for_fresh_report"
        assert calculator.as_dict() == before
    calculator.observe(_reading(2000, "103"))
    block = calculator.observe(_reading(3600, "105"))
    assert block is not None and block.imported_kwh == 5


def test_crash_checkpoint_before_boundary_does_not_invent_missing_split():
    calculator = _calculator()
    calculator.observe(_reading(0, "100"))
    calculator.observe(_reading(3500, "103"))
    calculator = _restore(calculator, 3700)
    assert calculator.observe(_reading(3800, "104")) is None
    assert calculator.reason == "boundary_gap"
    assert calculator.observe(_reading(7200, "106")) is None
    block = calculator.observe(_reading(10800, "107"))
    assert block is not None and block.imported_kwh == 1


def test_restart_after_closed_hour_emits_only_next_hour():
    calculator = _calculator()
    calculator.observe(_reading(0, "100"))
    first = calculator.observe(_reading(3600, "103"))
    assert first is not None
    calculator = _restore(calculator, 3601)
    assert calculator.observe(_reading(3600, "103")) is None
    second = calculator.observe(_reading(7200, "107"))
    assert second is not None
    assert second.start == first.end
    assert first.imported_kwh + second.imported_kwh == 7


def test_interpolated_boundary_survives_json_restart():
    calculator = _calculator()
    calculator.observe(_reading(-10, "100"))
    calculator.observe(_reading(10, "100.02"))
    calculator = _restore(calculator, 20)
    block = calculator.observe(_reading(3600, "103.01"))
    assert block is not None
    assert block.imported_kwh == 3
    assert block.start_interpolated and not block.end_interpolated


@pytest.mark.parametrize(
    ("start", "following"),
    [
        ("2026-03-29T01:00:00+01:00", "2026-03-29T03:00:00+02:00"),
        ("2026-10-25T02:00:00+02:00", "2026-10-25T02:00:00+01:00"),
        ("2026-11-30T23:00:00+01:00", "2026-12-01T00:00:00+01:00"),
    ],
)
def test_clock_changes_and_month_rollover_keep_distinct_elapsed_hours(start, following):
    begin = datetime.fromisoformat(start)
    end = datetime.fromisoformat(following)
    calculator = HourlyImportCalculator(started_at=begin - timedelta(seconds=1))
    calculator.observe(ImportReading("reader", begin, Decimal(100)))
    block = calculator.observe(ImportReading("reader", end, Decimal(103)))
    assert block is not None and block.imported_kwh == 3
    assert block.start.tzinfo == block.end.tzinfo == UTC
    assert block.end - block.start == timedelta(hours=1)
    next_block = calculator.observe(
        ImportReading("reader", block.end + timedelta(hours=1), Decimal(105))
    )
    assert next_block is not None and next_block.start == block.end


def test_summer_civil_midnight_remains_previous_day_in_fixed_tariff_clock():
    begin = datetime.fromisoformat("2026-07-01T00:00:00+02:00")
    calculator = HourlyImportCalculator(started_at=begin - timedelta(seconds=1))
    calculator.observe(ImportReading("reader", begin, Decimal(100)))
    block = calculator.observe(
        ImportReading("reader", begin + timedelta(hours=1), Decimal(103))
    )
    assert block is not None
    tariff_start = block.start.astimezone(timezone(timedelta(hours=1)))
    assert tariff_start.isoformat() == "2026-06-30T23:00:00+01:00"


def test_empty_state_json_round_trip_and_first_fresh_baseline():
    calculator = _restore(_calculator(), -1)
    assert calculator.as_dict() == _calculator().as_dict()
    calculator.observe(_reading(0, "100"))
    assert calculator.observe(_reading(3600, "101")) is not None


@pytest.mark.parametrize("value", ["NaN", "sNaN", "Infinity", "-Infinity", "-1"])
def test_invalid_register_values_rejected(value):
    with pytest.raises(ValueError):
        _reading(0, value)


@pytest.mark.parametrize("unit", ["W", "kW", "MWh", "", None])
def test_non_energy_and_unsupported_units_rejected(unit):
    with pytest.raises(ValueError):
        _reading(0, "1", unit=unit)


@pytest.mark.parametrize("source", ["", " ", None, 123])
def test_source_identity_required(source):
    with pytest.raises(ValueError):
        _reading(0, "1", source=source)


@pytest.mark.parametrize("epoch", [-1, True, "1", None])
def test_meter_epoch_must_be_nonnegative_integer(epoch):
    with pytest.raises(ValueError):
        _reading(0, "1", epoch=epoch)


def test_naive_times_and_non_decimal_registers_rejected():
    with pytest.raises(ValueError):
        HourlyImportCalculator(started_at=datetime(2026, 11, 30))
    with pytest.raises(ValueError):
        ImportReading("reader", datetime(2026, 11, 30), Decimal(1))
    with pytest.raises(ValueError):
        ImportReading("reader", _START, 1.0)


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("version",), 2),
        (("version",), True),
        (("previous",), None),
        (("latest",), None),
        (("latest", "source"), "other"),
        (("latest", "at"), "2026-11-30T09:00:00+00:00"),
        (("latest", "at"), "2026-11-30T10:00:01+00:00"),
        (("latest", "at"), "2026-12-01T00:00:00+00:00"),
        (("latest", "meter_kwh"), "101"),
        (("previous", "meter_epoch"), "0"),
        (("previous", "meter_kwh"), True),
        (("previous", "meter_kwh"), "NaN"),
        (("boundary", "at"), "2026-11-30T10:00:01+00:00"),
        (("boundary", "at"), "2026-11-30T09:00:00+00:00"),
        (("boundary", "at"), "2026-11-30T10:00:00"),
        (("boundary", "meter_kwh"), "101"),
        (("boundary", "meter_kwh"), "99"),
        (("boundary", "meter_kwh"), "-1"),
        (("boundary", "interpolated"), 1),
        (("boundary", "interpolated"), True),
    ],
)
def test_corrupt_checkpoint_rejected(path, value):
    calculator = _calculator()
    calculator.observe(_reading(0, "100"))
    state = deepcopy(calculator.as_dict())
    node = state
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    with pytest.raises((ValueError, KeyError)):
        HourlyImportCalculator.from_dict(
            state, started_at=_START + timedelta(seconds=1)
        )


def test_checkpoint_cannot_keep_boundary_after_rejected_decrease():
    calculator = _calculator()
    calculator.observe(_reading(0, "100"))
    boundary = calculator.as_dict()["boundary"]
    calculator.observe(_reading(100, "1"))
    state = calculator.as_dict()
    state["boundary"] = boundary
    with pytest.raises(ValueError):
        HourlyImportCalculator.from_dict(
            state, started_at=_START + timedelta(seconds=101)
        )


def test_checkpoint_requires_reading_for_boundary():
    calculator = _calculator()
    calculator.observe(_reading(0, "100"))
    state = calculator.as_dict()
    state["previous"] = state["latest"] = None
    with pytest.raises(ValueError):
        HourlyImportCalculator.from_dict(
            state, started_at=_START + timedelta(seconds=1)
        )
