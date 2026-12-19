"""Explicit optional hour-block source selection, separate from cost sources."""

from decimal import Decimal, InvalidOperation
from typing import Any

import probatio as vol
from homeassistant.config_entries import ConfigFlowResult
from homeassistant.core import HomeAssistant, valid_entity_id
from homeassistant.helpers import entity_registry as er, selector

from .flow_navigation import NavigationFlow

from .const import DOMAIN
from .flow_sources import FLOW_KEYS

from .hourly_import_settings import (
    HOURLY_IMPORT_ENTITY,
    HOURLY_IMPORT_TIMESTAMP,
    HOURLY_IMPORT_REVISION,
    HOURLY_IMPORT_CONFIRMED,
    HOURLY_IMPORT_CONFIRMATION,
)
from .source_confirmation import (
    SourceFingerprints,
    previously_confirmed,
    replaced_while_editing,
    source_fingerprints,
)

_ENABLED = "collect_hourly_import"
_CONFIRM = "confirm_lifetime_import"


def _source_errors(
    hass: HomeAssistant,
    values: dict[str, Any],
    previous: dict[str, Any],
    *,
    confirmation_required: bool = True,
) -> dict[str, str]:
    entity = values.get(HOURLY_IMPORT_ENTITY)
    if (
        not isinstance(entity, str)
        or not valid_entity_id(entity)
        or not entity.startswith("sensor.")
    ):
        return {HOURLY_IMPORT_ENTITY: "hourly_import_source_required"}
    registered = er.async_get(hass).async_get(entity)
    if registered and registered.platform == DOMAIN:
        return {HOURLY_IMPORT_ENTITY: "electricity_pro_source"}
    if entity in {previous.get(key) for key in FLOW_KEYS}:
        return {HOURLY_IMPORT_ENTITY: "hourly_import_not_import"}
    state = hass.states.get(entity)
    if state is None or state.state in ("unavailable", "unknown"):
        if entity != previous.get(HOURLY_IMPORT_ENTITY):
            return {HOURLY_IMPORT_ENTITY: "hourly_import_source_unavailable"}
    elif (
        state.attributes.get("unit_of_measurement") not in ("Wh", "kWh")
        or state.attributes.get("device_class") not in (None, "energy")
        or state.attributes.get("state_class")
        not in (None, "total", "total_increasing")
    ):
        return {HOURLY_IMPORT_ENTITY: "hourly_import_invalid_source"}
    elif state is not None:
        try:
            amount = Decimal(state.state)
            if not amount.is_finite() or amount < 0:
                raise ValueError
        except InvalidOperation, ValueError:
            return {HOURLY_IMPORT_ENTITY: "hourly_import_invalid_source"}
    if confirmation_required and values.get(_CONFIRM) is not True:
        return {_CONFIRM: "hourly_import_confirmation_required"}
    return {}


class HourlyImportFlow(NavigationFlow):
    """Collect only the new source's options, with an explicit role confirmation."""

    _hourly_import_shown_sources: SourceFingerprints

    def _hourly_confirmation(
        self, values: dict[str, Any], defaults: dict[str, Any]
    ) -> tuple[dict[str, Any], bool]:
        sources = source_fingerprints(
            self.hass, {HOURLY_IMPORT_ENTITY: values.get(HOURLY_IMPORT_ENTITY)}
        )
        proof = {
            "sources": sources,
            "timestamp_attribute": values.get(HOURLY_IMPORT_TIMESTAMP),
        }
        saved = defaults.get(HOURLY_IMPORT_CONFIRMATION)
        confirmed = (
            defaults.get(HOURLY_IMPORT_CONFIRMED) is True
            and defaults.get(HOURLY_IMPORT_ENTITY) == values.get(HOURLY_IMPORT_ENTITY)
            and defaults.get(HOURLY_IMPORT_TIMESTAMP)
            == values.get(HOURLY_IMPORT_TIMESTAMP)
            and isinstance(saved, dict)
            and saved.get("timestamp_attribute") == proof["timestamp_attribute"]
            and previously_confirmed(saved.get("sources"), sources)
        )
        return proof, not confirmed

    def _hourly_import_defaults(self) -> dict[str, Any]:
        raise NotImplementedError

    async def _async_hourly_import_complete(
        self, values: dict[str, Any]
    ) -> ConfigFlowResult:
        raise NotImplementedError

    async def async_step_hourly_import(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if (back := self._navigation_back(user_input)) is not None:
            return back
        defaults = self._hourly_import_defaults()
        values: dict[str, Any] = {
            _ENABLED: bool(defaults.get(HOURLY_IMPORT_ENTITY)),
            HOURLY_IMPORT_ENTITY: defaults.get(HOURLY_IMPORT_ENTITY),
            HOURLY_IMPORT_TIMESTAMP: defaults.get(HOURLY_IMPORT_TIMESTAMP),
        }
        errors: dict[str, str] = {}
        if user_input is not None:
            values.update(user_input)
            enabled = values[_ENABLED]
            entity = values.get(HOURLY_IMPORT_ENTITY) if enabled else None
            stamp = (
                (values.get(HOURLY_IMPORT_TIMESTAMP) or "").strip() if enabled else None
            )
            stamp = stamp or None
            values[HOURLY_IMPORT_ENTITY] = entity
            values[HOURLY_IMPORT_TIMESTAMP] = stamp
            proof, required = self._hourly_confirmation(values, defaults)
            if replaced_while_editing(
                self._hourly_import_shown_sources, proof["sources"]
            ):
                values[_CONFIRM] = False
                required = True
            errors = (
                _source_errors(
                    self.hass, values, defaults, confirmation_required=required
                )
                if enabled
                else {}
            )
            if not errors:
                revision = defaults.get(HOURLY_IMPORT_REVISION, 0)
                if type(revision) is not int or revision < 0:
                    revision = 0
                changed = (
                    entity != defaults.get(HOURLY_IMPORT_ENTITY)
                    or stamp != defaults.get(HOURLY_IMPORT_TIMESTAMP)
                    or bool(enabled) != bool(defaults.get(HOURLY_IMPORT_CONFIRMED))
                    or (
                        enabled
                        and defaults.get(HOURLY_IMPORT_CONFIRMATION) is not None
                        and defaults[HOURLY_IMPORT_CONFIRMATION] != proof
                    )
                )
                confirmation = (
                    {HOURLY_IMPORT_CONFIRMATION: proof if enabled else None}
                    if enabled or HOURLY_IMPORT_CONFIRMATION in defaults
                    else {}
                )
                return await self._async_hourly_import_complete(
                    {
                        HOURLY_IMPORT_ENTITY: entity,
                        HOURLY_IMPORT_TIMESTAMP: stamp,
                        HOURLY_IMPORT_CONFIRMED: bool(enabled),
                        HOURLY_IMPORT_REVISION: revision + int(changed),
                        **confirmation,
                    }
                )
        schema = vol.Schema(
            {
                vol.Required(
                    _ENABLED, default=values[_ENABLED]
                ): selector.BooleanSelector(),
                vol.Optional(HOURLY_IMPORT_ENTITY): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="sensor")
                ),
                vol.Optional(HOURLY_IMPORT_TIMESTAMP): selector.TextSelector(),
            }
        )
        proof, required = self._hourly_confirmation(values, defaults)
        self._hourly_import_shown_sources = proof["sources"]
        if required:
            schema = schema.extend(
                {vol.Optional(_CONFIRM, default=False): selector.BooleanSelector()}
            )
        return self.async_show_form(
            step_id="hourly_import",
            data_schema=self.add_suggested_values_to_schema(schema, values),
            errors=errors,
        )
