"""Frozen saved-price decoding keeps precision without an API or evidence store."""

from copy import deepcopy
from dataclasses import replace
from decimal import Decimal
import json

import pytest

from custom_components.electricity_pro.saved_grid_prices import ImportedTerms
from tests.saved_grid_helpers import saved_terms


@pytest.mark.parametrize("operator", ["goteborg", "halmstad", "falu"])
def test_frozen_operator_snapshots_round_trip_without_price_normalization(operator):
    terms = saved_terms(operator)
    raw = terms.as_dict()
    assert ImportedTerms.from_dict(json.loads(json.dumps(raw))).as_dict() == raw
    assert {c.role for c in terms.components} == {"fixed", "transfer", "tax"}
    assert next(c.unit for c in terms.components if c.role == "fixed") == (
        "P1M" if operator == "falu" else "P1Y"
    )


@pytest.mark.parametrize("role", ["fixed", "transfer", "tax"])
def test_saved_zero_and_decimal_precision_remain_known(role):
    source = saved_terms()
    for amount in (Decimal(0), Decimal("0.1234567890123456789012345678")):
        terms = replace(
            source,
            components=tuple(
                replace(c, net=amount, gross=amount) if c.role == role else c
                for c in source.components
            ),
        )
        restored = ImportedTerms.from_dict(terms.as_dict())
        assert restored == terms
        assert next(c.gross for c in restored.components if c.role == role) == amount


@pytest.mark.parametrize(
    "fault",
    [
        "text",
        "oversized_text",
        "zone",
        "components",
        "too_many",
        "bounds",
        "missing_role",
        "duplicate",
        "currency",
        "unit",
        "negative",
        "net_above_gross",
        "no_offset",
        "bad_date",
        "bad_record",
    ],
)
def test_invalid_saved_evidence_is_rejected_without_repairing_it(fault):
    raw = saved_terms().as_dict()
    if fault == "text":
        raw["name"] = " "
    elif fault == "oversized_text":
        raw["name"] = "x" * 501
    elif fault == "zone":
        raw["timezone"] = "Not/AZone"
    elif fault == "components":
        raw["components"] = {}
    elif fault == "too_many":
        raw["components"] *= 34
    elif fault == "bounds":
        raw["valid_until"] = raw["valid_from"]
    elif fault == "missing_role":
        raw["components"].pop()
    elif fault == "duplicate":
        raw["components"][0]["id"] = raw["components"][1]["id"]
    elif fault == "currency":
        raw["components"][0]["currency"] = "EUR"
    elif fault == "unit":
        raw["components"][0]["unit"] = "kW"
    elif fault == "negative":
        raw["components"][0]["net"] = "-1"
    elif fault == "net_above_gross":
        raw["components"][0]["net"] = "999999999"
    elif fault == "no_offset":
        raw["fetched_at"] = "2026-12-03T00:00:00"
    elif fault == "bad_date":
        raw["tariff_from"] = "not-a-date"
    elif fault == "bad_record":
        raw = []
    before = deepcopy(raw)
    with pytest.raises((ValueError, KeyError)):
        ImportedTerms.from_dict(raw)
    assert raw == before
