"""One reviewed API choice across installation, options and restart recovery."""

from copy import deepcopy
import asyncio
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from homeassistant import config_entries
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.storage import Store
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.electricity_pro.const import DOMAIN
from custom_components.electricity_pro.coordinator import ElectricityProCoordinator
from custom_components.electricity_pro.eltariff_imports import EltariffImports
from custom_components.electricity_pro.grid_selection import INITIAL_GRID_TARIFF
from tests.flow_helpers import (
    confirm_measurements,
    confirm_market,
    confirm_supplier,
    confirm_production,
    confirm_review,
    form_values,
    TIBBER_CONTRACT,
)
from tests.test_eltariff import NOW
from tests.test_eltariff import preview, provider_data
from tests.test_eltariff import component
from tests.test_eltariff_config import http_session as http_session, serve, response
from tests.test_eltariff_imports import (
    hass_storage as hass_storage,
    hass_config_dir as hass_config_dir,
)
from tests.flow_helpers import confirm_grid


async def new_grid(hass, freezer, profile="custom"):
    freezer.move_to(NOW)
    await hass.config.async_set_time_zone("Europe/Stockholm")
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
    hass.states.async_set("sensor.power", "1000", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.price", "1.25", {"unit_of_measurement": "SEK/kWh"})
    manager = hass.config_entries.flow
    result = await manager.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await manager.async_configure(result["flow_id"], {"setup_method": profile})
    result = await confirm_measurements(
        manager, result, {"power_entity": "sensor.power"}
    )
    result = await confirm_market(manager, result)
    result = await confirm_supplier(manager, result, TIBBER_CONTRACT, manual_grid=False)
    assert result["step_id"] == "grid_choice"
    return manager, result


async def choose_api(manager, result, http_session, operator="goteborg"):
    data = serve(http_session, operator)
    result = await manager.async_configure(result["flow_id"], {"choice": operator})
    assert result["step_id"] == "grid_tariff"
    result = await manager.async_configure(
        result["flow_id"], {"tariff_id": data["response"]["tariffs"][0]["id"]}
    )
    assert result["step_id"] == "grid_tariff_review"
    return result


async def finish_setup(manager, result):
    result = await manager.async_configure(result["flow_id"], {"decision": "use"})
    result = await confirm_production(manager, result)
    result = await manager.async_configure(result["flow_id"], {})
    assert result["step_id"] == "review"
    return await confirm_review(manager, result)


@pytest.mark.parametrize("profile", ["custom", "tibber"])
@pytest.mark.parametrize("operator", ["goteborg", "halmstad", "falu"])
async def test_new_installation_selects_api_without_manual_amounts_and_starts_priced(
    hass, freezer, http_session, profile, operator
):
    manager, result = await new_grid(hass, freezer, profile)
    result = await choose_api(manager, result, http_session, operator)
    shown = form_values(result)
    assert {"fixed", "transfer", "tax", "validity"} <= shown.keys()
    assert "save_prices" not in shown and "confirm" not in shown
    assert not list(Path(hass.config.path(".storage")).glob("electricity_pro.*"))
    seen = []
    original = ElectricityProCoordinator._read

    def read(runtime, **kwargs):
        seen.append(runtime.grid_prices.selected)
        return original(runtime, **kwargs)

    with patch.object(ElectricityProCoordinator, "_read", read):
        result = await finish_setup(manager, result)
        await hass.async_block_till_done()
    assert result["type"] == "create_entry"
    entry = result["result"]
    runtime = entry.runtime_data
    assert seen and all(selected is not None for selected in seen)
    assert runtime.grid_prices.selected.operator == operator
    assert runtime.grid_prices.revision == 1
    assert INITIAL_GRID_TARIFF not in entry.data
    assert entry.data.get("grid_fee_per_kwh") is None
    assert entry.data.get("energy_tax_per_kwh") is None
    assert entry.data.get("fixed_grid_fee_monthly") is None
    assert runtime.hourly_import.history is None
    assert len(await EltariffImports(hass, entry.entry_id).async_periods()) == 1
    before = runtime.grid_prices.as_dict()
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert entry.runtime_data.grid_prices.as_dict() == before
    assert len(await EltariffImports(hass, entry.entry_id).async_periods()) == 1


@pytest.mark.parametrize("stage", ["choice", "tariff", "review", "after_choice"])
async def test_cancelled_installation_has_no_import_or_statistics_files(
    hass, freezer, http_session, stage
):
    manager, result = await new_grid(hass, freezer)
    if stage != "choice":
        data = serve(http_session)
        result = await manager.async_configure(
            result["flow_id"], {"choice": "goteborg"}
        )
        if stage != "tariff":
            result = await manager.async_configure(
                result["flow_id"], {"tariff_id": data["response"]["tariffs"][0]["id"]}
            )
        if stage == "after_choice":
            result = await manager.async_configure(
                result["flow_id"], {"decision": "use"}
            )
    manager.async_abort(result["flow_id"])
    assert not list(Path(hass.config.path(".storage")).glob("electricity_pro.*"))


async def test_options_one_confirmation_replaces_manual_fees_and_preserves_booked_costs(
    hass, freezer, http_session, setup_electricity_pro
):
    from tests.test_eltariff_activation import setup, meter
    from tests.test_grid_prices import local

    entry = await setup(hass, setup_electricity_pro, freezer)
    await meter(hass, freezer, local(15, 12) + timedelta(minutes=1), 101)
    before = deepcopy(entry.runtime_data._statistics_data()["local_costs"])
    settings = deepcopy((dict(entry.data), dict(entry.options)))
    manager = hass.config_entries.options
    root = await manager.async_init(entry.entry_id)
    result = await manager.async_configure(
        root["flow_id"], {"next_step_id": "grid_settings"}
    )
    assert result["step_id"] == "grid_choice"
    result = await choose_api(manager, result, http_session)
    result = await manager.async_configure(result["flow_id"], {"decision": "use"})
    assert result["step_id"] == "grid_choice"
    assert entry.runtime_data.grid_prices.selected.operator == "goteborg"
    assert form_values(result)["transfer"] == "0.23 SEK/kWh"
    assert entry.runtime_data._statistics_data()["local_costs"] == before
    assert (entry.data, entry.options) == settings
    revision = entry.runtime_data.grid_prices.revision
    serve(http_session)
    result = await manager.async_configure(result["flow_id"], {"choice": "refresh"})
    tariff_id = entry.runtime_data.grid_prices.selected.tariff_id
    assert form_values(result)["tariff_id"] == tariff_id
    result = await manager.async_configure(result["flow_id"], {"tariff_id": tariff_id})
    result = await manager.async_configure(result["flow_id"], {"decision": "use"})
    assert entry.runtime_data.grid_prices.revision == revision
    manager.async_abort(result["flow_id"])


async def test_preview_error_can_retry_or_choose_manual_without_writes(
    hass, freezer, http_session
):
    manager, result = await new_grid(hass, freezer)
    http_session.get.side_effect = TimeoutError()
    result = await manager.async_configure(result["flow_id"], {"choice": "goteborg"})
    assert result["errors"] == {"base": "eltariff_cannot_connect"}
    result = await manager.async_configure(result["flow_id"], {"choice": "manual"})
    assert result["step_id"] == "grid"
    manager.async_abort(result["flow_id"])
    assert not list(Path(hass.config.path(".storage")).glob("electricity_pro.*"))


async def test_expired_review_never_creates_entry_or_import(
    hass, freezer, http_session
):
    manager, result = await new_grid(hass, freezer)
    result = await choose_api(manager, result, http_session)
    freezer.move_to("2027-01-01T00:00:00Z")
    result = await manager.async_configure(result["flow_id"], {"decision": "use"})
    assert result["errors"] == {"base": "eltariff_expired"}
    manager.async_abort(result["flow_id"])
    assert not list(Path(hass.config.path(".storage")).glob("electricity_pro.*"))


def pending_entry(hass):
    terms = preview(provider_data()).import_terms
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            "power_entity": "sensor.power",
            **TIBBER_CONTRACT,
            INITIAL_GRID_TARIFF: {
                "terms": terms.as_dict(),
                "confirmed_at": NOW.isoformat(),
            },
        },
    )
    entry.add_to_hass(hass)
    return entry


async def pending_sources(hass, freezer):
    freezer.move_to(NOW)
    await hass.config.async_set_time_zone("Europe/Stockholm")
    hass.states.async_set("sensor.power", "1000", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.price", "1.25", {"unit_of_measurement": "SEK/kWh"})


async def test_first_start_write_failure_retains_draft_and_retry_deduplicates_evidence(
    hass, freezer
):
    await pending_sources(hass, freezer)
    entry = pending_entry(hass)
    with patch(
        "custom_components.electricity_pro.coordinator._StatisticsStore.async_save",
        side_effect=OSError("disk failure"),
    ):
        assert not await hass.config_entries.async_setup(entry.entry_id)
    assert INITIAL_GRID_TARIFF in entry.data
    assert entry.runtime_data.data is None
    assert entry.runtime_data.grid_prices.periods == ()
    assert len(await EltariffImports(hass, entry.entry_id).async_periods()) == 1
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert INITIAL_GRID_TARIFF not in entry.data
    assert entry.runtime_data.grid_prices.revision == 1
    assert len(await EltariffImports(hass, entry.entry_id).async_periods()) == 1


async def test_initial_selection_never_overwrites_an_existing_unpriced_checkpoint(
    hass, freezer
):
    await pending_sources(hass, freezer)
    entry = pending_entry(hass)
    key = f"{DOMAIN}.{entry.entry_id}.statistics"
    saved = {"unrelated": {"preserve": "original"}}
    await Store(hass, 1, key).async_save(saved)
    with patch.object(Store, "async_save") as save:
        assert not await hass.config_entries.async_setup(entry.entry_id)
        save.assert_not_called()
    assert await Store(hass, 1, key).async_load() == saved
    assert INITIAL_GRID_TARIFF in entry.data


async def test_setup_retry_after_committed_activation_does_not_reactivate_old_prices(
    hass, freezer
):
    await pending_sources(hass, freezer)
    entry = pending_entry(hass)
    original = deepcopy(dict(entry.data))
    assert await hass.config_entries.async_setup(entry.entry_id)
    checkpoint = entry.runtime_data.grid_prices.as_dict()
    assert await hass.config_entries.async_unload(entry.entry_id)
    # Simulate a crash after the price write and before removing the setup draft.
    hass.config_entries.async_update_entry(entry, data=original)
    with patch(
        "custom_components.electricity_pro.eltariff_imports.EltariffImports.async_confirm"
    ) as confirm:
        assert await hass.config_entries.async_setup(entry.entry_id)
        confirm.assert_not_called()
    assert entry.runtime_data.grid_prices.as_dict() == checkpoint
    assert INITIAL_GRID_TARIFF not in entry.data


@pytest.mark.parametrize("currency", ["EUR/kWh", "NOK/kWh"])
async def test_non_sek_source_cannot_silently_adopt_sek_api_prices(
    hass, freezer, http_session, currency
):
    manager, result = await new_grid(hass, freezer)
    result = await choose_api(manager, result, http_session)
    hass.states.async_set("sensor.price", "1.25", {"unit_of_measurement": currency})
    result = await manager.async_configure(result["flow_id"], {"decision": "use"})
    assert result["errors"] == {"base": "eltariff_activation_invalid"}
    manager.async_abort(result["flow_id"])


async def test_timezone_mismatch_is_explained_as_unsupported_context(
    hass, freezer, http_session
):
    manager, result = await new_grid(hass, freezer)
    result = await choose_api(manager, result, http_session)
    await hass.config.async_set_time_zone("Europe/Helsinki")
    result = await manager.async_configure(result["flow_id"], {"decision": "use"})
    assert result["errors"] == {"base": "eltariff_activation_invalid"}
    manager.async_abort(result["flow_id"])


@pytest.mark.parametrize("language", ["en", "sv"])
async def test_shared_flow_translations_resolve_fields_selectors_and_errors(
    hass, freezer, http_session, language
):
    from homeassistant.helpers.translation import async_get_translations

    manager, result = await new_grid(hass, freezer)
    labels = await async_get_translations(hass, language, "config", {DOMAIN})
    selectors = await async_get_translations(hass, language, "selector", {DOMAIN})
    for field in result["data_schema"].schema:
        assert labels[f"component.{DOMAIN}.config.step.grid_choice.data.{field.schema}"]
    options = next(
        value
        for key, value in result["data_schema"].schema.items()
        if key.schema == "choice"
    ).config["options"]
    assert "advanced" not in options and "back" not in options
    for choice in options:
        assert selectors[f"component.{DOMAIN}.selector.grid_choice.options.{choice}"]
    result = await choose_api(manager, result, http_session)
    for field in result["data_schema"].schema:
        assert labels[
            f"component.{DOMAIN}.config.step.grid_tariff_review.data.{field.schema}"
        ]
    manager.async_abort(result["flow_id"])


async def test_unsupported_tariff_is_visible_and_can_switch_to_manual(
    hass, freezer, http_session
):
    manager, result = await new_grid(hass, freezer)
    data = provider_data()
    component(data)["unit"] = "kW"
    http_session.get.side_effect = [response(data["info"]), response(data["response"])]
    result = await manager.async_configure(result["flow_id"], {"choice": "goteborg"})
    result = await manager.async_configure(
        result["flow_id"], {"tariff_id": data["response"]["tariffs"][0]["id"]}
    )
    assert form_values(result)["transfer_status"] == "unsupported"
    result = await manager.async_configure(result["flow_id"], {"decision": "use"})
    assert result["errors"] == {"base": "eltariff_unsupported_tariff"}
    result = await manager.async_configure(result["flow_id"], {"decision": "manual"})
    assert result["step_id"] == "grid"
    manager.async_abort(result["flow_id"])


@pytest.mark.parametrize("replacement", ["manual", "api"])
async def test_failed_initial_setup_can_be_replaced_in_options(
    hass, freezer, http_session, replacement
):
    await pending_sources(hass, freezer)
    entry = pending_entry(hass)
    with patch(
        "custom_components.electricity_pro.coordinator._StatisticsStore.async_save",
        side_effect=OSError("disk failure"),
    ):
        assert not await hass.config_entries.async_setup(entry.entry_id)
    manager = hass.config_entries.options
    result = await manager.async_init(entry.entry_id)
    result = await manager.async_configure(
        result["flow_id"], {"next_step_id": "grid_settings"}
    )
    if replacement == "manual":
        result = await manager.async_configure(result["flow_id"], {"choice": "manual"})
        result = await confirm_grid(
            manager, result, {"grid_fee_per_kwh": 0.1, "energy_tax_per_kwh": 0.2}
        )
    else:
        serve(http_session)
        result = await manager.async_configure(result["flow_id"], {"choice": "refresh"})
        tariff_id = form_values(result)["tariff_id"]
        result = await manager.async_configure(
            result["flow_id"], {"tariff_id": tariff_id}
        )
        result = await manager.async_configure(result["flow_id"], {"decision": "use"})
    assert result["type"] == "create_entry"
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert INITIAL_GRID_TARIFF not in entry.data
    assert (entry.runtime_data.grid_prices.selected is None) == (
        replacement == "manual"
    )


async def test_options_activation_failure_retains_current_prices_and_retries_once(
    hass, freezer, http_session, setup_electricity_pro
):
    from tests.test_eltariff_activation import setup

    entry = await setup(hass, setup_electricity_pro, freezer)
    await entry.runtime_data.async_activate_eltariff(0)
    freezer.tick(timedelta(minutes=1))
    before = entry.runtime_data.grid_prices.as_dict()
    manager = hass.config_entries.options
    root = await manager.async_init(entry.entry_id)
    result = await manager.async_configure(
        root["flow_id"], {"next_step_id": "grid_settings"}
    )
    result = await manager.async_configure(result["flow_id"], {"choice": "change"})
    serve(http_session, "halmstad")
    result = await manager.async_configure(result["flow_id"], {"operator": "halmstad"})
    tariff_id = provider_data("halmstad")["response"]["tariffs"][0]["id"]
    result = await manager.async_configure(result["flow_id"], {"tariff_id": tariff_id})
    accounts = deepcopy(entry.runtime_data._statistics_data()["local_costs"])
    with patch.object(
        entry.runtime_data._store, "async_save", side_effect=OSError("disk failure")
    ):
        result = await manager.async_configure(result["flow_id"], {"decision": "use"})
    assert result["errors"] == {"base": "eltariff_storage_failed"}
    assert entry.runtime_data.grid_prices.as_dict() == before
    assert entry.runtime_data._statistics_data()["local_costs"] == accounts
    assert len(await EltariffImports(hass, entry.entry_id).async_periods()) == 2
    result = await manager.async_configure(result["flow_id"], {"decision": "use"})
    assert entry.runtime_data.grid_prices.selected.operator == "halmstad"
    assert entry.runtime_data.grid_prices.revision == before["revision"] + 1
    assert len(await EltariffImports(hass, entry.entry_id).async_periods()) == 2
    manager.async_abort(result["flow_id"])


async def test_current_api_opens_editable_manual_draft_without_changing_source(
    hass, freezer, setup_electricity_pro
):
    from tests.test_eltariff_activation import setup

    entry = await setup(hass, setup_electricity_pro, freezer)
    saved = deepcopy(dict(entry.options))
    await entry.runtime_data.async_activate_eltariff(0)
    freezer.tick(timedelta(minutes=1))
    manager = hass.config_entries.options
    root = await manager.async_init(entry.entry_id)
    result = await manager.async_configure(
        root["flow_id"], {"next_step_id": "grid_settings"}
    )
    result = await manager.async_configure(result["flow_id"], {"choice": "manual"})
    assert result["step_id"] == "grid"
    assert form_values(result)["fixed_grid_fee_monthly"] == 310
    assert entry.runtime_data.grid_prices.selected is not None
    assert entry.options == saved
    manager.async_abort(result["flow_id"])
    assert entry.runtime_data.grid_prices.selected is not None


@pytest.mark.parametrize("method", ["api", "manual"])
async def test_options_cannot_replace_a_draft_while_startup_is_committing(
    hass, freezer, http_session, method
):
    await pending_sources(hass, freezer)
    entry = pending_entry(hass)
    manager = hass.config_entries.options
    result = await manager.async_init(entry.entry_id)
    result = await manager.async_configure(
        result["flow_id"], {"next_step_id": "grid_settings"}
    )
    if method == "manual":
        result = await manager.async_configure(result["flow_id"], {"choice": "manual"})
    else:
        serve(http_session)
        result = await manager.async_configure(result["flow_id"], {"choice": "refresh"})
        result = await manager.async_configure(
            result["flow_id"], {"tariff_id": form_values(result)["tariff_id"]}
        )
    from custom_components.electricity_pro.coordinator import _StatisticsStore

    original = _StatisticsStore.async_save
    entered = asyncio.Event()
    release = asyncio.Event()

    async def hold(store, data):
        entered.set()
        await release.wait()
        await original(store, data)

    with patch.object(_StatisticsStore, "async_save", hold):
        task = asyncio.create_task(hass.config_entries.async_setup(entry.entry_id))
        try:
            await entered.wait()
            before = deepcopy((dict(entry.data), dict(entry.options)))
            if method == "manual":
                result = await confirm_grid(manager, result, {"grid_fee_per_kwh": 0.1})
            else:
                result = await manager.async_configure(
                    result["flow_id"], {"decision": "use"}
                )
            assert result["errors"] == {"base": "eltariff_not_loaded"}
            assert (entry.data, entry.options) == before
        finally:
            release.set()
            assert await task
    assert entry.runtime_data.grid_prices.revision == 1
    manager.async_abort(result["flow_id"])


async def test_back_from_api_review_never_confirms_or_activates(
    hass, freezer, http_session
):
    from unittest.mock import patch
    from custom_components.electricity_pro.flow_navigation import NAVIGATION

    manager, result = await new_grid(hass, freezer)
    result = await choose_api(manager, result, http_session)
    assert result["step_id"] == "grid_tariff_review"
    with (
        patch(
            "custom_components.electricity_pro.eltariff_imports.EltariffImports.async_confirm"
        ) as confirm,
        patch(
            "custom_components.electricity_pro.coordinator.ElectricityProCoordinator.async_change_grid_prices"
        ) as change,
        patch("homeassistant.helpers.storage.Store.async_save") as save,
    ):
        result = await manager.async_configure(
            result["flow_id"], {NAVIGATION: "back", "decision": "use"}
        )
    assert result["step_id"] == "grid_tariff"
    assert not hass.config_entries.async_entries(DOMAIN)
    confirm.assert_not_called()
    change.assert_not_called()
    save.assert_not_called()
    result = await manager.async_configure(result["flow_id"], {NAVIGATION: "back"})
    assert result["step_id"] == "grid_choice"
    manager.async_abort(result["flow_id"])
