"""Visibility and truthful presentation for the optional dashboard groups."""

from pathlib import Path

from tests.test_dashboard_examples import _walk

import pytest
import yaml
from homeassistant.helpers.template import Template


DASHBOARDS = Path(__file__).parents[1] / "examples" / "dashboards"
CHANNELS = ("production", "grid_export", "household")
PERIODS = ("power", "today", "this_month")


def entity_id(channel, period):
    suffix = period
    if channel == "household":
        suffix = "demand_power" if period == "power" else f"energy_{period}"
    return f"sensor.electricity_pro_{channel}_{suffix}"


def matches(conditions, states):
    """Evaluate the state/and/or subset used here, with missing = unknown.

    Mirrors HA frontend checkStateCondition/checkOrCondition, rather than
    backend automation conditions (which have different missing-state rules).
    """

    def check(condition):
        if condition["condition"] == "or":
            return any(check(child) for child in condition["conditions"])
        if condition["condition"] == "and":
            return all(check(child) for child in condition["conditions"])
        assert condition["condition"] == "state"
        assert set(condition) == {"condition", "entity", "state_not"}
        return states.get(condition["entity"], "unknown") != condition["state_not"]

    return all(check(condition) for condition in conditions)


def visible_tiles(card, states):
    if card["type"] == "conditional":
        return (
            visible_tiles(card["card"], states)
            if matches(card["conditions"], states)
            else []
        )
    if card["type"] == "tile":
        return [card]
    return [
        tile for child in card.get("cards", []) for tile in visible_tiles(child, states)
    ]


@pytest.fixture(params=["", "-sv"])
def language_suffix(request):
    return request.param


@pytest.fixture(params=["electricity-pro.yaml", "electricity-pro-enhanced.yaml"])
def groups(request, language_suffix):
    dashboard = yaml.safe_load(
        (
            DASHBOARDS / request.param.replace(".yaml", f"{language_suffix}.yaml")
        ).read_text()
    )
    result = {}
    for channel in CHANNELS:
        for period, view_path in (
            ("power", "details"),
            ("today", "energy"),
            ("this_month", "energy"),
        ):
            view = next(v for v in dashboard["views"] if v["path"] == view_path)
            found = [
                card
                for card in _walk(view)
                if isinstance(card, dict)
                and card.get("type") == "conditional"
                and card.get("card", {}).get("type") == "vertical-stack"
                and entity_id(channel, period) in str(card["conditions"])
            ]
            assert len(found) == 1
            result[channel, period] = found[0]
    return result


@pytest.mark.parametrize(
    "path", sorted(DASHBOARDS.glob("*.yaml")), ids=lambda p: p.stem
)
@pytest.mark.parametrize(
    ("consumption", "time", "expected"),
    [
        (None, None, False),
        ("unknown", "unknown", False),
        ("unavailable", "unavailable", False),
        ("unknown", "unavailable", False),
        ("0", None, True),
        ("2.5", "2026-11-28T08:00:00+01:00", True),
        (None, "2026-11-28T08:00:00+01:00", True),
    ],
)
def test_monthly_peak_heading_requires_a_visible_value(
    path, consumption, time, expected
):
    """Hide an empty section while retaining known zero and either source."""
    details = next(
        v for v in yaml.safe_load(path.read_text())["views"] if v["path"] == "details"
    )
    heading = next(
        c
        for c in details["cards"]
        if c.get("type") == "conditional"
        and (c["card"].get("heading") or c["card"].get("title"))
        in ("Monthly peak hour", "Månadens topptimme")
    )
    states = {
        f"sensor.electricity_pro_monthly_peak_hour_{suffix}": state
        for suffix, state in (("consumption", consumption), ("time", time))
        if state is not None
    }
    assert matches(heading["conditions"], states) == expected


@pytest.mark.parametrize("state", [None, "unknown", "0", "1.5", "unavailable"])
@pytest.mark.parametrize("periods", [("power",), ("today", "this_month"), PERIODS])
@pytest.mark.parametrize("channel", CHANNELS)
def test_groups_handle_absence_zero_outages_and_independent_sources(
    groups, state, periods, channel
):
    states = {
        entity_id(channel, period): state for period in periods if state is not None
    }
    tiles = [tile for group in groups.values() for tile in visible_tiles(group, states)]
    expected = set(states) if state not in (None, "unknown") else set()
    assert {tile["entity"] for tile in tiles} == expected
    for (other_channel, period), group in groups.items():
        assert matches(group["conditions"], states) == (
            other_channel == channel
            and period in periods
            and state not in (None, "unknown")
        )


async def test_notes_are_partial_only_for_energy_and_do_not_infer_origin(
    hass, groups, language_suffix
):
    sv = bool(language_suffix)
    for (channel, period), group in groups.items():
        note = group["card"]["cards"][0]
        assert note["type"] == "markdown"
        for energy_configured in (False, True):
            if energy_configured:
                hass.states.async_set(entity_id(channel, "today"), "unavailable")
            text = Template(note["content"], hass).async_render(parse_result=False)
            assert (
                ("Delvis uppmätt energi" if sv else "Partial energy totals") in text
            ) == (period != "power")
            assert ("Om mätning av energiflöden" if sv else "Flow details") in text
            assert len(text.split()) < 55
            if channel == "production":
                assert (
                    "exklusive batteriurladdning"
                    if sv
                    else "excluding battery discharge"
                ) in text
            elif channel == "grid_export":
                assert (
                    "energi från ett batteri kan ingå"
                    if sv
                    else "may include a battery"
                ) in text
                assert "solar export" not in text.lower()
            else:
                assert (
                    "exklusive batteriladdning" if sv else "excluding battery charging"
                ) in text
                assert ("inte elnätsimport" if sv else "Not grid import") in text


def test_both_channels_visible_without_new_dependencies_or_calculations(
    groups, language_suffix
):
    states = {
        entity_id(channel, period): "0" for channel in CHANNELS for period in PERIODS
    }
    tiles = [tile for group in groups.values() for tile in visible_tiles(group, states)]
    assert len(tiles) == 9
    for tile in tiles:
        assert tile["type"] == "tile"
        assert tile["tap_action"] == {"action": "more-info"}
        assert ("(delvis uppmätt)" if language_suffix else "(partial)") in tile[
            "name"
        ] or tile["entity"].endswith("_power")
    for group in groups.values():
        # Export energy shares a group with its existing monetary card; the
        # measured-energy note and native tile still perform no calculations.
        note = group["card"]["cards"][0]
        assert "custom:" not in str(note)
        assert "float" not in str(note)
        assert "revenue" not in str(note)
