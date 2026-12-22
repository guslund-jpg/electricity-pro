# Electricity Pro Sensor Catalog

This catalogue describes implemented entities on `main`. See the
[latest published release](https://github.com/guslund-jpg/electricity-pro/releases/latest)
for the stable version; optional flow/compatibility entities below remain
**experimental / not hardware-verified**.

Keys identify implementation/unique-ID suffixes, not guaranteed entity IDs.
Home Assistant derives IDs from names and retains user renames. For example,
Energy Today retains key `current_energy`; dashboard labels can also differ.

The sensors and the Good Time binary sensor have English and Swedish display
resources. English is the fallback for other languages. Existing entity IDs,
unique IDs and user-defined display names are retained; new installations keep
the established English ID bases even when the display language is Swedish.
The dated [bilingual review](../validation/translation-review-sv.md#sensorer)
lists the default IDs and display names verified for that build. Dashboard YAML
has its own labels and is selected/copied separately from the Home Assistant
profile language.

Configured inputs control entity creation, while valid data and sufficient
coverage control availability. “Available” below means implemented, not that
every installation always has a reading. See the focused guides for coverage
attributes and reset rules.

Its purpose is to keep sensor naming, semantics, units, Home Assistant metadata,
and implementation strategy consistent as the integration grows.

## Sensor types

Electricity Pro sensors fall into three categories.

### Mirrored sensors

Mirrored sensors expose a value supplied by an existing Home Assistant entity.

Electricity Pro may validate the value, normalize supported units, and provide
consistent naming and metadata.

Examples:

- Current power
- Current price
- Cost today
- Phase current

### Calculated sensors

Calculated sensors derive a new value from one or more normalized inputs.

Calculations should be provider-independent and implemented as deterministic,
testable functions.

Examples:

- Current cost rate
- Remaining cost today

### Intelligence sensors

Intelligence sensors use statistics, forecasts, tariffs, or consumption
patterns to estimate future outcomes or recommend actions.

Examples:

- Consumption Timing Score Yesterday
- Estimated Base Load
- Cheapest continuous price windows
- Fixed/adaptive Good Time

## Design rules

Each sensor should have:

- a clear and provider-independent meaning;
- a stable entity key;
- an appropriate device class;
- an appropriate state class;
- a documented native unit;
- defined availability behaviour;
- automated tests;
- a clear implementation category.

Provider-specific names should not appear in Electricity Pro entity names.

A provider value should only be mirrored when its semantics are sufficiently
clear and broadly useful.

## Core sensors (stable release line)

| Category | Sensor | Entity key | Type | Unit | Device class | State class | Status |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Live | Current power | `current_power` | Mirrored | W | Power | Measurement | Available |
| Live | Current price | `current_price` | Mirrored | Currency/kWh | None | Measurement | Available |
| Live | Current supplier price | `current_supplier_price` | Calculated | Currency/kWh | None | Measurement | Source dependent |
| Live | Current market price | `current_market_price` | Forecast-derived | Currency/kWh | None | Measurement | Forecast dependent |
| Statistic | Average market price today | `average_market_price_today` | Calculated | Currency/kWh | None | Measurement | Forecast dependent |
| Live | Effective price | `effective_price` | Calculated | Currency/kWh | None | Measurement | Available |
| Live | Current cost rate | `current_cost_rate` | Calculated | Currency/h | None | Measurement | Available |
| Daily | Energy today | `current_energy` | Mirrored or total-accumulated-derived | kWh for derived values; source unit otherwise | Energy | Total increasing | Available |
| Monthly | Energy this month | `energy_this_month` | Calculated | kWh | Energy | Total | Available |
| Daily | Cost today | `cost_today` | External supplier total or local supplier estimate | Currency | Monetary | Total | Source/coverage dependent |
| Daily | Consumption-weighted average price today | `consumption_weighted_average_price_today` | Calculated | Currency/kWh | None | Measurement | Available |
| Monthly | Cost this month | `cost_this_month` | Calculated | Currency | Monetary | Total | Available |
| Daily | Total cost estimate today | `total_cost_today` | Local effective variable cost plus accrued fixed fees | Currency | Monetary | Total | Price/coverage dependent |
| Monthly | Total cost estimate this month | `total_cost_this_month` | Local effective variable cost plus accrued fixed fees | Currency | Monetary | Total | Price/coverage dependent |
| Daily | Remaining cost today | `remaining_cost_today` | Calculated | Currency | None | Measurement | Available |
| Daily | Peak power today | `peak_power_today` | Calculated | W | Power | Measurement | Available |
| Daily | Peak power time today | `peak_power_time_today` | Calculated | Timestamp | Timestamp | None | Available |
| Daily | Average power today | `average_power_today` | Calculated | W | Power | Measurement | Coverage dependent |
| Rolling | Estimated base load | `estimated_base_load` | Calculated | W | Power | Measurement | Available after 5 eligible days |
| Monthly | Monthly peak-hour time | `monthly_peak_hour_time` | Mirrored | Timestamp | Timestamp | None | Available |

The example dashboards label the existing Cost today/Cost this month sensors
as supplier costs. Their primary totals use the separate household estimates;
those include configured variable grid charges, energy tax and accrued fixed
fees. The consumption-weighted effective average excludes fixed fees and uses
matching priced-energy coverage, not necessarily all Energy today.
See [household cost estimates](../guides/costs-and-pricing.md#household-cost-estimates).

Energy today, Energy this month, Cost today, Cost this month and Total supplier
cost this month coalesce routine publication to once per minute, while internal
accounting still processes every observation. First known values, gaps and
unit/reset/period changes publish promptly. Automations on these totals can
therefore react later. See [total publication and Recorder](../guides/recorder.md#total-sensor-publication).

### Current Power and signed flow

`current_power` represents whole-home net grid exchange in watts. Positive
values mean import from the grid and negative values mean export. The configured
source must measure whole-home net exchange rather than solar generation alone.

Current Cost Rate uses the configured import price while power is non-negative
and becomes unavailable during export. Fixed-price export compensation has
separate daily/monthly estimates. Peak Power Today remains peak import. Average
Power Today, Estimated Base Load, and Consumption Timing Score reject local days
containing export rather than treating export as household consumption.

Finite negative Current Price and Effective Price values are valid. During
positive import they may produce a negative Current Cost Rate.

### Current Supplier Price

`current_supplier_price` is the VAT-inclusive market energy plus supplier markup,
excluding grid fees, energy tax and fixed fees. It is used for the supplier line
in both example dashboards. For a market-price source, the VAT rate and a markup
(including an explicit zero) must be configured. A supplier price declared to
already include markup uses that component once. VAT-included supplier inputs
are not taxed again.

The sensor remains unavailable if VAT or markup is unknown, or if the source
includes grid fees or energy tax that cannot safely be separated. Complete
household-price sources are not reverse-calculated into supplier prices.
`current_price` continues to expose the original source value for compatibility.
The new supplier sensor starts its own history when installed; it does not
rewrite the old source-price history.

### Current Market Price

`current_market_price` is the unadjusted exchange price for the unique
normalized forecast interval covering the current instant. It is separate from
Current Price, which remains the configured live supplier, market, or complete
price source, and from Effective Price, which includes applicable configured
variable components.

The sensor is created when a native market-price forecast source is configured.
It accepts finite negative prices and exposes the delivery interval, resolution,
currency, price area, publication time, included components, VAT treatment, and
price completeness. It is unavailable when the current interval is missing or
the normalized series is ambiguous because of overlaps, conflicting duplicate
prices, or mixed metadata.

The sensor's bounded `forecast` attribute contains the retained market delivery
dates for dashboard presentation, including earlier dates still needed for the
HA local day. Electricity Pro excludes
that bulk attribute from Recorder while retaining normal Current Market Price
state history. Automations should use the authoritative response-only
`electricity_pro.get_market_price_forecast` action and explicitly select the
Electricity Pro configuration to query.

### Average Market Price Today

`average_market_price_today` is the duration-weighted mean of the raw market
price intervals covering the complete local calendar day. It preserves the
forecast source's currency, price area, component scope, and VAT treatment.
The sensor is unavailable if the normalized series contains any gap or does
not cover local midnight through the following local midnight; a partial day
is never presented as a daily average. This also makes 23-hour and 25-hour
daylight-saving days behave correctly.

This sensor is intended for Home Assistant Recorder and long-term retrospective
statistics of market-price levels. It is **not a recommendation**, does not
describe the household's achieved price, and is not used by Good Time, cheapest
window, price-direction, or other scheduling insights. For recommendations,
use the dedicated forward-looking forecast insights instead.

It differs from Consumption-Weighted Average Price Today: this sensor weights
each market interval by its duration only, whereas the consumption-weighted
sensor reflects when the household actually used electricity and includes its
configured effective-price scope.

### Next inexpensive 1h window

`next_inexpensive_1h_window_start` is an absolute-threshold recommendation. It
has a timestamp only when the configured live and forecast Effective Prices are
complete and have matching currency, component and VAT semantics. Raw native
Nord Pool prices have partial component coverage. They qualify only when the
configured adjustments produce complete, comparable Effective Prices.

This safety rule does not affect Cheapest 1h, 2h, and 3h Window. Those sensors
rank the available forecast scheduling prices relative to one another and do
not claim that those prices equal the household's complete Effective Price.

The sensor is registered when a forecast and threshold are configured; an
existing sensor is retained even if either setting is removed. Missing or
incomparable data, or no qualifying window, makes it `unavailable`. A later
qualifying forecast restores its value without a manual reload.
Electricity Pro preserves its identity and activation choice. A sensor disabled
by a user, HA's defaults or an earlier integration version remains disabled
until enabled in Home Assistant. See [forecast recovery](forecast-retrieval.md#startup-and-entity-recovery).

## Other implemented entities (stable release line)

| Entity key(s) | Meaning and prerequisites | Unit | Device class / state class |
| --- | --- | --- | --- |
| `current_l1`, `current_l2`, `current_l3` | Optional mirrored phase currents; each needs its own source | A | Current / Measurement |
| `voltage_l1`, `voltage_l2`, `voltage_l3` | Optional mirrored phase voltages | V | Voltage / Measurement |
| `monthly_peak_hour_consumption` | Provider's highest hourly energy this month; not instantaneous power | Source energy unit | Energy / Total |
| `fixed_supplier_fee_this_month` | Full configured monthly supplier fee, not accrued fraction | Currency | Monetary / Total |
| `fixed_grid_fee_this_month` | Full configured monthly grid fee, separate from supplier cost | Currency | Monetary / Total |
| `total_supplier_cost_this_month` | Monthly supplier variable cost plus full configured supplier fee; excludes grid | Currency | Monetary / Total |
| `consumption_timing_score_yesterday` | Yesterday's consumption/price timing; coverage rules below | % | None / Measurement |
| `cheapest_1h_window_start`, `cheapest_2h_window_start`, `cheapest_3h_window_start` | Forecast-derived continuous-window starts, with a sufficiently long gap-free horizon | Timestamp | Timestamp / None |
| `cheapest_1h_window_average_effective_price`, `cheapest_2h_window_average_effective_price`, `cheapest_3h_window_average_effective_price` | Average **scheduling price** for each window; historical keys retained, not a complete household Effective Price claim | Currency/kWh | None / None |
| `price_direction` | Two-hour scheduling-price trend: rising/falling/stable | None | None / None |
| `next_inexpensive_1h_window_start` | Complete comparable Effective Price forecast plus configured threshold required | Timestamp | Timestamp / None |
| `good_time_to_use_electricity` | **Binary sensor** created for fixed-threshold or adaptive configuration; incomplete inputs can leave it unknown | On/off | None / Not applicable |

Forecast entities require a configured native Nord Pool entry. Window averages
use the configured VAT rate and applicable per-kWh additions; no fixed fees.
Missing/short/gapped forecasts can make individual insights unavailable.
[Forecast retrieval](forecast-retrieval.md) explains publication and retry timing.

### Price trend — next 2 hours

The existing `sensor.electricity_pro_price_direction` entity now compares the
duration-weighted average scheduling price from **now to one hour ahead** with
the average from **one to two hours ahead**. Its default entity name remains
Price direction to preserve identity; both example dashboards label it
**Price trend — next 2 hours**. No additional sensor is created.

Partial forecast intervals are clipped at now, the hour split and the end;
weights use elapsed seconds in UTC, including across midnight and DST. Configured
high/low grid-tariff changes split the averages even inside an hourly price interval.
The trend recalculates with cached forecast insights, including the existing
15-minute forecast tick and forecast/tariff refreshes; it does not make extra
forecast requests. The hour-boundary attributes show the last calculation's
anchor, rather than promising a continuously moving, second-by-second result.

Let A be the first hourly average and B the second. `delta = B - A`.
The state is `stable` when `abs(delta) <= 0.02 * max(abs(A), abs(B))`;
otherwise it is `rising` for a positive delta and `falling` for a negative one.
This inclusive 2% tolerance is symmetric and independent of currency scale.
Negative prices are not clamped: -2 to -3 is falling. There is no arbitrary
currency-specific absolute floor; near zero even a small absolute change can
be rising/falling, while two zero averages are stable. This is a tolerance band,
not stateful hysteresis or a guarantee that the classification never changes.

Both hours need contiguous, non-overlapping forecast coverage starting at now,
with matching currency, area and pricing metadata and consistent derived component
scope. Missing coverage, unresolved VAT, non-finite adjustments or a scope change
make the sensor unavailable; it does not jump ahead to a later available window.
Complete **time coverage** does not imply a complete bill: consistently partial
component scope is allowed and remains labelled partial. Prices include VAT and
configured supplier markup, variable grid fees and energy tax, without double
counting components already included. Fixed fees are excluded.

Attributes expose `first_hour_start`, `first_hour_end`, `second_hour_start`,
`second_hour_end`, `first_hour_average_scheduling_price`,
`second_hour_average_scheduling_price`, `delta`, `stable_tolerance`,
`stable_tolerance_percent` (2), `trend_duration_minutes` (120), currency, area
and price scope. Prices, delta and the absolute tolerance are in currency/kWh.
`published_at` is the oldest included publication timestamp, or unknown if any
included timestamp is missing; it is not a guarantee of a fresh upstream fetch.

**Changed meaning:** before v1.6 this entity compared two individual intervals,
with exact equality required for stable. The old `current_interval_*`,
`next_interval_*`, `current_scheduling_price` and `next_scheduling_price`
attributes are replaced by the hourly attributes above. Review personal
automations using this entity or its attributes. Good Time, costs and cheapest
windows do not consume its result and retain their existing behaviour.

## Optional flow entities (experimental)

These are independent measured channels, not derived balances or battery controls.
Power sources create power entities; lifetime energy sources independently create
daily/monthly totals. Unconfigured channels create no new entities.

| Entity key(s) | Displayed meaning | Unit | Device class / state class |
| --- | --- | --- | --- |
| `production_power` | AC production excluding battery discharge | W | Power / Measurement |
| `production_today`, `production_this_month` | Observed partial AC production energy | kWh | Energy / Total increasing |
| `grid_export_power` | Directional grid export, possibly including storage discharge | W | Power / Measurement |
| `grid_export_today`, `grid_export_this_month` | Observed partial exported energy; not necessarily solar | kWh | Energy / Total increasing |
| `household_power` | Household demand power, excluding battery charging | W | Power / Measurement |
| `household_today`, `household_this_month` | Household energy for the same non-storage load boundary | kWh | Energy / Total increasing |
| `flow_power_compatibility` | Opt-in diagnostic of configured optional power inputs; not balance readiness | None | None / None |

Flow counters preserve high-water marks across temporary dips and restore
compatible saved totals. They always report partial coverage in this increment;
daily rollover excludes the ambiguous boundary increment. Sources use HA receipt
timestamps, not verified acquisition times. Power is stale after five minutes,
energy after fifteen. See [sources and reset rules](../guides/production-export.md).

The compatibility sensor reports declaration/freshness/alignment reasons and
`quality: receipt_time_estimate`; even `aligned` always carries
`complete_balance_available: false`. It neither verifies energy conservation nor
changes existing import costs or analytics. See [diagnostic scope](../guides/flow-compatibility.md).

## Export compensation estimates

Selecting a lifetime grid-export energy source creates the following optional
development-branch sensors.

| Default entity ID | English name | Swedish name |
| --- | --- | --- |
| `sensor.electricity_pro_export_compensation_today` | Export compensation estimate today | Uppskattad exportersättning i dag |
| `sensor.electricity_pro_export_compensation_this_month` | Export compensation estimate this month | Uppskattad exportersättning den här månaden |

They expose checkpointed signed amounts with monetary device class, `total`
state class and the declared currency. Two display decimals are suggested while
native values retain full precision. `last_reset` follows the local calendar
day/month and survives reload or restart.

Attributes include `period`, `timezone`, `coverage`, `reason`,
`observed_export_kwh`, `priced_export_kwh`, `unpriced_export_kwh`,
`pricing_coverage_percent`, `history_started_at` and `price_declarations`.
Each declaration identifies its source, meter generation, currency, VAT
treatment and included components. Energy attributes display three decimals.
Pricing percentage uses unrounded energy and is absent for zero observed kWh.
Coverage always remains partial, including at 100 percent observed pricing.

Before a valid priced interval the amount is unavailable. Known zero prices or
zero export increments can produce an available zero. Existing booked amounts
remain available during a source gap or after disabling the price, with
`source_status` and `fixed_export_price_enabled` explaining the context. Mixed
declarations, currency changes and paused publication have explicit reasons.

Each series keeps its initial currency. Publication follows successful storage
writes, preserving closing periods before the next reset. Existing bookings at
sensor introduction form the visible start balance; Recorder counts subsequent
changes. See [export sensor design](../adr/0015-fixed-export-compensation.md#daily-and-monthly-sensors)
and [Recorder guidance](../guides/recorder.md#export-compensation-history).

The [Enhanced Clean dashboard examples](../../examples/dashboards/README.md#export-compensation-estimates-experimental)
show these estimates separately from import costs. More info contains partial
observed/priced energy coverage. Known zero and negative amounts remain signed
sensor readings; missing amounts are not replaced with zero. More info explains
when a booked amount remains after source loss or disabling fixed pricing. A daily
publication gap after midnight shows missing data rather than yesterday's amount.
Install the updated dashboard YAML to see the cards. On 21 November 2026 the
maintainer verified known-zero day/month amounts, coverage text and More info
with history in the then-available Swedish/English layouts on Core 2026.11.2.
Nonzero/signed and missing-data UI cases retain automated coverage only.
See the [beta validation record](../validation/v1.8.md).

<!-- markdownlint-disable-next-line MD033 -->
<a id="demand-charge-estimate-unreleased-experimental"></a>

## Demand charge estimate (optional)

Configured demand settings expose `demand_charge_estimate_this_month` (SEK,
monetary, two display decimals) and `demand_charge_status` (enum). Neither has a
statistical state class. The amount uses the same final rounding and committed
hours as the options preview; it is not included in daily/monthly costs or the
variable-cost chart. No new persisted format or historical billing is created.

Fewer than three peak days, missing prices, changed/unready sources and paused
storage expose a status without an amount. Known zero is numeric. Partial hour
coverage can produce a qualified provisional amount, not a complete bill.
Attributes include the month, source, peaks/mean, VAT-inclusive rate, coverage
and the fixed-UTC+1 model. Scope/epoch changes invalidate old evidence; source
silence alone does not erase previously committed hours. Month rollover does
not carry the previous month's amount into the new month.

Updates follow relevant committed-input and calendar changes, not power reports.
Unchanged snapshots do not create new history. All six examples show a separate
monthly group while enabled; turning the feature off hides it without resetting
stored hours or tariff periods. User entity-registry choices remain respected.

## Daily and monthly statistics

Average Power Today and Average Market Price Today are implemented and listed
in the current sensor catalog above. Monthly peak-hour consumption and time are
currently mirrored from compatible source integrations. Optional measured production/export channels on `main` use separate source
contracts; they are not inferred from signed net Current Power. Calculated
site balances and storage flows remain future work.

### Consumption-weighted average price today

This sensor has two paths:

- Without an external daily supplier-cost source, it divides locally observed
  complete-effective variable cost by the energy covered by those same prices.
  It can be available for a partial day; its denominator is not necessarily
  all Energy Today.
- With an external daily supplier-cost source, it uses Cost Today / Energy Today
  (energy converted to kWh), plus configured variable grid fee and Energy Tax.
  It requires complete daily energy coverage and a positive denominator.
  The external cost and energy must represent the same day and compatible scope.

Fixed fees are excluded. Missing or unsupported inputs make the result
unavailable. See [local estimates](../guides/costs-and-pricing.md#supplier-cost-estimates) and
[household totals](../guides/costs-and-pricing.md#household-cost-estimates).

The value is retrospective and is not a recommendation to consume electricity
now. It differs from Average Market Price Today, which would average the day's
market prices without considering when the household used electricity.

Cost Today and Energy Today must cover the same local calendar-day period. On
the first day, the result is only as complete as those source values; no
historical values are reconstructed by Electricity Pro.

Live Effective Price, Current Cost Rate, and Good Time require explicit pricing
metadata. Electricity Pro adds configured supplier markup, variable grid fee,
and Energy Tax only when those components are not already declared as part of
the selected source price. A configured supplier markup also enriches
market-only forecast scheduling prices. An entry with a configured price source
cannot load until its source type, included components, and VAT treatment are
confirmed in integration options.

### Monthly peak-hour consumption

This sensor is relevant for demand-based grid tariffs.

The current implementation mirrors a configured provider sensor; it does not
calculate a demand tariff or billing peak from interval history.

The sensor should represent:

> The largest energy consumption recorded during a single hourly interval in
> the current billing month.

It should not be mislabeled as instantaneous power.

### Energy this month

This sensor accumulates changes from the configured cumulative energy source,
persists its state across Home Assistant restarts, and resets at the start of
the local calendar month. Values are normalized to kWh.

The first reading establishes the baseline. The first month may therefore be
partial when Electricity Pro is installed or the energy source is configured
after the month has started. Later months are not automatically guaranteed
complete: rejected readings, gaps or resets can affect coverage. Inspect
period attributes and the [monthly recovery guide](../guides/monthly-energy-recovery.md).

### Cost this month

Without an external daily cost source, this sensor estimates supplier costs from
observed energy deltas and VAT-inclusive supplier prices. It starts with observed
consumption only and reports partial coverage. See
[local cost estimates](../guides/costs-and-pricing.md#supplier-cost-estimates) for daily totals, matching-coverage
effective average prices, and limits on gaps and sparse readings.

With an external daily cost source, the behavior below is unchanged.

This sensor accumulates changes from the configured Cost Today source,
persists its state across Home Assistant restarts, and handles the source's
daily reset. It resets at the start of the local calendar month and preserves
the source currency.

On first setup, the current Cost Today value seeds the monthly total so Cost
This Month includes the whole current day. The first month may still be partial
because costs from earlier days are unavailable. Completeness depends on source
continuity and coverage, not simply reaching the next month.

A future provider-independent implementation may calculate billing peaks from
historical interval data and configurable tariff rules.

## Monthly variable cost history

| Entity key | Display name | Type | Unit | Device class / state class |
| --- | --- | --- | --- | --- |
| `monthly_variable_cost_history` | Monthly variable cost history / Historik för rörlig månadskostnad | Archive-backed variable cost | Selected currency | Monetary / None |

This entity is created when both an import-energy entity and a live-price entity
are configured. It does not require Recorder. Configuration controls creation;
valid observed energy and component pricing control whether archive amounts
exist. Before any eligible archive row exists, there is no numeric state.

The state is the signed total of the **latest archived month** in the selected
currency, with suggested display precision of two decimals. It is not a running
sum of the chart, a full bill or necessarily the current month's cost: after a
month boundary it can still show the preceding month until a new row is booked.
Currency follows the current household-cost currency when known, otherwise the
latest archive row's currency; rows in other currencies are excluded rather than
combined. Fixed fees and export compensation are not part of this archive.

### History and coverage

The `months` attribute provides twelve local calendar positions, oldest first,
ending with the current month. Each row has `month` (`YYYY-MM`), `coverage`,
`priced_kwh`, `total` and `components`. Known values use Decimal strings;
known zero and negative amounts remain known values rather than missing data.
Known rows also have `display`, containing cent-rounded total/component lines
and a signed `rounding_adjustment` when needed to reconcile displayed amounts.

- `ongoing`: the current month has a recorded row; this does not promise complete
  coverage so far.
- `complete`: a closed month has continuous observed pricing from its first
  local midnight to the next month's first midnight.
- `partial`: a closed recorded month starts late, ends early or has an internal
  gap. Its amount covers only the recorded portions.
- `missing`: no archived row in the selected currency. Energy/total are `null`
  and components are empty; the chart leaves a gap instead of drawing zero.

History starts with eligible priced slices booked after archive collection
begins. It does not backfill Recorder data, older unsplit balances or periods
without observed component pricing. A late reading spanning local midnight can
book slices in both months under their cost-month keys. The bounded archive is
persisted in the `monthly_variable_cost_archive` statistics checkpoint section
and restored on restart; missing or invalid months remain gaps rather than
invented complete totals.

### Publication and Recorder

The chart entity reads the live archive and refreshes **once per minute** rather
than publishing each meter event. Its `months` attribute is explicitly excluded
from Recorder through `_unrecorded_attributes`; ordinary state history can still
be recorded. With **no state class**, this entity is not a long-term-statistics
source. Its chart data comes from the saved archive, separately from the
checkpoint-acknowledged variable-cost component sensors used for Recorder.
See [monthly chart data](../guides/costs-and-pricing.md#monthly-chart-data) and
[component history](../guides/recorder.md#variable-cost-component-history).

## Current insights

### Average Power Today

`average_power_today` is the duration-weighted mean of Current Power during the
observed portion of the current local day. It does not average irregular sensor
updates as if they were equally spaced, and it does not require price, forecast,
or Energy Today data.

The sensor becomes available when Electricity Pro has valid Current Power for
at least 90% of elapsed real time since local midnight and no uncovered gap
exceeds one hour. It resets to unavailable at midnight until a valid interval
has accumulated. Its attributes show the local date, coverage percentage,
covered minutes, and the method `duration_weighted_mean`.

### Estimated Base Load

`estimated_base_load` estimates the home's recent continuous background demand
from Current Power only. It does not require a price provider, Nord Pool, or
Home Assistant Recorder.

Electricity Pro calculates each completed local day's duration-weighted 10th
percentile from 15-minute mean-power buckets. The published value is the median
of at least five eligible days in the latest seven-day window. A day is eligible
when Current Power covered at least 90% of its actual duration, no uncovered gap
exceeded one hour, and no negative power was observed.

The sensor therefore remains unavailable for at least five completed days after
installation. Its attributes show the rolling window, eligible and required day
counts, daily estimates, and the fixed method `median_of_daily_p10`. It describes
observed whole-home demand and does not identify appliances or judge whether the
result is good or bad.

### Consumption Timing Score Yesterday

`consumption_timing_score_yesterday` is a retrospective score from 0 through
100. A high score means more of yesterday's electricity was consumed during
that day's relatively inexpensive Effective Price periods. It is not a
forecast and does not measure total energy efficiency.

The sensor becomes available after a completed local day only when Electricity
Pro observed at least 90% of the day, no data gap exceeded one hour, energy was
consumed, and prices varied enough for timing to be meaningful. Its attributes
include the date, coverage, energy, achieved and time-weighted prices, price
variation, and a plain-language rating. When a completed day fails these
quality rules, the entity is unavailable; Home Assistant does not expose
custom attributes while an entity is unavailable.

### Good time to use electricity

The optional `good_time_to_use_electricity` binary sensor supports two methods:

- **Fixed** preserves the original rule. It is on when Effective Price is at or
  below the configured threshold and off above it.
- **Adaptive** compares the current complete Effective Price with comparable
  historical prices from the same local hour. It first prefers the same
  weekday/weekend class and uses a recency-weighted target percentile. The
  default target is the cheapest 25 percent.

Adaptive history is maintained by Electricity Pro as compact hourly summaries;
it does not depend on Recorder. Only prices with compatible currency,
components, VAT treatment, completeness, and tariff configuration are mixed.
Changing price or tariff configuration restarts the comparable history.

While adaptive history is warming up, the configured fixed threshold is used
as an explicitly reported fallback. Without a fallback, the state is unknown
until sufficient comparable history exists. An optional absolute ceiling can
prevent a relatively favourable but objectively high price from being called
good.

Attributes explain the selected method, reason, thresholds, percentile,
historical cohort and sample counts. Adaptive describes a price as relatively
favourable; it is not financial advice or a recommendation to consume energy.

When a complete forecast has the same currency, components, VAT treatment, and
tariff definition, Adaptive also checks the next six hours. A future interval
suppresses a good-now result only when it qualifies for its own local-hour
cohort and is lower by at least 10 percent of the compatible history's
90th-to-10th-percentile range. A flat historical range, missing forecast, or
the currently supported partial Nord Pool market forecast never suppresses the
result. Attributes expose the comparison status and any materially better
interval.

## Not implemented / future work

Power factor, phase imbalance, full-month demand-charge forecasts, budget forecasts,
whole-day consumption prediction and automatic device control are not current
entities. Neither are calculated household balances, self-consumption or
self-sufficiency ratios, supplier/market-based export compensation and battery
charge/discharge scheduling. Fixed-rate partial export compensation estimates
are described above.

Daily/monthly measurements and partial accumulated cost estimates must not be
confused with predictions of the rest of the day or a complete future bill.
See the authoritative [roadmap](../../ROADMAP.md) and
[energy-flow design](../adr/0013-production-and-bidirectional-energy-flows.md).
