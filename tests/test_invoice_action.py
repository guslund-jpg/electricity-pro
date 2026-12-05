"""HA invoice requests, exact JSON responses and unchanged runtime accounts."""

from copy import deepcopy
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal as D
import json
from unittest.mock import patch

import pytest
import probatio as vol
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import storage
from homeassistant.helpers.translation import async_get_translations
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.electricity_pro.const import DOMAIN
from custom_components.electricity_pro.exceptions import ActionValidationError
from custom_components.electricity_pro.grid_prices import GridPrices
from custom_components.electricity_pro.hourly_import_history import (
    CommittedImportSnapshot,
)
from custom_components.electricity_pro.invoice_action import invoice_action_response
from tests.test_grid_invoice_input import BINDING, SCOPE, START, PERIOD, hour, evidence
from tests.test_grid_prices import annual_tariff, ZONE

ACTION = "reconcile_grid_invoice"


def prices():
    return GridPrices(str(ZONE)).change(START, annual_tariff(), None)


def snapshot(blocks=None):
    return CommittedImportSnapshot(
        BINDING,
        0,
        7,
        (hour(), hour(START + timedelta(hours=1))) if blocks is None else blocks,
    )


def request(roles=("transfer",)):
    return {
        "start": PERIOD.start.isoformat(),
        "end": PERIOD.end.isoformat(),
        "source": SCOPE[0],
        "meter_epoch": SCOPE[1],
        "currency": "SEK",
        "rows": [
            {
                "line_id": role,
                "role": role,
                "start": PERIOD.start.isoformat(),
                "end": PERIOD.end.isoformat(),
            }
            for role in roles
        ],
        "vat_evidence": [
            {
                "operator": e.operator,
                "tariff_id": e.tariff_id,
                "component_id": e.component_id,
                "start": e.period.start.isoformat(),
                "end": e.period.end.isoformat(),
                "rate": str(e.rate),
                "reference": e.reference,
            }
            for e in evidence(annual_tariff())
        ],
        "profile": {"rounding": "half_up", "vat_basis": "rate", "decimal_places": 2},
    }


def response(data, *, measured=True):
    return invoice_action_response(
        data,
        snapshot=snapshot() if measured else None,
        prices=prices(),
        as_of=PERIOD.end,
        collection_paused=False,
    )


async def setup(freezer, setup_electricity_pro, *, blocks=None):
    freezer.move_to(PERIOD.end)
    entry = await setup_electricity_pro(price_value="1.5", energy_value="100")
    entry.runtime_data._provider.grid_prices = prices()
    entry.runtime_data.hourly_import._committed = snapshot(blocks)
    return entry


async def call(hass, entry, data=None):
    payload = {"config_entry_id": entry.entry_id}
    if data is not None:
        payload["invoice"] = data
    return await hass.services.async_call(
        DOMAIN, ACTION, payload, blocking=True, return_response=True
    )


async def test_real_ha_action_discovers_scopes_and_returns_detached_exact_json(
    hass, freezer, setup_electricity_pro
):
    entry = await setup(freezer, setup_electricity_pro)
    discovery = await call(hass, entry)
    assert discovery["status"] == "sources" and discovery["complete"] is False
    assert discovery["sources"] == [{"source": SCOPE[0], "meter_epoch": 0}]
    assert discovery["measurement_revision"] == 7
    assert discovery["grid_prices"]["revision"] == 1
    assert discovery["comparison_scope"] == "declared_rows"
    data = request()
    data["invoice_gross"] = "0.46"
    result = await call(hass, entry, data)
    assert result["status"] == "complete" and result["complete"] is True
    assert result["comparison"]["net"] == "0.37"
    assert result["comparison"]["vat"] == "0.09"
    assert result["comparison"]["gross"] == "0.46"
    assert result["comparison"]["difference"] == "0.00"
    assert result["prepared"]["rows"][0]["line"]["net_amount"] == "0.368"
    assert json.loads(json.dumps(result, allow_nan=False)) == result
    discovery["grid_prices"]["periods"].clear()
    result["prepared"]["rows"].clear()
    assert entry.runtime_data.grid_prices == prices()
    assert (await call(hass, entry, data))["prepared"]["rows"]


@pytest.mark.parametrize("minute", [30, 60])
async def test_ha_action_uses_active_price_boundaries_without_allocating_hourly_energy(
    hass, freezer, setup_electricity_pro, minute
):
    entry = await setup(freezer, setup_electricity_pro)
    source = annual_tariff()
    changed = replace(
        source,
        components=tuple(
            replace(c, net=D(".4"), gross=D(".5")) if c.role == "transfer" else c
            for c in source.components
        ),
    )
    entry.runtime_data._provider.grid_prices = prices().change(
        START + timedelta(minutes=minute), changed, None
    )
    result = await call(hass, entry, request())
    if minute == 60:
        assert result["complete"]
        assert result["prepared"]["rows"][0]["line"]["net_amount"] == "0.584"
    else:
        assert not result["complete"]
        assert result["comparison"]["gross"] is None
        assert (
            result["prepared"]["rows"][0]["issues"][0]["reason"]
            == "price_change_within_hour"
        )


@pytest.mark.parametrize("mode", ["missing_vat", "bad_vat", "gap", "zero", "demand"])
async def test_ha_response_preserves_zero_unknown_vat_and_measurement_gaps(
    hass, freezer, setup_electricity_pro, mode
):
    blocks = (hour(),) if mode == "gap" else None
    if mode == "zero":
        blocks = (hour(amount="0"), hour(START + timedelta(hours=1), "0"))
    entry = await setup(freezer, setup_electricity_pro, blocks=blocks)
    data = request(
        ("transfer", "fixed", "demand") if mode == "demand" else ("transfer", "fixed")
    )
    if mode == "missing_vat":
        data["vat_evidence"] = []
    if mode == "bad_vat":
        data["vat_evidence"][0]["rate"] = "20"
    result = await call(hass, entry, data)
    rows = result["prepared"]["rows"]
    if mode == "zero":
        assert result["complete"]
        assert D(rows[0]["line"]["net_amount"]) == 0
        assert rows[0]["measurement"]["known_hours"] == 2
    else:
        assert result["status"] == "incomplete" and not result["complete"]
        assert result["comparison"]["gross"] is None
    if mode == "gap":
        assert rows[0]["line"]["net_amount"] is None
        assert rows[1]["line"]["net_amount"] is not None
        assert rows[0]["issues"][0]["reason"] == "measurement_gap"
    if mode in ("missing_vat", "bad_vat"):
        assert rows[0]["line"]["net_amount"] == "0.368"
        assert any(r["line"]["vat_rate"] is None for r in rows)
    if mode == "demand":
        assert rows[2]["issues"][0]["reason"] == "unsupported_role"


async def test_ha_calls_leave_accounts_states_settings_and_all_store_calls_untouched(
    hass, freezer, setup_electricity_pro
):
    entry = await setup(freezer, setup_electricity_pro)
    runtime = entry.runtime_data
    await hass.async_block_till_done()
    before = deepcopy(
        (runtime._statistics_data(), dict(entry.data), dict(entry.options))
    )
    states = hass.states.async_all()
    committed = runtime.hourly_import.committed
    with (
        patch.object(storage.Store, "async_save") as save,
        patch.object(storage.Store, "async_delay_save") as delay,
        patch.object(storage.Store, "async_load") as load,
        patch.object(runtime.hourly_import, "async_flush") as flush,
        patch.object(runtime, "_read") as read,
    ):
        for _ in range(3):
            await call(hass, entry)
            assert (await call(hass, entry, request()))["complete"]
        await hass.async_block_till_done()
        save.assert_not_called()
        delay.assert_not_called()
        load.assert_not_called()
        flush.assert_not_called()
        read.assert_not_called()
    assert (runtime._statistics_data(), entry.data, entry.options) == before
    assert hass.states.async_all() == states
    assert runtime.hourly_import.committed is committed


@pytest.mark.parametrize("mode", ["unknown", "foreign", "unloaded"])
async def test_ha_action_checks_selected_installation(
    hass, freezer, setup_electricity_pro, mode
):
    entry = await setup(freezer, setup_electricity_pro)
    if mode == "unknown":
        entry = MockConfigEntry(domain=DOMAIN)
    elif mode == "foreign":
        entry = MockConfigEntry(domain="other_integration")
        entry.add_to_hass(hass)
    else:
        assert await hass.config_entries.async_unload(entry.entry_id)
    with pytest.raises(ServiceValidationError) as raised:
        await call(hass, entry, request())
    assert raised.value.translation_key == (
        "config_entry_not_loaded" if mode == "unloaded" else "config_entry_not_found"
    )


@pytest.mark.parametrize(
    "mode,key",
    [
        ("request", "invoice_request_invalid"),
        ("scope", "invoice_source_invalid"),
        ("pending", "invoice_prices_changing"),
    ],
)
async def test_ha_action_translates_errors_without_changing_pending_state(
    hass, freezer, setup_electricity_pro, mode, key
):
    entry = await setup(freezer, setup_electricity_pro)
    data = request()
    runtime = entry.runtime_data
    if mode == "request":
        data["start"] = "2026-12-01T00:00:00"
    elif mode == "scope":
        data["meter_epoch"] = 1
    else:
        runtime._pending_grid_prices = prices()
    pending = runtime._pending_grid_prices
    try:
        with pytest.raises(ServiceValidationError) as raised:
            await call(hass, entry, data)
        assert raised.value.translation_key == key
        assert raised.value.translation_domain == DOMAIN
        assert isinstance(raised.value.__cause__, ActionValidationError)
        assert runtime._pending_grid_prices is pending
    finally:
        runtime._pending_grid_prices = None


async def test_action_requires_a_response_and_an_object_payload(
    hass, freezer, setup_electricity_pro
):
    entry = await setup(freezer, setup_electricity_pro)
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            DOMAIN, ACTION, {"config_entry_id": entry.entry_id}, blocking=True
        )
    with pytest.raises(vol.Invalid):
        await hass.services.async_call(
            DOMAIN,
            ACTION,
            {"config_entry_id": entry.entry_id, "invoice": []},
            blocking=True,
            return_response=True,
        )


@pytest.mark.parametrize("language", ["en", "sv"])
async def test_invoice_action_labels_and_errors_load_through_ha(
    hass, freezer, setup_electricity_pro, language
):
    await setup(freezer, setup_electricity_pro)
    services = await async_get_translations(hass, language, "services", {DOMAIN})
    name = services[f"component.{DOMAIN}.services.{ACTION}.name"]
    assert name == (
        "Stäm av nätfaktura (endast läsning)"
        if language == "sv"
        else "Reconcile grid invoice (read-only)"
    )
    errors = await async_get_translations(hass, language, "exceptions", {DOMAIN})
    for key in (
        "invoice_request_invalid",
        "invoice_source_invalid",
        "invoice_prices_changing",
    ):
        assert errors[f"component.{DOMAIN}.exceptions.{key}.message"].strip()


@pytest.mark.parametrize("missing", [False, True])
def test_missing_snapshot_and_empty_discovery_are_explicit(missing):
    data = None if missing else request(("transfer", "fixed"))
    result = response(data, measured=False)
    assert not result["complete"] and result["sources"] == []
    assert result["measurement_status"] == "missing"
    assert result["measurement_revision"] is None
    if data:
        assert result["prepared"]["rows"][0]["line"]["net_amount"] is None
        assert result["prepared"]["rows"][1]["line"]["net_amount"] is not None


def test_discovery_lists_retained_epochs_and_result_marks_paused_collection():
    old = hour(scope=("sensor.previous", 2))
    saved = snapshot((old, hour()))
    result = invoice_action_response(
        None, snapshot=saved, prices=prices(), as_of=PERIOD.end, collection_paused=False
    )
    assert {tuple(d.values()) for d in result["sources"]} == {
        (SCOPE[0], 0),
        ("sensor.previous", 2),
    }
    paused = invoice_action_response(
        request(),
        snapshot=None,
        prices=prices(),
        as_of=PERIOD.end,
        collection_paused=True,
    )
    assert paused["measurement_status"] == "paused" and not paused["complete"]


@pytest.mark.parametrize(
    "path,value",
    [
        (("start",), "2026-12-01T00:00:00"),
        (("end",), (PERIOD.start + timedelta(days=367)).isoformat()),
        (("typo",), True),
        (("rows",), request()["rows"] * 2),
        (("vat_evidence", 0, "rate"), 25.0),
        (("vat_evidence", 0, "rate"), True),
        (("vat_evidence", 0, "rate"), "NaN"),
        (("vat_evidence", 0, "rate"), "Infinity"),
        (("vat_evidence", 0, "rate"), "1e19"),
        (("vat_evidence", 0, "rate"), "1e-19"),
        (("vat_evidence", 0, "rate"), "2" * 97),
        (("profile", "rounding"), "guess"),
        (("profile", "decimal_places"), 7),
        (("meter_epoch",), True),
        (("source",), " "),
        (("rows",), {}),
        (("rows",), request()["rows"] * 33),
        (("vat_evidence",), request()["vat_evidence"] * 43),
        (("invoice_gross",), "0.001"),
        (("rows", 0, "net"), "999"),
        (("end",), 123),
        (("currency",), "sek"),
        (
            ("rows",),
            [*request()["rows"], {**request()["rows"][0], "line_id": "overlap"}],
        ),
    ],
)
def test_bad_request_is_localized_and_preserves_input(path, value):
    data = request()
    target = data
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = deepcopy(value)
    before = deepcopy(data)
    with pytest.raises(ActionValidationError) as raised:
        response(data)
    assert raised.value.translation_key == "invoice_request_invalid"
    assert data == before


def test_non_finite_precision_inputs_do_not_leak_arithmetic_errors():
    data = request()
    data["invoice_gross"] = "not-a-number"
    with pytest.raises(ActionValidationError, match="Invalid invoice request"):
        response(data)
