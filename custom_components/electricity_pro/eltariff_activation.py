"""Explicit selection and review of saved rates, separate from evidence import."""

from typing import Any

import probatio as vol
from homeassistant.config_entries import ConfigEntryBaseFlow, ConfigFlowResult
from homeassistant.helpers import selector
from homeassistant.helpers.translation import async_get_translations

from .coordinator import ElectricityProCoordinator
from .eltariff import EltariffError
from .eltariff_imports import EltariffImports
from .eltariff_prices import ImportedPeriod
from .const import DOMAIN


class EltariffActivationFlow(ConfigEntryBaseFlow):
    _activation_periods: tuple[ImportedPeriod, ...] = ()
    _activation_index: int | None = None

    def _eltariff_entry_id(self) -> str:
        raise NotImplementedError

    def _eltariff_manual_defaults(self) -> dict[str, Any]:
        raise NotImplementedError

    def _eltariff_runtime(self) -> ElectricityProCoordinator | None:
        raise NotImplementedError

    async def _async_manual_label(self) -> str:
        translations = await async_get_translations(
            self.hass,
            str(self.context.get("language") or self.hass.config.language),
            "selector",
            {DOMAIN},
        )
        return translations.get(
            f"component.{DOMAIN}.selector.eltariff_source.options.manual", "Manual"
        )

    async def async_step_grid_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        raise NotImplementedError

    async def async_step_eltariff_use(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors = {}
        if user_input is not None:
            source = user_input.get("source")
            if source == "manual":
                self._activation_index = None
                return await self.async_step_eltariff_activate()
            if (
                isinstance(source, str)
                and source.isdigit()
                and int(source) < len(self._activation_periods)
            ):
                self._activation_index = int(source)
                return await self.async_step_eltariff_activate()
            errors["base"] = "eltariff_activation_invalid"
        else:
            try:
                self._activation_periods = await EltariffImports(
                    self.hass, self._eltariff_entry_id()
                ).async_periods()
            except EltariffError as error:
                errors["base"] = f"eltariff_{error}"
                self._activation_periods = ()
        options: list[selector.SelectOptionDict] = [
            {"value": "manual", "label": await self._async_manual_label()}
        ]
        for index, period in enumerate(self._activation_periods):
            terms = period.terms
            options.append(
                {
                    "value": str(index),
                    "label": f"{terms.name} ({terms.product}; {terms.valid_from}–{terms.valid_until})",
                }
            )
        return self.async_show_form(
            step_id="eltariff_use",
            errors=errors,
            data_schema=vol.Schema(
                {
                    vol.Required("source"): selector.SelectSelector(
                        selector.SelectSelectorConfig(options=options)
                    )
                }
            ),
        )

    async def async_step_eltariff_activate(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        runtime = self._eltariff_runtime()
        errors = {}
        if user_input is not None:
            if user_input.get("confirm") is not True:
                return await self.async_step_grid_settings()
            try:
                if runtime is None:
                    raise EltariffError("not_loaded")
                await runtime.async_activate_eltariff(self._activation_index)
            except EltariffError as error:
                errors["base"] = f"eltariff_{error}"
            else:
                return await self.async_step_grid_settings()
        fields: dict[Any, Any] = {}

        def text(key: str, value: str) -> None:
            fields[vol.Optional(key, default=value)] = selector.TextSelector(
                selector.TextSelectorConfig(read_only=True)
            )

        selected = runtime.grid_prices.selected if runtime is not None else None
        manual_label = await self._async_manual_label()
        text(
            "active",
            f"{selected.name} ({selected.product}; {selected.valid_from}–{selected.valid_until})"
            if selected
            else manual_label,
        )
        manual = self._eltariff_manual_defaults()
        for key in (
            "grid_fee_per_kwh",
            "grid_fee_high_per_kwh",
            "energy_tax_per_kwh",
            "fixed_grid_fee_monthly",
        ):
            value = manual.get(key)
            text(f"manual_{key}", str(value) if value is not None else "—")
        index = self._activation_index
        if index is not None and index < len(self._activation_periods):
            terms = self._activation_periods[index].terms
            text(
                "selected",
                f"{terms.name} ({terms.product}; {terms.valid_from}–{terms.valid_until}; {terms.timezone})",
            )
            for role, amount in terms.gross_amounts().items():
                text(f"selected_{role}", str(amount))
        else:
            text("selected", manual_label)
        fields[vol.Optional("confirm", default=False)] = selector.BooleanSelector()
        return self.async_show_form(
            step_id="eltariff_activate", data_schema=vol.Schema(fields), errors=errors
        )
