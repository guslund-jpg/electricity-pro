"""Run the shipped flexible-load reminder against the real planning action."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml
from homeassistant.core import Context, CoreState, State, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.script import Script, async_validate_actions_config
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    async_fire_time_changed,
    async_mock_service,
    mock_restore_cache,
)

PACKAGE = Path(__file__).parents[1] / "examples/automations/flexible_load_reminder.yaml"
STATUS = "input_select.ep_load_status"
START = "input_text.ep_load_start"
# 11:00 in Stockholm. Prices are known until 17:00 and cheapest 13:00-15:00.
NOW = datetime(2026, 12, 22, 10, tzinfo=UTC)
PRICES = (2, 1, 0.4, 0.4, 1, 2)


def intervals(prices, start=NOW):
    return [
        {
            "start": (start + timedelta(hours=index)).isoformat(),
            "end": (start + timedelta(hours=index + 1)).isoformat(),
            "price": price * 1000,
        }
        for index, price in enumerate(prices)
    ]


@pytest.fixture
def stored():
    """States restored from before a restart."""
    return {}


@pytest.fixture
async def notifications(hass, setup_electricity_pro, freezer, stored):
    await hass.config.async_set_time_zone("Europe/Stockholm")
    freezer.move_to(NOW)
    await setup_electricity_pro(
        forecast_price_area="SE3",
        forecast_currency="SEK",
        forecast_nordpool_config_entry="nordpool-entry-id",
        forecast_intervals=intervals(PRICES),
    )
    if stored:
        mock_restore_cache(hass, [State(*item) for item in stored.items()])
        hass.set_state(CoreState.not_running)
    calls = async_mock_service(hass, "persistent_notification", "create")
    package = yaml.safe_load(PACKAGE.read_text())
    for domain in ("input_select", "input_text", "input_number", "script"):
        assert await async_setup_component(hass, domain, {domain: package[domain]})
    assert await async_setup_component(
        hass, "automation", {"automation": package["automation"]}
    )
    if stored:
        await hass.async_start()
    await hass.async_block_till_done()
    yield calls
    await hass.services.async_call(
        "automation",
        "turn_off",
        {"entity_id": "automation.ep_load_reminder"},
        blocking=True,
    )


async def request(hass, deadline="2026-12-22 17:00:00", hours=2, **data):
    await hass.services.async_call(
        "script",
        "ep_load_request",
        {"duration": {"hours": hours}, "deadline": deadline, **data},
        blocking=True,
    )
    await hass.async_block_till_done()


async def go_to(hass, freezer, hour, minute=0, day=22):
    """Move to a Stockholm time and run what is due."""
    freezer.move_to(datetime(2026, 12, day, hour - 1, minute, 1, tzinfo=UTC))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()


def messages(calls):
    return [
        (c.data["title"].split(" — ")[1], " ".join(c.data["message"].split()))
        for c in calls
    ]


async def test_installing_does_nothing(hass, notifications, freezer):
    await go_to(hass, freezer, 12, 5)
    assert hass.states.get(STATUS).state == "idle"
    assert not notifications


async def test_plans_once_and_reminds_once(hass, notifications, freezer):
    await request(hass)
    assert messages(notifications) == [
        (
            "start planned",
            "Start 2026-12-22 13:00. Average 0.4 SEK/kWh, compared with 1.5 for the"
            " latest start.",
        )
    ]
    for hour, minute in ((12, 0), (12, 5), (12, 59)):
        await go_to(hass, freezer, hour, minute)
    assert len(notifications) == 1
    await go_to(hass, freezer, 13)
    assert messages(notifications)[1:] == [
        (
            "start now",
            "Start now. It should be finished around 2026-12-22 15:00."
            " Nothing was started for you.",
        )
    ]
    assert hass.states.get(STATUS).state == "idle"
    for hour, minute in ((13, 1), (13, 5), (14, 5)):
        await go_to(hass, freezer, hour, minute)
    assert len(notifications) == 2


async def test_earliest_start_and_text_duration(hass, notifications):
    await request(hass, earliest_start="2026-12-22 14:00:00")
    assert "Start 2026-12-22 14:00." in messages(notifications)[0][1]
    await hass.services.async_call(
        "script",
        "ep_load_request",
        {"duration": "01:30:00", "deadline": "2026-12-22 17:00:00"},
        blocking=True,
    )
    assert "Start 2026-12-22 13:00." in messages(notifications)[1][1]
    assert float(hass.states.get("input_number.ep_load_minutes").state) == 90


async def test_plan_that_starts_now_gives_only_the_reminder(hass, notifications):
    await request(hass, deadline="2026-12-22 13:00:00")
    assert [title for title, _ in messages(notifications)] == ["start now"]


async def test_waiting_falls_back_to_latest_start(hass, notifications, freezer):
    await request(hass, deadline="2026-12-22 19:00:00")
    assert messages(notifications)[0][0] == "waiting for prices"
    assert "2026-12-22 17:00" in messages(notifications)[0][1]
    for minute in (5, 20, 35):
        await go_to(hass, freezer, 12, minute)
    assert len(notifications) == 1, "asking again must stay silent"
    await go_to(hass, freezer, 17)
    title, message = messages(notifications)[1]
    assert title == "start now"
    assert "Prices never reached the deadline" in message
    assert len(notifications) == 2


async def test_plan_replaces_waiting_when_prices_arrive(hass, notifications, freezer):
    await request(
        hass, deadline="2026-12-22 19:00:00", earliest_start="2026-12-22 14:00:00"
    )
    requests = []

    async def planned(call):
        requests.append(call.data)
        return {
            "status": "planned",
            "start": "2026-12-22T15:00:00+01:00",
            "latest_start": "2026-12-22T17:00:00+01:00",
            "average_scheduling_price": 1.0,
            "latest_start_average_price": 2.0,
            "currency": "SEK",
        }

    hass.services.async_register(
        "electricity_pro",
        "plan_flexible_load",
        planned,
        supports_response=SupportsResponse.ONLY,
    )
    await go_to(hass, freezer, 12, 5)
    assert requests[0]["duration"] == {"minutes": 120}
    assert requests[0]["deadline"] == "2026-12-22 19:00:00+01:00"
    assert requests[0]["earliest_start"] == "2026-12-22 14:00:00"
    assert "Start 2026-12-22 15:00." in messages(notifications)[1][1]
    await go_to(hass, freezer, 12, 20)
    assert len(requests) == 1, "a plan is never asked for again"
    await go_to(hass, freezer, 15)
    assert messages(notifications)[2][0] == "start now"


async def test_failure_while_waiting_keeps_latest_start(hass, notifications, freezer):
    await request(hass, deadline="2026-12-22 19:00:00")
    hass.services.async_remove("electricity_pro", "plan_flexible_load")
    await go_to(hass, freezer, 12, 5)
    assert hass.states.get(STATUS).state == "waiting_for_prices"
    await go_to(hass, freezer, 17)
    assert messages(notifications)[1][0] == "start now"


async def test_refused_requests_keep_the_earlier_plan(hass, notifications):
    await request(hass)
    before = hass.states.get(START).state
    await request(hass, deadline="2026-12-22 12:00:00")
    assert messages(notifications)[1][0] == "not enough time"
    for bad in ({"hours": 0.1}, {"deadline": "2026-12-01 07:00:00"}):
        with pytest.raises(HomeAssistantError):
            await request(hass, **bad)
    assert hass.states.get(START).state == before
    assert hass.states.get(STATUS).state == "planned"


async def test_new_request_replaces_and_cancel_clears(hass, notifications, freezer):
    await request(hass)
    await request(hass, earliest_start="2026-12-22 14:00:00")
    await go_to(hass, freezer, 13)
    assert len(notifications) == 2, "the replaced start must not remind"
    await hass.services.async_call("script", "ep_load_cancel", blocking=True)
    await go_to(hass, freezer, 14)
    await go_to(hass, freezer, 14, 5)
    assert [title for title, _ in messages(notifications)[2:]] == ["reminder cancelled"]


def saved(status, start, deadline):
    return {
        STATUS: status,
        START: f"2026-12-22 {start}:00+01:00",
        "input_text.ep_load_deadline": f"2026-12-22 {deadline}:00+01:00",
        "input_number.ep_load_minutes": "120",
    }


@pytest.mark.parametrize("stored", [saved("planned", "13:00", "17:00")])
async def test_restart_keeps_the_plan(hass, notifications, freezer):
    assert not notifications
    await go_to(hass, freezer, 13)
    assert messages(notifications)[0][0] == "start now"


@pytest.mark.parametrize(
    ("stored", "expected", "text"),
    [
        (saved("planned", "10:00", "17:00"), "start now", "This reminder is late."),
        (saved("waiting_for_prices", "10:30", "12:30"), "start now", "13:00."),
        (saved("planned", "08:00", "10:00"), "start missed", "has passed"),
    ],
)
async def test_restart_after_the_start(hass, notifications, expected, text):
    assert [title for title, _ in messages(notifications)] == [expected]
    assert text in messages(notifications)[0][1]
    assert hass.states.get(STATUS).state == "idle"


def test_package_has_no_device_actions():
    """Only helpers, its own scripts, the planner and a notification are called."""

    def actions(node):
        if isinstance(node, dict):
            if isinstance(node.get("action"), str):
                yield node["action"]
            for value in node.values():
                yield from actions(value)
        elif isinstance(node, list):
            for value in node:
                yield from actions(value)

    assert set(actions(yaml.safe_load(PACKAGE.read_text()))) == {
        "electricity_pro.plan_flexible_load",
        "input_number.set_value",
        "input_select.select_option",
        "input_text.set_value",
        "persistent_notification.create",
        "script.ep_load_notify",
        "script.ep_load_request",
    }


async def test_documented_automation_requests_tomorrow_morning(hass, notifications):
    """The nightly example in the instructions gives a valid request."""
    guide = PACKAGE.with_name("flexible-load.md").read_text()
    block = next(b for b in guide.split("```yaml\n") if b.startswith("alias: Plan"))
    nightly = yaml.safe_load(block.split("```")[0])
    await Script(
        hass,
        await async_validate_actions_config(hass, cv.SCRIPT_SCHEMA(nightly["actions"])),
        "Nightly",
        "test",
    ).async_run(context=Context())
    await hass.async_block_till_done()
    assert messages(notifications)[0][0] == "waiting for prices"
    assert hass.states.get("input_text.ep_load_deadline").state == (
        "2026-12-23 07:00:00+01:00"
    )
