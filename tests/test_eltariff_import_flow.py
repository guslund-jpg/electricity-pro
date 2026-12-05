"""Explicit consent and durable readback without changing calculation inputs."""

from copy import deepcopy
from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.storage import Store

from custom_components.electricity_pro.eltariff_imports import (
    EltariffImports,
    _ImportStore,
)
from custom_components.electricity_pro.provider import ElectricityProEntityProvider
from tests.flow_helpers import grid_advanced
from tests.flow_helpers import form_values
from tests.test_eltariff import NOW
from tests.test_eltariff_config import http_session as http_session, serve, open_preview


@pytest.fixture
def hass_storage():
    yield {}


@pytest.fixture
def hass_config_dir(hass_tmp_config_dir):
    return hass_tmp_config_dir


async def selected(hass, http_session, operator="goteborg"):
    data = serve(http_session, operator)
    entry, manager, result = await open_preview(hass)
    result = await manager.async_configure(result["flow_id"], {"operator": operator})
    result = await manager.async_configure(
        result["flow_id"], {"tariff_id": data["response"]["tariffs"][0]["id"]}
    )
    return entry, manager, result


@pytest.mark.parametrize(
    ("operator", "fixed", "transfer"),
    [
        ("goteborg", "205.00", "0.23"),
        ("halmstad", "102.08", "0.28"),
        ("falu", "135.00", "0.1125"),
    ],
)
async def test_confirmation_saves_original_prices_without_options_reload_or_input_changes(
    hass, http_session, operator, fixed, transfer
):
    with patch(
        "custom_components.electricity_pro.eltariff_config.dt_util.utcnow",
        return_value=NOW,
    ):
        entry, manager, result = await selected(hass, http_session, operator)
        before = deepcopy((dict(entry.data), dict(entry.options)))
        inputs = ElectricityProEntityProvider(hass, entry).read().context
        assert form_values(result)["save_prices"] is False
        assert form_values(result)["manual_fixed_grid_fee_monthly"] == "123"
        with patch.object(hass.config_entries, "async_reload") as reload:
            result = await manager.async_configure(
                result["flow_id"], {"save_prices": True, "fixed_amount": "0 SEK"}
            )
            assert (
                result["type"] is FlowResultType.FORM
                and result["step_id"] == "eltariff_saved"
            )
            fields = form_values(result)
            assert fields["import_status"] == "saved" and fields["period_count"] == "1"
            assert (
                fields["stored_fixed"] == fixed
                and fields["stored_transfer"] == transfer
            )
            assert fields["stored_tax"] == "0.45"
            assert (entry.data, entry.options) == before
            assert ElectricityProEntityProvider(hass, entry).read().context == inputs
            reload.assert_not_called()
        saved = await EltariffImports(hass, entry.entry_id).async_periods()
        assert saved[0].confirmed_at == NOW
        result = await manager.async_configure(result["flow_id"], {})
        result = await grid_advanced(manager, result)
        result = await manager.async_configure(
            result["flow_id"], {"next_step_id": "eltariff_saved"}
        )
        assert form_values(result)["period_count"] == "1"
        manager.async_abort(result["flow_id"])


async def test_reopening_and_confirming_same_api_evidence_keeps_first_start(
    hass, http_session
):
    with patch(
        "custom_components.electricity_pro.eltariff_config.dt_util.utcnow",
        return_value=NOW,
    ) as clock:
        entry, manager, result = await selected(hass, http_session)
        result = await manager.async_configure(result["flow_id"], {"save_prices": True})
        manager.async_abort(result["flow_id"])
        first = await EltariffImports(hass, entry.entry_id).async_periods()
        clock.return_value = NOW + timedelta(minutes=1)
        data = serve(http_session)
        result = await manager.async_init(entry.entry_id)
        result = await manager.async_configure(
            result["flow_id"], {"next_step_id": "grid_settings"}
        )
        result = await grid_advanced(manager, result)
        result = await manager.async_configure(
            result["flow_id"], {"next_step_id": "eltariff"}
        )
        result = await manager.async_configure(
            result["flow_id"], {"operator": "goteborg"}
        )
        result = await manager.async_configure(
            result["flow_id"], {"tariff_id": data["response"]["tariffs"][0]["id"]}
        )
        result = await manager.async_configure(result["flow_id"], {"save_prices": True})
        assert form_values(result)["import_status"] == "duplicate"
        assert await EltariffImports(hass, entry.entry_id).async_periods() == first
        manager.async_abort(result["flow_id"])


async def test_unchecked_or_canceled_confirmation_writes_no_import(hass, http_session):
    with patch(
        "custom_components.electricity_pro.eltariff_config.dt_util.utcnow",
        return_value=NOW,
    ):
        entry, manager, result = await selected(hass, http_session)
        result = await manager.async_configure(
            result["flow_id"], {"save_prices": False}
        )
        manager.async_abort(result["flow_id"])
        assert await EltariffImports(hass, entry.entry_id).async_periods() == ()


async def test_expired_preview_cannot_be_confirmed_and_save_failure_requires_retry(
    hass, http_session
):
    with patch(
        "custom_components.electricity_pro.eltariff_config.dt_util.utcnow",
        return_value=NOW,
    ) as clock:
        entry, manager, result = await selected(hass, http_session)
        clock.return_value = NOW + timedelta(days=1)
        result = await manager.async_configure(result["flow_id"], {"save_prices": True})
        assert result["errors"] == {"base": "eltariff_expired"}
        clock.return_value = NOW
        with patch.object(_ImportStore, "async_save", AsyncMock()):
            result = await manager.async_configure(
                result["flow_id"], {"save_prices": True}
            )
        assert result["errors"] == {"base": "eltariff_storage_failed"}
        assert not form_values(result)["save_prices"]
        assert await EltariffImports(hass, entry.entry_id).async_periods() == ()
        result = await manager.async_configure(result["flow_id"], {"save_prices": True})
        assert form_values(result)["import_status"] == "saved"
        manager.async_abort(result["flow_id"])


async def test_saved_history_errors_never_replace_existing_data_or_call_api(
    hass, http_session
):
    entry, manager, result = await open_preview(hass)
    manager.async_abort(result["flow_id"])
    key = f"electricity_pro.{entry.entry_id}.eltariff_imports"
    invalid = {"version": 999, "periods": []}
    await Store(hass, 1, key).async_save(invalid)
    result = await manager.async_init(entry.entry_id)
    result = await manager.async_configure(
        result["flow_id"], {"next_step_id": "grid_settings"}
    )
    result = await grid_advanced(manager, result)
    result = await manager.async_configure(
        result["flow_id"], {"next_step_id": "eltariff_saved"}
    )
    assert result["errors"] == {"base": "eltariff_storage_invalid"}
    assert form_values(result)["import_status"] == "invalid"
    assert await Store(hass, 1, key).async_load() == invalid
    http_session.get.assert_not_called()
    manager.async_abort(result["flow_id"])
