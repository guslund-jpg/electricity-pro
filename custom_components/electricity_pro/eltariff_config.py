"""Transient tariff selection and read-only previews in the Grid options menu."""

from typing import Any
from zoneinfo import ZoneInfo

import probatio as vol
from homeassistant.config_entries import ConfigFlowResult
from homeassistant.helpers import selector
from homeassistant.util import dt as dt_util

from .eltariff import CHARGE_STATUSES, OPERATORS, EltariffError, TariffPreview
from .eltariff_api import async_tariff_previews
from .eltariff_imports import EltariffImports
from .eltariff_prices import ImportedPeriod
from .eltariff_activation import EltariffActivationFlow


def _preview_schema(preview: TariffPreview, manual: dict[str, Any]) -> vol.Schema:
    fields: dict[Any, Any] = {}

    def text(key: str, value: str) -> None:
        fields[vol.Optional(key, default=value)] = selector.TextSelector(
            selector.TextSelectorConfig(read_only=True)
        )

    text("tariff", f"{preview.name} ({preview.product})")
    text("evaluated_on", str(preview.evaluated_on))
    text(
        "validity",
        f"{preview.valid_from}–{preview.valid_to} ({preview.timezone})",
    )
    for key, charge in (
        ("fixed", preview.fixed),
        ("transfer", preview.transfer),
        ("tax", preview.tax),
    ):
        fields[vol.Optional(f"{key}_status", default=charge.status)] = (
            selector.SelectSelector(
                selector.SelectSelectorConfig(
                    read_only=True,
                    options=list(CHARGE_STATUSES),
                    translation_key="eltariff_charge_status",
                )
            )
        )
        if charge.amount is not None:
            amount = f"{charge.amount:.2f}" if key == "fixed" else str(charge.amount)
            text(f"{key}_amount", f"{amount} SEK")
        if charge.published:
            text("fixed_published", "; ".join(charge.published))
    text(
        "excluded_components",
        str(preview.excluded_components)
        if preview.excluded_components is not None
        else "—",
    )
    for key in (
        "fixed_grid_fee_monthly",
        "grid_fee_per_kwh",
        "grid_fee_high_per_kwh",
        "energy_tax_per_kwh",
    ):
        value = manual.get(key)
        text(f"manual_{key}", str(value) if value is not None else "—")
    fields[
        vol.Optional(
            "import_status", default="ready" if preview.import_terms else "unsupported"
        )
    ] = selector.SelectSelector(
        selector.SelectSelectorConfig(
            read_only=True,
            options=["ready", "unsupported"],
            translation_key="eltariff_import_status",
        )
    )
    if preview.import_terms is not None:
        terms = preview.import_terms
        text(
            "price_validity",
            f"{terms.valid_from}–{terms.valid_until} ({terms.timezone})",
        )
        fields[vol.Optional("save_prices", default=False)] = selector.BooleanSelector()
    return vol.Schema(fields)


class EltariffFlow(EltariffActivationFlow):
    """Save evidence only on explicit consent; never update pricing/options."""

    _eltariff_choices: tuple[TariffPreview, ...] = ()
    _eltariff_preview: TariffPreview | None = None
    _eltariff_save_status = "stored"

    def _eltariff_entry_id(self) -> str:
        raise NotImplementedError

    def _eltariff_manual_defaults(self) -> dict[str, Any]:
        raise NotImplementedError

    async def async_step_grid_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        raise NotImplementedError

    async def async_step_eltariff(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if (back := self._navigation_back(user_input)) is not None:
            return back
        errors = {}
        self._eltariff_choices = ()
        self._eltariff_preview = None
        if user_input is not None:
            try:
                self._eltariff_choices = await async_tariff_previews(
                    self.hass, user_input["operator"], dt_util.utcnow()
                )
            except EltariffError as error:
                errors["base"] = f"eltariff_{error}"
            else:
                return await self.async_step_eltariff_tariff()
        options: list[selector.SelectOptionDict] = [
            {"value": key, "label": operator.name}
            for key, operator in OPERATORS.items()
        ]
        return self.async_show_form(
            step_id="eltariff",
            data_schema=vol.Schema(
                {
                    vol.Required("operator"): selector.SelectSelector(
                        selector.SelectSelectorConfig(options=options)
                    )
                }
            ),
            errors=errors,
        )

    async def async_step_eltariff_tariff(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if (back := self._navigation_back(user_input)) is not None:
            return back
        errors = {}
        if user_input is not None:
            preview = next(
                (p for p in self._eltariff_choices if p.id == user_input["tariff_id"]),
                None,
            )
            if preview is None or not preview.valid_at(dt_util.utcnow()):
                errors["base"] = "eltariff_expired"
            else:
                self._eltariff_preview = preview
                return await self.async_step_eltariff_preview()
        options: list[selector.SelectOptionDict] = [
            {
                "value": p.id,
                "label": f"{p.name} ({p.product}; {p.valid_from}–{p.valid_to})",
            }
            for p in self._eltariff_choices
        ]
        return self.async_show_form(
            step_id="eltariff_tariff",
            data_schema=vol.Schema(
                {
                    vol.Required("tariff_id"): selector.SelectSelector(
                        selector.SelectSelectorConfig(options=options)
                    )
                }
            ),
            errors=errors,
        )

    async def async_step_eltariff_preview(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if (back := self._navigation_back(user_input)) is not None:
            return back
        if user_input is not None:
            if user_input.get("save_prices") is True:
                return await self._async_save_eltariff()
            self._eltariff_choices = ()
            self._eltariff_preview = None
            return await self.async_step_grid_settings()
        if self._eltariff_preview is None:
            return await self.async_step_eltariff()
        return self.async_show_form(
            step_id="eltariff_preview",
            data_schema=_preview_schema(
                self._eltariff_preview, self._eltariff_manual_defaults()
            ),
        )

    async def _async_save_eltariff(self) -> ConfigFlowResult:
        preview = self._eltariff_preview
        now = dt_util.utcnow()
        errors = {}
        if preview is None or not preview.valid_at(now):
            errors["base"] = "eltariff_expired"
        elif preview.import_terms is None:
            errors["base"] = "eltariff_import_invalid"
        else:
            try:
                _, added = await EltariffImports(
                    self.hass, self._eltariff_entry_id()
                ).async_confirm(preview.import_terms, now)
            except EltariffError as error:
                errors["base"] = f"eltariff_{error}"
            else:
                self._eltariff_save_status = "saved" if added else "duplicate"
                self._eltariff_choices = ()
                self._eltariff_preview = None
                return await self.async_step_eltariff_saved()
        if preview is None:
            return await self.async_step_eltariff()
        return self.async_show_form(
            step_id="eltariff_preview",
            data_schema=_preview_schema(preview, self._eltariff_manual_defaults()),
            errors=errors,
        )

    async def async_step_eltariff_saved(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if (back := self._navigation_back(user_input)) is not None:
            return back
        if user_input is not None:
            self._eltariff_save_status = "stored"
            return await self.async_step_grid_settings()
        errors = {}
        periods: tuple[ImportedPeriod, ...] = ()
        try:
            periods = await EltariffImports(
                self.hass, self._eltariff_entry_id()
            ).async_periods()
        except EltariffError as error:
            errors["base"] = f"eltariff_{error}"
        status = (
            "invalid" if errors else self._eltariff_save_status if periods else "empty"
        )
        rows = []
        for period in periods:
            zone = ZoneInfo(period.terms.timezone)
            rows.append(
                f"{period.start.astimezone(zone).isoformat()} – {period.end.astimezone(zone).isoformat()}: {period.terms.name} ({period.terms.product})"
            )
        fields: dict[Any, Any] = {
            vol.Optional("import_status", default=status): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    read_only=True,
                    options=["saved", "duplicate", "stored", "empty", "invalid"],
                    translation_key="eltariff_import_status",
                )
            ),
            vol.Optional(
                "period_count", default=str(len(periods)) if not errors else "—"
            ): selector.TextSelector(selector.TextSelectorConfig(read_only=True)),
            vol.Optional(
                "periods", default="\n".join(rows) or "—"
            ): selector.TextSelector(
                selector.TextSelectorConfig(read_only=True, multiline=True)
            ),
        }
        if periods:
            for role, amount in periods[-1].terms.gross_amounts().items():
                value = f"{amount:.2f}" if role == "fixed" else str(amount)
                fields[vol.Optional(f"stored_{role}", default=value)] = (
                    selector.TextSelector(selector.TextSelectorConfig(read_only=True))
                )
        return self.async_show_form(
            step_id="eltariff_saved", data_schema=vol.Schema(fields), errors=errors
        )
