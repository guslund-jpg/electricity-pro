"""HA report/freshness contracts; synthetic P1IB/Pulse data, no live devices."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
import json

import pytest
from homeassistant.const import EVENT_HOMEASSISTANT_STOP, EVENT_STATE_REPORTED
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed_exact

from custom_components.electricity_pro.hourly_import import (
    HourlyImportCalculator,
    ImportReading,
)
from custom_components.electricity_pro.hourly_import_source import HourlyImportSource

START = datetime(2026, 12, 3, 10, tzinfo=UTC)
ENTITY = "sensor.lifetime_import"


@pytest.fixture(autouse=True)
def report_clock(hass, freezer, monkeypatch):
    freezer.move_to(START)
    loop_start = hass.loop.time()
    monkeypatch.setattr(
        hass.loop,
        "time",
        lambda: loop_start + (dt_util.utcnow() - START).total_seconds(),
    )


async def report(hass, freezer, seconds, value="0", *, attrs=None, entity=ENTITY):
    freezer.move_to(START + timedelta(seconds=seconds))
    hass.states.async_set(
        entity,
        value,
        {"unit_of_measurement": "kWh", **(attrs or {})},
    )
    await hass.async_block_till_done()


async def tick(hass, freezer, seconds):
    freezer.move_to(START + timedelta(seconds=seconds))
    async_fire_time_changed_exact(hass, dt_util.utcnow())
    await hass.async_block_till_done()


async def test_unchanged_zero_reports_are_fresh_without_force_update(hass, freezer):
    readings = []
    adapter = HourlyImportSource(hass, ENTITY, readings.append)
    adapter.start()
    try:
        await report(hass, freezer, 1)
        assert adapter.status == "waiting_for_reports"
        assert not readings
        for seconds in range(2, 71):
            await report(hass, freezer, seconds)
        assert len(readings) == 69
        assert {r.meter_kwh for r in readings} == {Decimal(0)}
        assert readings[0].at == START + timedelta(seconds=2)
        assert readings[-1].at == START + timedelta(seconds=70)
        assert adapter.status == "fresh"
        assert adapter.timestamp_provenance == "ha_receipt"
        assert adapter.last_report_at == readings[-1].at
        assert hass.states.get(ENTITY).last_changed == START + timedelta(seconds=1)
    finally:
        adapter.stop()


async def test_mqtt_suppressed_repeats_and_other_entities_cannot_refresh(hass, freezer):
    readings = []
    adapter = HourlyImportSource(hass, ENTITY, readings.append)
    adapter.start()
    try:
        await report(hass, freezer, 1)
        await report(hass, freezer, 2)
        # Model native MQTT filtering: repeated payloads produce no HA write.
        # Another entity/heartbeat cannot confirm the selected register's value.
        await report(hass, freezer, 40, entity="sensor.p1ib_telegram_received")
        await tick(hass, freezer, 76)
        assert adapter.status == "stale"
        assert len(readings) == 1
        assert hass.states.get(ENTITY).state == "0"
        await report(hass, freezer, 77)
        assert adapter.status == "waiting_for_reports"
        assert len(readings) == 1
        await report(hass, freezer, 78)
        assert adapter.status == "fresh"
        assert len(readings) == 2
    finally:
        adapter.stop()


async def test_cached_start_value_and_lone_replay_are_not_baselines(hass, freezer):
    await report(hass, freezer, 0, "100")
    readings = []
    adapter = HourlyImportSource(hass, ENTITY, readings.append)
    adapter.start()
    try:
        assert not readings
        await report(hass, freezer, 1, "900")  # an ambiguous startup replay
        assert not readings
        await report(hass, freezer, 2, "101")  # first confirmed current value
        assert [r.meter_kwh for r in readings] == [Decimal(101)]
        assert adapter.status == "fresh"
    finally:
        adapter.stop()


async def test_native_report_time_deduplicates_metadata_and_retained_replays(
    hass, freezer
):
    readings = []
    adapter = HourlyImportSource(
        hass, ENTITY, readings.append, timestamp_attribute="report_seen"
    )
    adapter.start()
    try:
        for seconds in (1, 2):
            await report(
                hass,
                freezer,
                seconds,
                "0",
                attrs={"report_seen": (START + timedelta(seconds=seconds)).isoformat()},
            )
        assert adapter.timestamp_provenance == "source_attribute"
        assert len(readings) == 1
        await report(
            hass,
            freezer,
            3,
            attrs={
                "report_seen": (START + timedelta(seconds=2)).isoformat(),
                "icon": "mdi:flash",
            },
        )
        assert len(readings) == 1
        assert adapter.last_report_at == START + timedelta(seconds=2)
        await report(
            hass,
            freezer,
            4,
            attrs={"report_seen": (START + timedelta(seconds=1)).isoformat()},
        )
        assert len(readings) == 1
        await tick(hass, freezer, 76)
        assert adapter.status == "stale"
    finally:
        adapter.stop()


async def test_receipt_time_is_not_taken_from_mutating_state_object(hass, freezer):
    readings = []
    adapter = HourlyImportSource(hass, ENTITY, readings.append)
    adapter.start()
    try:
        await report(hass, freezer, 1)
        for seconds in (2, 3, 4):
            freezer.move_to(START + timedelta(seconds=seconds))
            hass.states.async_set(ENTITY, "0", {"unit_of_measurement": "kWh"})
        await hass.async_block_till_done()
        assert [r.at for r in readings] == [
            START + timedelta(seconds=seconds) for seconds in (2, 3, 4)
        ]
    finally:
        adapter.stop()


async def test_metadata_only_changes_do_not_arm_source(hass, freezer):
    readings = []
    adapter = HourlyImportSource(hass, ENTITY, readings.append)
    adapter.start()
    try:
        await report(hass, freezer, 1)
        await report(hass, freezer, 2, attrs={"friendly_name": "Renamed meter"})
        assert not readings
        assert adapter.last_report_at == START + timedelta(seconds=1)
        await report(hass, freezer, 3, attrs={"friendly_name": "Renamed meter"})
        assert len(readings) == 1
    finally:
        adapter.stop()


@pytest.mark.parametrize("missing", ["unknown", "unavailable", None])
async def test_outage_and_return_require_two_reports(hass, freezer, missing):
    readings = []
    adapter = HourlyImportSource(hass, ENTITY, readings.append)
    adapter.start()
    try:
        await report(hass, freezer, 1, "100")
        await report(hass, freezer, 2, "101")
        if missing is None:
            hass.states.async_remove(ENTITY)
            await hass.async_block_till_done()
        else:
            await report(hass, freezer, 3, missing)
        assert adapter.status == "unavailable"
        await report(hass, freezer, 4, "900")
        assert len(readings) == 1
        await report(hass, freezer, 5, "102")
        assert [r.meter_kwh for r in readings] == [Decimal(101), Decimal(102)]
    finally:
        adapter.stop()


@pytest.mark.parametrize(
    ("value", "attrs", "status"),
    [
        ("abc", {}, "invalid_report"),
        ("NaN", {}, "invalid_report"),
        ("Infinity", {}, "invalid_report"),
        ("-1", {}, "invalid_report"),
        ("0", {"unit_of_measurement": "W"}, "unsupported_unit"),
        ("0", {"unit_of_measurement": None}, "unsupported_unit"),
        ("0", {"restored": True}, "waiting_for_reports"),
    ],
)
async def test_invalid_source_report_is_never_zero_filled(
    hass, freezer, value, attrs, status
):
    readings = []
    adapter = HourlyImportSource(hass, ENTITY, readings.append)
    adapter.start()
    try:
        await report(hass, freezer, 1, value, attrs=attrs)
        assert adapter.status == status
        assert not readings
        await report(hass, freezer, 2)
        assert not readings
        await report(hass, freezer, 3)
        if status in ("unsupported_unit", "waiting_for_reports"):
            # Clearing incompatible/restored metadata is not a new meter report.
            assert not readings
            await report(hass, freezer, 4)
        assert len(readings) == 1
    finally:
        adapter.stop()


@pytest.mark.parametrize(
    ("stamp", "status"),
    [
        (None, "invalid_report"),
        ("not a date", "invalid_report"),
        ("2026-12-03T10:00:01", "invalid_report"),
        ("2026-12-03T10:01:00+00:00", "future_report"),
        ("2026-12-03T09:00:00+00:00", "stale"),
        ("2026-12-03T10:00:00+00:00", "waiting_for_reports"),
    ],
)
async def test_declared_report_time_has_no_receipt_time_fallback(
    hass, freezer, stamp, status
):
    readings = []
    adapter = HourlyImportSource(
        hass, ENTITY, readings.append, timestamp_attribute="sample_at"
    )
    adapter.start()
    try:
        await report(hass, freezer, 1, attrs={"sample_at": stamp})
        assert adapter.status == status
        assert not readings
    finally:
        adapter.stop()


@pytest.mark.parametrize("delivery", ["old", "future"])
async def test_delayed_or_future_ha_delivery_is_rejected(hass, freezer, delivery):
    readings = []
    adapter = HourlyImportSource(hass, ENTITY, readings.append)
    adapter.start()
    try:
        await report(hass, freezer, 1)
        await report(hass, freezer, 2)
        freezer.move_to(START + timedelta(seconds=80))
        at = START + timedelta(seconds=3 if delivery == "old" else 81)
        hass.bus.async_fire(
            EVENT_STATE_REPORTED,
            {
                "entity_id": ENTITY,
                "new_state": hass.states.get(ENTITY),
                "last_reported": at,
                "old_last_reported": START + timedelta(seconds=2),
            },
        )
        await hass.async_block_till_done()
        assert adapter.status == ("stale" if delivery == "old" else "future_report")
        assert len(readings) == 1
    finally:
        adapter.stop()


async def test_aware_source_timestamp_normalizes_offset_without_changing_provenance(
    hass, freezer
):
    from datetime import timezone

    readings = []
    adapter = HourlyImportSource(
        hass, ENTITY, readings.append, timestamp_attribute="sample_at"
    )
    adapter.start()
    try:
        for seconds in (1, 2):
            at = (START + timedelta(seconds=seconds)).astimezone(
                timezone(timedelta(hours=2))
            )
            await report(hass, freezer, seconds, attrs={"sample_at": at})
        assert len(readings) == 1
        assert readings[0].at == START + timedelta(seconds=2)
        assert adapter.timestamp_provenance == "source_attribute"
    finally:
        adapter.stop()


async def test_sixty_second_gap_rearms_even_before_watchdog_runs(hass, freezer):
    readings = []
    adapter = HourlyImportSource(hass, ENTITY, readings.append)
    adapter.start()
    try:
        await report(hass, freezer, 1)
        await report(hass, freezer, 62)
        assert not readings
        await report(hass, freezer, 63)
        assert len(readings) == 1
    finally:
        adapter.stop()


async def test_equivalent_units_and_meter_epoch_are_preserved(hass, freezer):
    readings = []
    adapter = HourlyImportSource(hass, ENTITY, readings.append, meter_epoch=2)
    adapter.start()
    try:
        await report(hass, freezer, 1, "1000", attrs={"unit_of_measurement": "Wh"})
        await report(hass, freezer, 2, "1")
        assert readings[0].meter_kwh == 1
        assert readings[0].meter_epoch == 2
    finally:
        adapter.stop()


async def test_registry_replacement_under_same_entity_id_requires_rearming(
    hass, freezer
):
    registry = er.async_get(hass)
    first = registry.async_get_or_create(
        "sensor", "test", "old", suggested_object_id="lifetime_import"
    )
    readings = []
    adapter = HourlyImportSource(hass, ENTITY, readings.append)
    adapter.start()
    try:
        await report(hass, freezer, 1, "100")
        await report(hass, freezer, 2, "101")
        registry.async_remove(first.entity_id)
        hass.states.async_remove(ENTITY)
        await hass.async_block_till_done()
        second = registry.async_get_or_create(
            "sensor", "test", "new", suggested_object_id="lifetime_import"
        )
        assert second.entity_id == ENTITY
        await report(hass, freezer, 3, "1000")
        assert len(readings) == 1
        await report(hass, freezer, 4, "1001")
        assert len(readings) == 2
        assert readings[0].source != readings[1].source
        assert readings[1].source.endswith(second.id)
    finally:
        adapter.stop()


async def test_stop_restart_and_shutdown_cleanup(hass, freezer, caplog):
    readings = []
    adapter = HourlyImportSource(hass, ENTITY, readings.append)
    adapter.start()
    adapter.start()
    await report(hass, freezer, 1)
    await report(hass, freezer, 2)
    assert len(readings) == 1
    freezer.move_to(START + timedelta(seconds=3))
    adapter.stop()
    adapter.stop()
    hass.states.async_set(ENTITY, "1", {"unit_of_measurement": "kWh"})
    await hass.async_block_till_done()
    assert len(readings) == 1
    await tick(hass, freezer, 100)
    assert adapter.status == "stopped"
    adapter.start()
    assert len(readings) == 1
    await report(hass, freezer, 101)
    assert len(readings) == 1
    await report(hass, freezer, 102)
    assert len(readings) == 2
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done()
    await report(hass, freezer, 103)
    assert len(readings) == 2
    assert adapter.status == "stopped"
    assert "Unable to remove unknown job listener" not in caplog.text


async def test_restored_calculator_uses_current_report_not_cached_replay(hass, freezer):
    calculator = HourlyImportCalculator(started_at=START - timedelta(hours=2))

    calculator.observe(ImportReading(ENTITY, START - timedelta(hours=1), Decimal(100)))
    # Keep a known hour boundary at 10:00 for the pending hour.
    calculator.observe(ImportReading(ENTITY, START, Decimal(102)))
    saved = json.loads(json.dumps(calculator.as_dict()))
    calculator = HourlyImportCalculator.from_dict(saved, started_at=START)
    blocks = []

    def consume(reading):
        if block := calculator.observe(reading):
            blocks.append(block)

    adapter = HourlyImportSource(hass, ENTITY, consume)
    adapter.start()
    try:
        await report(hass, freezer, 1, "900")
        await report(hass, freezer, 2, "102")
        # A long internal silence still retains energy if the end boundary is known.
        # Re-arm shortly before that boundary, discarding the ambiguous first report.
        await tick(hass, freezer, 3500)
        await report(hass, freezer, 3599, "105")
        await report(hass, freezer, 3600, "105")
        assert len(blocks) == 1
        assert blocks[0].imported_kwh == 3
    finally:
        adapter.stop()


@pytest.mark.parametrize(
    "kwargs",
    [
        {"entity_id": "invalid"},
        {"entity_id": "switch.meter"},
        {"entity_id": None},
        {"meter_epoch": -1},
        {"meter_epoch": True},
        {"timestamp_attribute": ""},
        {"timestamp_attribute": 123},
    ],
)
def test_invalid_binding_rejected(hass, kwargs):
    with pytest.raises(ValueError):
        HourlyImportSource(
            hass, **{"entity_id": ENTITY, **kwargs}, on_reading=lambda _: None
        )
