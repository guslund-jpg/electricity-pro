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
    # Reviewed non-demand cards, including v2/v3 chart presentation.
    # Standard retains the original d96e9ed baseline.
    "electricity-pro-enhanced.yaml": "571f5dca7d79784b64f66b327246e447ac94f06422517d4ed69369735a39fa66",
    "electricity-pro-enhanced-clean-sv.yaml": "bc5f6a70062e5f1525ef688b7e537f6ad287e113ede8bd410d0d1a4d9bed6d79",
    "electricity-pro.yaml": "2d8ee46114dbe67cf93a82fdfde7f9ac2518628a0659ee05500966d10f62c119",
    "electricity-pro-enhanced-clean.yaml": "1104962652514587dbe9a613179ba584c6be639bc3f11aee2ffe60d5bd1e3c4c",
    "electricity-pro-enhanced-sv.yaml": "23e2b2715b79ea23565fe60f0d7b7d29fafae0ae0c89c617eb4ce705a00a635f",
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
