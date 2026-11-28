"""Tests for Electricity Pro integration setup."""

from collections.abc import Callable
from datetime import UTC, datetime
from types import CoroutineType
from typing import Any
from unittest.mock import PropertyMock, patch

import probatio as vol
import pytest

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryError, ServiceValidationError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.electricity_pro import async_setup_entry
from custom_components.electricity_pro.const import (
    ATTR_CONFIG_ENTRY_ID,
    CONF_POWER_ENTITY,
    CONF_PRICE_ENTITY,
    DOMAIN,
    SERVICE_GET_MARKET_PRICE_FORECAST,
)

ENTITY_ID = "sensor.electricity_pro_current_power"


@pytest.mark.parametrize(
    "action",
    [
        SERVICE_GET_MARKET_PRICE_FORECAST,
        "reset_monthly_energy",
        "confirm_meter_reset",
        "confirm_flow_meter_reset",
    ],
)
@pytest.mark.parametrize(
    "entry_kind", ["missing", "other_domain", "other_domain_unloaded", "unloaded"]
)
async def test_actions_reject_entries_before_accessing_runtime_data(
    hass, setup_electricity_pro, action, entry_kind
) -> None:
    """Only loaded entries owned by this integration reach the typed boundary."""
    await setup_electricity_pro()
    entry_id = "missing"
    if entry_kind != "missing":
        entry = MockConfigEntry(
            domain="other_domain" if entry_kind.startswith("other_domain") else DOMAIN,
            data={},
        )
        entry.add_to_hass(hass)
        # A loaded foreign entry must still be rejected by the domain guard.
        if entry_kind == "other_domain":
            entry.mock_state(hass, ConfigEntryState.LOADED)
        entry_id = entry.entry_id
        # No runtime_data: reaching it would raise instead of a validation error.
        assert not hasattr(entry, "runtime_data")

    data = {ATTR_CONFIG_ENTRY_ID: entry_id}
    if action != SERVICE_GET_MARKET_PRICE_FORECAST:
        data["confirm_reset"] = True
    if action == "confirm_flow_meter_reset":
        data.update(channel="production", source_entity="sensor.production_energy")
    with pytest.raises(ServiceValidationError) as raised:
        await hass.services.async_call(
            DOMAIN,
            action,
            data,
            blocking=True,
            return_response=action == SERVICE_GET_MARKET_PRICE_FORECAST,
        )
    if action == "confirm_flow_meter_reset":
        expected = "Electricity Pro configuration must be loaded"
        key = "config_entry_must_be_loaded"
    elif entry_kind == "unloaded":
        expected = "Electricity Pro config entry is not loaded"
        key = "config_entry_not_loaded"
    else:
        expected = "Electricity Pro config entry not found"
        key = "config_entry_not_found"
    assert str(raised.value) == expected
    assert raised.value.translation_domain == DOMAIN
    assert raised.value.translation_key == key
    assert raised.value.translation_placeholders is None
    assert raised.value.__cause__ is None


@pytest.mark.parametrize(
    "action",
    [
        SERVICE_GET_MARKET_PRICE_FORECAST,
        "reset_monthly_energy",
        "confirm_meter_reset",
        "confirm_flow_meter_reset",
    ],
)
async def test_actions_require_an_explicit_entry_id(
    hass, setup_electricity_pro, action
):
    """Even with a loaded entry, omitted selection cannot reach a coordinator."""
    await setup_electricity_pro()
    data = {}
    if action != SERVICE_GET_MARKET_PRICE_FORECAST:
        data["confirm_reset"] = True
    if action == "confirm_flow_meter_reset":
        data.update(channel="production", source_entity="sensor.production_energy")
    with pytest.raises(vol.Invalid):
        await hass.services.async_call(
            DOMAIN,
            action,
            data,
            blocking=True,
            return_response=action == SERVICE_GET_MARKET_PRICE_FORECAST,
        )


@pytest.mark.parametrize(
    "action",
    [
        SERVICE_GET_MARKET_PRICE_FORECAST,
        "reset_monthly_energy",
        "confirm_meter_reset",
        "confirm_flow_meter_reset",
    ],
)
@pytest.mark.parametrize("error_type", [ValueError, RuntimeError])
@pytest.mark.parametrize(
    "message", ["example action failure", "Market-price forecast is unavailable"]
)
async def test_actions_preserve_domain_error_wrapping_and_unexpected_errors(
    hass, setup_electricity_pro, action, error_type, message
):
    """Preserve ValueError messages/causes and propagate other exceptions intact."""
    entry = await setup_electricity_pro()
    error = error_type(message)
    coordinator = entry.runtime_data
    data = {ATTR_CONFIG_ENTRY_ID: entry.entry_id}
    if action == SERVICE_GET_MARKET_PRICE_FORECAST:
        patcher = patch.object(
            type(coordinator),
            "market_price_forecast_response",
            new_callable=PropertyMock,
            side_effect=error,
        )
    else:
        data["confirm_reset"] = True
        if action == "confirm_flow_meter_reset":
            data.update(channel="production", source_entity="sensor.production_energy")
        patcher = patch.object(coordinator, f"async_{action}", side_effect=error)
    expected = ServiceValidationError if error_type is ValueError else error_type
    with patcher, pytest.raises(expected) as raised:
        await hass.services.async_call(
            DOMAIN,
            action,
            data,
            blocking=True,
            return_response=action == SERVICE_GET_MARKET_PRICE_FORECAST,
        )
    assert str(raised.value) == message
    if error_type is ValueError:
        assert raised.value.__cause__ is error
        assert raised.value.translation_domain is None
        assert raised.value.translation_key is None
    else:
        assert raised.value is error


def test_forecast_action_uses_integration_owned_config_entry_field() -> None:
    """The action field must not depend on a version-specific HA constant."""
    assert ATTR_CONFIG_ENTRY_ID == "config_entry_id"


async def test_setup_rejects_price_source_without_metadata(
    hass: HomeAssistant,
) -> None:
    """A configured price source must have explicit component semantics."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Electricity Pro",
        data={
            CONF_POWER_ENTITY: "sensor.test_power",
            CONF_PRICE_ENTITY: "sensor.test_price",
        },
    )

    with pytest.raises(ConfigEntryError, match="explicit pricing metadata"):
        await async_setup_entry(hass, entry)


async def test_setup_and_unload_entry(
    hass: HomeAssistant,
) -> None:
    """Test setting up and unloading Electricity Pro."""
    source_entity_id = "sensor.test_power"

    hass.states.async_set(
        source_entity_id,
        "1000",
        {
            "unit_of_measurement": "W",
            "device_class": "power",
        },
    )

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Electricity Pro",
        data={
            CONF_POWER_ENTITY: source_entity_id,
        },
    )
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.get(ENTITY_ID) is not None

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.NOT_LOADED

    state = hass.states.get(ENTITY_ID)

    if state is not None:
        assert state.state == "unavailable"
        assert state.attributes.get("restored") is True


@pytest.mark.parametrize(
    "action",
    ["reset_monthly_energy", "confirm_meter_reset", "confirm_flow_meter_reset"],
)
async def test_reset_actions_target_only_selected_entry(
    hass,
    setup_electricity_pro,
    action,
) -> None:
    """Only the selected loaded coordinator receives a confirmed reset."""
    other = await setup_electricity_pro()
    entry = await setup_electricity_pro()
    data = {"config_entry_id": entry.entry_id, "confirm_reset": True}
    args = ()
    if action == "confirm_flow_meter_reset":
        data.update(channel="production", source_entity="sensor.production_energy")
        args = ("production", "sensor.production_energy")
    with (
        patch.object(entry.runtime_data, f"async_{action}") as reset,
        patch.object(other.runtime_data, f"async_{action}") as other_reset,
    ):
        await hass.services.async_call(
            DOMAIN,
            action,
            data,
            blocking=True,
        )
        reset.assert_awaited_once_with(*args)
        other_reset.assert_not_awaited()


@pytest.mark.parametrize("confirmation", [{}, {"confirm_reset": False}])
@pytest.mark.parametrize(
    "action",
    ["reset_monthly_energy", "confirm_meter_reset", "confirm_flow_meter_reset"],
)
async def test_reset_actions_require_confirmation(
    hass,
    setup_electricity_pro,
    confirmation,
    action,
) -> None:
    """Missing or false confirmation must not reset anything."""
    entry = await setup_electricity_pro()
    data = {"config_entry_id": entry.entry_id, **confirmation}
    if action == "confirm_flow_meter_reset":
        data.update(channel="production", source_entity="sensor.production_energy")
    with patch.object(entry.runtime_data, f"async_{action}") as reset:
        with pytest.raises(vol.Invalid):
            await hass.services.async_call(
                DOMAIN,
                action,
                data,
                blocking=True,
            )
        reset.assert_not_awaited()


@pytest.mark.parametrize("action", ["reset_monthly_energy", "confirm_meter_reset"])
async def test_reset_monthly_energy_rejects_wrong_entry(
    hass, setup_electricity_pro, action
):
    """Never apply the action to an unrelated configuration."""
    entry = await setup_electricity_pro()
    with patch.object(entry.runtime_data, f"async_{action}") as reset:
        with pytest.raises(ServiceValidationError):
            await hass.services.async_call(
                DOMAIN,
                action,
                {"config_entry_id": "missing", "confirm_reset": True},
                blocking=True,
            )
        reset.assert_not_awaited()


async def test_get_market_price_forecast_action_returns_normalized_series(
    hass: HomeAssistant,
    setup_electricity_pro: Callable[..., CoroutineType[Any, Any, MockConfigEntry]],
) -> None:
    """The response-only action should return one explicit entry's series."""
    with patch(
        "custom_components.electricity_pro.coordinator.dt_util.now",
        return_value=datetime(2026, 8, 13, 10, 1, tzinfo=UTC),
    ):
        await setup_electricity_pro()
        entry = await setup_electricity_pro(
            forecast_price_area="SE3",
            forecast_currency="SEK",
            forecast_nordpool_config_entry="nordpool-entry-id",
            forecast_intervals=[
                {
                    "start": "2026-08-13T10:00:00+00:00",
                    "end": "2026-08-13T10:15:00+00:00",
                    "price": -50,
                },
                {
                    "start": "2026-08-13T10:15:00+00:00",
                    "end": "2026-08-13T10:30:00+00:00",
                    "price": 300,
                },
            ],
        )

    response = await hass.services.async_call(
        DOMAIN,
        SERVICE_GET_MARKET_PRICE_FORECAST,
        {ATTR_CONFIG_ENTRY_ID: entry.entry_id},
        blocking=True,
        return_response=True,
    )

    assert response is not None
    assert response["currency"] == "SEK"
    assert response["area"] == "SE3"
    assert response["intervals"] == [
        {
            "start": "2026-08-13T10:00:00+00:00",
            "end": "2026-08-13T10:15:00+00:00",
            "price": -0.05,
        },
        {
            "start": "2026-08-13T10:15:00+00:00",
            "end": "2026-08-13T10:30:00+00:00",
            "price": 0.3,
        },
    ]


async def test_get_market_price_forecast_action_requires_loaded_entry(
    hass: HomeAssistant,
    setup_electricity_pro: Callable[..., CoroutineType[Any, Any, MockConfigEntry]],
) -> None:
    """The action should reject unknown and unloaded config entries."""
    entry = await setup_electricity_pro()
    await hass.config_entries.async_unload(entry.entry_id)

    with pytest.raises(ServiceValidationError, match="not loaded"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_GET_MARKET_PRICE_FORECAST,
            {ATTR_CONFIG_ENTRY_ID: entry.entry_id},
            blocking=True,
            return_response=True,
        )


async def test_get_market_price_forecast_action_rejects_unavailable_series(
    hass: HomeAssistant,
    setup_electricity_pro: Callable[..., CoroutineType[Any, Any, MockConfigEntry]],
) -> None:
    """The action should report when no normalized forecast is configured."""
    entry = await setup_electricity_pro()

    with pytest.raises(ServiceValidationError, match="unavailable"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_GET_MARKET_PRICE_FORECAST,
            {ATTR_CONFIG_ENTRY_ID: entry.entry_id},
            blocking=True,
            return_response=True,
        )
