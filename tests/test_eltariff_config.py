"""Exercise HTTP boundaries and the real options flow without external traffic."""

from copy import deepcopy
from datetime import timedelta
import json
from unittest.mock import MagicMock, patch

import aiohttp
import pytest
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.electricity_pro.eltariff import OPERATORS, EltariffError
from custom_components.electricity_pro.eltariff_api import (
    MAX_RESPONSE_BYTES,
    async_tariff_previews,
)
from tests.flow_helpers import grid_advanced
from tests.flow_helpers import form_values
from tests.test_eltariff import NOW, provider_data


def response(payload, status=200):
    raw = (
        payload
        if isinstance(payload, bytes)
        else json.dumps(payload, default=float).encode()
    )

    async def chunks(size):
        for offset in range(0, len(raw), size):
            yield raw[offset : offset + size]

    result = MagicMock()
    result.status = status
    result.content.iter_chunked.side_effect = chunks
    result.__aenter__.return_value = result
    result.__aexit__.return_value = False
    return result


@pytest.fixture
def http_session():
    session = MagicMock()
    with patch(
        "custom_components.electricity_pro.eltariff_api.async_get_clientsession",
        return_value=session,
    ):
        yield session


def serve(session, operator="goteborg"):
    data = provider_data(operator)
    session.get.side_effect = [response(data["info"]), response(data["response"])]
    return data


@pytest.mark.parametrize("operator", OPERATORS)
async def test_public_client_fetches_only_reviewed_endpoints_and_preserves_prices(
    hass, http_session, operator
):
    data = serve(http_session, operator)
    rows = await async_tariff_previews(hass, operator, NOW)
    assert rows[0].id == data["response"]["tariffs"][0]["id"]
    assert [c.args[0] for c in http_session.get.call_args_list] == [
        f"{OPERATORS[operator].base_url}/info",
        f"{OPERATORS[operator].base_url}/tariffs",
    ]
    for call in http_session.get.call_args_list:
        assert call.kwargs["allow_redirects"] is False
        assert call.kwargs["timeout"].total == 15
        assert call.kwargs["headers"]["User-Agent"].startswith("Electricity-Pro")
        assert not {"Authorization", "Cookie"} & call.kwargs["headers"].keys()


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (301, "cannot_connect"),
        (429, "cannot_connect"),
        (500, "cannot_connect"),
        (401, "authentication"),
        (403, "authentication"),
    ],
)
async def test_http_failure_does_not_follow_redirects_or_request_tariffs(
    hass, http_session, status, expected
):
    http_session.get.return_value = response({}, status)
    with pytest.raises(EltariffError, match=expected):
        await async_tariff_previews(hass, "goteborg", NOW)
    assert http_session.get.call_count == 1


@pytest.mark.parametrize(
    "payload", [b"not json", b"\xff", b"x" * (MAX_RESPONSE_BYTES + 1)]
)
async def test_invalid_or_oversized_response_is_rejected(hass, http_session, payload):
    http_session.get.return_value = response(payload)
    with pytest.raises(EltariffError, match="invalid_response"):
        await async_tariff_previews(hass, "goteborg", NOW)


@pytest.mark.parametrize("error", [TimeoutError(), aiohttp.ClientConnectionError()])
async def test_transport_timeout_and_connection_failure_are_safe(
    hass, http_session, error
):
    http_session.get.side_effect = error
    with pytest.raises(EltariffError, match="cannot_connect"):
        await async_tariff_previews(hass, "goteborg", NOW)


async def test_unknown_operator_never_sends_a_request(hass, http_session):
    with pytest.raises(EltariffError, match="invalid_operator"):
        await async_tariff_previews(hass, "https://unreviewed.invalid", NOW)
    http_session.get.assert_not_called()


async def open_preview(hass):
    entry = MockConfigEntry(
        domain="electricity_pro",
        data={"power_entity": "sensor.power", "fixed_grid_fee_monthly": 123},
        options={
            "energy_tax_per_kwh": 0,
            "demand_tariff_enabled": True,
            "unrelated": {"keep": [1]},
        },
    )
    entry.add_to_hass(hass)
    manager = hass.config_entries.options
    result = await manager.async_init(entry.entry_id)
    result = await manager.async_configure(
        result["flow_id"], {"next_step_id": "grid_settings"}
    )
    result = await grid_advanced(manager, result)
    result = await manager.async_configure(
        result["flow_id"], {"next_step_id": "eltariff"}
    )
    return entry, manager, result


@pytest.mark.parametrize("operator", OPERATORS)
async def test_preview_return_and_cancellation_never_save_or_reload(
    hass, http_session, operator
):
    data = serve(http_session, operator)
    with patch(
        "custom_components.electricity_pro.eltariff_config.dt_util.utcnow",
        return_value=NOW,
    ):
        entry, manager, result = await open_preview(hass)
        before = deepcopy((dict(entry.data), dict(entry.options)))
        with patch.object(hass.config_entries, "async_reload") as reload:
            http_session.get.assert_not_called()  # opening the form is not a request
            result = await manager.async_configure(
                result["flow_id"], {"operator": operator}
            )
            assert result["step_id"] == "eltariff_tariff"
            result = await manager.async_configure(
                result["flow_id"], {"tariff_id": data["response"]["tariffs"][0]["id"]}
            )
            assert result["step_id"] == "eltariff_preview"
            fields = form_values(result)
            assert fields["transfer_status"] == fields["tax_status"] == "known"
            assert fields["evaluated_on"] == "2026-12-04"
            if operator == "falu":
                assert fields["fixed_amount"] == "135.00 SEK"
                assert fields["transfer_amount"] == "0.1125 SEK"
            elif operator == "goteborg":
                assert fields["fixed_amount"] == "205.00 SEK"
                assert fields["excluded_components"] == "1"
            result = await manager.async_configure(
                result["flow_id"],
                {"fixed_amount": "0 SEK", "transfer_status": "missing"},
            )
            assert result["type"] is FlowResultType.MENU
            assert result["step_id"].startswith("grid_choice")
            assert http_session.get.call_count == 2
            manager.async_abort(result["flow_id"])
            reload.assert_not_called()
        assert (entry.data, entry.options) == before


@pytest.mark.parametrize("stage", ["operator", "tariff", "preview"])
async def test_cancel_at_any_stage_keeps_data_and_options(hass, http_session, stage):
    data = serve(http_session)
    with patch(
        "custom_components.electricity_pro.eltariff_config.dt_util.utcnow",
        return_value=NOW,
    ):
        entry, manager, result = await open_preview(hass)
        before = deepcopy((dict(entry.data), dict(entry.options)))
        if stage != "operator":
            result = await manager.async_configure(
                result["flow_id"], {"operator": "goteborg"}
            )
        if stage == "preview":
            result = await manager.async_configure(
                result["flow_id"], {"tariff_id": data["response"]["tariffs"][0]["id"]}
            )
        manager.async_abort(result["flow_id"])
        assert (entry.data, entry.options) == before


async def test_failed_fetch_can_retry_without_mutating_saved_settings(
    hass, http_session
):
    with patch(
        "custom_components.electricity_pro.eltariff_config.dt_util.utcnow",
        return_value=NOW,
    ):
        entry, manager, result = await open_preview(hass)
        before = deepcopy((dict(entry.data), dict(entry.options)))
        http_session.get.return_value = response({}, 503)
        result = await manager.async_configure(
            result["flow_id"], {"operator": "goteborg"}
        )
        assert result["errors"] == {"base": "eltariff_cannot_connect"}
        serve(http_session)
        result = await manager.async_configure(
            result["flow_id"], {"operator": "goteborg"}
        )
        assert result["step_id"] == "eltariff_tariff"
        assert (entry.data, entry.options) == before
        manager.async_abort(result["flow_id"])


async def test_tariff_selection_crossing_local_midnight_requires_refetch(
    hass, http_session
):
    data = serve(http_session)
    with patch(
        "custom_components.electricity_pro.eltariff_config.dt_util.utcnow",
        return_value=NOW,
    ) as now:
        entry, manager, result = await open_preview(hass)
        result = await manager.async_configure(
            result["flow_id"], {"operator": "goteborg"}
        )
        now.return_value = NOW + timedelta(days=1)
        result = await manager.async_configure(
            result["flow_id"], {"tariff_id": data["response"]["tariffs"][0]["id"]}
        )
        assert result["errors"] == {"base": "eltariff_expired"}
        assert entry.options["energy_tax_per_kwh"] == 0
        manager.async_abort(result["flow_id"])
