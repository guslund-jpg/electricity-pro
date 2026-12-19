"""In-memory Back navigation; only Continue reaches the existing step handlers."""

from collections.abc import Container, Iterable, Mapping
from copy import copy, deepcopy
from dataclasses import dataclass
from typing import Any, cast

import probatio as vol
from homeassistant.config_entries import ConfigEntryBaseFlow, ConfigFlowResult
from homeassistant.core import callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers import selector

NAVIGATION = "configuration_navigation"
BACK_STEP = "navigation_back"

# Only integration editing state is copied. Never snapshot HA, a coordinator,
# config entries, storage, or the flow manager's own state.
_DRAFT_PREFIXES = (
    "_measurement_",
    "_market_",
    "_supplier_",
    "_grid_",
    "_production_",
    "_hourly_import_",
    "_insight_",
    "_vat_",
    "_markup_",
    "_pending_",
    "_tibber_",
    "_selected_tibber_",
    "_setup_tibber",
    "_opened_demand",
    "_shown_demand_scope",
    "_export_price_",
)


def _optional_fields(schema: vol.Schema) -> dict[Any, Any]:
    """Let the HA form submit Back even with missing required/nested fields."""
    fields: dict[Any, Any] = {}
    for key, value in schema.schema.items():
        marker = vol.Optional(
            key.schema, default=key.default, description=deepcopy(key.description)
        )
        if isinstance(value, section):
            value = copy(value)
            value.schema = vol.Schema(_optional_fields(value.schema))
        fields[marker] = value
    return fields


class NavigationSchema(vol.Schema):
    """Keep the exact original validation for Continue, bypass it only for Back."""

    def __init__(self, original: vol.Schema) -> None:
        self.original = original
        self.submitted: dict[str, Any] | None = None
        super().__init__(
            {
                vol.Optional(NAVIGATION, default="continue"): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=["continue", "back"],
                        mode=selector.SelectSelectorMode.LIST,
                        translation_key=NAVIGATION,
                    )
                ),
                **_optional_fields(original),
            }
        )

    def __call__(self, data: Any, *, context: Any = None) -> Any:
        if isinstance(data, dict) and data.get(NAVIGATION) == "back":
            # Discard all accompanying fields, including confirmation flags.
            return {NAVIGATION: "back"}
        if not isinstance(data, dict):
            return self.original(data, context=context)
        if data.get(NAVIGATION, "continue") != "continue":
            raise vol.Invalid("Invalid navigation", path=[NAVIGATION])
        values = {key: value for key, value in data.items() if key != NAVIGATION}
        validated = self.original(values, context=context)
        self.submitted = deepcopy(validated)
        return validated


@dataclass
class _Frame:
    result: ConfigFlowResult
    draft: dict[str, Any]


class NavigationFlow(ConfigEntryBaseFlow):
    """Remember displayed screens and their transient drafts, never saved state."""

    _navigation_root_sections: frozenset[str] = frozenset()

    def _navigation_has_parent(self, step_id: str | None) -> bool:
        frames = self._navigation_frames
        return bool(
            frames
            and frames[0].result.get("step_id") != step_id
            and not (
                frames[0].result.get("step_id") == "menu"
                and self._navigation_key(step_id) in self._navigation_root_sections
            )
        )

    @property
    def _navigation_frames(self) -> list[_Frame]:
        return cast(list[_Frame], self.__dict__.setdefault("_navigation_history", []))

    def _navigation_draft(self) -> dict[str, Any]:
        return deepcopy(
            {
                key: value
                for key, value in self.__dict__.items()
                if key.startswith(_DRAFT_PREFIXES)
            }
        )

    def _navigation_key(self, step_id: str | None) -> str | None:
        """Group alternate views of one screen without changing their translations."""
        return step_id

    def _navigation_remember(self, result: ConfigFlowResult) -> ConfigFlowResult:
        frames = self._navigation_frames
        for index, frame in enumerate(frames):
            if self._navigation_key(
                frame.result.get("step_id")
            ) == self._navigation_key(result.get("step_id")):
                del frames[index:]
                break
        frames.append(_Frame(result, self._navigation_draft()))
        return result

    @callback
    def async_show_form(
        self,
        *,
        step_id: str | None = None,
        data_schema: vol.Schema | None = None,
        errors: dict[str, str] | None = None,
        description_placeholders: Mapping[str, str] | None = None,
        last_step: bool | None = None,
        preview: str | None = None,
    ) -> ConfigFlowResult:
        if self._navigation_has_parent(step_id):
            data_schema = NavigationSchema(data_schema or vol.Schema({}))
        return self._navigation_remember(
            super().async_show_form(
                step_id=step_id,
                data_schema=data_schema,
                errors=errors,
                description_placeholders=description_placeholders,
                last_step=last_step,
                preview=preview,
            )
        )

    @callback
    def async_show_menu(
        self,
        *,
        step_id: str | None = None,
        menu_options: Container[str],
        sort: bool = False,
        description_placeholders: Mapping[str, str] | None = None,
    ) -> ConfigFlowResult:
        options = list(cast(Iterable[str], menu_options))
        if self._navigation_has_parent(step_id):
            options.append(BACK_STEP)
        return self._navigation_remember(
            super().async_show_menu(
                step_id=step_id,
                menu_options=options,
                sort=sort,
                description_placeholders=description_placeholders,
            )
        )

    def _navigation_back(
        self, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult | None:
        if user_input is None or user_input.get(NAVIGATION) != "back":
            return None
        frames = self._navigation_frames
        if len(frames) > 1:
            frames.pop()
        frame = frames[-1]
        for key in list(self.__dict__):
            if key.startswith(_DRAFT_PREFIXES):
                del self.__dict__[key]
        self.__dict__.update(deepcopy(frame.draft))
        result = dict(frame.result)
        result["errors"] = {}
        schema = result.get("data_schema")
        if isinstance(schema, NavigationSchema) and schema.submitted is not None:
            # Show previously entered values, but require a new explicit submit.
            result["data_schema"] = NavigationSchema(
                self.add_suggested_values_to_schema(schema.original, schema.submitted)
            )
        frame.result = cast(ConfigFlowResult, result)
        return frame.result

    async def async_step_navigation_back(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        result = self._navigation_back({NAVIGATION: "back"})
        assert result is not None
        return result
