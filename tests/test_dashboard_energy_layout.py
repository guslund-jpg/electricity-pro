"""Energy layout and displayed accounting use existing entities and amounts."""

from decimal import Decimal
from pathlib import Path

from homeassistant.helpers.template import Template
from markdown_it import MarkdownIt
import pytest
import yaml

from tests.test_dashboard_energy_flows import matches
from tests.test_dashboard_examples import MONTHLY_TOTAL, _walk

ROOT = Path(__file__).parents[1] / "examples/dashboards"


@pytest.fixture(params=sorted(ROOT.glob("*enhanced*.yaml")), ids=lambda p: p.stem)
def energy(request):
    path = request.param
    view = next(
        v for v in yaml.safe_load(path.read_text())["views"] if v["path"] == "energy"
    )
    return path, view


@pytest.mark.parametrize("value", [None, "unknown", "0", "-1.23"])
async def test_variable_card_preserves_missing_zero_sign_and_currency(
    hass, energy, value
):
    path, view = energy
    hass.states.async_set(
        MONTHLY_TOTAL, "10", {"variable_cost": value, "unit_of_measurement": "EUR"}
    )
    card = next(
        c
        for c in _walk(view)
        if isinstance(c, dict)
        and c.get("type") == "custom:mushroom-template-card"
        and "variable_cost" in c.get("primary", "")
    )
    rendered = Template(card["primary"], hass).async_render(
        {"entity": card["entity"]}, parse_result=False
    )
    expected = (
        ("Uppgift saknas" if path.stem.endswith("-sv") else "Not available")
        if value in (None, "unknown")
        else ("0.00" if value == "0" else "-1.23")
    )
    if path.stem.endswith("-sv"):
        expected = expected.replace(".", ",")
    assert rendered.strip() == expected + " EUR"
    assert card["tap_action"] == {"action": "more-info"}


@pytest.mark.parametrize(
    "state,shown",
    [(None, False), ("unknown", False), ("unavailable", True), ("0", True)],
)
def test_optional_flow_section_hides_empty_heading_but_keeps_zero_and_outage(
    energy, state, shown
):
    _, view = energy
    for section, period in zip(
        view["sections"][5:], ("today", "this_month"), strict=True
    ):
        states = (
            {}
            if state is None
            else {f"sensor.electricity_pro_grid_export_{period}": state}
        )
        assert matches(section["visibility"], states) is shown
        assert matches(section["visibility"], {}) is False


async def test_cost_table_uses_total_estimate_not_external_supplier_total(hass, energy):
    path, view = energy
    hass.states.async_set(
        "sensor.electricity_pro_cost_this_month",
        "99.99",
        {"unit_of_measurement": "EUR"},
    )
    hass.states.async_set(
        MONTHLY_TOTAL,
        "9.19",
        {
            "variable_cost": "4.20",
            "accrued_fixed_fees": "5.00",
            "accrued_fixed_fee_breakdown": {"supplier": "3.00", "grid": "2.00"},
            "monthly_cost_display": {
                "total": "9.19",
                "lines": {
                    "variable": "4.20",
                    "supplier": "3.00",
                    "grid": "2.00",
                    "rounding_adjustment": "-0.01",
                },
            },
            "variable_cost_breakdown": {
                "vat_display": {
                    "total": "4.20",
                    "lines": {
                        "market_energy_excluding_vat": "1.00",
                        "market_energy": "2.95",
                        "vat": "0.25",
                    },
                },
                "priced_energy_kwh": "2",
            },
            "unit_of_measurement": "EUR",
            "priced_energy_kwh": "2",
            "missing_components": [],
        },
    )
    note = view["sections"][2]["cards"][0]["cards"][1]
    rendered = Template(note["content"], hass).async_render(parse_result=False)
    assert "99.99" not in rendered and "99,99" not in rendered
    assert "EUR" in rendered and "SEK" not in rendered
    rows = [
        line.split("|")[1:3] for line in rendered.splitlines() if line.startswith("|")
    ][2:]
    amounts = [
        Decimal(amount.strip().strip("*").replace(",", ".")) for _, amount in rows
    ]
    assert amounts == [
        Decimal(v)
        for v in ("1.00", "2.95", "0.25", "4.20", "3.00", "2.00", "-0.01", "9.19")
    ]
    assert sum(amounts[:3]) == amounts[3]
    assert sum(amounts[3:7]) == amounts[7]
    assert rows[-1][0].strip().startswith("**")

    html = MarkdownIt("commonmark").enable("table").render(rendered)
    assert html.count("<table>") == 1
    assert "<tbody>" in html
    assert html.count("<tr>") == len(rows) + 1
    assert "9,19" in html if path.stem.endswith("-sv") else "9.19" in html
