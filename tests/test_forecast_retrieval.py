"""Market-clock scheduling, publication retries and non-destructive caching."""

import asyncio
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
import logging
from unittest.mock import AsyncMock, Mock, patch
from zoneinfo import ZoneInfo

import aiohttp
import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.electricity_pro.const import DOMAIN
from custom_components.electricity_pro.coordinator import ElectricityProCoordinator
from custom_components.electricity_pro.forecast import ForecastInterval
from custom_components.electricity_pro.nordpool import (
    NORDPOOL_TIME_ZONE,
    forecast_delivery_dates,
)

MARKET = ZoneInfo(NORDPOOL_TIME_ZONE)
RETRIEVE = "custom_components.electricity_pro.coordinator.async_get_nordpool_forecast_intervals_for_date"
LOGGER = "custom_components.electricity_pro.coordinator"


@pytest.fixture
def manual_coordinator_timers():
    """Manual-tick tests own the clock; do not also run periodic callbacks."""
    with patch(
        "custom_components.electricity_pro.coordinator.async_track_time_interval",
        return_value=Mock(),
    ) as timers:
        yield timers


def market_day(day):
    """Real UTC boundaries for a 23-, 24- or 25-hour market delivery day."""
    start = datetime.combine(day, time(), MARKET).astimezone(UTC)
    end = datetime.combine(day + timedelta(days=1), time(), MARKET).astimezone(UTC)
    return [
        ForecastInterval(
            start=start + timedelta(hours=offset),
            end=start + timedelta(hours=offset + 1),
            market_price=Decimal("0.5"),
            currency="SEK",
            area="SE3",
        )
        for offset in range(int((end - start).total_seconds() // 3600))
    ]


def coordinator(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            "power_entity": "sensor.power",
            "forecast_nordpool_config_entry": "nordpool-id",
        },
    )
    entry.add_to_hass(hass)
    return ElectricityProCoordinator(hass, entry)


@pytest.mark.parametrize("zone", ["UTC", "Europe/Stockholm", "Europe/Helsinki"])
@pytest.mark.parametrize(
    "day", [date(2026, 1, 15), date(2026, 7, 15), date(2026, 3, 29), date(2026, 10, 25)]
)
async def test_startup_and_tick_share_market_gate(
    hass, freezer, zone, day, manual_coordinator_timers
):
    await hass.config.async_set_time_zone(zone)
    before = datetime.combine(day, time(12, 59), MARKET)
    freezer.move_to(before)
    fetch = AsyncMock(side_effect=lambda *args, **kw: market_day(kw["target_date"]))
    expected = ([day - timedelta(days=1)] if zone == "Europe/Helsinki" else []) + [day]
    with patch(RETRIEVE, fetch):
        first = coordinator(hass)
        await first.async_start()
        assert [
            call.kwargs["target_date"] for call in fetch.await_args_list
        ] == expected
        fetch.reset_mock()
        at_gate = datetime.combine(day, time(13), MARKET)
        freezer.move_to(at_gate)
        await first._async_forecast_tick(at_gate.astimezone(UTC))
        assert [call.kwargs["target_date"] for call in fetch.await_args_list] == [
            day + timedelta(days=1)
        ]
        fetch.reset_mock()
        restarted = coordinator(hass)
        await restarted.async_start()
        assert [call.kwargs["target_date"] for call in fetch.await_args_list] == [
            *expected,
            day + timedelta(days=1),
        ]
        assert first.forecast_intervals == restarted.forecast_intervals


@pytest.mark.parametrize(
    ("zone", "stamp", "expected"),
    [
        ("UTC", "2026-07-14T22:15:00+00:00", [date(2026, 7, 14), date(2026, 7, 15)]),
        (
            "Europe/Helsinki",
            "2026-07-14T21:15:00+00:00",
            [date(2026, 7, 14), date(2026, 7, 15)],
        ),
        ("Europe/Stockholm", "2026-07-14T22:15:00+00:00", [date(2026, 7, 15)]),
    ],
)
def test_delivery_date_is_not_the_installation_date(zone, stamp, expected):
    assert (
        list(
            forecast_delivery_dates(
                datetime.fromisoformat(stamp),
                local_timezone=ZoneInfo(zone),
                market_timezone=MARKET,
            )
        )
        == expected
    )


@pytest.mark.parametrize(
    ("day", "hours"), [(date(2026, 3, 29), 23), (date(2026, 10, 25), 25)]
)
async def test_dst_delivery_days_retain_actual_utc_intervals(hass, freezer, day, hours):
    await hass.config.async_set_time_zone("Europe/Stockholm")
    freezer.move_to(datetime.combine(day, time(8), MARKET))
    prices = market_day(day)
    assert len(prices) == hours
    with patch(RETRIEVE, AsyncMock(return_value=prices)):
        subject = coordinator(hass)
        await subject.async_start()
    assert subject.forecast_intervals == prices


async def test_late_publication_retries_quietly_then_stops_on_success(
    hass, freezer, caplog, manual_coordinator_timers
):
    await hass.config.async_set_time_zone("UTC")
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    day = date(2026, 7, 15)
    tomorrow = day + timedelta(days=1)
    fetch = AsyncMock(
        side_effect=lambda *args, **kw: (
            market_day(day) if kw["target_date"] == day else []
        )
    )
    freezer.move_to("2026-07-15T11:00:00+00:00")
    with patch(RETRIEVE, fetch):
        subject = coordinator(hass)
        await subject.async_start()

        async def tick(stamp):
            instant = datetime.fromisoformat(stamp)
            freezer.move_to(instant)
            await hass.async_block_till_done()
            await subject._async_forecast_tick(instant)

        for stamp in ("2026-07-15T11:15:00+00:00", "2026-07-15T18:00:00+00:00"):
            await tick(stamp)
        assert [call.kwargs["target_date"] for call in fetch.await_args_list] == [
            day,
            tomorrow,
            tomorrow,
            tomorrow,
        ]
        assert subject.forecast_intervals == market_day(day)
        assert not [
            r
            for r in caplog.records
            if r.name == LOGGER and r.levelno >= logging.WARNING
        ]
        assert "future delivery date" in caplog.text
        fetch.side_effect = None
        fetch.return_value = market_day(tomorrow)
        await tick("2026-07-15T18:15:00+00:00")
        fetch.reset_mock()
        await tick("2026-07-15T18:30:00+00:00")
        fetch.assert_not_awaited()
        # Market midnight in UTC still needs the previous date for the local day.
        await tick("2026-07-15T22:15:00+00:00")
        assert subject.forecast_intervals == market_day(day) + market_day(tomorrow)
        await tick("2026-07-16T00:15:00+00:00")
        assert subject.forecast_intervals == market_day(tomorrow)


@pytest.mark.parametrize("lookup_ready", [True, False], ids=["ready", "pending"])
async def test_registered_forecast_timer_retries_then_uses_cached_success(
    hass, freezer, caplog, lookup_ready
):
    """Exercise the real HA timer without also invoking the callback manually."""
    await hass.config.async_set_time_zone("UTC")
    day = date(2026, 7, 15)
    tomorrow = day + timedelta(days=1)
    freezer.move_to("2026-07-15T11:00:00+00:00")
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    fetch = AsyncMock(
        side_effect=lambda *args, **kw: (
            market_day(day) if kw["target_date"] == day else []
        )
    )

    async def lookup_timezone(zone):
        assert zone == NORDPOOL_TIME_ZONE
        if lookup_ready:
            return MARKET
        result = asyncio.get_running_loop().create_future()
        hass.loop.call_soon(result.set_result, MARKET)
        return await result

    with (
        patch(RETRIEVE, fetch),
        patch(
            "custom_components.electricity_pro.coordinator.dt_util.async_get_time_zone",
            side_effect=lookup_timezone,
        ),
    ):
        subject = coordinator(hass)
        await subject.async_start()
        assert [c.kwargs["target_date"] for c in fetch.await_args_list] == [
            day,
            tomorrow,
        ]
        fetch.reset_mock()
        for minute in (15, 30):
            instant = datetime(2026, 7, 15, 11, minute, tzinfo=UTC)
            freezer.move_to(instant)
            async_fire_time_changed(hass, instant)
            # HA interval callbacks are background jobs; the timezone lookup
            # can still be pending when the ordinary task queue is empty.
            await hass.async_block_till_done(wait_background_tasks=True)
            assert [c.kwargs["target_date"] for c in fetch.await_args_list] == [
                tomorrow
            ]
            fetch.reset_mock()
        fetch.side_effect = None
        fetch.return_value = market_day(tomorrow)
        instant = datetime(2026, 7, 15, 11, 45, tzinfo=UTC)
        freezer.move_to(instant)
        async_fire_time_changed(hass, instant)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert [c.kwargs["target_date"] for c in fetch.await_args_list] == [tomorrow]
        assert subject.forecast_intervals == market_day(day) + market_day(tomorrow)
        fetch.reset_mock()
        instant += timedelta(minutes=15)
        freezer.move_to(instant)
        async_fire_time_changed(hass, instant)
        await hass.async_block_till_done(wait_background_tasks=True)
        fetch.assert_not_awaited()
        assert not [
            r
            for r in caplog.records
            if r.name == LOGGER and r.levelno >= logging.WARNING
        ]


async def test_empty_date_becomes_warning_when_delivery_day_arrives(
    hass, freezer, caplog
):
    await hass.config.async_set_time_zone("Europe/Stockholm")
    freezer.move_to("2026-07-15T21:45:00+00:00")
    with patch(RETRIEVE, AsyncMock(return_value=[])):
        subject = coordinator(hass)
        await subject._async_forecast_tick(datetime(2026, 7, 15, 21, 45, tzinfo=UTC))
        caplog.clear()
        await subject._async_forecast_tick(datetime(2026, 7, 15, 22, 0, tzinfo=UTC))
        await subject._async_forecast_tick(datetime(2026, 7, 15, 22, 15, tzinfo=UTC))
    warnings = [
        r for r in caplog.records if r.name == LOGGER and r.levelno == logging.WARNING
    ]
    assert len(warnings) == 1
    assert "2026-07-16" in warnings[0].message
    assert "no forecast intervals" in warnings[0].message


@pytest.mark.parametrize(
    "error",
    [
        HomeAssistantError("action unavailable"),
        TimeoutError("network timeout"),
        ValueError("malformed intervals"),
        ServiceValidationError(
            translation_domain="nordpool", translation_key="authentication_error"
        ),
        ServiceValidationError(
            translation_domain="nordpool", translation_key="connection_error"
        ),
    ],
)
async def test_real_failures_warn_without_erasing_valid_cache(hass, caplog, error):
    subject = coordinator(hass)
    day = date(2026, 7, 15)
    tomorrow = day + timedelta(days=1)
    prices = market_day(tomorrow)
    with patch(RETRIEVE, AsyncMock(return_value=prices)):
        assert await subject._async_refresh_forecast_intervals(
            tomorrow, market_today=day
        )
    published = subject.forecast_intervals
    caplog.clear()
    with patch(RETRIEVE, AsyncMock(side_effect=error)):
        for _ in range(2):
            assert not await subject._async_refresh_forecast_intervals(
                tomorrow, market_today=day
            )
    warnings = [
        r for r in caplog.records if r.name == LOGGER and r.levelno == logging.WARNING
    ]
    assert len(warnings) == 1
    assert "Unable to refresh" in warnings[0].message
    assert subject.forecast_intervals == prices
    assert subject.forecast_intervals is published
    with patch(RETRIEVE, AsyncMock(return_value=prices)):
        assert await subject._async_refresh_forecast_intervals(
            tomorrow, market_today=day
        )
    assert tomorrow not in subject._forecast_failures


async def test_missing_market_timezone_preserves_cache_and_can_recover(
    hass, freezer, caplog
):
    """A failed timezone lookup must not discard a valid cached delivery date."""
    await hass.config.async_set_time_zone("UTC")
    now = datetime(2026, 7, 15, 11, tzinfo=UTC)
    freezer.move_to(now)
    day, tomorrow = now.date(), now.date() + timedelta(days=1)
    subject = coordinator(hass)
    prices = market_day(day)
    with patch(RETRIEVE, AsyncMock(return_value=prices)):
        assert await subject._async_refresh_forecast_intervals(day, market_today=day)
    published = subject.forecast_intervals
    response = subject.market_price_forecast_response
    window = subject.cheapest_1h_window
    with (
        patch(
            "custom_components.electricity_pro.coordinator.dt_util.async_get_time_zone",
            AsyncMock(return_value=None),
        ),
        patch(RETRIEVE, AsyncMock()) as retrieve,
    ):
        await subject._async_forecast_tick(now)
        retrieve.assert_not_awaited()
    assert subject.forecast_intervals is published
    assert subject.market_price_forecast_response == response
    assert subject.cheapest_1h_window is window
    errors = [
        r for r in caplog.records if r.name == LOGGER and r.levelno == logging.ERROR
    ]
    assert len(errors) == 1
    assert (
        f"Unable to load Nord Pool market timezone {NORDPOOL_TIME_ZONE}"
        in errors[0].message
    )

    with patch(RETRIEVE, AsyncMock(return_value=market_day(tomorrow))) as retrieve:
        await subject._async_forecast_tick(now)
    assert [c.kwargs["target_date"] for c in retrieve.await_args_list] == [tomorrow]
    assert subject.forecast_intervals == prices + market_day(tomorrow)


@pytest.mark.parametrize(
    "config_entry_id", [None, "", 42], ids=["cleared", "empty", "type"]
)
async def test_invalid_forecast_entry_preserves_cache_warns_once_and_can_recover(
    hass, freezer, caplog, config_entry_id
):
    """Invalid or cleared options must not fall back to the saved source."""
    await hass.config.async_set_time_zone("UTC")
    freezer.move_to("2026-07-15T11:00:00+00:00")
    day = date(2026, 7, 15)
    tomorrow = day + timedelta(days=1)
    subject = coordinator(hass)
    prices = market_day(day)
    with patch(RETRIEVE, AsyncMock(return_value=prices)):
        assert await subject._async_refresh_forecast_intervals(day, market_today=day)
    published = subject.forecast_intervals
    response = subject.market_price_forecast_response
    hass.config_entries.async_update_entry(
        subject._entry, options={"forecast_nordpool_config_entry": config_entry_id}
    )
    with patch(RETRIEVE, AsyncMock()) as retrieve:
        for _ in range(2):
            assert not await subject._async_refresh_forecast_intervals(
                tomorrow, market_today=day
            )
        retrieve.assert_not_awaited()
    assert subject.forecast_intervals is published
    assert subject.market_price_forecast_response == response
    warnings = [
        r for r in caplog.records if r.name == LOGGER and r.levelno == logging.WARNING
    ]
    assert len(warnings) == 1
    assert "Forecast Nord Pool config entry is required" in warnings[0].message

    hass.config_entries.async_update_entry(
        subject._entry, options={"forecast_nordpool_config_entry": "restored-id"}
    )
    with patch(RETRIEVE, AsyncMock(return_value=market_day(tomorrow))) as retrieve:
        assert await subject._async_refresh_forecast_intervals(
            tomorrow, market_today=day
        )
    retrieve.assert_awaited_once_with(
        hass, config_entry_id="restored-id", target_date=tomorrow, area=None
    )
    assert subject.forecast_intervals == prices + market_day(tomorrow)
    assert tomorrow not in subject._forecast_failures


async def test_empty_and_conflicting_refreshes_preserve_cached_series(hass):
    subject = coordinator(hass)
    day = date(2026, 7, 15)
    prices = market_day(day)
    with patch(RETRIEVE, AsyncMock(return_value=prices)):
        await subject._async_refresh_forecast_intervals(day, market_today=day)
    conflict = ForecastInterval(
        start=prices[0].start,
        end=prices[0].end,
        market_price=Decimal(9),
        currency="SEK",
        area="SE3",
    )
    for response in ([], [*prices, conflict]):
        with patch(RETRIEVE, AsyncMock(return_value=response)):
            assert not await subject._async_refresh_forecast_intervals(
                day, market_today=day
            )
        assert subject.forecast_intervals == prices
    with patch(RETRIEVE, AsyncMock(return_value=[])):
        assert not await subject._async_refresh_forecast_intervals(
            day, market_today=day - timedelta(days=1)
        )
    assert subject.forecast_intervals == prices


NETWORK_ERRORS = [
    aiohttp.ClientConnectorDNSError(
        Mock(), OSError(None, "Timeout while contacting DNS servers")
    ),
    aiohttp.ServerDisconnectedError(),
]


@pytest.fixture
async def nordpool_action(hass, freezer):
    """Register the native action so failures cross the real service boundary."""
    await hass.config.async_set_time_zone(NORDPOOL_TIME_ZONE)
    freezer.move_to("2026-07-15T11:15:00+00:00")
    today = date(2026, 7, 15)
    failures = {}

    async def get_prices(call):
        day = call.data["date"]
        if day in failures:
            raise failures[day]
        return {
            "SE3": [
                {
                    "start": interval.start.isoformat(),
                    "end": interval.end.isoformat(),
                    "price": 500,
                }
                for interval in market_day(date.fromisoformat(day))
            ]
        }

    hass.services.async_register(
        "nordpool",
        "get_prices_for_date",
        get_prices,
        supports_response=SupportsResponse.ONLY,
    )
    nordpool = MockConfigEntry(
        domain="nordpool", data={"areas": ["SE3"], "currency": "SEK"}
    )
    nordpool.add_to_hass(hass)
    hass.states.async_set("sensor.power", "1000", {"unit_of_measurement": "W"})
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            "power_entity": "sensor.power",
            "forecast_nordpool_config_entry": nordpool.entry_id,
        },
    )
    entry.add_to_hass(hass)
    return entry, failures, today, today + timedelta(days=1)


@pytest.mark.parametrize("error", NETWORK_ERRORS, ids=["dns", "disconnected"])
async def test_network_error_during_startup_still_loads_and_recovers(
    hass, freezer, caplog, nordpool_action, error
):
    """The native action does not translate every aiohttp error."""
    entry, failures, today, tomorrow = nordpool_action
    failures.update({today.isoformat(): error, tomorrow.isoformat(): error})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data.forecast_intervals == []
    assert hass.states.get("sensor.electricity_pro_current_power").state == "1000"

    failures.clear()
    retry_at = datetime(2026, 7, 15, 11, 30, tzinfo=UTC)
    freezer.move_to(retry_at)
    async_fire_time_changed(hass, retry_at)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(entry.runtime_data.forecast_intervals) == 48
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]


async def test_network_error_for_one_day_keeps_the_other_and_warns_once(
    hass, caplog, nordpool_action
):
    entry, failures, today, tomorrow = nordpool_action
    failures[today.isoformat()] = NETWORK_ERRORS[0]
    assert await hass.config_entries.async_setup(entry.entry_id)
    subject = entry.runtime_data
    await subject._async_forecast_tick(datetime(2026, 7, 15, 11, 30, tzinfo=UTC))
    assert subject.forecast_intervals[0].start == market_day(tomorrow)[0].start
    assert len(subject.forecast_intervals) == 24
    warnings = [
        r for r in caplog.records if r.name == LOGGER and r.levelno == logging.WARNING
    ]
    assert len(warnings) == 1
    assert "Timeout while contacting DNS servers" in warnings[0].getMessage()
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
