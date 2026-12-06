"""Shared source facts, declared economic roles and safe base-price support."""

from copy import deepcopy
from dataclasses import FrozenInstanceError, replace
from decimal import Decimal
import hashlib
import json

import pytest

from custom_components.electricity_pro.eltariff import OPERATORS, tariff_previews
from custom_components.electricity_pro.eltariff_prices import (
    confirm_period,
    restore_periods,
)
from custom_components.electricity_pro.tariff_normalization import (
    MAIN_TAX_PROFILE,
    RoleProfile,
    assess_base_prices,
    normalize_group,
)
from tests.test_eltariff import NOW, component, preview, provider_data, tariff


def normalized(data):
    return tuple(
        normalize_group(kind, tariff(data).get(kind), NOW.date())
        for kind in ("fixedPrice", "energyPrice")
    )


@pytest.mark.parametrize(
    ("operator", "digest"),
    [
        (
            "goteborg",
            "d9f0ba7810437431bbe4eecbe4fae7b7010755abd0ef8fc48e07a8eafa66b379",
        ),
        (
            "halmstad",
            "9ce3d46b17eb301c3b2abb24897a7fc258b0537bb2698f6f0172ef8e7e7dded3",
        ),
        ("falu", "1532e97f6de3300d2c0c1c0625ea08e167227dad6117bcc1f36e05417267fbcd"),
    ],
)
def test_three_provider_storage_contracts_match_pre_refactor_baseline(operator, digest):
    # Captured from 26ca6fc at NOW with the unchanged public provider fixtures.
    # Existing rate/period/round-trip tests also assert their individual meanings.
    evidence = preview(provider_data(operator), operator).import_terms
    assert evidence is not None
    raw = json.dumps(evidence.as_dict(), sort_keys=True, separators=(",", ":"))
    assert hashlib.sha256(raw.encode()).hexdigest() == digest
    assert OPERATORS[operator].role_profile is MAIN_TAX_PROFILE


def test_same_structure_and_profile_do_not_depend_on_company_identity():
    data = provider_data()
    expected = preview(data)
    changed = deepcopy(data)
    tariff(changed).update(companyName="Different company", companyOrgNo="other")
    operator = replace(OPERATORS["goteborg"], name="Different company", org_no="other")
    actual = tariff_previews(operator, changed["info"], changed["response"], NOW)[0]
    assert (actual.fixed, actual.transfer, actual.tax) == (
        expected.fixed,
        expected.transfer,
        expected.tax,
    )
    assert actual.excluded_components == expected.excluded_components
    # Only the existing registered sources may create persisted import evidence.
    assert actual.import_terms is None


def test_free_references_require_a_declared_profile_not_names_amounts_or_vat():
    data = provider_data()
    for row in tariff(data)["energyPrice"]["components"]:
        row["reference"] = "wire" if row["reference"] == "main" else "levy"
        row["name"] = "Energy tax"  # Deliberately misleading on the transfer row.
        row["price"].update(priceIncVat="0.45", priceExVat="0.36")
    fixed, energy = normalized(data)
    assert {c.reference for c in energy.components} == {"wire", "levy"}
    assert {c.pricing_type for c in energy.components} == {"fixed"}
    for profile in (None, MAIN_TAX_PROFILE):
        result = assess_base_prices(fixed, energy, profile)
        assert result.status == "unsupported" and result.components is None
    declared = RoleProfile(
        "reviewed-references", (("wire", "transfer"), ("levy", "tax"))
    )
    result = assess_base_prices(fixed, energy, declared)
    assert result.status == "supported"
    assert result.transfer.amount == result.tax.amount == Decimal("0.45")
    assert {c.role for c in result.components} == {"fixed", "transfer", "tax"}


@pytest.mark.parametrize("reference", ["fixed", "energy_tax", "other", None, 7])
def test_unknown_additive_energy_is_never_silently_excluded_from_base_prices(reference):
    data = provider_data()
    extra = deepcopy(component(data))
    extra.update(id="extra", reference=reference)
    tariff(data)["energyPrice"]["components"].append(extra)
    result = assess_base_prices(*normalized(data), MAIN_TAX_PROFILE)
    assert result.transfer.amount == Decimal("0.23")
    assert result.tax.amount == Decimal("0.45")
    assert result.status == "unsupported"
    assert result.reasons == ("unmapped_energy_reference",)
    assert result.components is None and preview(data).import_terms is None
    assert preview(data).excluded_components == 2  # Unknown energy plus demand.


@pytest.mark.parametrize(
    ("mutation", "expected"),
    [
        ("zero", "supported"),
        ("missing_vat", "incomplete"),
        ("missing_price", "invalid"),
        ("duplicate_id", "invalid"),
        ("group_unit", "unsupported"),
        ("component_unit", "unsupported"),
        ("unknown_function", "unsupported"),
        ("schedule", "unsupported"),
        ("spot", "unsupported"),
        ("external", "unsupported"),
    ],
)
def test_support_classifies_evidence_without_guessing_or_running_expressions(
    mutation, expected
):
    data = provider_data()
    row = component(data)
    if mutation == "zero":
        row["price"].update(priceIncVat=0, priceExVat=0)
    elif mutation == "missing_vat":
        row["price"].pop("priceIncVat")
    elif mutation == "missing_price":
        row["price"] = None
    elif mutation == "duplicate_id":
        row["id"] = component(data, "fixedPrice")["id"]
    elif mutation == "group_unit":
        tariff(data)["energyPrice"]["unit"] = "kW"
    elif mutation == "component_unit":
        row["unit"] = "kW"
    elif mutation == "unknown_function":
        tariff(data)["energyPrice"]["costFunction"] = "raise_if_executed()"
    elif mutation == "schedule":
        row["recurringPeriods"] = [{"frequency": "P1D"}]
    elif mutation == "spot":
        row.update(type="spot", spotPriceSettings={"unknown": True})
    else:
        row["url"] = "/dynamic-price"
    before = deepcopy(data)
    result = assess_base_prices(*normalized(data), MAIN_TAX_PROFILE)
    assert result.status == expected
    assert (result.components is not None) == (expected == "supported")
    assert data == before
    if mutation == "zero":
        assert result.transfer.amount == 0
    elif mutation == "missing_vat":
        assert result.transfer.status == "vat_missing"


def test_normalized_snapshot_is_detached_and_keeps_source_boundaries_and_flags():
    data = provider_data()
    row = component(data)
    row.update(url="/source", recurringPeriods=[{}], spotPriceSettings={"x": 1})
    future = deepcopy(row)
    future.update(
        id="future",
        validPeriod={"fromIncluding": "2026-12-05", "toExcluding": "2027-01-01"},
    )
    tariff(data)["energyPrice"]["components"].append(future)
    _, energy = normalized(data)
    source = next(c for c in energy.components if c.reference == "main")
    assert source.scheduled and source.external and source.spot_settings
    assert source.status == "unsupported" and source.price is None
    assert future["id"] not in {c.id for c in energy.components}
    assert "2026-12-05" in {d.isoformat() for d in energy.boundaries}
    row["reference"] = "changed"
    row["validPeriod"]["fromIncluding"] = "2026-12-02"
    assert source.reference == "main" and source.valid_from.isoformat() == "2026-01-01"
    with pytest.raises(FrozenInstanceError):
        source.reference = "changed"


def test_changing_current_profile_cannot_reinterpret_saved_canonical_periods(
    monkeypatch,
):
    data = provider_data()
    evidence = preview(data).import_terms
    periods = confirm_period((), evidence, NOW)
    raw = {"version": 1, "periods": [p.as_dict() for p in periods]}
    monkeypatch.setitem(
        OPERATORS, "goteborg", replace(OPERATORS["goteborg"], role_profile=None)
    )
    assert preview(data).import_terms is None
    assert restore_periods(json.loads(json.dumps(raw))) == periods
    assert {c.role for c in periods[0].terms.components} == {"fixed", "transfer", "tax"}


@pytest.mark.parametrize(
    ("name", "roles"),
    [
        ("", ()),
        ("x", (("main", "tax"), ("main", "transfer"))),
        ("x", (("", "tax"),)),
        ("x", (("main", "power"),)),
    ],
)
def test_invalid_role_declarations_are_rejected(name, roles):
    with pytest.raises(ValueError, match="role profile"):
        RoleProfile(name, roles)


def test_unknown_group_and_inconsistent_known_price_are_not_supported():
    with pytest.raises(ValueError, match="base-price group"):
        normalize_group("powerPrice", {}, NOW.date())
    fixed, energy = normalized(provider_data())
    broken = replace(fixed, components=(replace(fixed.components[0], price=None),))
    result = assess_base_prices(broken, energy, MAIN_TAX_PROFILE)
    assert result.status == "invalid" and result.components is None
