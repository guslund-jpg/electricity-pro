"""Validation tests for the optional energy flow card examples."""

from pathlib import Path
import re

import pytest
import yaml

CARDS = Path(__file__).parents[1] / "examples" / "cards"
ENGLISH = CARDS / "power-flow-card-plus.yaml"
SWEDISH = CARDS / "power-flow-card-plus-sv.yaml"
POWER = "sensor.electricity_pro_current_power"
MISSING = ["unavailable", "unknown"]


def _load(path: Path) -> tuple[dict, dict]:
    """Return the message and the flow card."""
    stack = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert stack["type"] == "vertical-stack"
    message, flow = stack["cards"]
    return message, flow


@pytest.mark.parametrize("path", [ENGLISH, SWEDISH], ids=lambda p: p.stem)
def test_missing_power_shows_a_message_instead_of_zero(path: Path) -> None:
    message, flow = _load(path)
    assert message["type"] == "markdown"
    assert message["visibility"] == [
        {"condition": "state", "entity": POWER, "state": MISSING}
    ]
    assert flow["type"] == "custom:power-flow-card-plus"
    assert flow["visibility"] == [
        {"condition": "state", "entity": POWER, "state_not": MISSING}
    ]


@pytest.mark.parametrize("path", [ENGLISH, SWEDISH], ids=lambda p: p.stem)
def test_devices_hide_when_missing_but_keep_a_real_zero(path: Path) -> None:
    _, flow = _load(path)
    devices = flow["entities"]["individual"]
    assert 1 <= len(devices) <= 4
    for device in devices:
        assert device["display_zero"] is True
        assert device["visibility"] == [
            {
                "condition": "state",
                "entity": device["entity"],
                "state_not": MISSING,
            }
        ]


def test_only_labels_differ_between_languages() -> None:
    def normalized(path: Path) -> tuple[dict, dict]:
        message, flow = _load(path)
        message["content"] = ""
        entities = flow["entities"]
        for item in (entities["grid"], entities["home"], *entities["individual"]):
            assert item["name"]
            item["name"] = ""
        return message, flow

    assert normalized(ENGLISH) == normalized(SWEDISH)


@pytest.mark.parametrize("path", [ENGLISH, SWEDISH], ids=lambda p: p.stem)
def test_example_uses_only_generic_entities(path: Path) -> None:
    entities = set(re.findall(r"sensor\.\w+", path.read_text(encoding="utf-8")))
    assert entities == {
        POWER,
        "sensor.electricity_pro_effective_price",
        "sensor.electricity_pro_current_cost_rate",
        "sensor.heat_pump_power",
        "sensor.dishwasher_power",
    }


def test_guide_snippets_are_valid_yaml() -> None:
    guide = (CARDS / "README.md").read_text(encoding="utf-8")
    snippets = re.findall(r"```yaml\n(.*?)```", guide, re.DOTALL)
    assert len(snippets) == 4
    assert all(isinstance(yaml.safe_load(item), dict) for item in snippets)
