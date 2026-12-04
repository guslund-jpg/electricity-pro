"""Transient tariff selection and read-only previews in the Grid options menu."""

from typing import Any

import probatio as vol
from homeassistant.config_entries import ConfigEntryBaseFlow, ConfigFlowResult
from homeassistant.helpers import selector
from homeassistant.util import dt as dt_util

from .eltariff import CHARGE_STATUSES, OPERATORS, EltariffError, TariffPreview
from .eltariff_api import async_tariff_previews


def _preview_schema(preview: TariffPreview) -> vol.Schema:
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
    return vol.Schema(fields)


class EltariffFlow(ConfigEntryBaseFlow):
    """Keep API data inside this flow; never create/update a config entry."""

    _eltariff_choices: tuple[TariffPreview, ...] = ()
    _eltariff_preview: TariffPreview | None = None

    async def async_step_grid_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        raise NotImplementedError

    async def async_step_eltariff(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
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
        if user_input is not None:
            self._eltariff_choices = ()
            self._eltariff_preview = None
            return await self.async_step_grid_settings()
        if self._eltariff_preview is None:
            return await self.async_step_eltariff()
        return self.async_show_form(
            step_id="eltariff_preview",
            data_schema=_preview_schema(self._eltariff_preview),
        )
