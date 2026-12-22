"""Execute the copied forecast generators against interval boundaries and gaps."""

from datetime import UTC, date, datetime, time, timedelta
from itertools import pairwise
import json
from pathlib import Path
import shutil
import subprocess
from zoneinfo import ZoneInfo

import pytest
import yaml

from custom_components.electricity_pro.nordpool import forecast_delivery_dates

ROOT = Path(__file__).parents[1] / "examples" / "dashboards"
BASE = datetime(2026, 11, 29, 10, tzinfo=UTC)
MINUTE = 60_000


def _walk(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk(child)


@pytest.fixture(
    params=[
        (name, view)
        for name in (
            "electricity-pro-enhanced-clean.yaml",
            "electricity-pro-enhanced-clean-sv.yaml",
        )
        for view in ("overview", "prices")
    ],
    ids="-".join,
)
def forecast_chart(request):
    name, path = request.param
    views = yaml.safe_load((ROOT / name).read_text())["views"]
    view = next(view for view in views if view["path"] == path)
    charts = [
        card
        for card in _walk(view)
        if card.get("type") == "custom:apexcharts-card"
        and any(
            series.get("entity") == "sensor.electricity_pro_current_market_price"
            and "data_generator" in series
            for series in card.get("series", [])
        )
    ]
    assert len(charts) == 1
    return charts[0]


def _interval(start, end, price):
    return {
        "start": (BASE + timedelta(minutes=start)).isoformat(),
        "end": (BASE + timedelta(minutes=end)).isoformat(),
        "price": price,
    }


def _generate(chart, intervals):
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required to execute the ApexCharts data generator")
    result = subprocess.run(
        [
            node,
            "-e",
            """
const { script, intervals } = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
const entity = { attributes: { forecast: intervals } };
process.stdout.write(JSON.stringify(new Function('entity', script)(entity)));
""",
        ],
        input=json.dumps(
            {"script": chart["series"][0]["data_generator"], "intervals": intervals}
        ),
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(result.stdout)


def test_forecast_chart_keeps_source_updates_and_end_exclusive_display(forecast_chart):
    assert forecast_chart["graph_span"] == "60h"
    assert forecast_chart["span"] == {"start": "day"}
    assert forecast_chart["now"]["show"] is True
    assert forecast_chart["update_delay"] == "3s"
    assert "update_interval" not in forecast_chart
    series = forecast_chart["series"][0]
    assert series["extend_to"] is False
    assert series["curve"] == "stepline"


@pytest.mark.parametrize(
    "intervals,expected",
    [
        pytest.param([], [], id="empty-series"),
        pytest.param(
            [_interval(0, 15, 0.5)],
            [(0, 0.5), (15 * MINUTE - 1, 0.5), (15 * MINUTE, None)],
            id="single-interval-stops-at-end",
        ),
        pytest.param(
            [_interval(0, 15, 0.5), _interval(30, 45, -0.2), _interval(45, 60, 0)],
            [
                (0, 0.5),
                (15 * MINUTE - 1, 0.5),
                (15 * MINUTE, None),
                (30 * MINUTE, -0.2),
                (45 * MINUTE, 0),
                (60 * MINUTE - 1, 0),
                (60 * MINUTE, None),
            ],
            id="missing-quarter-negative-and-known-zero",
        ),
        pytest.param(
            [_interval(0, 15, 0), _interval(15, 30, -0.2)],
            [(0, 0), (15 * MINUTE, -0.2), (30 * MINUTE - 1, -0.2), (30 * MINUTE, None)],
            id="touching-intervals-have-no-gap",
        ),
        pytest.param(
            [_interval(0, 10, 1.2), _interval(120, 180, 0.3)],
            [
                (0, 1.2),
                (10 * MINUTE - 1, 1.2),
                (10 * MINUTE, None),
                (120 * MINUTE, 0.3),
                (180 * MINUTE - 1, 0.3),
                (180 * MINUTE, None),
            ],
            id="long-gap-with-different-interval-lengths",
        ),
    ],
)
def test_forecast_points_preserve_only_known_intervals(
    forecast_chart, intervals, expected
):
    points = _generate(forecast_chart, intervals)
    origin = int(BASE.timestamp() * 1000)
    assert points == [[origin + offset, value] for offset, value in expected]
    assert all(a[0] < b[0] for a, b in pairwise(points))


@pytest.mark.parametrize(
    "start,boundary,end",
    [
        (
            "2026-03-29T01:45:00+01:00",
            "2026-03-29T03:00:00+02:00",
            "2026-03-29T03:15:00+02:00",
        ),
        (
            "2026-10-25T02:45:00+02:00",
            "2026-10-25T02:00:00+01:00",
            "2026-10-25T02:15:00+01:00",
        ),
    ],
    ids=["skipped-clock-hour", "repeated-clock-hour"],
)
def test_dst_clock_changes_do_not_create_false_price_gaps(
    forecast_chart, start, boundary, end
):
    points = _generate(
        forecast_chart,
        [
            {"start": start, "end": boundary, "price": -0.5},
            {"start": boundary, "end": end, "price": 0},
        ],
    )
    start_ms, boundary_ms, end_ms = [
        int(datetime.fromisoformat(value).timestamp() * 1000)
        for value in (start, boundary, end)
    ]
    assert boundary_ms - start_ms == end_ms - boundary_ms == 15 * MINUTE
    assert points == [
        [start_ms, -0.5],
        [boundary_ms, 0],
        [end_ms - 1, 0],
        [end_ms, None],
    ]


@pytest.mark.parametrize("zone", ["Europe/Stockholm", "Europe/Helsinki"])
@pytest.mark.parametrize(
    "day",
    [date(2026, 3, 28), date(2026, 3, 29), date(2026, 10, 24), date(2026, 10, 25)],
)
def test_sixty_hours_covers_sweden_finland_delivery_policy(zone, day):
    local = ZoneInfo(zone)
    market = ZoneInfo("Europe/Stockholm")
    for clock in (time(0, 1), time(12, 59), time(13), time(23, 59)):
        now = datetime.combine(day, clock, market)
        dates = forecast_delivery_dates(
            now, local_timezone=local, market_timezone=market
        )
        start = datetime.combine(now.astimezone(local).date(), time(), local)
        end = datetime.combine(dates[-1] + timedelta(days=1), time(), market)
        assert end.astimezone(UTC) - start.astimezone(UTC) <= timedelta(hours=60)
