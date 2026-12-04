"""Characterize forecast-result composition before the #476 extraction."""

from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.electricity_pro.coordinator import ElectricityProCoordinator
from custom_components.electricity_pro.forecast import ForecastInterval
from custom_components.electricity_pro.forecast_results import ForecastResults

_START = datetime(2026, 11, 30, 22, tzinfo=UTC)
_HOUR = timedelta(hours=1)


def test_forecast_results_start_empty_and_cannot_be_mutated():
    """An unloaded/restarted owner has no retained windows or mutable fields."""
    result = ForecastResults()
    assert result.cheapest_1h_window is None
    assert result.cheapest_2h_window is None
    assert result.cheapest_3h_window is None
    assert result.next_inexpensive_1h_window is None
    assert result.price_direction is None
    assert result.prices_are_comparable is False
    assert result.adaptive_prices == ()
    with pytest.raises(FrozenInstanceError):
        result.prices_are_comparable = True


async def _subject(hass, freezer, *, now=_START, settings=None):
    """Use declared live inputs and raw quarter-hour forecasts across midnight."""
    freezer.move_to(now)
    await hass.config.async_set_time_zone("Europe/Stockholm")
    hass.states.async_set("sensor.power", "1000", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.price", "1", {"unit_of_measurement": "SEK/kWh"})
    entry = MockConfigEntry(
        domain="electricity_pro",
        data={
            "power_entity": "sensor.power",
            "price_entity": "sensor.price",
            "pricing_strategy": "market_price_plus_tariff",
            "price_included_components": ["market_energy"],
            "price_vat_treatment": "excluded",
            "price_vat_rate": 25,
            "price_completeness": "partial",
            "grid_fee_per_kwh": 0.2,
            "energy_tax_per_kwh": 0.1,
            "supplier_markup_per_kwh": 0.1,
            "good_price_threshold": 0,
            **(settings or {}),
        },
    )
    entry.add_to_hass(hass)
    subject = ElectricityProCoordinator(hass, entry)
    intervals = [
        ForecastInterval(
            start=now + timedelta(minutes=15 * index),
            end=now + timedelta(minutes=15 * (index + 1)),
            market_price=Decimal(price),
            currency="SEK",
            area="SE3",
        )
        for index, price in enumerate(["1"] * 4 + ["-0.5"] * 4 + ["0"] * 4)
    ]
    subject.forecast_intervals[:] = intervals
    return subject, intervals


async def test_forecast_results_preserve_exact_prices_vat_and_publication_boundaries(
    hass, freezer
):
    """Record all result families, signed/zero prices and raw-cache immutability."""
    subject, raw = await _subject(hass, freezer)
    publication = subject.forecast_intervals
    with (
        patch.object(subject, "async_set_updated_data") as publish,
        patch.object(subject._store, "async_delay_save") as save,
    ):
        subject._recalculate_forecast_insights()
    publish.assert_not_called()
    save.assert_not_called()

    for hours, start, price in (
        (1, _START + _HOUR, Decimal("-0.225")),
        (2, _START + _HOUR, Decimal("0.0875")),
        (3, _START, Decimal("0.6083333333333333333333333333")),
    ):
        result = getattr(subject, f"cheapest_{hours}h_window")
        assert result.start == start
        assert result.end == start + hours * _HOUR
        assert result.duration_minutes == hours * 60
        assert result.interval_count == hours * 4
        assert result.average_scheduling_price == price
        assert result.pricing_metadata.scope.vat.value == "included"

    next_window = subject.next_inexpensive_1h_window
    assert next_window.start == _START + _HOUR
    assert next_window.threshold == Decimal(0)
    assert next_window.average_scheduling_price == Decimal("-0.225")
    direction = subject.price_direction
    assert direction.direction == "falling"
    assert direction.current_scheduling_price == Decimal("1.65")
    assert direction.next_scheduling_price == Decimal("-0.225")
    assert subject.forecast_prices_are_comparable is True
    assert [price.effective_price for price in subject.adaptive_forecast_prices] == (
        [Decimal("1.65")] * 4 + [Decimal("-0.225")] * 4 + [Decimal("0.40")] * 4
    )
    assert subject.forecast_intervals is publication
    assert subject.forecast_intervals == raw
    assert all(interval.pricing_metadata.vat_rate is None for interval in raw)


@pytest.mark.parametrize("reason", ["empty", "expired", "unknown_vat"])
async def test_forecast_results_clear_expired_or_unusable_windows(
    hass, freezer, reason
):
    """No old selected window or direction survives recalculation without coverage."""
    subject, _ = await _subject(hass, freezer)
    subject._recalculate_forecast_insights()
    assert subject.cheapest_1h_window is not None
    if reason == "empty":
        subject.forecast_intervals.clear()
    elif reason == "expired":
        freezer.move_to(_START + timedelta(days=1))
    else:
        hass.config_entries.async_update_entry(
            subject._entry, options={"price_vat_rate": None}
        )
    subject._recalculate_forecast_insights()
    assert subject.cheapest_1h_window is None
    assert subject.cheapest_2h_window is None
    assert subject.cheapest_3h_window is None
    assert subject.next_inexpensive_1h_window is None
    assert subject.price_direction is None


async def test_forecast_results_do_not_bridge_a_missing_quarter_hour(hass, freezer):
    """Keep the later complete hour while rejecting windows across a price gap."""
    subject, _ = await _subject(hass, freezer)
    del subject.forecast_intervals[5]
    subject._recalculate_forecast_insights()
    assert subject.cheapest_1h_window.start == _START + timedelta(minutes=90)
    assert subject.cheapest_1h_window.average_scheduling_price == Decimal("0.0875")
    assert subject.cheapest_2h_window is None
    assert subject.cheapest_3h_window is None
    assert subject.next_inexpensive_1h_window is None
    assert subject.price_direction is None


async def test_recalculation_replaces_results_without_changing_previous_snapshot(
    hass, freezer
):
    """Later recalculation must leave previously returned results intact."""
    subject, _ = await _subject(hass, freezer)
    subject._recalculate_forecast_insights()
    previous = subject._forecast_results
    freezer.move_to(_START + timedelta(days=1))
    subject._recalculate_forecast_insights()
    assert subject._forecast_results is not previous
    assert subject.cheapest_1h_window is None
    assert previous.cheapest_1h_window.start == _START + _HOUR
    assert previous.price_direction.direction == "falling"
    assert previous.adaptive_prices[4].effective_price == Decimal("-0.225")


@pytest.mark.parametrize(
    "settings", [{"good_price_threshold": None}, {"price_entity": None}]
)
async def test_forecast_results_retain_windows_without_comparable_live_threshold(
    hass, freezer, settings
):
    """Standalone planning survives absent thresholds or incompatible live inputs."""
    subject, _ = await _subject(hass, freezer, settings=settings)
    subject._recalculate_forecast_insights()
    assert subject.cheapest_1h_window.average_scheduling_price == Decimal("-0.225")
    assert subject.price_direction.direction == "falling"
    assert subject.next_inexpensive_1h_window is None
    if "price_entity" in settings:
        assert subject.forecast_prices_are_comparable is False
        assert subject.adaptive_forecast_prices == ()
    else:
        assert subject.forecast_prices_are_comparable is True
        assert len(subject.adaptive_forecast_prices) == 12


@pytest.mark.parametrize(
    "start",
    [
        datetime(2026, 3, 29, 0, tzinfo=UTC),
        datetime(2026, 10, 25, 0, tzinfo=UTC),
    ],
)
async def test_forecast_results_keep_elapsed_durations_across_both_dst_changes(
    hass, freezer, start
):
    """Local skipped/repeated hours must retain real three-hour coverage."""
    subject, _ = await _subject(hass, freezer, now=start)
    subject._recalculate_forecast_insights()
    result = subject.cheapest_3h_window
    assert result.start == start
    assert result.end == start + 3 * _HOUR
    assert result.interval_count == 12
    assert result.average_scheduling_price == Decimal("0.6083333333333333333333333333")


async def test_imported_rates_match_live_price_and_never_plan_past_expiry(
    hass, freezer
):
    from dataclasses import replace
    from tests.test_grid_prices import local, tariff

    source = tariff(end=local(16).date())
    now = local(15, 22)
    subject, raw = await _subject(hass, freezer, now=now)
    subject._provider.grid_prices = subject.grid_prices.change(
        now, source, Decimal(310)
    )
    subject._recalculate_forecast_insights()
    assert subject._provider.read().context.grid_fee_per_kwh == Decimal(".23")
    assert subject.cheapest_1h_window.start == now + _HOUR
    assert subject.cheapest_1h_window.average_scheduling_price == Decimal(".155")
    assert subject.cheapest_2h_window.end == local(16)
    assert subject.cheapest_3h_window is None
    assert len(subject.adaptive_forecast_prices) == 8
    assert subject.price_direction.next_scheduling_price == Decimal(".155")
    assert subject.forecast_intervals == raw
    subject.forecast_intervals[:] = [replace(i, currency="EUR") for i in raw]
    subject._recalculate_forecast_insights()
    assert subject.cheapest_1h_window is None
    assert subject.adaptive_forecast_prices == ()
    subject.forecast_intervals[:] = raw
    freezer.move_to(local(16))
    subject._recalculate_forecast_insights()
    assert subject.cheapest_1h_window is None
    assert subject.price_direction is None


async def test_manual_high_low_schedule_is_dormant_until_explicit_return(hass, freezer):
    from tests.test_grid_prices import local, tariff

    now = local(15, 12)
    subject, _ = await _subject(
        hass,
        freezer,
        now=now,
        settings={
            "grid_fee_high_per_kwh": 0.9,
            "grid_fee_high_start": "06:00",
            "grid_fee_high_end": "22:00",
            "grid_fee_high_season_start": "01-01",
            "grid_fee_high_season_end": "12-31",
        },
    )
    assert subject._provider.grid_fee_at(now) == Decimal(".9")
    subject._provider.grid_prices = subject.grid_prices.change(
        now, tariff(), Decimal(310)
    )
    assert subject._provider.grid_fee_at(now) == Decimal(".23")
    assert subject._provider.grid_fee_at(now + timedelta(hours=12)) == Decimal(".23")
    assert subject._provider.grid_fee_change_times(now, now + timedelta(hours=12)) == ()
    subject._provider.grid_prices = subject.grid_prices.change(
        now + timedelta(minutes=1), None, Decimal(310)
    )
    assert subject._provider.grid_fee_at(now + timedelta(minutes=2)) == Decimal(".9")
    assert subject._provider.grid_fee_at(now + timedelta(hours=12)) == Decimal(".2")
