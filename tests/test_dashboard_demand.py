"""All six demand groups preserve existing cost cards and qualify missing data."""

import hashlib
import json
from pathlib import Path

from homeassistant.helpers.template import Template
import pytest
import yaml

from tests.test_dashboard_export_compensation import visible

ROOT = Path(__file__).parents[1] / "examples/dashboards"
STATUS = "sensor.electricity_pro_demand_charge_status"
AMOUNT = "sensor.electricity_pro_demand_charge_estimate_this_month"
BASELINES = {
    # Existing cards at d96e9ed; the separate demand group is the only YAML addition.
    "electricity-pro-enhanced.yaml": "1531eb3d33b85bf56fbec1649f30a60bfec7998380e6a3aadc7a40fb10f7be3f",
    "electricity-pro-enhanced-clean-sv.yaml": "442fa48472d7297ec95079e05321b7a864facc35988f797c01b83969213d69b4",
    "electricity-pro.yaml": "2d8ee46114dbe67cf93a82fdfde7f9ac2518628a0659ee05500966d10f62c119",
    "electricity-pro-enhanced-clean.yaml": "462ea43696ef1a7f644df0c9a753b5ee899baba49f04f630f7ba172a4c375432",
    "electricity-pro-enhanced-sv.yaml": "556d8f88c1bd9ab5f8124f8022eb28b4b5075acebb67e87d5d4497496311c569",
    "electricity-pro-sv.yaml": "ec1095b82be22f1f112ebb7737a4e5c50da4ceda9ca7fdaa462a093088e79cb6",
}


@pytest.fixture(params=sorted(ROOT.glob("*.yaml")), ids=lambda p: p.stem)
def dashboard(request):
    path = request.param
    data = yaml.safe_load(path.read_text())
    view = next(v for v in data["views"] if v["path"] == "energy")
    group = next(
        c
        for c in view["cards"]
        if c.get("type") == "conditional" and STATUS in str(c.get("conditions"))
    )
    return path, data, view, group


def test_existing_totals_charts_and_other_cards_remain_exactly_unchanged(dashboard):
    path, data, view, group = dashboard
    view["cards"].remove(group)
    digest = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    assert digest == BASELINES[path.name]


@pytest.mark.parametrize(
    "status",
    [
        None,
        "unknown",
        "unavailable",
        "disabled",
        "partial",
        "insufficient_days",
        "source_changed",
        "storage_paused",
        "no_price",
        "covered_so_far",
    ],
)
async def test_whole_group_follows_feature_status_not_amount_availability(
    hass, dashboard, status
):
    path, data, view, group = dashboard
    if status is not None:
        hass.states.async_set(STATUS, status)
    assert visible(group["conditions"], hass) == (
        status not in (None, "unknown", "unavailable", "disabled")
    )
    assert all(STATUS not in str(v) for v in data["views"] if v["path"] != "energy")
    month = next(
        i
        for i, c in enumerate(view["cards"])
        if c.get("title", c.get("heading")) in ("Den här månaden", "This month")
    )
    assert view["cards"][month + 2] is group


@pytest.mark.parametrize("amount", [None, "unknown", "unavailable", "0.00", "343.00"])
async def test_missing_is_hidden_zero_is_numeric_and_separation_note_always_visible(
    hass, dashboard, amount
):
    path, data, view, group = dashboard
    hass.states.async_set(
        STATUS, "partial", {"known_hours": 4, "expected_hours": 97, "observed_days": 3}
    )
    if amount is not None:
        hass.states.async_set(AMOUNT, amount, {"unit_of_measurement": "SEK"})
    cards = group["card"]["cards"]
    money = next(c for c in cards if c.get("type") == "conditional")
    assert visible(money["conditions"], hass) == (
        amount not in (None, "unknown", "unavailable")
    )
    assert money["card"]["tap_action"] == {"action": "more-info"}
    status = next(c for c in cards if c.get("entity") == STATUS)
    assert status["tap_action"] == {"action": "more-info"}
    rendered = Template(cards[-1]["content"], hass).async_render(parse_result=False)
    assert (
        "Ingår inte i total kostnad."
        if path.stem.endswith("-sv")
        else "Not included in total cost."
    ) in rendered
    assert ("4 / 97" in rendered) == ("clean" not in path.stem)
    assert (
        AMOUNT not in cards[-1]["content"]
    )  # Notes never replace missing money with zero.
