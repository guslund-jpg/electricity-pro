"""Characterize flow ownership through the unchanged coordinator boundary."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
import json
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.electricity_pro.const import DOMAIN
from custom_components.electricity_pro.coordinator import ElectricityProCoordinator
from custom_components.electricity_pro.energy_flows import FlowCounter
from custom_components.electricity_pro.flow_sources import CHANNELS


def entry(**overrides):
    return MockConfigEntry(
        domain=DOMAIN,
        data={
            "power_entity": "sensor.net",
            **{f"{c}_energy_entity": f"sensor.{c}" for c in CHANNELS},
            **overrides,
        },
    )


def report(hass, coordinator, **values):
    for channel, value in values.items():
        hass.states.async_set(
            f"sensor.{channel}", str(value), {"unit_of_measurement": "kWh"}
        )
    return coordinator._read_flows(dt_util.now())


def checkpoint(channel, *, timezone="UTC", source=None):
    """Literal pre-extraction schema; do not generate it with the serializer."""
    return {
        "scope": {
            "source": source or f"sensor.{channel}",
            "channel": channel,
            "counter_kind": "lifetime",
            "boundary": "site_ac",
            "timezone": timezone,
            "revision": 1,
        },
        "counter": {
            "day": "2026-11-30",
            "month": "2026-11",
            "high_water": "102.125",
            "today": "2.125",
            "this_month": "2.125",
            "started": "2026-11-30T12:00:00+00:00",
            "pending_boundary": False,
            "generation": 0,
        },
    }


async def test_exact_checkpoint_roundtrip_and_transient_attributes(hass, freezer):
    await hass.config.async_set_time_zone("UTC")
    freezer.move_to("2026-11-30T12:00:00+00:00")
    coordinator = ElectricityProCoordinator(hass, entry())
    report(hass, coordinator, **dict.fromkeys(CHANNELS, "100"))
    report(hass, coordinator, **dict.fromkeys(CHANNELS, "102.125"))
    expected = {c: checkpoint(c) for c in CHANNELS}
    saved = json.loads(json.dumps(coordinator._statistics_data()))
    assert saved["directional_flows"] == expected
    assert coordinator.flow_values["production_today"] == (
        Decimal("2.125"),
        {
            "source_entity": "sensor.production",
            "channel": "production",
            "boundary": "site_ac",
            "origin": "derived",
            "timestamp_provenance": "ha_receipt",
            "original_unit": "kWh",
            "reason": "partial",
            "counter_kind": "lifetime",
            "coverage": "partial",
            "tracking_started_at": "2026-11-30T12:00:00+00:00",
            "meter_generation": 0,
            "period": "2026-11-30",
        },
    )
    restored = ElectricityProCoordinator(hass, entry())
    with patch.object(restored._store, "async_load", return_value=saved):
        await restored._async_restore_statistics()
    assert restored.flow_values == {}
    assert restored.flow_compatibility == {"status": "disabled"}
    assert restored._statistics_data()["directional_flows"] == expected
    restored._read_flows(dt_util.now())
    for c in CHANNELS:
        assert restored.flow_values[f"{c}_today"][0] == Decimal("2.125")
    assert not restored._read_flows(dt_util.now())


@pytest.mark.parametrize("changed_channel", CHANNELS)
async def test_source_change_only_discards_its_counter(hass, freezer, changed_channel):
    await hass.config.async_set_time_zone("UTC")
    freezer.move_to("2026-11-30T12:00:00+00:00")
    saved = {"directional_flows": {c: checkpoint(c) for c in CHANNELS}}
    coordinator = ElectricityProCoordinator(
        hass, entry(**{f"{changed_channel}_energy_entity": "sensor.replacement"})
    )
    with patch.object(coordinator._store, "async_load", return_value=saved):
        await coordinator._async_restore_statistics()
    actual = coordinator._statistics_data()["directional_flows"]
    for c in CHANNELS:
        if c != changed_channel:
            assert actual[c] == checkpoint(c)
    assert actual[changed_channel]["scope"]["source"] == "sensor.replacement"
    assert actual[changed_channel]["counter"]["high_water"] is None
    hass.states.async_set("sensor.replacement", "900", {"unit_of_measurement": "kWh"})
    coordinator._read_flows(dt_util.now())
    assert coordinator.flow_values[f"{changed_channel}_today"][0] == 0


@pytest.mark.parametrize("broken", [None, {}, {"high_water": "NaN"}])
async def test_invalid_channel_does_not_discard_healthy_channels(hass, broken):
    await hass.config.async_set_time_zone("UTC")
    saved = {c: checkpoint(c) for c in CHANNELS}
    saved["production"]["counter"] = broken
    coordinator = ElectricityProCoordinator(hass, entry())
    with patch.object(
        coordinator._store, "async_load", return_value={"directional_flows": saved}
    ):
        await coordinator._async_restore_statistics()
    actual = coordinator._statistics_data()["directional_flows"]
    assert actual["production"]["counter"]["high_water"] is None
    assert actual["grid_export"] == checkpoint("grid_export")
    assert actual["household"] == checkpoint("household")


@pytest.mark.parametrize(
    "field,value",
    [
        ("channel", "other"),
        ("counter_kind", "daily"),
        ("boundary", "other"),
        ("timezone", "Europe/Stockholm"),
        ("revision", 2),
    ],
)
async def test_scope_mismatch_does_not_restore_an_unrelated_baseline(
    hass, field, value
):
    await hass.config.async_set_time_zone("UTC")
    saved = {c: checkpoint(c) for c in CHANNELS}
    saved["production"]["scope"][field] = value
    coordinator = ElectricityProCoordinator(hass, entry())
    with patch.object(
        coordinator._store, "async_load", return_value={"directional_flows": saved}
    ):
        await coordinator._async_restore_statistics()
    actual = coordinator._statistics_data()["directional_flows"]
    assert actual["production"]["counter"]["high_water"] is None
    assert actual["grid_export"] == checkpoint("grid_export")
    assert actual["household"] == checkpoint("household")


async def test_import_monthly_reset_preserves_flows_and_latest_checkpoint(
    hass, freezer
):
    await hass.config.async_set_time_zone("UTC")
    freezer.move_to("2026-11-30T12:00:00+00:00")
    coordinator = ElectricityProCoordinator(hass, entry(energy_entity="sensor.import"))
    hass.states.async_set("sensor.import", "10", {"unit_of_measurement": "kWh"})
    report(hass, coordinator, **dict.fromkeys(CHANNELS, "100"))
    report(hass, coordinator, **dict.fromkeys(CHANNELS, "102.125"))
    before = coordinator._statistics_data()["directional_flows"]
    with patch.object(coordinator._store, "async_save") as save:
        await coordinator.async_reset_monthly_energy()
    assert coordinator._statistics_data()["directional_flows"] == before
    assert save.call_args.args[0]["directional_flows"] == before
    report(hass, coordinator, **dict.fromkeys(CHANNELS, "103.125"))
    saved = coordinator._statistics_data()["directional_flows"]
    for channel in CHANNELS:
        assert saved[channel]["counter"]["today"] == "3.125"


@pytest.mark.parametrize(
    "day", ["2026-11-19", "2026-11-30", "2026-03-28", "2026-10-24"]
)
async def test_restart_across_local_boundary_keeps_only_observed_increments(
    hass, freezer, day
):
    await hass.config.async_set_time_zone("Europe/Stockholm")
    start = datetime.fromisoformat(day).replace(
        hour=23, minute=59, tzinfo=ZoneInfo("Europe/Stockholm")
    )
    freezer.move_to(start)
    coordinator = ElectricityProCoordinator(hass, entry())
    report(hass, coordinator, **dict.fromkeys(CHANNELS, "100"))
    report(hass, coordinator, **dict.fromkeys(CHANNELS, "102"))
    saved = json.loads(json.dumps(coordinator._statistics_data()))
    freezer.move_to(start + timedelta(minutes=2))
    restored = ElectricityProCoordinator(hass, entry())
    with patch.object(restored._store, "async_load", return_value=saved):
        await restored._async_restore_statistics()
    restored._read_flows(dt_util.now())
    for c in CHANNELS:
        assert restored.flow_values[f"{c}_today"][0] is None
        assert restored.flow_values[f"{c}_today"][1]["reason"] == "previous_day_reading"
    report(hass, restored, **dict.fromkeys(CHANNELS, "105"))
    for c in CHANNELS:
        assert restored.flow_values[f"{c}_today"][0] == 0
    report(hass, restored, **dict.fromkeys(CHANNELS, "106"))
    for c in CHANNELS:
        assert restored.flow_values[f"{c}_today"][0] == 1
        assert restored.flow_values[f"{c}_this_month"][0] == (
            1 if day == "2026-11-30" else 3
        )
    # Closing export publications may still need a save acknowledgement.
    # Repeated reads must not change the directional energy checkpoint.
    before = restored._statistics_data()["directional_flows"]
    restored._read_flows(dt_util.now())
    assert restored._statistics_data()["directional_flows"] == before


async def test_read_counter_export_and_publication_order(hass, freezer):
    await hass.config.async_set_time_zone("UTC")
    freezer.move_to("2026-11-30T12:00:00+00:00")
    coordinator = ElectricityProCoordinator(hass, entry())
    report(hass, coordinator, **dict.fromkeys(CHANNELS, "100"))
    events = []
    read = coordinator._provider.flow_sources.read
    update = FlowCounter.update
    observe = coordinator._export_tracker.observe
    advance = coordinator._export_tracker.advance
    history = coordinator._export_tracker.update_history

    def read_source(channel, quantity, now):
        events.append(("read", channel, quantity))
        return read(channel, quantity, now)

    def update_counter(counter, meter, now):
        events.append(("counter", meter))
        return update(counter, meter, now)

    def observe_export(reading, counter, now, periods, *, accepted):
        events.append(("export", counter.last_increment, accepted))
        assert coordinator.flow_values["grid_export_today"][0] == 0
        return observe(reading, counter, now, periods, accepted=accepted)

    def advance_export(now):
        events.append("advance")
        return advance(now)

    def update_history(**kwargs):
        events.append("history")
        assert coordinator.flow_values["grid_export_today"][0] == 2
        return history(**kwargs)

    with (
        patch.object(coordinator._provider.flow_sources, "read", read_source),
        patch.object(FlowCounter, "update", update_counter),
        patch.object(coordinator._export_tracker, "observe", observe_export),
        patch.object(coordinator._export_tracker, "advance", advance_export),
        patch.object(coordinator._export_tracker, "update_history", update_history),
    ):
        report(hass, coordinator, **dict.fromkeys(CHANNELS, "102"))
    assert events == [
        "advance",
        ("read", "production", "power"),
        ("read", "production", "energy"),
        ("counter", Decimal(102)),
        ("read", "grid_export", "power"),
        ("read", "grid_export", "energy"),
        ("counter", Decimal(102)),
        ("export", Decimal(2), True),
        ("read", "household", "power"),
        ("read", "household", "energy"),
        ("counter", Decimal(102)),
        "history",
    ]


@pytest.mark.parametrize(
    "start", ["2026-03-29T01:55:00+01:00", "2026-10-25T02:55:00+02:00"]
)
async def test_dst_shift_and_restart_do_not_reset_daily_counters(hass, freezer, start):
    await hass.config.async_set_time_zone("Europe/Stockholm")
    first = datetime.fromisoformat(start)
    freezer.move_to(first)
    coordinator = ElectricityProCoordinator(hass, entry())
    report(hass, coordinator, **dict.fromkeys(CHANNELS, "100"))
    saved = json.loads(json.dumps(coordinator._statistics_data()))
    freezer.move_to(first.astimezone(UTC) + timedelta(minutes=10))
    restored = ElectricityProCoordinator(hass, entry())
    with patch.object(restored._store, "async_load", return_value=saved):
        await restored._async_restore_statistics()
    report(hass, restored, **dict.fromkeys(CHANNELS, "102"))
    for channel in CHANNELS:
        assert restored.flow_values[f"{channel}_today"][0] == 2
        assert restored.flow_values[f"{channel}_this_month"][0] == 2
        assert (
            restored.flow_values[f"{channel}_today"][1]["period"]
            == first.date().isoformat()
        )
