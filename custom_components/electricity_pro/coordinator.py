"""Data coordinator for Electricity Pro."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, TypedDict

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_STOP, UnitOfEnergy
from homeassistant.core import (
    Event,
    EventStateChangedData,
    HomeAssistant,
    CoreState,
    callback,
)
from homeassistant.exceptions import HomeAssistantError, ConfigEntryError
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_change,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .adaptive_price import (
    AdaptiveForecastPrice,
    AdaptivePriceHistory,
    AdaptivePriceObservation,
    AdaptivePriceScope,
)
from .base_load import (
    AveragePowerResult,
    BaseLoadBucketAccumulator,
    BaseLoadEstimateResult,
    BaseLoadObservation,
    BaseLoadSummaryHistory,
    calculate_average_power,
)
from .calculations import (
    calculate_current_cost_rate,
    calculate_supplier_price,
    calculate_declared_effective_price,
    calculate_effective_price_breakdown,
    effective_price_metadata,
)
from .cost_ledger import CostLedger, VariableCostSummary
from .grid_config import GRID_KEYS, grid_errors, grid_mode
from .exceptions import ActionValidationError
from .monthly_cost_archive import MonthlyVariableCost, MonthlyVariableCostArchive
from .directional_flow_tracker import (
    DirectionalFlowTracker,
    FlowCompatibilityAttributes,
)
from .export_ledger import ExportLedger
from .export_observation import ExportIntervalResult
from .export_price_config import EXPORT_PRICE_PERIODS
from .export_statistics import ExportStatistics
from .export_tracker import ExportTracker
from .history_storage import stored_list, stored_record
from .hourly_import_storage import HourlyImportCollection
from .demand_publication import DemandEstimatePublication
from .invoice_action import invoice_action_response
from .flow_sources import CHANNELS
from .flow_compatibility import PowerInput
from .grid_prices import GridPrices
from .grid_selection import INITIAL_GRID_TARIFF, initial_terms, validate_selection
from .eltariff import EltariffError
from .eltariff_imports import EltariffImports
from .eltariff_prices import ImportedTerms
from .pricing import PriceComponent
from .const import (
    CONF_ENERGY_TAX_PER_KWH,
    CONF_FORECAST_NORDPOOL_CONFIG_ENTRY,
    CONF_FORECAST_PRICE_AREA,
    CONF_GRID_FEE_HIGH_END,
    CONF_GRID_FEE_HIGH_PER_KWH,
    CONF_GRID_FEE_HIGH_SEASON_END,
    CONF_GRID_FEE_HIGH_SEASON_START,
    CONF_GRID_FEE_HIGH_START,
    CONF_GRID_FEE_PER_KWH,
    CONF_GRID_FEE_WORKDAY_ENTITY,
    CONF_PRICE_COMPLETENESS,
    CONF_PRICE_ENTITY,
    CONF_PRICE_INCLUDED_COMPONENTS,
    CONF_PRICE_VAT_TREATMENT,
    CONF_PRICE_VAT_RATE,
    CONF_PRICING_STRATEGY,
    CONF_SUPPLIER_MARKUP_PER_KWH,
    DOMAIN,
)
from .forecast import (
    ForecastCache,
    DailyAverageMarketPriceResult,
    ForecastInterval,
    MarketPriceForecastResponse,
    current_market_price_interval,
    daily_average_market_price,
    serialize_market_price_forecast,
)
from .forecast_insights import (
    ForecastDirectionInsight,
    ForecastWindowInsight,
    NextInexpensive1hWindowInsight,
)
from .forecast_results import ForecastResults, calculate_forecast_results
from .nordpool import (
    NORDPOOL_TIME_ZONE,
    async_get_nordpool_forecast_intervals_for_date,
    forecast_delivery_dates,
)
from .pricing_config import vat_rate_from_mapping
from .data import (
    ElectricityProData,
    IntegrationResults,
    ProviderSnapshot,
)
from .provider import ElectricityProEntityProvider
from .price_results import with_consumption_weighted_average_price
from .recorder_periods import RecorderPeriodBaseline
from .settings import resolve_settings
from .statistics_engine import (
    CalendarPeriod,
    CumulativeStatistic,
    DailyConsumptionFromTotal,
    DailyPeakSnapshot,
    DailyPeakStatistic,
    StatisticsSnapshot,
)
from .statistics_storage import (
    Checkpoint,
    StatisticsComponent,
    dump_components,
    restore_components,
    section,
)
from .timing_score import (
    CompletedTimingScore,
    TimingBucketAccumulator,
    TimingObservation,
    TimingScoreResult,
)
from .variable_cost_statistics import VariableCostHistory, VariableCostStatistics
from .workday import async_get_non_working_dates

_LOGGER = logging.getLogger(__name__)
_VARIABLE_COST_STATISTICS = "variable_cost_statistics"
_MONTHLY_VARIABLE_COST_ARCHIVE = "monthly_variable_cost_archive"
_RECORDER_PERIOD_BASELINE = "recorder_period_baseline"


class _StatisticsStore(Store[dict[str, Any]]):
    """Notify the coordinator only when a checkpoint was actually written."""

    def __init__(
        self,
        hass: HomeAssistant,
        key: str,
        saved: Callable[[dict[str, Any]], None],
        current: Callable[[dict[str, Any]], bool] = lambda _: True,
    ) -> None:
        super().__init__(hass, _STORAGE_VERSION, key, atomic_writes=True)
        self._saved = saved
        self._current = current

    async def _async_write_data(self, data: dict[str, Any]) -> None:
        # Store.async_save also returns on a failed write or a deferred final write.
        # HA holds its write lock here. Resolve delayed snapshots before checking
        # their revision; an older queued snapshot must not undo an activation.
        if "data_func" in data:
            data["data"] = data.pop("data_func")()
        if self._current(data["data"]):
            await super()._async_write_data(data)
            self._saved(data["data"])


class _DataUpdates(TypedDict, total=False):
    """Field-specific updates to selected and derived integration results."""

    current_energy: Decimal | None
    current_effective_price: Decimal | None
    current_cost_rate: Decimal | None
    current_supplier_price: Decimal | None
    consumption_weighted_average_price_today: Decimal | None
    current_energy_unit: str | None
    energy_today_period_complete: bool
    peak_power_today: Decimal | None
    peak_power_time_today: datetime | None
    energy_this_month: Decimal | None
    energy_this_month_unit: str | None
    energy_month_start: date | None
    cost_day_start: date | None
    cost_month_start: date | None
    household_cost_today: Decimal | None
    household_cost_this_month: Decimal | None
    household_cost_unit: str | None
    household_variable_today: Decimal
    household_variable_month: Decimal
    household_variable_breakdown_month: VariableCostSummary | None
    household_fixed_today: Decimal
    household_fixed_month: Decimal
    household_fixed_supplier_month: Decimal | None
    household_fixed_grid_month: Decimal | None
    household_priced_energy_today: Decimal
    household_priced_energy_month: Decimal
    household_missing_fees: tuple[str, ...]
    local_cost_estimate: bool
    accumulated_cost_today: Decimal | None
    accumulated_cost_today_unit: str | None
    cost_this_month: Decimal | None
    cost_this_month_unit: str | None
    local_effective_cost_today: Decimal
    local_priced_energy_today: Decimal
    local_supplier_energy_today: Decimal
    local_supplier_energy_month: Decimal
    fixed_supplier_fee_this_month_unit: str | None
    fixed_grid_fee_this_month_unit: str | None
    total_supplier_cost_this_month: Decimal | None
    total_supplier_cost_this_month_unit: str | None


_STORAGE_VERSION = 1
_ENERGY_THIS_MONTH = "energy_this_month"
_ENERGY_TODAY_FROM_TOTAL = "energy_today_from_total"
_ENERGY_TODAY_SOURCE_ENTITY = "energy_today_source_entity"
_ENERGY_TODAY_PERIOD_COMPLETE = "energy_today_period_complete"
_COST_THIS_MONTH = "cost_this_month"
_COST_THIS_MONTH_UNIT = "cost_this_month_unit"
_PEAK_POWER_TODAY = "peak_power_today"
_TIMING_BUCKETS = "consumption_timing_buckets"
_TIMING_RESULT = "consumption_timing_score_yesterday"
_BASE_LOAD_BUCKETS = "base_load_buckets"
_BASE_LOAD_DAILY_SUMMARIES = "base_load_daily_summaries"
_ADAPTIVE_PRICE_HISTORY = "adaptive_price_history"
_KWH_PER_WH = Decimal("0.001")
_FORECAST_REFRESH_INTERVAL = timedelta(minutes=15)
_WORKDAY_REFRESH_INTERVAL = timedelta(hours=6)
_HOLIDAY_LOOKAHEAD_DAYS = 32
_TIMING_TICK_INTERVAL = timedelta(minutes=5)
_TIMING_POWER_MAX_HOLD = timedelta(minutes=10)
_STATISTICS_SAVE_DELAY = 60
_ADAPTIVE_SCOPE_CONFIG_KEYS = (
    CONF_PRICE_ENTITY,
    CONF_PRICING_STRATEGY,
    CONF_PRICE_INCLUDED_COMPONENTS,
    CONF_PRICE_VAT_TREATMENT,
    CONF_PRICE_VAT_RATE,
    CONF_PRICE_COMPLETENESS,
    CONF_SUPPLIER_MARKUP_PER_KWH,
    CONF_ENERGY_TAX_PER_KWH,
    CONF_GRID_FEE_PER_KWH,
    CONF_GRID_FEE_HIGH_PER_KWH,
    CONF_GRID_FEE_HIGH_START,
    CONF_GRID_FEE_HIGH_END,
    CONF_GRID_FEE_HIGH_SEASON_START,
    CONF_GRID_FEE_HIGH_SEASON_END,
    CONF_GRID_FEE_WORKDAY_ENTITY,
)


class ElectricityProCoordinator(DataUpdateCoordinator[ElectricityProData]):
    """Coordinate Electricity Pro provider updates."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
        )

        self._entry = entry
        self.hourly_import = HourlyImportCollection(
            hass, entry.entry_id, resolve_settings(entry.data, entry.options)
        )
        self.demand_estimate = DemandEstimatePublication(
            hass,
            entry.entry_id,
            self.hourly_import,
            resolve_settings(entry.data, entry.options),
        )
        self._local_costs = CostLedger()
        self._monthly_variable_cost_archive = MonthlyVariableCostArchive()
        self._local_timezone = dt_util.get_default_time_zone()
        self.recorder_period_baseline = RecorderPeriodBaseline(
            dt_util.now().astimezone(self._local_timezone).date(), self._local_timezone
        )
        self._export_tracker = ExportTracker(self._local_timezone, dt_util.utcnow)
        self.export_statistics_signal = f"{DOMAIN}_{entry.entry_id}_export_statistics"
        self._provider = ElectricityProEntityProvider(
            hass=hass,
            entry=entry,
        )
        self._grid_change_lock = asyncio.Lock()
        self._pending_grid_prices: GridPrices | None = None
        self._deferred_rollover: datetime | None = None
        self._flows = DirectionalFlowTracker(
            self._local_timezone, self._provider.flow_sources.bindings
        )
        self._energy_this_month = CumulativeStatistic(CalendarPeriod.MONTH)
        self._monthly_energy_started: str | None = None
        self._monthly_energy_legacy = False
        self._energy_today_from_total = DailyConsumptionFromTotal()
        self._energy_today_period_complete = False
        self._cost_this_month = CumulativeStatistic(CalendarPeriod.MONTH)
        self._peak_power_today = DailyPeakStatistic()
        self._timing_buckets = TimingBucketAccumulator(self._local_timezone)
        self._completed_timing_score = CompletedTimingScore(self._local_timezone)
        self._timing_observation = TimingObservation()
        self._base_load_buckets = BaseLoadBucketAccumulator(self._local_timezone)
        self._base_load_summaries = BaseLoadSummaryHistory(self._local_timezone)
        self._base_load_observation = BaseLoadObservation()
        self._adaptive_price_history = AdaptivePriceHistory(self._local_timezone)
        self._adaptive_price_observation = AdaptivePriceObservation()
        self._adaptive_tariff_signature = _adaptive_tariff_signature(entry)
        self._cost_this_month_unit: str | None = None
        self._forecast_cache = ForecastCache()
        self._forecast_failures: dict[date, str] = {}
        self._forecast_results = ForecastResults()
        self._statistics_save_pending = False
        self._variable_cost_history = (
            VariableCostHistory() if "recorder" in hass.config.components else None
        )
        self._inactive_variable_cost_statistics: dict[str, object] = {}
        self.recorded_variable_costs: VariableCostStatistics | None = None
        self.variable_cost_statistics_signal = (
            f"{DOMAIN}_{entry.entry_id}_variable_costs"
        )
        self._store = _StatisticsStore(
            hass,
            f"{DOMAIN}.{entry.entry_id}.statistics",
            self._async_statistics_saved,
            self._grid_checkpoint_current,
        )
        self._statistics_components = self._build_statistics_components()

    async def async_start(self) -> None:
        """Start listening for provider source changes."""
        initial = self._entry.data.get(INITIAL_GRID_TARIFF)
        had_statistics = (
            await self.hass.async_add_executor_job(Path(self._store.path).exists)
            if initial is not None
            else False
        )
        await self._async_restore_statistics()
        if initial is not None:
            await self._async_initialize_grid_tariff(had_statistics)
        self._entry.async_on_unload(self._async_save_statistics)
        await self.hourly_import.async_start()
        self._entry.async_on_unload(self.hourly_import.async_stop)
        self.demand_estimate.start()
        self._entry.async_on_unload(self.demand_estimate.stop)
        local_today = dt_util.now().astimezone(self._local_timezone).date()
        self._finalize_restored_timing_days(local_today)
        self._finalize_restored_base_load_days(local_today)
        cancel_daily_rollover = async_track_time_change(
            self.hass,
            self._async_daily_rollover,
            hour=0,
            minute=0,
            second=0,
        )
        self._entry.async_on_unload(cancel_daily_rollover)
        self.hass.bus.async_listen_once(
            EVENT_HOMEASSISTANT_STOP,
            lambda event: cancel_daily_rollover(),
        )
        self._entry.async_on_unload(
            async_track_time_interval(
                self.hass,
                self._async_timing_tick,
                _TIMING_TICK_INTERVAL,
                cancel_on_shutdown=True,
            )
        )
        if self._workday_entity_id is not None:
            await self._async_refresh_non_working_dates(dt_util.now())
            self._entry.async_on_unload(
                async_track_time_interval(
                    self.hass,
                    self._async_workday_tick,
                    _WORKDAY_REFRESH_INTERVAL,
                    cancel_on_shutdown=True,
                )
            )
        if self._forecast_configured:
            await self._async_forecast_tick(dt_util.now())

            self._entry.async_on_unload(
                async_track_time_interval(
                    self.hass,
                    self._async_forecast_tick,
                    _FORECAST_REFRESH_INTERVAL,
                    cancel_on_shutdown=True,
                )
            )

        self._entry.async_on_unload(
            async_track_state_change_event(
                self.hass,
                self._provider.source_entity_ids,
                self._async_source_changed,
            )
        )

        self.async_set_updated_data(self._read(power_observed=True))
        prices = self._provider.grid_prices
        if (
            prices.periods
            and prices.selected is None
            and prices.periods[-1].manual_fixed != self._provider.manual_fixed_grid_fee
        ):
            await self.async_change_grid_prices(None)

    @property
    def grid_prices(self) -> GridPrices:
        return self._provider.grid_prices

    async def _async_initialize_grid_tariff(self, had_statistics: bool) -> None:
        """Consume a confirmed setup draft once, before the first priced reading."""
        if not self.grid_prices.periods:
            if had_statistics:
                raise ConfigEntryError(
                    "Initial grid tariff cannot replace existing statistics"
                )
            try:
                terms = initial_terms(dict(self._entry.data))
                if terms is None:
                    raise ValueError("Missing initial tariff")
                at = datetime.fromisoformat(
                    self._entry.data[INITIAL_GRID_TARIFF]["confirmed_at"]
                )
                if at.utcoffset() is None:
                    raise ValueError("Initial tariff confirmation needs an offset")
                validate_selection(terms, at, str(self._local_timezone))
                validate_selection(terms, dt_util.utcnow(), str(self._local_timezone))
                unit = self._provider.read().readings.current_price_unit
                if unit is not None and _currency_from_price_unit(unit) != "SEK":
                    raise ValueError("Imported grid prices require SEK")
                await EltariffImports(self.hass, self._entry.entry_id).async_confirm(
                    terms, at
                )
                proposed = self.grid_prices.change(at, terms, None)
                self._pending_grid_prices = proposed
                snapshot = self._statistics_data()
                snapshot["grid_prices"] = proposed.as_dict()
                task = asyncio.create_task(self._store.async_save(snapshot))
                interrupted = False
                while not task.done():
                    try:
                        await asyncio.shield(task)
                    except asyncio.CancelledError:
                        interrupted = True
                task.result()
                if self.grid_prices != proposed:
                    raise ValueError("Initial tariff write was not acknowledged")
                if interrupted:
                    raise asyncio.CancelledError
            except (
                HomeAssistantError,
                OSError,
                ValueError,
                KeyError,
                TypeError,
            ) as error:
                raise ConfigEntryError(
                    "Grid tariff setup could not be completed; retry or select grid prices again"
                ) from error
            finally:
                self._pending_grid_prices = None
        data = dict(self._entry.data)
        data.pop(INITIAL_GRID_TARIFF)
        self.hass.config_entries.async_update_entry(self._entry, data=data)

    def reconcile_grid_invoice_response(self, request: object) -> dict[str, Any]:
        """Capture acknowledged inputs in one loop turn without triggering I/O."""
        if self._pending_grid_prices is not None:
            raise ActionValidationError(
                "A grid price change is in progress; retry after it completes",
                translation_key="invoice_prices_changing",
            )
        return invoice_action_response(
            request,
            snapshot=self.hourly_import.committed,
            prices=self.grid_prices,
            as_of=dt_util.utcnow(),
            collection_paused=self.hourly_import.paused,
        )

    def _grid_checkpoint_current(self, data: dict[str, Any]) -> bool:
        expected = self._pending_grid_prices or self.grid_prices
        return bool(data.get("grid_prices", {}).get("revision", 0) == expected.revision)

    async def async_activate_eltariff(self, index: int | None) -> None:
        """Activate only a freshly loaded, explicitly selected saved snapshot."""
        terms = None
        if index is not None:
            periods = await EltariffImports(
                self.hass, self._entry.entry_id
            ).async_periods()
            if not 0 <= index < len(periods):
                raise EltariffError("import_invalid")
            terms = periods[index].terms
        await self.async_change_grid_prices(terms)

    async def async_change_grid_prices(
        self,
        terms: ImportedTerms | None,
        *,
        manual_fixed: Decimal | None = None,
        manual_override: bool = False,
        manual_settings: dict[str, Any] | None = None,
    ) -> None:
        """Acknowledge one coherent cost checkpoint before publishing the new source."""
        async with self._grid_change_lock:
            if self.hass.state in (
                CoreState.stopping,
                CoreState.final_write,
                CoreState.stopped,
            ):
                raise EltariffError("storage_failed")
            provider = None
            if manual_settings is not None:
                manual_settings = dict(manual_settings)
                if (
                    terms is not None
                    or set(manual_settings) != set(GRID_KEYS)
                    or grid_errors(manual_settings, grid_mode(manual_settings))
                ):
                    raise EltariffError("activation_invalid")
                provider = ElectricityProEntityProvider(
                    self.hass, self._entry, grid_settings=manual_settings
                )
                workday = manual_settings.get(CONF_GRID_FEE_WORKDAY_ENTITY)
                await self._async_refresh_non_working_dates(
                    dt_util.now(),
                    provider=provider,
                    workday_entity=workday if isinstance(workday, str) else None,
                )
                manual_override = True
                manual_fixed = provider.manual_fixed_grid_fee
                if self.hass.state in (
                    CoreState.stopping,
                    CoreState.final_write,
                    CoreState.stopped,
                ):
                    raise EltariffError("storage_failed")
                if (
                    self._entry.state is not ConfigEntryState.LOADED
                    or getattr(self._entry, "runtime_data", None) is not self
                ):
                    raise EltariffError("not_loaded")
            before = self._read()
            now = dt_util.now().astimezone(self._local_timezone)
            manual = (
                self._provider.manual_fixed_grid_fee
                if not manual_override
                else manual_fixed
            )
            try:
                proposed = self.grid_prices.change(now, terms, manual)
            except ValueError as error:
                raise EltariffError("activation_invalid") from error
            if proposed == self.grid_prices and manual_settings is None:
                return
            if (
                terms is not None
                and _currency_from_price_unit(before.readings.current_price_unit)
                != "SEK"
            ):
                raise EltariffError("activation_invalid")
            self._pending_grid_prices = proposed
            snapshot = self._statistics_data_for_save()
            snapshot["grid_prices"] = proposed.as_dict()
            # Cancellation must not release the freeze while executor I/O is live.
            task = asyncio.create_task(self._store.async_save(snapshot))
            interrupted = False
            try:
                while not task.done():
                    try:
                        await asyncio.shield(task)
                    except asyncio.CancelledError:
                        interrupted = True
                task.result()
                if self.grid_prices != proposed:
                    raise EltariffError("storage_failed")
                if provider is not None and manual_settings is not None:
                    # Publish the edited amounts only after the price checkpoint
                    # is acknowledged, even when the saving task was cancelled.
                    provider.grid_prices = proposed
                    self._provider = provider
                    self.hass.config_entries.async_update_entry(
                        self._entry,
                        options={**self._entry.options, **manual_settings},
                    )
                # Resolve at consent, even if the disk write crosses expiry.
                # The old source reading still covers the open meter interval.
                context = replace(
                    before.context,
                    grid_fee_per_kwh=self._provider.grid_fee_at(now),
                    energy_tax_per_kwh=self._provider.energy_tax_at(now),
                )
                breakdown = calculate_effective_price_breakdown(
                    before.readings.current_price,
                    context.pricing_metadata,
                    context.grid_fee_per_kwh,
                    context.energy_tax_per_kwh,
                    context.supplier_markup_per_kwh,
                )
                effective = calculate_declared_effective_price(
                    before.readings.current_price,
                    context.pricing_metadata,
                    context.grid_fee_per_kwh,
                    context.energy_tax_per_kwh,
                    context.supplier_markup_per_kwh,
                )
                if (
                    context.pricing_metadata is None
                    or effective_price_metadata(
                        context.pricing_metadata,
                        context.grid_fee_per_kwh,
                        context.energy_tax_per_kwh,
                        context.supplier_markup_per_kwh,
                    ).completeness.value
                    != "complete"
                ):
                    effective = None
                self._local_costs.observe_price(
                    now,
                    before.results.current_supplier_price,
                    effective,
                    breakdown
                    if breakdown is not None and breakdown.total == effective
                    else None,
                )
            except (HomeAssistantError, OSError, ValueError) as error:
                raise EltariffError("storage_failed") from error
            finally:
                self._pending_grid_prices = None
                if self._deferred_rollover is not None:
                    rollover, self._deferred_rollover = self._deferred_rollover, None
                    self._async_daily_rollover(rollover)
                self.async_set_updated_data(self._read())
                self._recalculate_forecast_insights()
            if interrupted:
                raise asyncio.CancelledError

    @property
    def export_compensation(self) -> ExportIntervalResult | None:
        """Return the latest export interval valued at its declared fixed price."""
        return self._export_tracker.result

    @property
    def export_ledger(self) -> ExportLedger:
        """Expose the existing booking view while the tracker owns its state."""
        return self._export_tracker.ledger

    @property
    def recorded_export_statistics(self) -> Mapping[str, ExportStatistics]:
        """Return only checkpoint-acknowledged export sensor values."""
        return self._export_tracker.recorded_statistics

    @property
    def export_statistics_paused(self) -> bool:
        """Keep unavailable publication distinct from a known zero amount."""
        return self._export_tracker.paused

    @property
    def fixed_export_price_enabled(self) -> bool:
        periods = resolve_settings(self._entry.data, self._entry.options).get(
            EXPORT_PRICE_PERIODS, []
        )
        source = self._provider.flow_sources.bindings["grid_export_energy_entity"]
        return isinstance(periods, list) and any(
            isinstance(period, dict)
            and period.get("meter") == source
            and period.get("valid_until") is None
            for period in periods
        )

    @property
    def timing_score_yesterday(self) -> tuple[date, TimingScoreResult] | None:
        """Return the most recently finalized timing score."""
        return self._completed_timing_score.result

    @property
    def estimated_base_load(self) -> BaseLoadEstimateResult | None:
        """Return the latest rolling base-load calculation."""
        return self._base_load_summaries.result

    @property
    def average_power_today(self) -> tuple[date, AveragePowerResult] | None:
        """Return the duration-weighted mean for the elapsed local day."""
        now = dt_util.now().astimezone(self._local_timezone)
        period_start = now.date()
        day_start = datetime.combine(
            period_start,
            datetime.min.time(),
            tzinfo=self._local_timezone,
        )
        elapsed_duration = now.astimezone(UTC) - day_start.astimezone(UTC)
        if elapsed_duration <= timedelta(0):
            return None
        return period_start, calculate_average_power(
            self._base_load_buckets.intervals_for_date(period_start),
            elapsed_duration=elapsed_duration,
            longest_uncovered_gap=self._base_load_buckets.longest_uncovered_gap(
                period_start,
                day_start=day_start,
                day_end=now,
            ),
            bidirectional_power_observed=(
                self._base_load_buckets.bidirectional_observed(period_start)
            ),
        )

    @property
    def adaptive_price_history(self) -> AdaptivePriceHistory:
        """Return the bounded persisted Effective Price history."""
        return self._adaptive_price_history

    @property
    def adaptive_price_scope(self) -> AdaptivePriceScope | None:
        """Return the compatibility scope of the current Effective Price."""
        return self._adaptive_price_observation.scope

    @callback
    def _schedule_statistics_save(self, *, immediate: bool = False) -> None:
        """Keep the first pending deadline while routine readings accumulate."""
        if self._pending_grid_prices is not None:
            return
        if self._statistics_save_pending and not immediate:
            return
        self._statistics_save_pending = True
        self._store.async_delay_save(
            self._statistics_data_for_save,
            delay=0 if immediate else _STATISTICS_SAVE_DELAY,
        )

    @callback
    def _statistics_data_for_save(self) -> dict[str, Any]:
        """Capture the latest state at write time and allow the next checkpoint."""
        data = self._statistics_data()
        self._statistics_save_pending = False
        return data

    @property
    def monthly_variable_cost_history(self) -> tuple[MonthlyVariableCost, ...]:
        """Return the recorded months for the optional variable cost chart."""
        return self._monthly_variable_cost_archive.months

    @property
    def variable_cost_statistics_enabled(self) -> bool:
        """Report whether this entry can publish statistics sensors."""
        return self._variable_cost_history is not None

    @callback
    def _async_statistics_saved(self, data: dict[str, Any]) -> None:
        pending = self._pending_grid_prices
        if pending is not None and data.get("grid_prices") == pending.as_dict():
            self._provider.grid_prices = pending
            self._adaptive_tariff_signature = _adaptive_tariff_signature(
                self._entry, pending
            )
        self._async_export_statistics_saved(data)
        history = self._variable_cost_history
        if history is None or _VARIABLE_COST_STATISTICS not in data:
            return
        saved = VariableCostStatistics.from_dict(data[_VARIABLE_COST_STATISTICS][0])
        finished_period = history.confirm(saved)
        previous = self.recorded_variable_costs
        if previous != saved:
            # Recorder uses the first numeric state as zero. If consumption arrived
            # before this write, send the new component's zero before its amount.
            known = dict(previous.amounts) if previous is not None else {}
            baseline = replace(
                saved,
                amounts=tuple(
                    (key, amount if key in known else Decimal(0))
                    for key, amount in saved.amounts
                ),
            )
            if baseline != saved:
                self.recorded_variable_costs = baseline
                async_dispatcher_send(self.hass, self.variable_cost_statistics_signal)
            self.recorded_variable_costs = saved
            async_dispatcher_send(self.hass, self.variable_cost_statistics_signal)
        if history.dirty:
            self._schedule_statistics_save(immediate=finished_period)

    @callback
    def _async_export_statistics_saved(self, data: dict[str, Any]) -> None:
        self._export_tracker.confirm_saved(
            data,
            publish=lambda: async_dispatcher_send(
                self.hass, self.export_statistics_signal
            ),
            schedule_save=lambda immediate: self._schedule_statistics_save(
                immediate=immediate
            ),
        )

    async def _async_save_statistics(self) -> None:
        """Flush the latest checkpoint for unload or a user-initiated reset."""
        async with self._grid_change_lock:
            await self._store.async_save(self._statistics_data_for_save())

    async def _async_timing_tick(self, now: datetime) -> None:
        """Close timing-history segments while source states remain quiet."""
        self.async_set_updated_data(self._read())

    @callback
    def _async_daily_rollover(self, now: datetime) -> None:
        """Finalize timing history and clear daily state at local midnight."""
        if self._pending_grid_prices is not None:
            self._deferred_rollover = now
            return
        local_now = now.astimezone(self._local_timezone)
        self._read_flows(local_now)
        inputs = self._provider.read()
        energy_kwh = _energy_in_kwh(
            inputs.readings.import_energy_value,
            inputs.readings.import_energy_unit,
        )
        if self._provider.energy_source_is_lifetime_total:
            self._energy_today_from_total.reset(energy_kwh, local_now)
            self._energy_today_period_complete = (
                energy_kwh is not None
                and not self._energy_today_from_total.source_reset_detected
            )
        _, results = self._update_timing_history(
            inputs, local_now, power_observed=False
        )
        self._update_base_load_history(inputs, local_now, power_observed=False)
        self._update_adaptive_price_history(inputs, local_now, results)
        self._finalize_timing_day(local_now.date() - timedelta(days=1))
        self._finalize_base_load_day(local_now.date() - timedelta(days=1))
        self._timing_buckets.retain_dates({local_now.date()})
        self._base_load_buckets.retain_dates({local_now.date()})
        self._adaptive_price_history.retain_for_date(local_now.date())
        peak_cleared = self._peak_power_today.clear()
        if self.data is not None:
            data = self.data
            if local_now.day == 1 and self.variable_cost_statistics_enabled:
                data = self._read()
            rollover_updates: _DataUpdates = {}
            if self._provider.energy_source_is_lifetime_total:
                rollover_updates["current_energy"] = (
                    Decimal(0) if energy_kwh is not None else None
                )
                rollover_updates["current_energy_unit"] = (
                    UnitOfEnergy.KILO_WATT_HOUR if energy_kwh is not None else None
                )
                rollover_updates["energy_today_period_complete"] = (
                    self._energy_today_period_complete
                )
            if peak_cleared:
                rollover_updates["peak_power_today"] = None
                rollover_updates["peak_power_time_today"] = None
            self.async_set_updated_data(
                replace(
                    data,
                    results=with_consumption_weighted_average_price(
                        replace(data.results, **rollover_updates), data.context
                    ),
                )
            )
        self._schedule_statistics_save(immediate=True)

    @callback
    def _async_source_changed(
        self,
        event: Event[EventStateChangedData],
    ) -> None:
        """Handle a configured source entity change."""
        self.async_set_updated_data(
            self._read(
                power_observed=(
                    event.data["entity_id"] == self._provider.power_entity_id
                )
            )
        )

    @property
    def forecast_intervals(self) -> list[ForecastInterval]:
        """Return the currently stored forecast intervals."""
        return self._forecast_cache.intervals

    @property
    def current_market_price_interval(self) -> ForecastInterval | None:
        """Return the normalized market-price interval covering now."""
        return current_market_price_interval(
            self._forecast_cache.intervals,
            now=dt_util.now(),
        )

    @property
    def average_market_price_today(self) -> DailyAverageMarketPriceResult | None:
        """Return the complete local day's duration-weighted market average."""
        local_now = dt_util.now().astimezone(self._local_timezone)
        period_start = datetime.combine(
            local_now.date(),
            datetime.min.time(),
            tzinfo=self._local_timezone,
        )
        period_end = datetime.combine(
            local_now.date() + timedelta(days=1),
            datetime.min.time(),
            tzinfo=self._local_timezone,
        )
        return daily_average_market_price(
            self._forecast_cache.intervals,
            period_start=period_start,
            period_end=period_end,
        )

    @property
    def market_price_forecast_response(self) -> MarketPriceForecastResponse:
        """Return the serialized bounded market-price forecast series."""
        return serialize_market_price_forecast(self._forecast_cache.intervals)

    @property
    def cheapest_1h_window(self) -> ForecastWindowInsight | None:
        """Return the cheapest upcoming one-hour forecast window."""
        return self._forecast_results.cheapest_1h_window

    @property
    def cheapest_2h_window(self) -> ForecastWindowInsight | None:
        """Return the cheapest upcoming two-hour forecast window."""
        return self._forecast_results.cheapest_2h_window

    @property
    def cheapest_3h_window(self) -> ForecastWindowInsight | None:
        """Return the cheapest upcoming three-hour forecast window."""
        return self._forecast_results.cheapest_3h_window

    @property
    def next_inexpensive_1h_window(self) -> NextInexpensive1hWindowInsight | None:
        """Return the next upcoming 1-hour window at or below the good price threshold."""
        return self._forecast_results.next_inexpensive_1h_window

    @property
    def forecast_prices_are_comparable(self) -> bool:
        """Return whether live and forecast Effective Prices can be compared."""
        return self._forecast_results.prices_are_comparable

    @property
    def adaptive_forecast_prices(self) -> tuple[AdaptiveForecastPrice, ...]:
        """Return complete future Effective Prices compatible with adaptive mode."""
        return self._forecast_results.adaptive_prices

    @property
    def forecast_configured(self) -> bool:
        """Return whether a forecast source is configured."""
        return self._forecast_configured

    def is_flow_source_configured(self, channel: str, quantity: str) -> bool:
        """Return whether a supported channel/quantity has a selected source.

        This describes configuration, not live reading availability. Accepts
        CHANNELS with power or energy; unsupported pairs raise KeyError.
        Provider bindings remain private and are not exposed for mutation.
        """
        key = f"{channel}_{quantity}_entity"
        return bool(self._provider.flow_sources.bindings[key])

    @property
    def flow_compatibility_enabled(self) -> bool:
        """Return whether the optional input diagnostic is explicitly enabled."""
        return self._provider.flow_sources.compatibility_enabled

    @property
    def price_direction(self) -> ForecastDirectionInsight | None:
        """Return the currently calculated near-term price direction."""
        return self._forecast_results.price_direction

    @property
    def _forecast_configured(self) -> bool:
        """Return whether native Nord Pool forecast retrieval is configured."""
        config_entry_id = resolve_settings(self._entry.data, self._entry.options).get(
            CONF_FORECAST_NORDPOOL_CONFIG_ENTRY
        )
        return isinstance(config_entry_id, str) and bool(config_entry_id)

    @property
    def _workday_entity_id(self) -> str | None:
        """Return the configured Home Assistant Workday entity ID."""
        entity_id = resolve_settings(self._entry.data, self._entry.options).get(
            CONF_GRID_FEE_WORKDAY_ENTITY
        )
        return entity_id if isinstance(entity_id, str) and entity_id else None

    async def _async_workday_tick(self, now: datetime) -> None:
        """Refresh non-working dates and dependent live/forecast values."""
        await self._async_refresh_non_working_dates(now)
        self._recalculate_forecast_insights()
        self.async_set_updated_data(self._read())

    async def _async_refresh_non_working_dates(
        self,
        now: datetime,
        *,
        provider: ElectricityProEntityProvider | None = None,
        workday_entity: str | None = None,
    ) -> bool:
        """Refresh the cached local dates excluded from high grid tariffs."""
        entity_id = self._workday_entity_id if provider is None else workday_entity
        target = self._provider if provider is None else provider
        if entity_id is None:
            target.set_grid_tariff_excluded_dates(frozenset())
            return True

        local_today = now.astimezone(self._local_timezone).date()
        start = local_today - timedelta(days=1)
        end = local_today + timedelta(days=_HOLIDAY_LOOKAHEAD_DAYS)
        try:
            excluded_dates = await async_get_non_working_dates(
                self.hass,
                entity_id=entity_id,
                start=start,
                end=end,
            )
        except (HomeAssistantError, TimeoutError, ValueError) as err:
            _LOGGER.warning(
                "Unable to refresh grid-tariff Workday source %s; "
                "using the ordinary weekday schedule: %s",
                entity_id,
                err,
            )
            target.set_grid_tariff_excluded_dates(frozenset())
            return False

        target.set_grid_tariff_excluded_dates(excluded_dates)
        return True

    async def _async_forecast_tick(self, now: datetime) -> None:
        """Refresh published dates and expire cached insights as time advances."""
        # Load through HA's asynchronous timezone helper, never blocking the loop.
        market_timezone = await dt_util.async_get_time_zone(NORDPOOL_TIME_ZONE)
        if market_timezone is None:
            _LOGGER.error(
                "Unable to load Nord Pool market timezone %s", NORDPOOL_TIME_ZONE
            )
            return
        dates = forecast_delivery_dates(
            now, local_timezone=self._local_timezone, market_timezone=market_timezone
        )
        market_today = now.astimezone(market_timezone).date()

        self._forecast_cache.discard_before(dates[0])
        self._forecast_failures = {
            day: failure
            for day, failure in self._forecast_failures.items()
            if day >= dates[0]
        }

        for target_date in dates:
            if not self._forecast_cache.has_date(target_date):
                await self._async_refresh_forecast_intervals(
                    target_date, market_today=market_today
                )

        self._rebuild_forecast_intervals()
        self._recalculate_forecast_insights()
        if self.data is not None:
            self.async_set_updated_data(self.data)

    async def _async_refresh_forecast_intervals(
        self, target_date: date, *, market_today: date
    ) -> bool:
        """Retrieve forecast intervals for one date and store them."""
        try:
            settings = resolve_settings(self._entry.data, self._entry.options)
            nordpool_config_entry_id = settings.get(CONF_FORECAST_NORDPOOL_CONFIG_ENTRY)
            if (
                not isinstance(nordpool_config_entry_id, str)
                or not nordpool_config_entry_id
            ):
                raise ValueError("Forecast Nord Pool config entry is required")

            intervals = await async_get_nordpool_forecast_intervals_for_date(
                self.hass,
                config_entry_id=nordpool_config_entry_id,
                target_date=target_date,
                area=settings.get(CONF_FORECAST_PRICE_AREA),
            )
            if not intervals:
                if target_date > market_today:
                    # The native action maps NordPoolEmptyResponseError to an
                    # empty area list. Do not infer this from arbitrary errors.
                    _LOGGER.debug(
                        "Nord Pool has no forecast intervals for future delivery date %s; retrying later",
                        target_date,
                    )
                    self._forecast_failures.pop(target_date, None)
                    return False
                raise ValueError("Nord Pool returned no forecast intervals")
            # Validate before replacing a cache entry: malformed refreshes must
            # not destroy an otherwise usable series from this or another day.
            self._forecast_cache.validate_replacement(target_date, intervals)
        except (HomeAssistantError, TimeoutError, ValueError) as err:
            failure = (
                f"{type(err).__name__}:{getattr(err, 'translation_key', None)}:{err}"
            )
            log = (
                _LOGGER.debug
                if self._forecast_failures.get(target_date) == failure
                else _LOGGER.warning
            )
            log(
                "Unable to refresh Nord Pool forecast intervals for %s: %s",
                target_date,
                err,
            )
            self._forecast_failures[target_date] = failure
            return False

        self._forecast_failures.pop(target_date, None)
        self._forecast_cache.store_validated(target_date, intervals)
        self._rebuild_forecast_intervals()
        self._recalculate_forecast_insights()
        return True

    def _rebuild_forecast_intervals(self) -> None:
        """Build one ordered forecast sequence from the cached delivery dates."""
        try:
            self._forecast_cache.rebuild()
        except ValueError as err:
            _LOGGER.warning("Unable to publish market-price forecast series: %s", err)
            self._forecast_cache.clear_published()

    @property
    def _monthly_energy_source(self) -> dict[str, object]:
        """Scope monthly baselines to their source and accumulation semantics."""
        return {
            "entity_id": self._provider.energy_entity_id,
            "lifetime_total": self._provider.energy_source_is_lifetime_total,
        }

    @property
    def monthly_energy_attributes(self) -> dict[str, object]:
        """Describe coverage without claiming reconstructed monthly history."""
        snapshot = self._energy_this_month.snapshot
        partial = (
            snapshot is None
            or not isinstance(self._monthly_energy_started, str)
            or self._monthly_energy_started[:7] == snapshot.period_start.isoformat()[:7]
        )
        return {
            "tracking_started_at": self._monthly_energy_started,
            "coverage": (
                "unverified"
                if self._monthly_energy_legacy
                else "partial"
                if partial
                else "tracked"
            ),
            "source_entity": self._provider.energy_entity_id,
        }

    async def async_confirm_meter_reset(self) -> None:
        """Accept a known lifetime meter replacement, retaining existing totals."""
        if self._pending_grid_prices is not None:
            raise HomeAssistantError(
                "A grid price change is being saved; retry shortly"
            )
        if not self._provider.energy_source_is_lifetime_total:
            raise ActionValidationError(
                "This action requires a lifetime accumulated energy source",
                translation_key="lifetime_energy_required",
            )
        inputs = self._provider.read()
        energy = _energy_in_kwh(
            inputs.readings.import_energy_value,
            inputs.readings.import_energy_unit,
        )
        if energy is None or not energy.is_finite() or energy < 0:
            raise ActionValidationError(
                "A valid energy reading is required before confirming",
                translation_key="energy_reading_required_to_confirm",
            )
        now = dt_util.now().astimezone(self._local_timezone)
        self._energy_today_from_total.confirm_meter_reset(energy, now)
        self._energy_today_period_complete = False
        self._local_costs.confirm_meter_reset(energy)
        self.async_set_updated_data(self._read())
        await self._async_save_statistics()

    async def async_reset_monthly_energy(self) -> None:
        """Discard only this entry's monthly energy total and establish a baseline."""
        if self._pending_grid_prices is not None:
            raise HomeAssistantError(
                "A grid price change is being saved; retry shortly"
            )
        data = self._read()
        energy = _energy_in_kwh(
            data.results.current_energy, data.results.current_energy_unit
        )
        if energy is None:
            raise ActionValidationError(
                "A valid energy reading is required before resetting",
                translation_key="energy_reading_required_to_reset",
            )
        now = dt_util.now().astimezone(self._local_timezone)
        self._energy_this_month = CumulativeStatistic(CalendarPeriod.MONTH)
        self._energy_this_month.update(energy, now)
        self._monthly_energy_started = now.isoformat()
        self._monthly_energy_legacy = False
        self.async_set_updated_data(
            replace(
                data,
                results=replace(
                    data.results,
                    energy_this_month=Decimal(0),
                    energy_this_month_unit=UnitOfEnergy.KILO_WATT_HOUR,
                ),
            )
        )
        await self._async_save_statistics()

    @property
    def _local_cost_scope(self) -> dict[str, object]:
        """Tie estimates to source, pricing configuration and timezone."""
        settings = resolve_settings(self._entry.data, self._entry.options)
        return {
            "settings": {
                key: value
                for key, value in settings.items()
                if key in _ADAPTIVE_SCOPE_CONFIG_KEYS
                or key
                in (
                    "energy_entity",
                    "energy_source_type",
                    "accumulated_cost_today_entity",
                )
            },
            "timezone": str(self._local_timezone),
        }

    def _build_statistics_components(self) -> tuple[StatisticsComponent, ...]:
        """Register existing sections in their original load and dump order."""
        return (
            StatisticsComponent(
                ("grid_prices",),
                self._restore_grid_prices,
                lambda: (
                    {"grid_prices": self.grid_prices.as_dict()}
                    if self.grid_prices.periods
                    else {}
                ),
            ),
            StatisticsComponent(
                (_RECORDER_PERIOD_BASELINE,),
                self._restore_recorder_period_baseline,
                lambda: {
                    _RECORDER_PERIOD_BASELINE: self.recorder_period_baseline.as_dict()
                },
                "Ignoring invalid Recorder period baseline",
            ),
            StatisticsComponent(
                ("export_ledger", "export_statistics"),
                self._restore_export_checkpoint,
                self._export_tracker.as_dict,
                scope=lambda _: True,
            ),
            StatisticsComponent(
                ("directional_flows",),
                self._restore_directional_flows,
                self._flows.as_dict,
            ),
            StatisticsComponent(
                ("local_costs", "local_cost_scope"),
                self._restore_local_costs,
                lambda: {
                    "local_costs": self._local_costs.as_dict(),
                    "local_cost_scope": self._local_cost_scope,
                },
                "Ignoring invalid local cost estimate state",
                scope=lambda stored: self._cost_scope_matches(
                    stored.get("local_cost_scope")
                ),
            ),
            StatisticsComponent(
                (_MONTHLY_VARIABLE_COST_ARCHIVE,),
                self._restore_monthly_cost_archive,
                lambda: section(
                    _MONTHLY_VARIABLE_COST_ARCHIVE,
                    self._monthly_variable_cost_archive.as_dict() or None,
                ),
                "Ignoring invalid monthly variable cost archive",
            ),
            StatisticsComponent(
                (_VARIABLE_COST_STATISTICS,),
                self._restore_variable_cost_statistics,
                self._dump_variable_cost_statistics,
                "Pausing variable cost statistics with an invalid checkpoint",
                recover=self._pause_variable_cost_statistics,
            ),
            StatisticsComponent(
                (
                    _ENERGY_THIS_MONTH,
                    "monthly_energy_source",
                    "monthly_energy_started",
                    "monthly_energy_legacy",
                ),
                self._restore_monthly_energy,
                self._dump_monthly_energy,
                "Ignoring invalid persisted energy statistics state",
                scope=lambda stored: (
                    _ENERGY_THIS_MONTH in stored
                    and (
                        stored.get("monthly_energy_source") is None
                        or stored["monthly_energy_source"]
                        == self._monthly_energy_source
                    )
                ),
            ),
            StatisticsComponent(
                (
                    _ENERGY_TODAY_FROM_TOTAL,
                    _ENERGY_TODAY_SOURCE_ENTITY,
                    _ENERGY_TODAY_PERIOD_COMPLETE,
                ),
                self._restore_daily_energy,
                self._dump_daily_energy,
                "Ignoring invalid persisted lifetime energy baseline",
                scope=lambda stored: (
                    self._provider.energy_source_is_lifetime_total
                    and stored.get(_ENERGY_TODAY_SOURCE_ENTITY)
                    == self._provider.energy_entity_id
                    and _ENERGY_TODAY_FROM_TOTAL in stored
                ),
            ),
            StatisticsComponent(
                (_COST_THIS_MONTH, _COST_THIS_MONTH_UNIT),
                self._restore_monthly_cost,
                self._dump_monthly_cost,
                "Ignoring invalid persisted cost statistics state",
                scope=lambda stored: (
                    _COST_THIS_MONTH in stored
                    and isinstance(stored.get(_COST_THIS_MONTH_UNIT), str)
                    and bool(stored[_COST_THIS_MONTH_UNIT])
                ),
            ),
            StatisticsComponent(
                (_PEAK_POWER_TODAY,),
                self._restore_daily_peak,
                lambda: section(
                    _PEAK_POWER_TODAY, _snapshot_dict(self._peak_power_today.snapshot)
                ),
                "Ignoring invalid persisted daily peak state",
            ),
            StatisticsComponent(
                (_TIMING_BUCKETS,),
                self._restore_timing_buckets,
                lambda: {_TIMING_BUCKETS: self._timing_buckets.as_dict()},
                "Ignoring invalid persisted timing bucket history",
            ),
            StatisticsComponent(
                (_TIMING_RESULT,),
                self._restore_timing_result,
                lambda: section(_TIMING_RESULT, self._completed_timing_score.as_dict()),
                "Ignoring invalid persisted timing score result",
                scope=lambda stored: isinstance(stored.get(_TIMING_RESULT), dict),
                recover=lambda _: self._completed_timing_score.clear(),
            ),
            StatisticsComponent(
                (_BASE_LOAD_BUCKETS,),
                self._restore_base_load_buckets,
                lambda: {_BASE_LOAD_BUCKETS: self._base_load_buckets.as_dict()},
                "Ignoring invalid persisted base-load bucket history",
            ),
            StatisticsComponent(
                (_BASE_LOAD_DAILY_SUMMARIES,),
                self._restore_base_load_summaries,
                lambda: {
                    _BASE_LOAD_DAILY_SUMMARIES: self._base_load_summaries.as_list()
                },
                "Ignoring invalid persisted base-load summaries",
                scope=lambda stored: isinstance(
                    stored.get(_BASE_LOAD_DAILY_SUMMARIES), list
                ),
            ),
            StatisticsComponent(
                (_ADAPTIVE_PRICE_HISTORY,),
                self._restore_adaptive_price_history,
                lambda: {
                    _ADAPTIVE_PRICE_HISTORY: self._adaptive_price_history.as_dict()
                },
                "Ignoring invalid persisted adaptive price history",
            ),
        )

    def _restore_grid_prices(self, stored: Checkpoint) -> None:
        self._provider.grid_prices = GridPrices.from_dict(
            stored["grid_prices"], str(self._local_timezone)
        )
        self._adaptive_tariff_signature = _adaptive_tariff_signature(
            self._entry, self.grid_prices
        )

    def _cost_scope_matches(self, previous: object) -> bool:
        if not self.grid_prices.periods:
            return previous == self._local_cost_scope
        if not isinstance(previous, dict) or not isinstance(
            previous.get("settings"), dict
        ):
            return False

        def without_grid(scope: dict[str, Any]) -> dict[str, Any]:
            return {
                **scope,
                "settings": {
                    k: v
                    for k, v in scope.get("settings", {}).items()
                    if not k.startswith("grid_fee_") and k != CONF_ENERGY_TAX_PER_KWH
                },
            }

        return without_grid(previous) == without_grid(self._local_cost_scope)

    def _restore_recorder_period_baseline(self, stored: Checkpoint) -> None:
        self.recorder_period_baseline = RecorderPeriodBaseline.from_dict(
            stored[_RECORDER_PERIOD_BASELINE],
            self._local_timezone,
            dt_util.now().astimezone(self._local_timezone).date(),
        )

    def _restore_export_checkpoint(self, stored: Checkpoint) -> None:
        for warning in self._export_tracker.restore(
            stored,
            source_configured=self.is_flow_source_configured("grid_export", "energy"),
        ):
            _LOGGER.warning(warning)

    def _restore_directional_flows(self, stored: Checkpoint) -> None:
        self._flows.restore(stored, _LOGGER.warning)

    def _restore_local_costs(self, stored: Checkpoint) -> None:
        self._local_costs = CostLedger.from_dict(stored_record(stored["local_costs"]))

    def _restore_monthly_cost_archive(self, stored: Checkpoint) -> None:
        self._monthly_variable_cost_archive = MonthlyVariableCostArchive.from_dict(
            stored[_MONTHLY_VARIABLE_COST_ARCHIVE]
        )

    def _restore_variable_cost_statistics(self, stored: Checkpoint) -> None:
        history = self._variable_cost_history
        if history is None:
            self._pause_variable_cost_statistics(stored)
        else:
            history.restore(stored[_VARIABLE_COST_STATISTICS])
            self.recorded_variable_costs = history.saved

    def _pause_variable_cost_statistics(self, stored: Checkpoint) -> None:
        self._variable_cost_history = None
        self._inactive_variable_cost_statistics[_VARIABLE_COST_STATISTICS] = stored[
            _VARIABLE_COST_STATISTICS
        ]

    def _dump_variable_cost_statistics(self) -> dict[str, Any]:
        data: dict[str, Any] = {}
        history = self._variable_cost_history
        if history is not None and (periods := history.as_list()):
            data[_VARIABLE_COST_STATISTICS] = periods
        data.update(self._inactive_variable_cost_statistics)
        return data

    def _restore_monthly_energy(self, stored: Checkpoint) -> None:
        snapshot = StatisticsSnapshot.from_dict(stored[_ENERGY_THIS_MONTH])
        self._energy_this_month = CumulativeStatistic(CalendarPeriod.MONTH, snapshot)
        self._monthly_energy_legacy = (
            stored.get("monthly_energy_source") is None
            or stored.get("monthly_energy_legacy") is True
        )
        self._monthly_energy_started = stored.get("monthly_energy_started")

    def _dump_monthly_energy(self) -> dict[str, Any]:
        data = section(
            _ENERGY_THIS_MONTH, _snapshot_dict(self._energy_this_month.snapshot)
        )
        if data:
            data.update(
                monthly_energy_source=self._monthly_energy_source,
                monthly_energy_started=self._monthly_energy_started,
                monthly_energy_legacy=self._monthly_energy_legacy,
            )
        return data

    def _restore_daily_energy(self, stored: Checkpoint) -> None:
        self._energy_today_from_total = DailyConsumptionFromTotal(
            StatisticsSnapshot.from_dict(stored[_ENERGY_TODAY_FROM_TOTAL])
        )
        self._energy_today_period_complete = (
            stored.get(_ENERGY_TODAY_PERIOD_COMPLETE) is True
        )

    def _dump_daily_energy(self) -> dict[str, Any]:
        data = section(
            _ENERGY_TODAY_FROM_TOTAL,
            _snapshot_dict(self._energy_today_from_total.snapshot),
        )
        if not (
            self._provider.energy_source_is_lifetime_total
            and self._provider.energy_entity_id is not None
        ):
            return {}
        if data:
            data[_ENERGY_TODAY_SOURCE_ENTITY] = self._provider.energy_entity_id
            data[_ENERGY_TODAY_PERIOD_COMPLETE] = self._energy_today_period_complete
        return data

    def _restore_monthly_cost(self, stored: Checkpoint) -> None:
        self._cost_this_month = CumulativeStatistic(
            CalendarPeriod.MONTH, StatisticsSnapshot.from_dict(stored[_COST_THIS_MONTH])
        )
        self._cost_this_month_unit = stored[_COST_THIS_MONTH_UNIT]

    def _dump_monthly_cost(self) -> dict[str, Any]:
        data = section(_COST_THIS_MONTH, _snapshot_dict(self._cost_this_month.snapshot))
        if self._cost_this_month_unit is None:
            return {}
        if data:
            data[_COST_THIS_MONTH_UNIT] = self._cost_this_month_unit
        return data

    def _restore_daily_peak(self, stored: Checkpoint) -> None:
        snapshot = DailyPeakSnapshot.from_dict(stored[_PEAK_POWER_TODAY])
        if (
            snapshot.period_start
            == dt_util.now().astimezone(self._local_timezone).date()
        ):
            self._peak_power_today = DailyPeakStatistic(snapshot)

    def _restore_timing_buckets(self, stored: Checkpoint) -> None:
        self._timing_buckets = TimingBucketAccumulator.from_dict(
            self._local_timezone, stored[_TIMING_BUCKETS]
        )

    def _restore_timing_result(self, stored: Checkpoint) -> None:
        result = stored[_TIMING_RESULT]
        self._completed_timing_score.restore(
            period_start=result["period_start"], result=result["result"]
        )

    def _restore_base_load_buckets(self, stored: Checkpoint) -> None:
        self._base_load_buckets = BaseLoadBucketAccumulator.from_dict(
            self._local_timezone, stored[_BASE_LOAD_BUCKETS]
        )

    def _restore_base_load_summaries(self, stored: Checkpoint) -> None:
        rows = [
            stored_record(row)
            for row in stored_list(stored[_BASE_LOAD_DAILY_SUMMARIES])
        ]
        self._base_load_summaries.restore(rows)

    def _restore_adaptive_price_history(self, stored: Checkpoint) -> None:
        self._adaptive_price_history = AdaptivePriceHistory.from_dict(
            self._local_timezone, stored[_ADAPTIVE_PRICE_HISTORY]
        )

    async def _async_restore_statistics(self) -> None:
        """Restore independent sections in their declared compatibility order."""
        stored = await self._store.async_load()
        if stored is not None:
            restore_components(stored, self._statistics_components, _LOGGER.warning)

    @callback
    def _read(self, *, power_observed: bool = False) -> ElectricityProData:
        """Read provider data and update derived statistics."""
        if self._pending_grid_prices is not None and self.data is not None:
            return self.data
        return self._read_sources(power_observed=power_observed)

    def _read_sources(self, *, power_observed: bool = False) -> ElectricityProData:
        """Consume source observations only outside an atomic grid-price change."""
        inputs = self._provider.read()
        source_energy_kwh = _energy_in_kwh(
            inputs.readings.import_energy_value,
            inputs.readings.import_energy_unit,
        )

        now = dt_util.now().astimezone(self._local_timezone)
        updates: _DataUpdates = {
            "cost_day_start": now.date(),
            "cost_month_start": now.date().replace(day=1),
        }
        should_save = self._read_flows(now)

        if self._provider.energy_source_is_lifetime_total:
            if source_energy_kwh is None:
                energy_kwh = None
                updates["current_energy"] = None
                updates["current_energy_unit"] = None
            else:
                previous_snapshot = self._energy_today_from_total.snapshot
                if (
                    previous_snapshot is None
                    or previous_snapshot.period_start != now.date()
                ):
                    self._energy_today_period_complete = False
                energy_kwh = self._energy_today_from_total.update(
                    source_energy_kwh,
                    now,
                )
                if self._energy_today_from_total.source_reset_detected:
                    self._energy_today_period_complete = False
                    # Do not feed a rejected reading into a freshly scoped ledger.
                    source_energy_kwh = None
                updates["current_energy"] = energy_kwh
                updates["current_energy_unit"] = UnitOfEnergy.KILO_WATT_HOUR
                should_save = True
            updates["energy_today_period_complete"] = self._energy_today_period_complete
        else:
            energy_kwh = source_energy_kwh

        timing_closed, results = self._update_timing_history(
            inputs,
            now,
            power_observed=power_observed,
        )
        should_save |= timing_closed
        should_save |= self._update_base_load_history(
            inputs,
            now,
            power_observed=power_observed,
        )
        should_save |= self._update_adaptive_price_history(inputs, now, results)

        if (
            inputs.readings.current_power is not None
            and inputs.readings.current_power >= 0
        ):
            should_save |= self._peak_power_today.update(
                inputs.readings.current_power, now
            )
        peak_snapshot = self._peak_power_today.snapshot
        updates["peak_power_today"] = (
            peak_snapshot.peak_power_w if peak_snapshot is not None else None
        )
        updates["peak_power_time_today"] = (
            peak_snapshot.peak_time if peak_snapshot is not None else None
        )

        if energy_kwh is None:
            updates["energy_this_month"] = None
            updates["energy_this_month_unit"] = None
        else:
            if self._monthly_energy_started is None:
                self._monthly_energy_started = now.isoformat()
            previous_month = self._energy_this_month.snapshot
            if (
                previous_month is not None
                and previous_month.period_start != now.date().replace(day=1)
            ):
                self._monthly_energy_legacy = False
            updates["energy_this_month"] = self._energy_this_month.update(
                energy_kwh,
                now,
            )
            updates["energy_this_month_unit"] = UnitOfEnergy.KILO_WATT_HOUR
            updates["energy_month_start"] = now.date().replace(day=1)
            should_save = True

        cost = inputs.readings.external_cost_today
        cost_unit = inputs.readings.external_cost_today_unit
        settings = resolve_settings(self._entry.data, self._entry.options)
        use_local_cost = not settings.get("accumulated_cost_today_entity")
        supplier = results.current_supplier_price
        breakdown = calculate_effective_price_breakdown(
            inputs.readings.current_price,
            inputs.context.pricing_metadata,
            inputs.context.grid_fee_per_kwh,
            inputs.context.energy_tax_per_kwh,
            inputs.context.supplier_markup_per_kwh,
        )
        if (
            inputs.context.pricing_metadata is None
            or effective_price_metadata(
                inputs.context.pricing_metadata,
                inputs.context.grid_fee_per_kwh,
                inputs.context.energy_tax_per_kwh,
                inputs.context.supplier_markup_per_kwh,
            ).completeness.value
            != "complete"
        ):
            breakdown = None
        effective = breakdown.total if breakdown is not None else None
        ledger = self._local_costs
        archive = self._monthly_variable_cost_archive
        should_save |= archive.prune(now.date())
        history = self._variable_cost_history
        currency = _currency_from_price_unit(inputs.readings.current_price_unit)
        before = ledger.as_dict()
        self._expire_imported_costs(now, inputs)
        bookings = ledger.update(
            now,
            source_energy_kwh,
            supplier,
            effective,
            currency,
            lifetime=self._provider.energy_source_is_lifetime_total,
            breakdown=breakdown,
            monthly_archive=archive,
        )
        should_save |= before != ledger.as_dict()
        monthly_components = ledger.monthly_variable_cost
        if history is not None:
            history.update(
                now,
                ledger.unit,
                breakdown
                if currency is not None and source_energy_kwh is not None
                else None,
                bookings,
                pending_since=ledger.pending_interval_start(now),
            )
            should_save |= history.dirty
        fixed_fees = self.grid_prices.fixed_fees(
            now,
            inputs.context.fixed_supplier_fee_this_month,
            inputs.context.fixed_grid_fee_this_month,
        )
        known_day = ledger.unit is not None and (
            ledger.daily_energy > 0
            or (effective is not None and source_energy_kwh is not None)
        )
        known_month = ledger.unit is not None and (
            ledger.monthly_energy > 0
            or (effective is not None and source_energy_kwh is not None)
        )
        updates.update(
            _DataUpdates(
                household_cost_today=ledger.daily_effective + fixed_fees.today
                if known_day
                else None,
                household_cost_this_month=ledger.monthly_effective + fixed_fees.month
                if known_month
                else None,
                household_cost_unit=ledger.unit,
                household_variable_today=ledger.daily_effective,
                household_variable_month=ledger.monthly_effective,
                household_variable_breakdown_month=monthly_components,
                household_fixed_today=fixed_fees.today,
                household_fixed_month=fixed_fees.month,
                household_fixed_supplier_month=fixed_fees.supplier_month,
                household_fixed_grid_month=fixed_fees.grid_month,
                household_priced_energy_today=ledger.daily_energy,
                household_priced_energy_month=ledger.monthly_energy,
                household_missing_fees=(
                    fixed_fees.missing
                    + (("complete_variable_price",) if effective is None else ())
                ),
            )
        )
        if use_local_cost:
            known = ledger.unit is not None and (
                ledger.monthly_supplier_energy > 0
                or (supplier is not None and source_energy_kwh is not None)
            )
            known_today = ledger.unit is not None and (
                ledger.daily_supplier_energy > 0
                or (supplier is not None and source_energy_kwh is not None)
            )
            updates.update(
                _DataUpdates(
                    local_cost_estimate=True,
                    accumulated_cost_today=ledger.daily_supplier
                    if known_today
                    else None,
                    accumulated_cost_today_unit=ledger.unit if known_today else None,
                    cost_this_month=ledger.monthly_supplier if known else None,
                    cost_this_month_unit=ledger.unit if known else None,
                    local_effective_cost_today=ledger.daily_effective,
                    local_priced_energy_today=ledger.daily_energy,
                    local_supplier_energy_today=ledger.daily_supplier_energy,
                    local_supplier_energy_month=ledger.monthly_supplier_energy,
                )
            )
            should_save |= before != ledger.as_dict()
        elif cost is None or cost_unit is None:
            updates["cost_this_month"] = None
            updates["cost_this_month_unit"] = None
        else:
            if (
                self._cost_this_month_unit is not None
                and self._cost_this_month_unit != cost_unit
            ):
                self._cost_this_month = CumulativeStatistic(CalendarPeriod.MONTH)
            self._cost_this_month_unit = cost_unit
            if self._cost_this_month.snapshot is None:
                self._cost_this_month = CumulativeStatistic(
                    CalendarPeriod.MONTH,
                    StatisticsSnapshot(
                        period_start=CalendarPeriod.MONTH.start(now),
                        last_value=cost,
                        value=cost,
                    ),
                )
            updates["cost_this_month"] = self._cost_this_month.update(cost, now)
            updates["cost_this_month_unit"] = cost_unit
            should_save = True

        monthly_cost = updates.get("cost_this_month")
        monthly_cost_unit = updates.get("cost_this_month_unit")
        fixed_fee = inputs.context.fixed_supplier_fee_this_month
        fixed_fee_unit = (
            monthly_cost_unit
            if isinstance(monthly_cost_unit, str)
            else _currency_from_price_unit(inputs.readings.current_price_unit)
        )
        updates["fixed_supplier_fee_this_month_unit"] = (
            fixed_fee_unit if fixed_fee is not None else None
        )
        updates["fixed_grid_fee_this_month_unit"] = (
            fixed_fee_unit
            if inputs.context.fixed_grid_fee_this_month is not None
            else None
        )
        if (
            isinstance(monthly_cost, Decimal)
            and fixed_fee is not None
            and fixed_fee_unit is not None
        ):
            updates["total_supplier_cost_this_month"] = monthly_cost + fixed_fee
            updates["total_supplier_cost_this_month_unit"] = fixed_fee_unit
        else:
            updates["total_supplier_cost_this_month"] = None
            updates["total_supplier_cost_this_month_unit"] = None

        if should_save:
            self._schedule_statistics_save()

        return ElectricityProData(
            readings=inputs.readings,
            context=inputs.context,
            results=with_consumption_weighted_average_price(
                replace(results, **updates), inputs.context
            ),
        )

    def _update_timing_history(
        self,
        inputs: ProviderSnapshot,
        now: datetime,
        *,
        power_observed: bool,
    ) -> tuple[bool, IntegrationResults]:
        """Close the prior observation before calculating this snapshot's price."""
        bucket_closed = self._timing_observation.advance(
            now,
            self._timing_buckets,
            power_w=inputs.readings.current_power,
            power_observed=power_observed,
            maximum_hold=_TIMING_POWER_MAX_HOLD,
        )
        results = _initial_results(inputs)
        self._timing_observation.set_effective_price(results.current_effective_price)
        return bucket_closed, results

    def _update_base_load_history(
        self,
        inputs: ProviderSnapshot,
        now: datetime,
        *,
        power_observed: bool,
    ) -> bool:
        """Integrate power-only history independently of price availability."""
        return self._base_load_observation.update(
            now,
            self._base_load_buckets,
            power_w=inputs.readings.current_power,
            bidirectional_power=inputs.readings.current_power_bidirectional,
            power_observed=power_observed,
            maximum_hold=_TIMING_POWER_MAX_HOLD,
        )

    def _expire_imported_costs(self, now: datetime, inputs: ProviderSnapshot) -> None:
        pending = self._local_costs.pending_interval_start(now)
        metadata = inputs.context.pricing_metadata
        if pending is None or (
            metadata is not None
            and all(
                metadata.scope.includes(c)
                for c in (PriceComponent.VARIABLE_GRID_FEE, PriceComponent.ENERGY_TAX)
            )
        ):
            return
        for boundary in self.grid_prices.boundaries(pending, now):
            if self.grid_prices.amount_at("transfer", boundary, Decimal(0)) is None:
                self._local_costs.expire_effective_price(
                    boundary.astimezone(self._local_timezone)
                )

    def _update_adaptive_price_history(
        self,
        inputs: ProviderSnapshot,
        now: datetime,
        results: IntegrationResults,
    ) -> bool:
        """Integrate compatible Effective Price into bounded hourly history."""
        hour_closed = self._adaptive_price_observation.advance(
            now, self._adaptive_price_history
        )
        scope = self._adaptive_scope(inputs)
        scope_changed = self._adaptive_price_observation.set_price(
            now,
            self._adaptive_price_history,
            effective_price=results.current_effective_price,
            scope=scope,
        )
        return hour_closed or scope_changed

    def _adaptive_scope(
        self,
        inputs: ProviderSnapshot,
    ) -> AdaptivePriceScope | None:
        """Return a complete compatibility scope for the current price."""
        currency = _currency_from_price_unit(inputs.readings.current_price_unit)
        if currency is None or inputs.context.pricing_metadata is None:
            return None
        effective_metadata = effective_price_metadata(
            inputs.context.pricing_metadata,
            inputs.context.grid_fee_per_kwh,
            inputs.context.energy_tax_per_kwh,
            inputs.context.supplier_markup_per_kwh,
        )
        scope = AdaptivePriceScope.from_metadata(
            currency=currency,
            unit=f"{currency}/kWh",
            metadata=effective_metadata,
            tariff_signature=self._adaptive_tariff_signature,
        )
        return scope if scope.is_comparable else None

    def _finalize_restored_timing_days(self, local_today: date) -> None:
        """Finalize a retained previous day after a restart across midnight."""
        previous_day = local_today - timedelta(days=1)
        if self._timing_buckets.intervals_for_date(previous_day):
            self._finalize_timing_day(previous_day)
        self._timing_buckets.retain_dates({local_today})

    def _finalize_timing_day(self, period_start: date) -> None:
        """Calculate and retain one completed local-day timing result."""
        self._completed_timing_score.finalize_day(
            period_start,
            self._timing_buckets,
            bidirectional_power_observed=(
                self._base_load_buckets.bidirectional_observed(period_start)
            ),
        )

    def _finalize_restored_base_load_days(self, local_today: date) -> None:
        """Finalize retained power history after a restart across midnight."""
        previous_day = local_today - timedelta(days=1)
        if self._base_load_buckets.intervals_for_date(
            previous_day
        ) or self._base_load_buckets.bidirectional_observed(previous_day):
            self._finalize_base_load_day(previous_day)
        self._base_load_buckets.retain_dates({local_today})
        self._recalculate_base_load(previous_day)

    def _finalize_base_load_day(self, period_start: date) -> None:
        """Calculate and retain one completed local-day base-load summary."""
        self._base_load_summaries.finalize_day(period_start, self._base_load_buckets)

    def _recalculate_base_load(self, window_end: date) -> None:
        """Refresh the rolling estimate and enforce seven-day retention."""
        self._base_load_summaries.recalculate(window_end)

    def _recalculate_forecast_insights(self) -> None:
        """Recalculate cached forecast insight results from current intervals."""
        rate = vat_rate_from_mapping(
            resolve_settings(self._entry.data, self._entry.options)
        )
        intervals = [
            replace(
                interval,
                pricing_metadata=replace(interval.pricing_metadata, vat_rate=rate),
            )
            for interval in self._forecast_cache.intervals
            if self.grid_prices.covers(interval.start, interval.end)
            and (self.grid_prices.selected is None or interval.currency == "SEK")
        ]
        now = dt_util.now()
        inputs = self._provider.read()
        self._forecast_results = calculate_forecast_results(
            intervals,
            now=now,
            context=inputs.context,
            live_scope=self._adaptive_scope(inputs),
            tariff_signature=self._adaptive_tariff_signature,
            grid_fee_at=self._provider.grid_fee_at,
            grid_fee_change_times=self._provider.grid_fee_change_times,
            energy_tax_at=self._provider.energy_tax_at,
        )

    @callback
    def _statistics_data(self) -> dict[str, Any]:
        """Return serializable statistics state."""
        return dump_components(self._statistics_components)

    @property
    def flow_values(
        self,
    ) -> dict[str, tuple[Decimal | None, dict[str, str | int | None]]]:
        return self._flows.values

    @property
    def flow_compatibility(self) -> FlowCompatibilityAttributes:
        return self._flows.compatibility

    def _read_flows(self, now: datetime) -> bool:
        """Order HA acquisition, independent counters, export and publication."""
        changed = self._export_tracker.advance(now)
        power_inputs: list[PowerInput] = []
        settings = self._provider.flow_sources.compatibility_settings
        for channel in CHANNELS:
            for quantity in ("power", "energy"):
                reading = self._provider.flow_sources.read(channel, quantity, now)
                if quantity == "power":
                    power = self._flows.observe_power(
                        channel,
                        reading,
                        compatibility_enabled=self._provider.flow_sources.compatibility_enabled,
                        settings=settings,
                    )
                    if power is not None:
                        power_inputs.append(power)
                    continue
                observation = self._flows.observe_energy(channel, reading, now)
                if channel == "grid_export":
                    changed |= self._export_tracker.observe(
                        reading,
                        observation.counter,
                        now,
                        resolve_settings(self._entry.data, self._entry.options).get(
                            EXPORT_PRICE_PERIODS, []
                        ),
                        accepted=observation.accepted,
                    )
                changed |= observation.changed
                self._flows.publish_energy(channel, observation)
        changed |= self._export_tracker.update_history(
            source_configured=self.is_flow_source_configured("grid_export", "energy")
        )
        if self._provider.flow_sources.compatibility_enabled:
            self._flows.assess_compatibility(power_inputs, settings, now)
        return changed

    async def async_confirm_flow_meter_reset(self, channel: str, source: str) -> None:
        """Explicitly rebaseline one unchanged source binding, not all meters."""
        if channel not in CHANNELS or self._flows.scope(channel)["source"] != source:
            raise ActionValidationError(
                "Select the currently configured directional energy source",
                translation_key="flow_source_mismatch",
            )
        now = dt_util.now().astimezone(self._local_timezone)
        reading = self._provider.flow_sources.read(channel, "energy", now)
        if (
            reading.value is None
            or reading.observed_at is None
            or reading.observed_at.astimezone(self._local_timezone).date() != now.date()
        ):
            raise ActionValidationError(
                "A valid fresh lifetime energy reading is required",
                translation_key="flow_energy_reading_required",
            )
        self._flows.counter(channel).confirm_reset(reading.value, now)
        self.async_set_updated_data(self._read())
        await self._async_save_statistics()


def _initial_results(inputs: ProviderSnapshot) -> IntegrationResults:
    """Compute live prices and cost rate once for this immutable input snapshot."""
    results = IntegrationResults.from_inputs(inputs)
    price = calculate_declared_effective_price(
        inputs.readings.current_price,
        inputs.context.pricing_metadata,
        inputs.context.grid_fee_per_kwh,
        inputs.context.energy_tax_per_kwh,
        inputs.context.supplier_markup_per_kwh,
    )
    return replace(
        results,
        current_effective_price=price,
        current_cost_rate=calculate_current_cost_rate(
            inputs.readings.current_power, price
        ),
        current_supplier_price=calculate_supplier_price(
            inputs.readings.current_price,
            inputs.context.pricing_metadata,
            inputs.context.supplier_markup_per_kwh,
        ),
    )


def _energy_in_kwh(
    value: Decimal | None,
    unit: str | None,
) -> Decimal | None:
    """Normalize a cumulative energy measurement to kilowatt-hours."""
    if value is None:
        return None
    if unit == UnitOfEnergy.KILO_WATT_HOUR:
        return value
    if unit == UnitOfEnergy.WATT_HOUR:
        return value * _KWH_PER_WH
    return None


def _currency_from_price_unit(unit: str | None) -> str | None:
    """Return a currency from a currency-per-kWh unit."""
    if unit is None:
        return None
    for suffix in ("/kWh", "/kwh"):
        if unit.endswith(suffix):
            currency = unit[: -len(suffix)].strip()
            return currency or None
    return None


def _adaptive_tariff_signature(
    entry: ConfigEntry, grid: GridPrices | None = None
) -> str:
    """Return a stable fingerprint for price-affecting configuration."""
    settings = resolve_settings(entry.data, entry.options)
    relevant_settings = {
        key: settings[key] for key in _ADAPTIVE_SCOPE_CONFIG_KEYS if key in settings
    }
    if grid is not None and grid.selected is not None:
        relevant_settings = {
            k: v
            for k, v in relevant_settings.items()
            if not k.startswith("grid_fee_") and k != CONF_ENERGY_TAX_PER_KWH
        }
        relevant_settings["eltariff_rates"] = {
            role: str(amount)
            for role, amount in grid.selected.gross_amounts().items()
            if role != "fixed"
        }
    serialized = json.dumps(
        relevant_settings,
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _snapshot_dict(
    snapshot: StatisticsSnapshot | DailyPeakSnapshot | None,
) -> dict[str, str] | None:
    """Serialize optional snapshots without treating a known zero as missing."""
    return snapshot.as_dict() if snapshot is not None else None
