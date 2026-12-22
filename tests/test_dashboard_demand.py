"""Both demand groups preserve existing cost cards and qualify missing data."""

import hashlib
import json
from pathlib import Path

from homeassistant.helpers.template import Template
import pytest
import yaml

from tests.test_dashboard_export_compensation import visible
from tests.test_dashboard_examples import _walk

ROOT = Path(__file__).parents[1] / "examples/dashboards"
STATUS = "sensor.electricity_pro_demand_charge_status"
AMOUNT = "sensor.electricity_pro_demand_charge_estimate_this_month"
BASELINES = {
    "electricity-pro-enhanced-clean-sv.yaml": "56131f943da8dea2ab559b1fb0d5d40f33ccf58233957603dfe84eba870ba2b1",
    "electricity-pro-enhanced-clean.yaml": "49b8de9bcb39079a06681ad46f4cd435f04b0343d095119a8f28567b99188834",
}


@pytest.fixture(params=sorted(ROOT.glob("*.yaml")), ids=lambda p: p.stem)
def dashboard(request):
    path = request.param
    data = yaml.safe_load(path.read_text())
    view = next(v for v in data["views"] if v["path"] == "energy")
    group = next(
        c
        for c in _walk(view)
        if isinstance(c, dict)
        and c.get("type") == "conditional"
        and STATUS in str(c.get("conditions"))
    )
    return path, data, view, group


def test_other_views_remain_identical(dashboard):
    path, data, view, group = dashboard
    data["views"] = [v for v in data["views"] if v["path"] != "energy"]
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
    assert view["sections"][4]["cards"][0]["cards"] == [group]
    assert view["sections"][4]["visibility"] == group["conditions"]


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
    assert "4 / 97" in rendered
    assert (
        AMOUNT not in cards[-1]["content"]
    )  # Notes never replace missing money with zero.
