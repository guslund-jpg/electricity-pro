"""Manual-only setup and recovery of previously confirmed development tariffs."""

from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from homeassistant import config_entries
from homeassistant.helpers.storage import Store
from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.electricity_pro.const import DOMAIN
from custom_components.electricity_pro.saved_grid_tariff import INITIAL_GRID_TARIFF
from custom_components.electricity_pro.config_flow import (
    ElectricityProConfigFlow,
    ElectricityProOptionsFlow,
)
from tests.saved_grid_helpers import saved_terms
from tests.test_saved_grid_runtime import (
    hass_storage as hass_storage,
    hass_config_dir as hass_config_dir,
)
from tests.flow_helpers import (
    TIBBER_CONTRACT,
    confirm_measurements,
    confirm_market,
    confirm_supplier,
    confirm_grid,
    confirm_production,
    confirm_review,
)


async def sources(hass, freezer):
    freezer.move_to(saved_terms().fetched_at)
    await hass.config.async_set_time_zone("Europe/Stockholm")
    hass.states.async_set("sensor.power", "1000", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.price", "1.25", {"unit_of_measurement": "SEK/kWh"})


def pending_entry(hass):
    terms = saved_terms()
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            "power_entity": "sensor.power",
            **TIBBER_CONTRACT,
            INITIAL_GRID_TARIFF: {
                "terms": terms.as_dict(),
                "confirmed_at": terms.fetched_at.isoformat(),
            },
        },
    )
    entry.add_to_hass(hass)
    return entry


@pytest.mark.parametrize("profile", ["custom", "tibber"])
async def test_new_installation_goes_directly_to_manual_fees_without_api_or_import_store(
    hass, freezer, profile
):
    await sources(hass, freezer)
    if profile == "tibber":
        native = MockConfigEntry(domain="tibber")
        native.add_to_hass(hass)
        device = dr.async_get(hass).async_get_or_create(
            config_entry_id=native.entry_id, identifiers={("tibber", "home")}
        )
        for key in ("power", "electricity_price"):
            er.async_get(hass).async_get_or_create(
                "sensor", "tibber", key, translation_key=key, device_id=device.id
            )
    manager = hass.config_entries.flow
    with patch(
        "homeassistant.helpers.aiohttp_client.async_get_clientsession"
    ) as client:
        result = await manager.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await manager.async_configure(
            result["flow_id"], {"setup_method": profile}
        )
        result = await confirm_measurements(
            manager, result, {"power_entity": "sensor.power"}
        )
        result = await confirm_market(manager, result)
        result = await confirm_supplier(manager, result, TIBBER_CONTRACT)
        assert result["step_id"] == "grid"
        result = await confirm_grid(
            manager,
            result,
            {
                "grid_fee_per_kwh": 0,
                "energy_tax_per_kwh": 0.45,
                "fixed_grid_fee_monthly": 205,
            },
        )
        result = await confirm_production(manager, result)
        result = await manager.async_configure(result["flow_id"], {})
        with patch(
            "custom_components.electricity_pro.async_setup_entry", return_value=True
        ):
            result = await confirm_review(manager, result)
        client.assert_not_called()
    assert result["type"] == "create_entry"
    assert result["data"]["grid_fee_per_kwh"] == 0
    assert result["data"]["fixed_grid_fee_monthly"] == 205
    assert INITIAL_GRID_TARIFF not in result["data"]
    assert not list(Path(hass.config.path(".storage")).glob("*.eltariff_imports"))


@pytest.mark.parametrize(
    "flow_class", [ElectricityProConfigFlow, ElectricityProOptionsFlow]
)
def test_archived_acquisition_and_activation_steps_are_not_available(flow_class):
    for name in (
        "grid_operator",
        "grid_refresh",
        "grid_tariff",
        "grid_tariff_review",
        "eltariff",
        "eltariff_tariff",
        "eltariff_preview",
        "eltariff_saved",
        "eltariff_use",
        "eltariff_activate",
    ):
        assert not hasattr(flow_class, f"async_step_{name}")


async def test_pending_confirmed_setup_retries_atomic_price_checkpoint_without_import_store(
    hass, freezer
):
    await sources(hass, freezer)
    entry = pending_entry(hass)
    before = deepcopy(dict(entry.data))
    with patch(
        "custom_components.electricity_pro.coordinator._StatisticsStore.async_save",
        side_effect=OSError("disk failure"),
    ):
        assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.data == before
    assert entry.runtime_data.grid_prices.periods == ()
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert INITIAL_GRID_TARIFF not in entry.data
    prices = entry.runtime_data.grid_prices
    assert prices.selected == saved_terms()
    assert prices.periods[-1].start == datetime.fromisoformat(
        before[INITIAL_GRID_TARIFF]["confirmed_at"]
    )
    assert not list(Path(hass.config.path(".storage")).glob("*.eltariff_imports"))
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert entry.runtime_data.grid_prices == prices


async def test_pending_setup_never_overwrites_existing_unpriced_statistics(
    hass, freezer
):
    await sources(hass, freezer)
    entry = pending_entry(hass)
    key = f"{DOMAIN}.{entry.entry_id}.statistics"
    saved = {"unrelated": {"preserve": "original"}}
    await Store(hass, 1, key).async_save(saved)
    with patch.object(Store, "async_save") as save:
        assert not await hass.config_entries.async_setup(entry.entry_id)
        save.assert_not_called()
    assert await Store(hass, 1, key).async_load() == saved
    assert INITIAL_GRID_TARIFF in entry.data


async def test_expired_pending_setup_can_be_cancelled_or_replaced_with_manual_without_accounting(
    hass, freezer
):
    await sources(hass, freezer)
    entry = pending_entry(hass)
    freezer.move_to("2027-01-02T00:00:00+01:00")
    assert not await hass.config_entries.async_setup(entry.entry_id)
    manager = hass.config_entries.options
    root = await manager.async_init(entry.entry_id)
    menu = await manager.async_configure(
        root["flow_id"], {"next_step_id": "grid_settings"}
    )
    result = await manager.async_configure(
        menu["flow_id"], {"next_step_id": "grid_manual"}
    )
    manager.async_abort(result["flow_id"])
    assert INITIAL_GRID_TARIFF in entry.data
    root = await manager.async_init(entry.entry_id)
    menu = await manager.async_configure(
        root["flow_id"], {"next_step_id": "grid_settings"}
    )
    result = await manager.async_configure(
        menu["flow_id"], {"next_step_id": "grid_manual"}
    )
    result = await confirm_grid(
        manager, result, {"grid_fee_per_kwh": 0.23, "fixed_grid_fee_monthly": 205}
    )
    assert result["type"] == "create_entry"
    assert INITIAL_GRID_TARIFF not in entry.data
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert entry.runtime_data.grid_prices.selected is None


async def test_crash_after_committed_price_change_does_not_replay_initial_tariff(
    hass, freezer
):
    await sources(hass, freezer)
    entry = pending_entry(hass)
    original = deepcopy(dict(entry.data))
    assert await hass.config_entries.async_setup(entry.entry_id)
    freezer.tick(timedelta(minutes=1))
    await entry.runtime_data.async_change_grid_prices(None)
    prices = entry.runtime_data.grid_prices
    booked = entry.runtime_data._statistics_data()["local_costs"]
    assert await hass.config_entries.async_unload(entry.entry_id)
    # A crash can leave the already consumed draft in the config entry.
    hass.config_entries.async_update_entry(entry, data=original)
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert entry.runtime_data.grid_prices == prices
    assert entry.runtime_data.grid_prices.selected is None
    assert entry.runtime_data._statistics_data()["local_costs"] == booked
    assert INITIAL_GRID_TARIFF not in entry.data


async def test_dormant_import_evidence_is_never_read_rewritten_or_deleted(
    hass, setup_electricity_pro, freezer
):
    from tests.test_manual_grid_edit import active_draft

    entry, manager, result = await active_draft(hass, setup_electricity_pro, freezer)
    path = Path(
        hass.config.path(".storage", f"{DOMAIN}.{entry.entry_id}.eltariff_imports")
    )
    evidence = b"frozen archived evidence: leave untouched, even if unreadable"
    await hass.async_add_executor_job(path.write_bytes, evidence)
    manager.async_abort(result["flow_id"])
    assert await hass.config_entries.async_reload(entry.entry_id)
    root = await manager.async_init(entry.entry_id)
    menu = await manager.async_configure(
        root["flow_id"], {"next_step_id": "grid_settings"}
    )
    result = await manager.async_configure(
        menu["flow_id"], {"next_step_id": "grid_manual"}
    )
    result = await confirm_grid(
        manager, result, {"grid_fee_per_kwh": 0.23, "fixed_grid_fee_monthly": 205}
    )
    assert result["type"] == "create_entry"
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert await hass.async_add_executor_job(path.read_bytes) == evidence
