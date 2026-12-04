"""Opt-in demand price periods and a read-only preview; no monetary publication."""

from decimal import Decimal, InvalidOperation
from typing import Any

import probatio as vol
from homeassistant.config_entries import ConfigEntryBaseFlow, ConfigFlowResult
from homeassistant.helpers import selector
from homeassistant.util import dt as dt_util

from .demand_tariff import (
    DEMAND_ENABLED,
    DEMAND_PERIODS,
    DEMAND_SCOPE,
    DEMAND_STATUSES,
    NORMAL_TIME,
    DemandResult,
    DemandScope,
    DemandTariffPeriod,
    calculate_demand,
    demand_settings,
    input_month,
    price_for_month,
    tariff_month,
    tariff_periods,
    updated_tariff_periods,
)
from .hourly_import_history import CommittedImportSnapshot
from .hourly_import_storage import HourlyImportCollection

_PRICE = "demand_price_per_kw"
_VAT_INCLUDED = "demand_vat_included"
_VAT_RATE = "demand_vat_rate"
_FROM = "demand_valid_from"
_CONFIRM = "confirm_demand_source"


def ready_snapshot(
    collection: HourlyImportCollection | None,
) -> CommittedImportSnapshot | None:
    if collection is None or collection.committed is None or collection.history is None:
        return None
    committed = collection.committed
    history = collection.history
    if (committed.binding, committed.epoch) != (history.binding, history.epoch):
        return None
    return committed


def demand_preview(
    collection: HourlyImportCollection | None,
    values: dict[str, Any],
) -> DemandResult:
    now = dt_util.utcnow()
    if values.get(DEMAND_ENABLED) is not True:
        return DemandResult(tariff_month(now), "disabled")
    if collection is not None and collection.paused:
        return DemandResult(tariff_month(now), "storage_paused")
    snapshot = ready_snapshot(collection)
    if snapshot is None:
        return DemandResult(tariff_month(now), "source_not_ready")
    try:
        scope, periods = demand_settings(values)
        if scope != DemandScope(snapshot.binding.source, snapshot.epoch):
            return DemandResult(tariff_month(now), "source_changed")
        return calculate_demand(snapshot.blocks, scope, periods, now)
    except KeyError, ValueError, TypeError, ArithmeticError:
        return DemandResult(tariff_month(now), "invalid_settings")


def _number(value: object, *, maximum: Decimal | None = None) -> Decimal:
    amount = Decimal(str(value).strip().replace(",", "."))
    if (
        not amount.is_finite()
        or amount < 0
        or (maximum is not None and amount > maximum)
    ):
        raise ValueError("Invalid demand tariff amount")
    return amount


def _period_input(
    values: dict[str, Any],
) -> tuple[DemandTariffPeriod | None, dict[str, str]]:
    errors = {}
    price, vat, month = None, None, None
    try:
        price = _number(values.get(_PRICE))
    except InvalidOperation, ValueError:
        errors[_PRICE] = "invalid_demand_price"
    try:
        vat = _number(values.get(_VAT_RATE), maximum=Decimal(100))
    except InvalidOperation, ValueError:
        errors[_VAT_RATE] = "invalid_demand_vat"
    try:
        month = input_month(str(values.get(_FROM)))
    except ValueError:
        errors[_FROM] = "invalid_demand_month"
    if errors or price is None or vat is None or month is None:
        return None, errors
    return DemandTariffPeriod(month, price, values[_VAT_INCLUDED], vat), {}


def _preview_fields(
    result: DemandResult, snapshot: CommittedImportSnapshot | None
) -> dict[Any, Any]:
    fields: dict[Any, Any] = {
        vol.Optional(
            "demand_preview_status", default=result.status
        ): selector.SelectSelector(
            selector.SelectSelectorConfig(
                read_only=True,
                options=list(DEMAND_STATUSES),
                translation_key="demand_status",
            )
        )
    }

    def text(key: str, value: str, *, multiline: bool = False) -> None:
        fields[vol.Optional(key, default=value)] = selector.TextSelector(
            selector.TextSelectorConfig(read_only=True, multiline=multiline)
        )

    if snapshot is not None:
        text("demand_preview_source", snapshot.binding.entity_id)
    if result.status in ("no_price", "insufficient_days", "partial", "covered_so_far"):
        text("demand_preview_days", f"{len(result.peaks)} / 3")
        text("demand_preview_hours", f"{result.known_hours} / {result.expected_hours}")
        text("demand_preview_interpolated", str(result.interpolated_hours))
    if result.peaks:
        rows = []
        for peak in result.peaks:
            start, end = (
                peak.block.start.astimezone(NORMAL_TIME),
                peak.block.end.astimezone(NORMAL_TIME),
            )
            rows.append(
                f"{start:%Y-%m-%d %H:%M}–{end:%H:%M} (UTC+01:00): {peak.block.mean_kw} kW"
            )
        text("demand_preview_peaks", "\n".join(rows), multiline=True)
    if result.mean_kw is not None:
        text("demand_preview_mean", f"{result.mean_kw:.3f} kW")
    if result.displayed_amount is not None:
        text("demand_preview_amount", f"{result.displayed_amount} SEK")
    return fields


class DemandTariffFlow(ConfigEntryBaseFlow):
    """Edit only demand options, always showing the saved committed-data preview."""

    _opened_demand = False
    _shown_demand_scope: DemandScope | None = None

    def _demand_defaults(self) -> dict[str, Any]:
        raise NotImplementedError

    def _demand_collection(self) -> HourlyImportCollection | None:
        raise NotImplementedError

    async def _async_demand_complete(self, values: dict[str, Any]) -> ConfigFlowResult:
        raise NotImplementedError

    def _demand_save(
        self,
        values: dict[str, Any],
        defaults: dict[str, Any],
        snapshot: CommittedImportSnapshot | None,
    ) -> tuple[dict[str, Any] | None, dict[str, str]]:
        if not values[DEMAND_ENABLED]:
            return {DEMAND_ENABLED: False}, {}
        period, errors = _period_input(values)
        if snapshot is None:
            errors["base"] = "demand_hourly_source_required"
        if values.get(_CONFIRM) is not True:
            errors[_CONFIRM] = "demand_source_confirmation_required"
        if errors or period is None or snapshot is None:
            return None, errors
        try:
            previous = tariff_periods(defaults.get(DEMAND_PERIODS, []))
        except KeyError, ValueError, TypeError, ArithmeticError:
            return None, {"base": "invalid_demand_settings"}
        try:
            updated = updated_tariff_periods(previous, period, dt_util.utcnow())
        except ValueError:
            return None, {_FROM: "closed_demand_period"}
        return {
            DEMAND_ENABLED: True,
            DEMAND_SCOPE: DemandScope(
                snapshot.binding.source, snapshot.epoch
            ).as_dict(),
            DEMAND_PERIODS: [p.as_dict() for p in updated],
        }, {}

    async def async_step_demand_tariff(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        defaults = self._demand_defaults()
        collection = self._demand_collection()
        snapshot = ready_snapshot(collection)
        errors: dict[str, str] = {}
        try:
            periods = tariff_periods(defaults.get(DEMAND_PERIODS, []))
            current = price_for_month(periods, tariff_month(dt_util.utcnow()))
            suggested = current or (periods[-1] if periods else None)
        except KeyError, ValueError, TypeError, ArithmeticError:
            suggested = None
        values: dict[str, Any] = {
            DEMAND_ENABLED: defaults.get(DEMAND_ENABLED) is True,
            _VAT_INCLUDED: suggested.vat_included if suggested else True,
            _VAT_RATE: str(suggested.vat_rate) if suggested else "25",
            _FROM: (
                suggested.valid_from if suggested else tariff_month(dt_util.utcnow())
            ).strftime("%Y-%m"),
        }
        if suggested is not None:
            values[_PRICE] = str(suggested.price_per_kw)
        if user_input is not None:
            owned = (DEMAND_ENABLED, _PRICE, _VAT_INCLUDED, _VAT_RATE, _FROM, _CONFIRM)
            values.update(
                {key: value for key, value in user_input.items() if key in owned}
            )
            current_scope = (
                DemandScope(snapshot.binding.source, snapshot.epoch)
                if snapshot
                else None
            )
            if (
                values[DEMAND_ENABLED]
                and self._opened_demand
                and current_scope != self._shown_demand_scope
            ):
                errors = {"base": "demand_source_changed"}
                values[_CONFIRM] = False
            else:
                saved, errors = self._demand_save(values, defaults, snapshot)
                if saved is not None:
                    return await self._async_demand_complete(saved)
        self._opened_demand = True
        self._shown_demand_scope = (
            DemandScope(snapshot.binding.source, snapshot.epoch) if snapshot else None
        )
        fields: dict[Any, Any] = {
            vol.Required(
                DEMAND_ENABLED, default=values[DEMAND_ENABLED]
            ): selector.BooleanSelector(),
            vol.Optional(_PRICE): selector.TextSelector(),
            vol.Required(
                _VAT_INCLUDED, default=values[_VAT_INCLUDED]
            ): selector.BooleanSelector(),
            vol.Required(_VAT_RATE): selector.TextSelector(),
            vol.Required(_FROM): selector.TextSelector(),
            vol.Required(_CONFIRM, default=False): selector.BooleanSelector(),
            **_preview_fields(demand_preview(collection, defaults), snapshot),
        }
        return self.async_show_form(
            step_id="demand_tariff",
            data_schema=self.add_suggested_values_to_schema(vol.Schema(fields), values),
            errors=errors,
        )
