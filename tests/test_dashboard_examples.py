"""Validation tests for the published dashboard examples."""

from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
import re
from typing import Any

import yaml
import pytest
from homeassistant.helpers.template import Template


DASHBOARD_EXAMPLES = Path(__file__).parents[1] / "examples" / "dashboards"
MONTHLY_TOTAL = "sensor.electricity_pro_total_cost_estimate_this_month"
DASHBOARDS_WITH_NOTES = sorted(DASHBOARD_EXAMPLES.glob("*.yaml"))

DASHBOARDS_WITH_COST_DETAILS = sorted(DASHBOARD_EXAMPLES.glob("*.yaml"))


def _language(path, english, swedish):
    """Select the expected user-facing assertion for each maintained example."""
    return swedish if path.stem.endswith("-sv") else english


def _monthly_cost_note(hass, path):
    dashboard = yaml.safe_load(path.read_text())
    note = next(
        card["content"]
        for card in _walk(dashboard)
        if isinstance(card, dict)
        and card.get("type") == "markdown"
        and MONTHLY_TOTAL in card["content"]
    )
    return Template(note, hass).async_render(parse_result=False)


def _cost_line(path, label, amount, currency, *, strong=False, bullet=False):
    """Assert the displayed amount in the monthly cost table."""
    emphasis = "**" if strong else ""
    return f"| {emphasis}{label}{emphasis} | {emphasis}{amount}{emphasis} |"


@pytest.mark.parametrize("coverage", ["partial", "unverified", "tracked"])
async def test_dashboard_coverage_notes_render(hass, coverage) -> None:
    """Render both dashboards against real HA templates and representative states."""
    hass.states.async_set(
        "sensor.electricity_pro_cost_today",
        "0.48",
        {
            "source": "local_estimate",
            "priced_energy_kwh": "0.2",
        },
    )
    hass.states.async_set(
        "sensor.electricity_pro_cost_this_month",
        "0.48",
        {
            "source": "local_estimate",
            "priced_energy_kwh": "0.2",
        },
    )
    hass.states.async_set(
        "sensor.electricity_pro_consumption_weighted_average_price_today",
        "2.97",
        {
            "source": "local_estimate",
            "priced_energy_kwh": "0.18",
        },
    )
    hass.states.async_set(
        "sensor.electricity_pro_energy_this_month",
        "0.55",
        {
            "coverage": coverage,
            "tracking_started_at": "2026-09-14T12:00:00+00:00",
        },
    )
    for path in DASHBOARDS_WITH_NOTES:
        dashboard = yaml.safe_load(path.read_text())
        cards = [
            item
            for item in _walk(dashboard)
            if isinstance(item, dict) and item.get("type") == "markdown"
        ]
        rendered = "\n".join(
            str(Template(card["content"], hass).async_render(parse_result=False))
            for card in cards
        )
        assert (
            _language(
                path, "Partial supplier estimate", "Delvis beräknad elhandelskostnad"
            )
            in rendered
        )
        assert "0.2" in rendered
        assert (
            _language(
                path, "Cost & coverage details", "Om kostnader och mätningens täckning"
            )
            in rendered
        )
        assert (
            _language(path, "Partial monthly energy", "Delvis uppmätt månadsenergi")
            in rendered
        ) == (coverage == "partial")
        assert (
            _language(path, "Unverified monthly energy", "Ej verifierad månadsenergi")
            in rendered
        ) == (coverage == "unverified")
        names = {
            item.get("name") for item in _walk(dashboard) if isinstance(item, dict)
        }
        assert _language(path, "Supplier cost today", "Elhandelskostnad i dag") in names
        assert (
            _language(
                path, "Supplier cost this month", "Elhandelskostnad den här månaden"
            )
            in names
        )
        assert _language(path, "Cost today", "Kostnad i dag") not in names
        entity_cards = [
            item["entity"]
            for item in _walk(dashboard)
            if isinstance(item, dict)
            and item.get("type") in {"tile", "custom:mushroom-entity-card"}
        ]
        for suffix in ("today", "this_month"):
            assert entity_cards.index(
                "sensor.electricity_pro_total_cost_estimate_" + suffix
            ) < entity_cards.index("sensor.electricity_pro_cost_" + suffix)


async def test_household_dashboard_notes_explain_missing_fixed_fees(hass) -> None:
    hass.states.async_set(
        "sensor.electricity_pro_total_cost_estimate_today",
        "2",
        {
            "missing_components": ["fixed_supplier_fee", "fixed_grid_fee"],
        },
    )
    for path in DASHBOARDS_WITH_NOTES:
        dashboard = yaml.safe_load(path.read_text())
        rendered = "\n".join(
            Template(item["content"], hass).async_render(parse_result=False)
            for item in _walk(dashboard)
            if isinstance(item, dict) and item.get("type") == "markdown"
        )
        assert (
            _language(
                path,
                "fixed supplier fee, fixed grid fee",
                "fast elhandelsavgift, fast elnätsavgift",
            )
            in rendered
        )
        assert (
            _language(
                path,
                "Demand/other unconfigured charges excluded",
                "Effektavgifter och andra ej konfigurerade avgifter ingår inte",
            )
            in rendered
        )


@pytest.mark.parametrize("split", [False, True], ids=["legacy", "split"])
@pytest.mark.parametrize(
    ("state", "fixed_fees", "missing", "expected_fixed"),
    [
        (
            "275",
            "35",
            ["fixed_grid_fee"],
            (
                "Known fixed fees so far** 35.00 EUR",
                "Kända fasta avgifter hittills** 35,00 EUR",
            ),
        ),
        (
            "240",
            "0",
            [],
            (
                "Known fixed fees so far** 0.00 EUR",
                "Kända fasta avgifter hittills** 0,00 EUR",
            ),
        ),
        (
            "240",
            "0",
            ["fixed_supplier_fee", "fixed_grid_fee"],
            (
                "Fixed fees so far** Not available",
                "Fasta avgifter hittills** Uppgift saknas",
            ),
        ),
        ("unavailable", "35", ["fixed_grid_fee"], None),
    ],
    ids=["one-missing-fee", "known-zero", "both-missing-fees", "unavailable"],
)
async def test_monthly_dashboard_cost_breakdown(
    hass, state, fixed_fees, missing, expected_fixed, split
) -> None:
    """Render the breakdown without confusing missing amounts with zero."""
    attributes = {
        "variable_cost": "240",
        "accrued_fixed_fees": fixed_fees,
        "unit_of_measurement": "EUR",
        "priced_energy_kwh": "160",
        "missing_components": missing,
    }
    supplier = None if "fixed_supplier_fee" in missing else fixed_fees
    grid = None if "fixed_grid_fee" in missing else "0"
    if split:
        attributes["accrued_fixed_fee_breakdown"] = {"supplier": supplier, "grid": grid}
        attributes["variable_cost_breakdown"] = None
    hass.states.async_set(MONTHLY_TOTAL, state, attributes)
    for path in DASHBOARDS_WITH_COST_DETAILS:
        rendered = _monthly_cost_note(hass, path)
        assert (
            _language(path, "Breakdown not yet available", "Uppdelning saknas ännu")
            in rendered
        ) == (state != "unavailable")
        assert "kWh with a breakdown" not in rendered
        assert "kWh med uppdelning" not in rendered
        show_missing_note = bool(missing) and (not split or state == "unavailable")
        assert (
            _language(path, "**Missing:**", "**Saknas:**") in rendered
        ) == show_missing_note
        if expected_fixed is None:
            assert "EUR" not in rendered
            assert "160.0 kWh" not in rendered
            assert (
                _language(
                    path, "Fixed supplier fee so far", "Fast elhandelsavgift hittills"
                )
                not in rendered
            )
        else:
            assert (
                _cost_line(
                    path,
                    _language(path, "Variable cost", "Rörlig kostnad"),
                    _language(path, "240.00", "240,00"),
                    "EUR",
                    strong=True,
                )
                in rendered
            )
            if split:
                labels_and_amounts = (
                    (
                        "Fixed supplier fee so far",
                        "Fast elhandelsavgift hittills",
                        supplier,
                    ),
                    ("Fixed grid fee so far", "Fast elnätsavgift hittills", grid),
                )
                for en, sv, fee in labels_and_amounts:
                    amount = (
                        _language(path, "Not available", "Uppgift saknas")
                        if fee is None
                        else _language(path, f"{fee}.00 EUR", f"{fee},00 EUR")
                    )
                    assert (
                        _cost_line(
                            path,
                            _language(path, en, sv),
                            amount.removesuffix(" EUR"),
                            "EUR",
                        )
                        in rendered
                    )
            else:
                if "enhanced" in path.stem:
                    both_missing = (
                        "fixed_supplier_fee" in missing and "fixed_grid_fee" in missing
                    )
                    label = (
                        _language(path, "Fixed fees so far", "Fasta avgifter hittills")
                        if both_missing
                        else _language(
                            path,
                            "Known fixed fees so far",
                            "Kända fasta avgifter hittills",
                        )
                    )
                    amount = (
                        _language(path, "Not available", "Uppgift saknas")
                        if both_missing
                        else _language(
                            path,
                            f"{float(fixed_fees):.2f}",
                            f"{float(fixed_fees):.2f}".replace(".", ","),
                        )
                    )
                    assert _cost_line(path, label, amount, "EUR") in rendered
                else:
                    assert _language(path, *expected_fixed) in rendered
            assert (
                _language(path, "160.0 kWh priced", "160.0 kWh prissatta") in rendered
            )


@pytest.mark.parametrize(
    ("gross", "net", "vat"),
    [
        ("2.95", "1.00", "0.25"),
        (None, "1.00", "0.25"),
        ("4.20", None, None),
        ("0.00", "0.00", "0.00"),
        ("-2.95", "-1.00", "-0.25"),
    ],
    ids=["mixed", "net-only", "legacy-gross-only", "mixed-zero", "mixed-negative"],
)
async def test_monthly_dashboard_itemizes_only_known_vat(hass, gross, net, vat):
    """Explain separate spot-cost intervals while retaining supplied amounts."""
    lines = {
        key: value
        for key, value in (
            ("market_energy", gross),
            ("market_energy_excluding_vat", net),
            ("vat", vat),
        )
        if value is not None
    }
    total = str(sum(map(Decimal, lines.values())))
    breakdown = {
        "display": {"total": total, "lines": {"market_energy": total}},
        "priced_energy_kwh": "2",
    }
    if vat is not None:
        breakdown["vat_display"] = {"total": total, "lines": lines}
    hass.states.async_set(
        MONTHLY_TOTAL,
        total,
        {
            "variable_cost": total,
            "accrued_fixed_fees": "0",
            "unit_of_measurement": "SEK",
            "variable_cost_breakdown": breakdown,
        },
    )
    for path in DASHBOARDS_WITH_COST_DETAILS:
        rendered = _monthly_cost_note(hass, path)
        rows = (
            ("Spot cost (excl. VAT)", "Spotkostnad (exkl. moms)", net),
            (
                "Spot cost (VAT not itemized)",
                "Spotkostnad (moms ej särredovisad)",
                gross,
            ),
            ("VAT on specified items", "Moms på specificerade poster", vat),
        )
        for english, swedish, amount in rows:
            label = _language(path, english, swedish)
            if amount is None:
                prefix = f"| {label} |" if "enhanced" in path.stem else f"- {label}"
                assert prefix not in rendered
            else:
                value = _language(path, amount, amount.replace(".", ","))
                assert (
                    rendered.count(_cost_line(path, label, value, "SEK", bullet=True))
                    == 1
                )
        explanation = _language(
            path,
            "The spot cost rows cover different consumption intervals.",
            "Spotkostnadsraderna gäller olika förbrukningsintervall.",
        )
        assert (explanation in rendered) == (gross is not None and net is not None)
        if gross is not None and net is not None:
            assert (
                _language(
                    path,
                    "include VAT and are not included in the VAT row.",
                    "inkluderar moms och ingår inte i momsraden.",
                )
                in rendered
            )
        assert (
            _cost_line(
                path,
                _language(path, "Variable cost", "Rörlig kostnad"),
                _language(path, total, total.replace(".", ",")),
                "SEK",
                strong=True,
            )
            in rendered
        )


@pytest.mark.parametrize("adjustment", ["-0.01", "+0.01", None])
async def test_monthly_dashboard_shows_total_estimate_rounding(hass, adjustment):
    lines = {"variable": "633.09", "supplier": "15.26", "grid": "186.83"}
    total = Decimal("835.18") + Decimal(adjustment or 0)
    if adjustment is not None:
        lines["rounding_adjustment"] = adjustment
    hass.states.async_set(
        MONTHLY_TOTAL,
        str(total),
        {
            "variable_cost": "633.09",
            "accrued_fixed_fees": "202.09",
            "accrued_fixed_fee_breakdown": {"supplier": "15.26", "grid": "186.83"},
            "monthly_cost_display": {"total": str(total), "lines": lines},
            "unit_of_measurement": "SEK",
        },
    )
    for path in DASHBOARDS_WITH_COST_DETAILS:
        rendered = _monthly_cost_note(hass, path)
        label = _language(
            path, "Total estimate rounding", "Avrundning av totalestimatet"
        )
        if adjustment is None:
            assert label not in rendered
        else:
            amount = _language(path, adjustment, adjustment.replace(".", ","))
            assert _cost_line(path, label, amount, "SEK") in rendered
            assert (
                _cost_line(
                    path,
                    _language(path, "Total estimate", "Totalestimat"),
                    _language(path, str(total), str(total).replace(".", ",")),
                    "SEK",
                    strong=True,
                )
                in rendered
            )


@pytest.mark.parametrize(
    ("rows", "covered"),
    [
        (
            (
                (
                    "supplier_price",
                    "52.00",
                    "Combined supplier price",
                    "Samlat elhandelspris",
                ),
                ("energy_tax", "18.00", "Energy tax", "Energiskatt"),
                (
                    "variable_grid_fee",
                    "9.00",
                    "Variable grid fee",
                    "Rörlig elnätsavgift",
                ),
                (
                    "unallocated_cost",
                    "20.00",
                    "Earlier unsplit cost",
                    "Äldre ospecificerad kostnad",
                ),
                ("rounding_adjustment", "+0.02", "Rounding", "Avrundning"),
            ),
            "60",
        ),
        (
            (
                (
                    "market_energy",
                    "-4.00",
                    "Spot cost (VAT not itemized)",
                    "Spotkostnad (moms ej särredovisad)",
                ),
                ("supplier_markup", "0.00", "Supplier markup", "Elhandelspåslag"),
            ),
            "80",
        ),
        (
            (
                (
                    "bundled_price",
                    "52.00",
                    "Combined variable price",
                    "Samlat rörligt pris",
                ),
            ),
            "80",
        ),
    ],
    ids=["partial-breakdown", "separate-rates", "complete-price"],
)
async def test_monthly_dashboard_shows_variable_lines_and_coverage(hass, rows, covered):
    lines = {key: amount for key, amount, _, _ in rows}
    total = str(sum(map(Decimal, lines.values())))
    hass.states.async_set(
        MONTHLY_TOTAL,
        total,
        {
            "variable_cost": total,
            "variable_cost_breakdown": {
                "display": {"total": total, "lines": lines},
                "priced_energy_kwh": covered,
            },
            "accrued_fixed_fees": "0",
            "unit_of_measurement": "EUR",
            "priced_energy_kwh": "80",
        },
    )
    for path in DASHBOARDS_WITH_COST_DETAILS:
        rendered = _monthly_cost_note(hass, path)
        assert (
            _cost_line(
                path,
                _language(path, "Variable cost", "Rörlig kostnad"),
                _language(path, total, total.replace(".", ",")),
                "EUR",
                strong=True,
            )
            in rendered
        )
        assert (
            _language(
                path,
                f"80.0 kWh priced, of which {covered}.0 kWh with a breakdown",
                f"80.0 kWh prissatta, varav {covered}.0 kWh med uppdelning",
            )
            in rendered
        )
        expected_rows = [
            _cost_line(
                path,
                _language(path, en, sv),
                _language(path, amount, amount.replace(".", ",")),
                "EUR",
                bullet=True,
            )
            for _, amount, en, sv in rows
        ]
        assert all(rendered.count(row) == 1 for row in expected_rows)
        assert [rendered.index(row) for row in expected_rows] == sorted(
            rendered.index(row) for row in expected_rows
        )


async def test_cost_notes_remain_compact_and_prioritize_household_coverage(
    hass,
) -> None:
    """Keep the normal household summaries short instead of repeating the guide."""
    for suffix in ("today", "this_month"):
        hass.states.async_set(
            "sensor.electricity_pro_total_cost_estimate_" + suffix,
            "25",
            {
                "variable_cost": "20",
                "accrued_fixed_fees": "5",
                "accrued_fixed_fee_breakdown": {"supplier": "3", "grid": "2"},
                "unit_of_measurement": "EUR",
                "priced_energy_kwh": "2.09",
                "missing_components": [],
            },
        )
        hass.states.async_set(
            "sensor.electricity_pro_cost_" + suffix,
            "4",
            {
                "source": "local_estimate",
                "priced_energy_kwh": "1.23",
            },
        )
    hass.states.async_set(
        "sensor.electricity_pro_energy_this_month",
        "2.47",
        {
            "coverage": "partial",
            "tracking_started_at": "2026-09-14T21:08:00+02:00",
        },
    )
    for path in DASHBOARDS_WITH_NOTES:
        dashboard = yaml.safe_load(path.read_text())
        notes = [
            item
            for item in _walk(dashboard)
            if isinstance(item, dict)
            and item.get("type") == "markdown"
            and "docs/guides/costs-and-pricing.md" in item.get("content", "")
        ]
        assert len(notes) >= 2
        for note in notes:
            text = Template(note["content"], hass).async_render(parse_result=False)
            assert _language(path, "2.09 kWh priced", "2.09 kWh prissatta") in text
            assert "1.23" not in text
            assert (
                len(
                    " ".join(
                        line for line in text.splitlines() if not line.startswith("|")
                    ).split()
                )
                <= 55
            )
            assert "docs/guides/costs-and-pricing.md" in text


async def test_dashboard_notes_do_not_call_external_costs_local_estimates(hass) -> None:
    """Absent attributes and provider totals render without misleading warnings."""
    hass.states.async_set("sensor.electricity_pro_cost_today", "50")
    for path in DASHBOARDS_WITH_NOTES:
        dashboard = yaml.safe_load(path.read_text())
        for card in _walk(dashboard):
            if isinstance(card, dict) and card.get("type") == "markdown":
                rendered = Template(card["content"], hass).async_render(
                    parse_result=False
                )
                assert (
                    _language(path, "Partial estimate", "Delvis beräknad kostnad")
                    not in rendered
                )
                assert (
                    _language(
                        path,
                        "Partial supplier estimate",
                        "Delvis beräknad elhandelskostnad",
                    )
                    not in rendered
                )
                assert (
                    _language(
                        path, "Unverified monthly energy", "Ej verifierad månadsenergi"
                    )
                    not in rendered
                )


def _walk(value: Any) -> Iterator[Any]:
    """Yield every nested value from a YAML document."""
    yield value
    if isinstance(value, dict):
        for child in value.values():
            yield from _walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk(child)


def test_dashboard_condition_state_not_is_scalar() -> None:
    """Home Assistant conditional cards require one state_not value."""
    for dashboard_path in DASHBOARD_EXAMPLES.glob("*.yaml"):
        dashboard = yaml.safe_load(dashboard_path.read_text(encoding="utf-8"))
        invalid = [
            item
            for item in _walk(dashboard)
            if isinstance(item, dict)
            and "state_not" in item
            and not isinstance(item["state_not"], str)
        ]
        assert not invalid, f"{dashboard_path.name} contains invalid state_not values"


@pytest.mark.parametrize("path", sorted(DASHBOARD_EXAMPLES.glob("*.yaml")))
def test_clean_dashboard_covers_core_measurements_and_insights(path) -> None:
    """Both maintained languages retain the core readings and chart dependencies."""
    assert {p.name for p in DASHBOARD_EXAMPLES.glob("*.yaml")} == {
        "electricity-pro-enhanced-clean.yaml",
        "electricity-pro-enhanced-clean-sv.yaml",
    }
    dashboard = yaml.safe_load(path.read_text(encoding="utf-8"))
    entity_ids = _referenced_entity_ids(dashboard)

    assert {
        "sensor.electricity_pro_current_power",
        "sensor.electricity_pro_current_market_price",
        "sensor.electricity_pro_current_supplier_price",
        "sensor.electricity_pro_effective_price",
        "sensor.electricity_pro_current_cost_rate",
        "sensor.electricity_pro_energy_today",
        "sensor.electricity_pro_cost_today",
        "sensor.electricity_pro_consumption_weighted_average_price_today",
        "sensor.electricity_pro_average_power_today",
        "sensor.electricity_pro_peak_power_today",
        "sensor.electricity_pro_peak_power_time_today",
        "sensor.electricity_pro_energy_this_month",
        "sensor.electricity_pro_cost_this_month",
        "binary_sensor.electricity_pro_good_time_to_use_electricity",
    } <= entity_ids

    assert {"custom:mushroom-template-card", "custom:apexcharts-card"} <= {
        str(item.get("type")) for item in _walk(dashboard) if isinstance(item, dict)
    }


@pytest.mark.parametrize("path", sorted(DASHBOARD_EXAMPLES.glob("*.yaml")))
def test_dashboard_tabs_group_daily_price_and_electrical_cards(path: Path) -> None:
    """Users can find the same kinds of cards in each localized layout."""
    views = yaml.safe_load(path.read_text(encoding="utf-8"))["views"]
    assert [view["path"] for view in views] == [
        "overview",
        "prices",
        "energy",
        "details",
    ]
    assert [view["title"] for view in views] == _language(
        path,
        ["Overview", "Prices", "Energy and costs", "Electrical Details"],
        ["Översikt", "Priser", "Energi och kostnader", "Eldetaljer"],
    )
    overview, prices, energy, details = map(_referenced_entity_ids, views)
    assert {
        "sensor.electricity_pro_current_power",
        "sensor.electricity_pro_effective_price",
        "sensor.electricity_pro_current_cost_rate",
    } <= overview
    cheapest = {
        f"sensor.electricity_pro_cheapest_{hours}h_window_{suffix}"
        for hours in (1, 2, 3)
        for suffix in ("start", "average_effective_price")
    }
    assert cheapest <= prices
    # The overview keeps the shortest and longest windows, each with its price.
    assert {entity for entity in cheapest if "_2h_" not in entity} <= overview
    assert {
        "sensor.electricity_pro_cheapest_1h_window_start",
        "sensor.electricity_pro_current_market_price",
    } <= prices
    assert {
        MONTHLY_TOTAL,
        "sensor.electricity_pro_energy_today",
        "sensor.electricity_pro_total_cost_estimate_today",
        "sensor.electricity_pro_export_compensation_today",
        "sensor.electricity_pro_energy_this_month",
        "sensor.electricity_pro_export_compensation_this_month",
    } <= energy
    assert {
        "sensor.electricity_pro_peak_power_time_today",
        "sensor.electricity_pro_monthly_peak_hour_consumption",
        "sensor.electricity_pro_current_l1",
        "sensor.electricity_pro_voltage_l3",
    } <= details
    assert MONTHLY_TOTAL not in overview | prices | details
    assert {entity for entity in overview if entity.endswith("_today")} == {
        "sensor.electricity_pro_total_cost_estimate_today",
        "sensor.electricity_pro_energy_today",
        "sensor.electricity_pro_consumption_weighted_average_price_today",
    }
    for channel in ("production", "grid_export", "household_energy"):
        daily = f"sensor.electricity_pro_{channel}_today"
        monthly = f"sensor.electricity_pro_{channel}_this_month"
        assert daily in energy and daily not in overview | prices | details
        assert monthly in energy and monthly not in overview | prices | details
    assert all(view["type"] == "sections" for view in views)
    assert all(view["max_columns"] == 2 for view in views)
    # History reads left to right into the upcoming prices.
    history, upcoming = [
        next(c for c in section["cards"] if c["type"] == "custom:apexcharts-card")
        for section in views[1]["sections"][1:]
    ]
    assert len(history["series"]) == 3 and "now" not in history
    assert upcoming["now"]["show"] is True
    assert all("column_span" not in s for s in views[1]["sections"][1:])
    assert all(
        chart["apex_config"]["chart"]["height"] == 420 for chart in (history, upcoming)
    )
    electrical = views[3]["sections"]
    assert "sensor.electricity_pro_current_l1" in _walk_entity_ids(electrical[0])
    assert "sensor.electricity_pro_peak_power_today" in _walk_entity_ids(electrical[1])
    power_charts = [
        view["path"]
        for view in views
        for card in _walk(view)
        if isinstance(card, dict)
        and card.get("type") in {"history-graph", "custom:apexcharts-card"}
        and "sensor.electricity_pro_current_power" in _walk_entity_ids(card)
    ]
    assert power_charts == ["overview", "details", "details"]


def _referenced_entity_ids(value: Any) -> set[str]:
    """Entities a card shows directly or reads in its templates."""
    return {
        entity
        for item in _walk(value)
        if isinstance(item, str)
        for entity in re.findall(r"(?:binary_)?sensor\.electricity_pro_\w+", item)
    }


def _walk_entity_ids(value: Any) -> Iterator[str]:
    for item in _walk(value):
        if isinstance(item, dict) and isinstance(item.get("entity"), str):
            yield item["entity"]


def test_enhanced_dashboard_live_header_precision() -> None:
    """Enhanced live charts use readable power and price precision."""
    dashboard = yaml.safe_load(
        (DASHBOARD_EXAMPLES / "electricity-pro-enhanced-clean.yaml").read_text(
            encoding="utf-8"
        )
    )
    series_by_entity = {
        series["entity"]: series
        for item in _walk(dashboard)
        if isinstance(item, dict) and isinstance(item.get("series"), list)
        for series in item["series"]
        if isinstance(series, dict) and "entity" in series
    }

    assert (
        series_by_entity["sensor.electricity_pro_current_power"]["float_precision"] == 0
    )
    for entity_id in (
        "sensor.electricity_pro_current_market_price",
        "sensor.electricity_pro_current_supplier_price",
        "sensor.electricity_pro_effective_price",
    ):
        assert series_by_entity[entity_id]["float_precision"] == 2


def test_enhanced_dashboard_advice_formats_effective_price_to_two_decimals() -> None:
    """Enhanced advice card should not expose raw effective-price precision."""
    dashboard = yaml.safe_load(
        (DASHBOARD_EXAMPLES / "electricity-pro-enhanced-clean.yaml").read_text(
            encoding="utf-8"
        )
    )
    advice = dashboard["views"][0]["header"]["card"]["content"]
    assert "binary_sensor.electricity_pro_good_time_to_use_electricity" in advice
    assert "'%.2f' | format" in advice


def test_enhanced_dashboard_spot_price_presentation() -> None:
    """Enhanced dashboard compares and previews provider-independent prices."""
    dashboard = yaml.safe_load(
        (DASHBOARD_EXAMPLES / "electricity-pro-enhanced-clean.yaml").read_text(
            encoding="utf-8"
        )
    )
    charts = [
        item
        for item in _walk(dashboard)
        if isinstance(item, dict) and item.get("type") == "custom:apexcharts-card"
    ]

    comparison = next(chart for chart in charts if len(chart["series"]) == 3)
    assert comparison["yaxis"][0]["min"] == "~0"
    assert [series["entity"] for series in comparison["series"]] == [
        "sensor.electricity_pro_current_market_price",
        "sensor.electricity_pro_current_supplier_price",
        "sensor.electricity_pro_effective_price",
    ]

    forecast = [chart for chart in charts if "now" in chart][-1]
    assert forecast["graph_span"] == "60h"
    assert forecast["span"] == {"start": "day"}
    assert forecast["yaxis"][0]["min"] == "~0"
    assert forecast["update_delay"] == "3s"
    # Interval polling can leave ApexCharts 2.2.3 busy before initialization.
    # Keep the forecast on the default entity-driven update path.
    assert "update_interval" not in forecast
    assert forecast["now"]["show"] is True
    assert forecast["apex_config"]["chart"] == {
        "height": 420,
        "animations": {"enabled": False},
        "redrawOnParentResize": True,
        "redrawOnWindowResize": True,
    }
    assert forecast["series"][0]["curve"] == "stepline"
    assert "entity.attributes.forecast" in forecast["series"][0]["data_generator"]


def test_enhanced_dashboard_phase_current_gauges_share_20a_scale() -> None:
    """Phase-current gauges should use one comparable example scale."""
    dashboard = yaml.safe_load(
        (DASHBOARD_EXAMPLES / "electricity-pro-enhanced-clean.yaml").read_text(
            encoding="utf-8"
        )
    )
    cards_by_entity = {
        item["entity"]: item
        for item in _walk(dashboard)
        if isinstance(item, dict)
        and item.get("type") == "gauge"
        and str(item.get("entity", "")).startswith("sensor.electricity_pro_current_l")
    }

    expected_entities = {
        "sensor.electricity_pro_current_l1",
        "sensor.electricity_pro_current_l2",
        "sensor.electricity_pro_current_l3",
    }
    assert cards_by_entity.keys() == expected_entities
    for card in cards_by_entity.values():
        assert card["min"] == 0
        assert card["max"] == 20
        assert card["needle"] is True
        assert card["severity"] == {"green": 0, "yellow": 14, "red": 18}


def _dashboard_templates(path: Path) -> list[str]:
    return [
        text
        for text in _walk(yaml.safe_load(path.read_text(encoding="utf-8")))
        if isinstance(text, str) and ("{{" in text or "{%" in text)
    ]


@pytest.mark.parametrize("path", sorted(DASHBOARD_EXAMPLES.glob("*.yaml")))
@pytest.mark.parametrize("state", [None, "unknown", "unavailable"])
async def test_dashboard_templates_never_show_missing_readings_as_zero(
    hass, path, state
) -> None:
    """The headline, windows and voltages show a dash when nothing is known."""
    views = yaml.safe_load(path.read_text(encoding="utf-8"))["views"]
    if state is not None:
        for entity in _referenced_entity_ids(views):
            hass.states.async_set(entity, state)
    for text in _dashboard_templates(path):
        # Mushroom passes the card's own entity to its templates.
        Template(text, hass).async_render({"entity": MONTHLY_TOTAL}, parse_result=False)

    def render(text):
        return Template(text, hass).async_render(parse_result=False)

    header = render(views[0]["header"]["card"]["content"])
    assert ">–<" in header and "0.00" not in header and "0,00" not in header
    voltage = next(
        c for c in _walk(views[3]) if isinstance(c, dict) and c.get("text_only")
    )
    assert render(voltage["content"]).endswith("L1 – · L2 – · L3 –")
    window = next(
        c
        for c in _walk(views[1])
        if isinstance(c, dict) and c.get("type") == "custom:mushroom-template-card"
    )
    assert render(window["primary"]) == "–"
    assert render(window["secondary"]) == ", 1 h"


@pytest.mark.parametrize("path", sorted(DASHBOARD_EXAMPLES.glob("*.yaml")))
@pytest.mark.parametrize("price", ["0", "-0.25"])
async def test_cheapest_window_card_shows_local_time_day_and_signed_price(
    hass, path, price, freezer
) -> None:
    """Known zero and negative prices stay visible in the sensor's currency."""
    await hass.config.async_set_time_zone("Europe/Stockholm")
    freezer.move_to("2026-12-22T12:00:00+00:00")
    prefix = "sensor.electricity_pro_cheapest_1h_window"
    hass.states.async_set(
        f"{prefix}_start",
        "2026-12-23T22:00:00+00:00",
        {"window_end": "2026-12-23T23:00:00+00:00"},
    )
    hass.states.async_set(
        f"{prefix}_average_effective_price", price, {"unit_of_measurement": "EUR/kWh"}
    )
    views = yaml.safe_load(path.read_text(encoding="utf-8"))["views"]
    overview, prices = [
        next(
            c
            for c in _walk(view)
            if isinstance(c, dict)
            and c.get("type") == "custom:mushroom-template-card"
            and c["entity"] == f"{prefix}_start"
        )
        for view in views[:2]
    ]

    def render(text):
        return Template(text, hass).async_render(parse_result=False)

    amount = _language(
        path, f"{float(price):.2f}", f"{float(price):.2f}".replace(".", ",")
    )
    assert render(prices["primary"]) == render(overview["primary"]) == "23:00–00:00"
    assert render(prices["secondary"]) == (
        _language(path, "Tomorrow", "I morgon") + f", 1 h · {amount} EUR/kWh"
    )
    assert render(overview["secondary"]) == (
        _language(path, "Cheapest 1 h tomorrow", "Billigaste 1 h i morgon")
        + f" · {amount} EUR/kWh"
    )
