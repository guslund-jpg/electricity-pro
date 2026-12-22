"""Exercise the published Enhanced chart and its coverage note in both languages."""

import json
import shutil
import subprocess
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
import yaml
from homeassistant.helpers.template import Template

from tests.test_dashboard_examples import _walk

from custom_components.electricity_pro.monthly_cost_archive import (
    MonthlyVariableCostArchive,
    monthly_cost_chart_rows,
)
from custom_components.electricity_pro.pricing import VariableCostComponent

ENTITY = "sensor.electricity_pro_monthly_variable_cost_history"
DASHBOARDS = Path(__file__).parents[1] / "examples" / "dashboards"


@pytest.fixture
def chart_rows():
    archive = MonthlyVariableCostArchive()
    for (start_month, start_day, end_month, end_day), kwh, amounts in (
        (
            (8, 1, 9, 1),
            40,
            {
                VariableCostComponent.BUNDLED_PRICE: "14.004",
                VariableCostComponent.ENERGY_TAX: "0.004",
            },
        ),
        (
            (9, 15, 9, 30),
            20,
            {
                VariableCostComponent.MARKET_ENERGY: "-3.005",
                VariableCostComponent.SUPPLIER_MARKUP: "0",
                VariableCostComponent.ENERGY_TAX: "0.006",
            },
        ),
        ((11, 1, 11, 2), 3, {VariableCostComponent.SUPPLIER_PRICE: "7"}),
    ):
        archive.record(
            datetime(2026, start_month, start_day, tzinfo=UTC),
            datetime(2026, end_month, end_day, tzinfo=UTC),
            "SEK",
            Decimal(kwh),
            tuple(
                (component, Decimal(amount)) for component, amount in amounts.items()
            ),
        )
    return monthly_cost_chart_rows(archive.months, date(2026, 11, 2))


@pytest.fixture(params=["", "-clean"], ids=["enhanced", "clean"])
def chart_variant(request):
    return request.param


@pytest.fixture(params=["en", "sv"])
def chart_cards(request, chart_variant):
    suffix = "-sv" if request.param == "sv" else ""
    dashboard = yaml.safe_load(
        (
            DASHBOARDS / f"electricity-pro-enhanced{chart_variant}{suffix}.yaml"
        ).read_text()
    )
    energy = next(view for view in dashboard["views"] if view["path"] == "energy")
    block = next(
        card
        for card in _walk(energy)
        if isinstance(card, dict)
        and card.get("type") == "conditional"
        and card["conditions"][0].get("entity") == ENTITY
    )
    assert block["conditions"] == [
        {"condition": "state", "entity": ENTITY, "state_not": "unavailable"},
        {"condition": "state", "entity": ENTITY, "state_not": "unknown"},
    ]
    chart, *notes = block["card"]["cards"]
    assert len(notes) == (0 if chart_variant else 1)
    coverage = notes[0] if notes else None
    return request.param, chart, coverage


@pytest.mark.parametrize("chart_variant", [""], indirect=True)
async def test_monthly_chart_coverage_labels(hass, chart_cards, chart_rows):
    language, _, note = chart_cards
    hass.states.async_set(
        ENTITY, "7", {"months": chart_rows, "unit_of_measurement": "SEK"}
    )
    text = Template(note["content"], hass).async_render(parse_result=False)
    rows = [line for line in text.splitlines() if line.startswith("| 2026-")]
    assert [line.split("|")[1].strip() for line in rows] == [
        "2026-08",
        "2026-09",
        "2026-11",
    ]
    labels = (
        ("Full month", "Partial coverage", "To date")
        if language == "en"
        else ("Hel månad", "Delvis täckt", "Hittills")
    )
    assert [line.split("|")[2].strip() for line in rows] == list(labels)
    assert [Decimal(line.split("|")[3].strip().replace(",", ".")) for line in rows] == [
        40,
        20,
        3,
    ]
    assert Decimal(rows[1].split("|")[4].strip().replace(",", ".")) == Decimal("-3.00")


def test_monthly_chart_series_keep_zero_negative_and_missing_distinct(
    chart_cards, chart_rows
):
    language, chart, _ = chart_cards
    assert chart["stacked"] and chart["all_series_config"]["type"] == "column"
    assert chart["apex_config"]["legend"]["showForNullSeries"] is False
    assert chart["apex_config"]["xaxis"]["tooltip"]["enabled"] is False
    assert chart["apex_config"]["tooltip"]["hideEmptySeries"] is False
    assert all(series["entity"] == ENTITY for series in chart["series"])
    assert len(chart_rows) == 12 and chart_rows[0]["month"] == "2025-12"
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required to execute the ApexCharts data generators")
    payload = {
        "series": chart["series"],
        "months": chart_rows,
        "tooltip": chart["apex_config"]["tooltip"]["custom"].removeprefix("EVAL:"),
    }
    result = subprocess.run(
        [
            node,
            "-e",
            """
const { series, months, tooltip } = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
const entity = { attributes: { months } };
const points = series.map(item => new Function('entity', item.data_generator)(entity));
const document = {
  querySelector: () => ({ hass: { states: { [series[0].entity]: entity } } }),
  createElement: () => ({children: [], style: {}, append(child) { this.children.push(child); }}),
};
const w = {
  globals: { seriesX: points.map(item => item.map(([timestamp]) => timestamp)) },
  config: {
    series: series.map((item, index) => ({...item, data: points[index]})),
    tooltip: { y: { formatter: value => `<strong>${value} SEK</strong>` } },
  },
};
const render = new Function('document', `return (${tooltip})`)(document);
const zeros = months.map(() => 0);
const plotted = points.map(item => item.length ? item.map(([, value]) => value) : zeros);
const lines = (index, values = plotted) =>
  render({series: values, dataPointIndex: index, w}).children.map(child => child.textContent);
const info = lines(9);
const filtered = lines(9, plotted.map((values, index) => index === 4 ? [] : values));
delete months[9].display;
const output = {points, info, filtered, legacy: lines(9), august: lines(8), november: lines(11)};
w.globals.seriesX[0] = [];
w.config.series[0].data = [];
output.withoutSpot = lines(11, plotted.map((values, index) => index === 0 ? zeros : values));
process.stdout.write(JSON.stringify(output));
""",
        ],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        check=True,
        timeout=10,
    )
    output = json.loads(result.stdout)
    points = output["points"]
    rounding = "Rounding" if language == "en" else "Avrundning"
    assert output["info"] == [
        "2026-09",
        f"{chart['series'][0]['name']}: -3 SEK",
        f"{chart['series'][1]['name']}: 0 SEK",
        f"{chart['series'][4]['name']}: 0.01 SEK",
        f"{rounding}: -0.01 SEK",
    ]
    assert output["filtered"] == [
        "2026-09",
        f"{chart['series'][0]['name']}: -3.005 SEK",
        f"{chart['series'][1]['name']}: 0 SEK",
    ]
    assert output["legacy"] == output["filtered"] + [
        f"{chart['series'][4]['name']}: 0.006 SEK",
    ]
    assert output["august"] == [
        "2026-08",
        f"{chart['series'][3]['name']}: 14 SEK",
        f"{chart['series'][4]['name']}: 0 SEK",
        f"{rounding}: +0.01 SEK",
    ]
    assert output["november"] == [
        "2026-11",
        f"{chart['series'][2]['name']}: 7 SEK",
    ]
    assert output["withoutSpot"] == output["november"]
    assert [[value for _, value in series[-4:]] for series in points] == [
        [None, -3.005, None, None],
        [None, 0, None, None],
        [None, None, None, 7],
        [14.004, None, None, None],
        [0.004, 0.006, None, None],
        [None, None, None, None],
    ]
    expected_dates = [
        int(
            datetime.fromisoformat(row["month"] + "-15T12:00:00+00:00").timestamp()
            * 1000
        )
        for row in chart_rows
    ]
    assert all(
        [timestamp for timestamp, _ in series] == expected_dates for series in points
    )


def test_monthly_chart_stacking_keeps_empty_middle_series_and_filters_legend(
    chart_cards,
):
    """Guard the empty-series input that made later columns overlap earlier ones."""
    _, chart, _ = chart_cards
    events = chart["apex_config"]["chart"]["events"]
    assert events["mounted"] == events["updated"]
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required to execute the ApexCharts callbacks")
    result = subprocess.run(
        [
            node,
            "-e",
            """
const { series, events } = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
const months = ['2026-09', '2026-10', '2026-11'].map(month => ({month, components: {}}));
months[2].components = {market_energy: '100', supplier_markup: '10', energy_tax: '20', variable_grid_fee: '5'};
const entity = {attributes: {months}};
const document = {querySelector: () => ({hass: {states: {[series[0].entity]: entity}}})};
// Reverse DOM order: component identity must come from the legend's series index.
const items = series.map((_, index) => ({
  getAttribute: name => name === 'rel' ? String(index + 1) : null,
  style: {display: 'flex'},
}));
const chart = {el: {querySelectorAll: () => [...items].reverse()}};
const handlers = Object.fromEntries(Object.entries(events).map(([name, text]) =>
  [name, new Function('document', `return (${text.replace(/^EVAL:/, '')})`)(document)]));
const points = series.map(item => new Function('entity', item.data_generator)(entity));
handlers.mounted(chart);
const output = {points, mounted: items.map(item => item.style.display)};
// ApexCharts can empty a manually hidden series. Its legend must remain clickable.
chart.w = {config: {series: series.map(() => ({data: []}))}};
handlers.updated(chart);
output.collapsed = items.map(item => item.style.display);
// A component first appearing with a known zero must become visible after an update.
months[2].components.supplier_price = '0';
handlers.updated(chart);
output.zero = items.map(item => item.style.display);
// A negative amount still counts as data; a removed component must disappear again.
months[2].components.bundled_price = '-2';
delete months[2].components.market_energy;
handlers.updated(chart);
output.changed = items.map(item => item.style.display);
months.forEach(row => row.components = {});
handlers.updated(chart);
output.empty = items.map(item => item.style.display);
document.querySelector = () => null;
handlers.updated(chart);
process.stdout.write(JSON.stringify(output));
""",
        ],
        input=json.dumps({"series": chart["series"], "events": events}),
        text=True,
        capture_output=True,
        check=True,
        timeout=10,
    )
    output = json.loads(result.stdout)
    points = output["points"]
    assert len(points) == 6 and all(len(series) == 3 for series in points)
    assert all(
        [timestamp for timestamp, _ in series]
        == [timestamp for timestamp, _ in points[0]]
        for series in points
    )
    assert [[value for _, value in series] for series in points] == [
        [None, None, 100],
        [None, None, 10],
        [None, None, None],
        [None, None, None],
        [None, None, 20],
        [None, None, 5],
    ]
    assert sum(series[-1][1] or 0 for series in points) == 135
    assert output["mounted"] == ["flex", "flex", "none", "none", "flex", "flex"]
    assert output["collapsed"] == output["mounted"]
    assert output["zero"] == ["flex", "flex", "flex", "none", "flex", "flex"]
    assert output["changed"] == ["none", "flex", "flex", "flex", "flex", "flex"]
    assert output["empty"] == ["none"] * 6
