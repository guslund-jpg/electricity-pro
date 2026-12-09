"""Clickable Grid settings with localized summaries; edits remain in leaf forms."""

import re
from typing import Any

import probatio as vol
from homeassistant.config_entries import ConfigFlowResult

from .grid_config import AMOUNT_KEYS, TIME_OF_USE, UNCONFIGURED, grid_mode
from .grid_selection import GridSelectionFlow, summary_values

GRID_MENU_STEPS = (
    "grid_choice",
    "grid_choice_expired",
    "grid_choice_manual",
    "grid_choice_time_of_use",
    "grid_choice_empty",
)


def _text(value: object) -> str:
    """Keep names/amounts literal inside the frontend's Markdown description."""
    if value is None:
        return "—"
    return re.sub(
        r"([\\`*_{}\[\]<>()#!|])",
        r"\\\1",
        str(value).replace("\n", " ").replace("\r", " "),
    )


class GridMenuFlow(GridSelectionFlow):
    """Use native menu rows for options; retain the guided installation forms."""

    def _navigation_key(self, step_id: str | None) -> str | None:
        # A manual/API/expiry change still returns to the same Grid screen.
        return (
            "grid_choice"
            if step_id in GRID_MENU_STEPS
            else super()._navigation_key(step_id)
        )

    async def async_step_grid_choice(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if (back := self._navigation_back(user_input)) is not None:
            return back
        if self._grid_choice_error:
            error, self._grid_choice_error = self._grid_choice_error, None
            return self.async_show_form(
                step_id="grid_menu_error",
                data_schema=vol.Schema({}),
                errors={"base": error},
            )
        current = self._grid_active_terms()
        if current is not None:
            values = summary_values(current)
            step_id = (
                "grid_choice"
                if values["tariff_status"] == "active"
                else "grid_choice_expired"
            )
            summary = {key: _text(value) for key, value in values.items()}
            choices = ["grid_refresh", "grid_operator", "grid_manual", "grid_advanced"]
        else:
            defaults = self._grid_defaults()
            mode = grid_mode(defaults)
            step_id = (
                "grid_choice_empty"
                if mode == UNCONFIGURED
                else "grid_choice_time_of_use"
                if mode == TIME_OF_USE
                else "grid_choice_manual"
            )
            summary = {
                key: _text(defaults.get(key))
                for key in (*AMOUNT_KEYS, "grid_fee_high_per_kwh")
            }
            choices = ["grid_operator", "grid_manual", "grid_advanced"]
        return self.async_show_menu(
            step_id=step_id, menu_options=choices, description_placeholders=summary
        )

    # HA validates that each rendered view has a step handler, including menus.
    async_step_grid_choice_empty = async_step_grid_choice
    async_step_grid_choice_manual = async_step_grid_choice
    async_step_grid_choice_time_of_use = async_step_grid_choice
    async_step_grid_choice_expired = async_step_grid_choice

    async def async_step_grid_refresh(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        current = self._grid_active_terms()
        if current is None:
            return await self.async_step_grid_choice()
        self._grid_refresh_id = current.tariff_id
        return await self._async_fetch_grid(current.operator)

    async def async_step_grid_manual(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self._async_grid_manual()

    async def async_step_grid_menu_error(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if (back := self._navigation_back(user_input)) is not None:
            return back
        return await self.async_step_grid_choice()
