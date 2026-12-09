"""One operator/tariff/review journey for setup and options; previews stay drafts."""

from datetime import datetime
from typing import Any

import probatio as vol
from homeassistant.config_entries import ConfigFlowResult
from homeassistant.helpers import selector
from homeassistant.util import dt as dt_util

from .eltariff import OPERATORS, EltariffError, TariffPreview
from .eltariff_api import async_tariff_previews
from .eltariff_prices import ImportedTerms
from .grid_config import GRID_KEYS, GridFlow, grid_mode, UNCONFIGURED

INITIAL_GRID_TARIFF = "initial_grid_tariff"


def initial_terms(values: dict[str, Any]) -> ImportedTerms | None:
    value = values.get(INITIAL_GRID_TARIFF)
    return ImportedTerms.from_dict(value["terms"]) if value is not None else None


def validate_selection(terms: ImportedTerms, at: datetime, timezone: str) -> None:
    if terms.timezone != timezone:
        raise EltariffError("activation_invalid")
    if terms.fetched_at > at or not terms.boundary(
        terms.valid_from
    ) <= at < terms.boundary(terms.valid_until):
        raise EltariffError("expired")


def summary_values(terms: ImportedTerms) -> dict[str, str]:
    amounts = terms.gross_amounts()
    values = {
        "operator": OPERATORS[terms.operator].name,
        "tariff": f"{terms.name} ({terms.product})",
        "fixed": f"{amounts['fixed']:.2f} SEK",
        "transfer": f"{amounts['transfer']} SEK/kWh",
        "tax": f"{amounts['tax']} SEK/kWh",
        "validity": f"{terms.valid_from}–{terms.valid_until} ({terms.timezone})",
    }
    annual = [
        c.gross for c in terms.components if c.role == "fixed" and c.unit == "P1Y"
    ]
    monthly = [
        c.gross for c in terms.components if c.role == "fixed" and c.unit == "P1M"
    ]
    if annual:
        values["annual_fixed"] = f"{sum(annual)} SEK"
        if monthly:
            values["monthly_component"] = f"{sum(monthly)} SEK"
    status = (
        "active"
        if terms.boundary(terms.valid_from)
        <= dt_util.utcnow()
        < terms.boundary(terms.valid_until)
        else "expired"
    )
    values["tariff_status"] = status
    return values


def summary_fields(terms: ImportedTerms) -> dict[Any, Any]:
    values = summary_values(terms)
    status = values.pop("tariff_status")
    fields: dict[Any, Any] = {
        vol.Optional(key, default=value): selector.TextSelector(
            selector.TextSelectorConfig(read_only=True)
        )
        for key, value in values.items()
    }
    fields[vol.Optional("tariff_status", default=status)] = selector.SelectSelector(
        selector.SelectSelectorConfig(
            read_only=True,
            options=["active", "expired"],
            translation_key="grid_tariff_status",
        )
    )
    return fields


class GridSelectionFlow(GridFlow):
    _grid_initial_terms: ImportedTerms | None = None
    _grid_previews: tuple[TariffPreview, ...] = ()
    _grid_candidate: TariffPreview | None = None
    _grid_refresh_id: str | None = None
    _grid_choice_error: str | None = None
    _grid_fetch_operator: str | None = None
    _grid_options = False

    def _grid_active_terms(self) -> ImportedTerms | None:
        return self._grid_initial_terms

    def _grid_selection_values(self) -> dict[str, Any]:
        return self._grid_defaults()

    def _validate_grid_selection(self, terms: ImportedTerms) -> None:
        validate_selection(terms, dt_util.utcnow(), self.hass.config.time_zone)
        values = self._grid_selection_values()
        entity = values.get("price_entity")
        state = self.hass.states.get(entity) if entity else None
        unit = state.attributes.get("unit_of_measurement") if state else None
        currency = values.get("forecast_currency") if entity is None else None
        if (unit is not None and unit not in ("SEK/kWh", "SEK/kwh")) or (
            currency is not None and currency != "SEK"
        ):
            raise EltariffError("activation_invalid")

    async def _async_grid_tariff_selected(
        self, terms: ImportedTerms
    ) -> ConfigFlowResult:
        self._grid_initial_terms = terms
        return await self._async_grid_complete(
            {key: self._grid_defaults().get(key) for key in GRID_KEYS}
        )

    async def _async_grid_manual(self) -> ConfigFlowResult:
        self._grid_initial_terms = None
        return await self.async_step_grid()

    async def async_step_grid_advanced(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        raise NotImplementedError

    async def async_step_menu(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        raise NotImplementedError

    async def async_step_grid_choice(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if (back := self._navigation_back(user_input)) is not None:
            return back
        current = self._grid_active_terms()
        choices = (
            ["refresh", "change", "manual"]
            if current
            else [*OPERATORS, "manual", "later"]
        )
        if self._grid_options:
            choices.append("advanced")
        errors = {}
        if user_input is not None:
            choice = user_input.get("choice")
            if choice in OPERATORS and choice in choices:
                return await self._async_fetch_grid(choice)
            if choice == "refresh" and current:
                self._grid_refresh_id = current.tariff_id
                return await self._async_fetch_grid(current.operator)
            if choice == "change" and current:
                return await self.async_step_grid_operator()
            if choice == "manual":
                return await self._async_grid_manual()
            if choice == "later" and current is None:
                self._grid_initial_terms = None
                return await self._async_grid_complete(dict.fromkeys(GRID_KEYS))
            if choice == "advanced" and self._grid_options:
                return await self.async_step_grid_advanced()
            errors["base"] = "eltariff_invalid_operator"
        if self._grid_choice_error:
            errors["base"] = self._grid_choice_error
            self._grid_choice_error = None
        fields = summary_fields(current) if current else {}
        if self._grid_options and current is None:
            status = (
                "not_configured"
                if grid_mode(self._grid_defaults()) == UNCONFIGURED
                else "manual"
            )
            fields[vol.Optional("source_status", default=status)] = (
                selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        read_only=True,
                        options=["manual", "not_configured"],
                        translation_key="grid_source_status",
                    )
                )
            )
        fields[vol.Required("choice")] = selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=choices, translation_key="grid_choice"
            )
        )
        return self.async_show_form(
            step_id="grid_choice", data_schema=vol.Schema(fields), errors=errors
        )

    async def async_step_grid_operator(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if (back := self._navigation_back(user_input)) is not None:
            return back
        if user_input is not None and user_input.get("operator") in OPERATORS:
            return await self._async_fetch_grid(user_input["operator"])
        return self.async_show_form(
            step_id="grid_operator",
            data_schema=vol.Schema(
                {
                    vol.Required("operator"): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=list(OPERATORS), translation_key="grid_choice"
                        )
                    )
                }
            ),
        )

    async def _async_fetch_grid(self, operator: str) -> ConfigFlowResult:
        self._grid_fetch_operator = operator
        self._grid_candidate = None
        try:
            self._grid_previews = await async_tariff_previews(
                self.hass, operator, dt_util.utcnow()
            )
        except EltariffError as error:
            self._grid_choice_error = f"eltariff_{error}"
            return await self.async_step_grid_choice()
        return await self.async_step_grid_tariff()

    async def async_step_grid_tariff(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if (back := self._navigation_back(user_input)) is not None:
            return back
        errors = {}
        if user_input is not None:
            candidate = next(
                (p for p in self._grid_previews if p.id == user_input.get("tariff_id")),
                None,
            )
            if candidate is None or not candidate.valid_at(dt_util.utcnow()):
                errors["base"] = "eltariff_expired"
            else:
                self._grid_candidate = candidate
                return await self.async_step_grid_tariff_review()
        options: list[selector.SelectOptionDict] = [
            {
                "value": p.id,
                "label": f"{p.name} ({p.product}; {p.valid_from}–{p.valid_to})",
            }
            for p in self._grid_previews
        ]
        field = (
            vol.Required("tariff_id", default=self._grid_refresh_id)
            if self._grid_refresh_id in {p.id for p in self._grid_previews}
            else vol.Required("tariff_id")
        )
        return self.async_show_form(
            step_id="grid_tariff",
            errors=errors,
            data_schema=vol.Schema(
                {
                    field: selector.SelectSelector(
                        selector.SelectSelectorConfig(options=options)
                    )
                }
            ),
        )

    async def async_step_grid_tariff_review(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if (back := self._navigation_back(user_input)) is not None:
            return back
        candidate = self._grid_candidate
        if candidate is None:
            return await self.async_step_grid_choice()
        errors = {}
        terms = candidate.import_terms
        if user_input is not None:
            decision = user_input.get("decision", "use")
            if decision == "manual":
                return await self._async_grid_manual()
            if decision == "change":
                return await self.async_step_grid_choice()
            if decision == "retry" and self._grid_fetch_operator is not None:
                self._grid_refresh_id = candidate.id
                return await self._async_fetch_grid(self._grid_fetch_operator)
            try:
                if terms is None:
                    raise EltariffError("unsupported_tariff")
                self._validate_grid_selection(terms)
                return await self._async_grid_tariff_selected(terms)
            except EltariffError as error:
                errors["base"] = f"eltariff_{error}"
        fields = summary_fields(terms) if terms else {}
        fields[
            vol.Optional(
                "excluded_components",
                default=str(candidate.excluded_components)
                if candidate.excluded_components is not None
                else "—",
            )
        ] = selector.TextSelector(selector.TextSelectorConfig(read_only=True))
        if not terms:
            fields[vol.Optional("tariff", default=candidate.name)] = (
                selector.TextSelector(selector.TextSelectorConfig(read_only=True))
            )
            for name, charge in (
                ("fixed", candidate.fixed),
                ("transfer", candidate.transfer),
                ("tax", candidate.tax),
            ):
                fields[vol.Optional(f"{name}_status", default=charge.status)] = (
                    selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            read_only=True,
                            options=[
                                "known",
                                "missing",
                                "unsupported",
                                "invalid",
                                "vat_missing",
                            ],
                            translation_key="eltariff_charge_status",
                        )
                    )
                )
        fields[vol.Required("decision", default="use" if terms else "manual")] = (
            selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=["use", "retry", "change", "manual"],
                    translation_key="grid_decision",
                )
            )
        )
        return self.async_show_form(
            step_id="grid_tariff_review", data_schema=vol.Schema(fields), errors=errors
        )
