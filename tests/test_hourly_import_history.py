"""Archive bounds, exact replay and indivisible hour/checkpoint restoration."""

from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
import json

import pytest

from custom_components.electricity_pro.hourly_import import (
    HourlyImportBlock,
    ImportReading,
)
from custom_components.electricity_pro.hourly_import_history import (
    HourlyImportHistory,
    ImportBinding,
    ImportBlockRecord,
    MAX_BLOCKS,
)

START = datetime(2026, 12, 1, tzinfo=UTC)
BINDING = ImportBinding("sensor.import", "sensor.import", None, 1)


def reading(seconds, value="100", source="sensor.import"):
    return ImportReading(source, START + timedelta(seconds=seconds), Decimal(value))


def complete_hour():
    history = HourlyImportHistory(BINDING, started_at=START - timedelta(seconds=1))
    assert history.observe(reading(0))
    assert not history.observe(reading(3599, "103"))
    assert history.observe(reading(3600, "103"))
    return history


def test_snapshot_is_detached_and_restores_both_hour_and_pending_state():
    history = complete_hour()
    snapshot = json.loads(json.dumps(history.as_dict()))
    restored = HourlyImportHistory.from_dict(snapshot, now=START + timedelta(hours=2))
    assert restored.blocks == history.blocks
    assert restored.calculator.as_dict() == history.calculator.as_dict()
    assert restored.revision == history.revision
    assert restored.blocks[0].block.imported_kwh == 3
    history.observe(reading(3601, "104"))
    assert snapshot["calculator"]["previous"]["meter_kwh"] == "103"


def test_zero_is_numeric_and_replays_do_not_increase_revision():
    history = HourlyImportHistory(BINDING, started_at=START - timedelta(seconds=1))
    history.observe(reading(0, "0"))
    history.observe(reading(3600, "0"))
    assert history.blocks[0].block.imported_kwh == 0
    revision = history.revision
    history.observe(reading(3600, "0"))
    history.append(history.blocks[0])
    assert history.revision == revision
    assert len(history.blocks) == 1


def test_binding_change_keeps_hours_but_breaks_continuity_and_increments_epoch():
    history = complete_hour()
    old_rows = history.blocks
    assert not history.bind(BINDING, START + timedelta(hours=1))
    replacement = replace(BINDING, revision=2)
    assert history.bind(replacement, START + timedelta(hours=1))
    assert history.epoch == 1
    assert history.blocks == old_rows
    assert history.calculator.as_dict()["previous"] is None
    history.observe(reading(3601, "10"))
    assert len(history.blocks) == 1
    assert history.calculator.as_dict()["previous"]["meter_epoch"] == 1


def test_source_timestamp_provenance_and_interpolated_flags_survive():
    binding = replace(BINDING, timestamp_attribute="sample_at")
    history = HourlyImportHistory(binding, started_at=START - timedelta(seconds=5))
    history.observe(reading(-1, "99"))
    history.observe(reading(1, "101"))
    history.observe(reading(3599, "103"))
    history.observe(reading(3601, "105"))
    record = history.blocks[0]
    assert record.block.imported_kwh == 4
    assert record.block.start_interpolated and record.block.end_interpolated
    assert record.timestamp_provenance == "source_attribute"
    restored = HourlyImportHistory.from_dict(
        history.as_dict(), now=START + timedelta(hours=2)
    )
    assert restored.blocks == history.blocks


def test_archive_rejects_conflicting_or_overlapping_replays():
    history = complete_hour()
    record = history.blocks[0]
    with pytest.raises(ValueError, match="Conflicting"):
        history.append(
            replace(record, block=replace(record.block, imported_kwh=Decimal(4)))
        )
    with pytest.raises(ValueError, match="Overlapping"):
        history.append(replace(record, block=replace(record.block, meter_epoch=1)))
    assert history.blocks == (record,)


def test_retention_limits_rows_and_drops_expired_hours_on_restore():
    history = HourlyImportHistory(BINDING, started_at=START)
    for hours in range(MAX_BLOCKS + 2):
        start = START + timedelta(hours=hours)
        history.append(
            ImportBlockRecord(
                HourlyImportBlock(
                    "sensor.old",
                    0,
                    start,
                    start + timedelta(hours=1),
                    Decimal(0),
                    False,
                    False,
                ),
                "ha_receipt",
            )
        )
    history.prune(START + timedelta(hours=MAX_BLOCKS + 2))
    assert len(history.blocks) == MAX_BLOCKS
    assert history.blocks[0].block.start == START + timedelta(hours=2)
    # A new binding retains historical rows under the previous epoch.
    history.bind(replace(BINDING, revision=2), START + timedelta(days=91))
    saved = history.as_dict()
    restored = HourlyImportHistory.from_dict(saved, now=START + timedelta(days=92))
    assert len(restored.blocks) == MAX_BLOCKS - 46
    assert restored.revision == saved["revision"] + 1


@pytest.mark.parametrize(
    "start",
    [
        datetime(2026, 3, 29, tzinfo=UTC),
        datetime(2026, 10, 25, tzinfo=UTC),
        datetime(2026, 11, 30, 23, tzinfo=UTC),
    ],
)
def test_clock_change_and_month_boundaries_keep_elapsed_utc_hours(start):
    history = HourlyImportHistory(BINDING, started_at=start - timedelta(seconds=1))
    for hour in range(4):
        history.observe(
            ImportReading("sensor.import", start + timedelta(hours=hour), Decimal(hour))
        )
    restored = HourlyImportHistory.from_dict(
        history.as_dict(), now=start + timedelta(hours=4)
    )
    assert [row.block.start for row in restored.blocks] == [
        start + timedelta(hours=n) for n in range(3)
    ]
    assert all(row.block.imported_kwh == 1 for row in restored.blocks)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("schema", 2),
        ("schema", True),
        ("epoch", -1),
        ("revision", 0),
        ("revision", True),
        ("blocks", {}),
        ("blocks", [None] * (MAX_BLOCKS + 1)),
        ("binding", {}),
        ("calculator", {}),
    ],
)
def test_invalid_snapshot_sections_are_not_recovered_as_empty(key, value):
    snapshot = complete_hour().as_dict()
    snapshot[key] = value
    with pytest.raises((KeyError, ValueError, TypeError)):
        HourlyImportHistory.from_dict(snapshot, now=START + timedelta(hours=2))


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("source", ""),
        ("source", "sensor.wrong"),
        ("meter_epoch", True),
        ("meter_epoch", 1),
        ("start", "2026-12-01T00:01:00+00:00"),
        ("start", "2026-12-01T00:00:00"),
        ("end", "2026-12-01T03:00:00+00:00"),
        ("imported_kwh", "NaN"),
        ("imported_kwh", "-1"),
        ("start_interpolated", 0),
        ("end_interpolated", None),
        ("timestamp_provenance", "invented"),
    ],
)
def test_corrupt_rows_are_rejected(key, value):
    snapshot = complete_hour().as_dict()
    snapshot["blocks"][0][key] = value
    with pytest.raises((ValueError, KeyError)):
        HourlyImportHistory.from_dict(snapshot, now=START + timedelta(hours=2))


@pytest.mark.parametrize(
    "mutation", ["source", "epoch", "ahead", "empty", "binding", "stamp", "revision"]
)
def test_checkpoint_and_binding_must_describe_the_same_saved_generation(mutation):
    snapshot = deepcopy(complete_hour().as_dict())
    if mutation in ("source", "epoch"):
        for key in ("previous", "latest"):
            snapshot["calculator"][key][
                "source" if mutation == "source" else "meter_epoch"
            ] = "sensor.wrong" if mutation == "source" else 2
    elif mutation == "ahead":
        snapshot["blocks"][0]["end"] = (START + timedelta(hours=2)).isoformat()
        snapshot["blocks"][0]["start"] = (START + timedelta(hours=1)).isoformat()
    elif mutation == "empty":
        snapshot["calculator"] = HourlyImportHistory(
            BINDING, started_at=START
        ).calculator.as_dict()
    elif mutation == "binding":
        snapshot["binding"]["source"] = "sensor.other"
    elif mutation == "stamp":
        snapshot["binding"]["timestamp_attribute"] = False
    else:
        snapshot["binding"]["revision"] = -1
    with pytest.raises(ValueError):
        HourlyImportHistory.from_dict(snapshot, now=START + timedelta(hours=3))
