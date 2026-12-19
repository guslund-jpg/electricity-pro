"""Clickable Grid settings with localized summaries; edits remain in leaf forms."""

import re
from typing import Any

from homeassistant.config_entries import ConfigFlowResult

from .grid_config import AMOUNT_KEYS, TIME_OF_USE, UNCONFIGURED, GridFlow, grid_mode

GRID_MENU_STEPS = (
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


class GridMenuFlow(GridFlow):
    """Manual charge summaries and separate optional demand controls."""

    def _navigation_key(self, step_id: str | None) -> str | None:
        # Alternate manual summaries belong to the same Grid screen.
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
        choices = ["grid_manual", "demand_settings"]
        return self.async_show_menu(
            step_id=step_id, menu_options=choices, description_placeholders=summary
        )

    # HA validates that each rendered view has a step handler, including menus.
    async_step_grid_choice_empty = async_step_grid_choice
    async_step_grid_choice_manual = async_step_grid_choice
    async_step_grid_choice_time_of_use = async_step_grid_choice

    async def async_step_grid_manual(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self.async_step_grid()
