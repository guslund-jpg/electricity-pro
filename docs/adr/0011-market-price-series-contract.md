# ADR-0011: Provider-Independent Market Price Series

## Status

**Accepted — 29 November 2026.**

The maintainer explicitly approved recording this decision as Accepted after
comparison with implementation `09730c6`. Current Market Price, the response-only
action, Recorder-excluded dashboard payload and complete-day market average are
implemented. Presentation limits and the separate Effective Price forecast scope
are recorded below. Acceptance records the design decision; release approval and
runtime/hardware validation remain separate.

The 28 November 2026 review (#451) retained Proposed because the reviewed
[PR #218](https://github.com/guslund-jpg/electricity-pro/pull/218),
[PR #295](https://github.com/guslund-jpg/electricity-pro/pull/295) and
[issue #217](https://github.com/guslund-jpg/electricity-pro/issues/217) did not
record explicit acceptance. Today's decision supersedes that status review;
it does not backdate approval to those earlier changes.

The context describes the original problem. See the
[sensor catalogue](../reference/sensors.md) and
[forecast retrieval policy](../reference/forecast-retrieval.md) for current use.

## Context

Electricity Pro already normalizes native Nord Pool day-ahead data into ordered
`ForecastInterval` values. The coordinator uses those intervals for cheapest
windows and price direction, but Home Assistant exposes neither the market
price covering the current instant nor the underlying interval series.

Users therefore cannot compare Market Price, Supplier Price, and Effective
Price through stable Electricity Pro entities. The enhanced dashboard also
cannot show the available future price horizon without referring directly to a
provider-specific entity or duplicating source-normalization rules in YAML.

The public contract must preserve three different meanings:

- **Market Price** is unadjusted exchange energy for one delivery interval;
- **Supplier Price** is the configured contracted variable price; and
- **Effective Price** is the live price after applicable configured variable
  components.

A market forecast with partial component scope must not be labelled forecast
Effective Price merely because Electricity Pro can add some known charges.

Home Assistant's sensor guidance recommends separate entities instead of large,
frequently changing attributes because Recorder can otherwise grow quickly.
Its action-response guidance identifies a JSON-serializable object stream as a
good use of response data. The dashboard currently uses ApexCharts Card, which
generates forecast series from an entity attribute rather than an action
response. The contract therefore needs an authoritative automation interface
and a bounded presentation bridge.

## Decision

### Reuse the normalized interval model

`ForecastInterval` remains the provider-independent internal price-series
model. A source adapter must provide:

- timezone-aware `start` and `end` boundaries;
- finite signed `market_price` in currency per kWh;
- non-empty `currency` and price `area`;
- optional timezone-aware `published_at`; and
- explicit pricing metadata.

Negative market prices are valid. Interval duration comes from the boundaries
and is never assumed to be one hour. Source adapters perform provider-specific
unit conversion before returning intervals.

All intervals in one published series must share currency, area, component
scope, VAT treatment, and completeness. They are ordered by start time and
deduplicated by the tuple `(start, end, currency, area)`. Conflicting duplicate
values, overlaps, invalid boundaries, or mixed metadata make the affected
series invalid rather than silently selecting one value. A rejected cache refresh
preserves an already validated cached series; otherwise invalid aggregate data
is not published. Retention does not extend an interval's validity as a current
price beyond its own boundaries.

### Current Market Price sensor

The implemented sensor has:

- name **Current Market Price**;
- entity key `current_market_price`;
- state equal to the market price for the unique interval where
  `start <= now < end`;
- unit `<currency>/kWh`;
- suggested display precision of two decimals; and
- Measurement state class.

The sensor is available only when exactly one valid interval covers the current
instant. It becomes unavailable for a missing interval, an overlap, stale data,
mixed series metadata, or an unconfigured market-price source. The source area,
interval boundaries, publication timestamp, price components, VAT treatment,
and completeness are transparent metadata.

This entity is separate from the existing Current Price sensor. Current Price
continues to mean the configured live price source and may be a supplier,
market, or externally complete price. Existing entity IDs and semantics remain
unchanged.

### Authoritative forecast response action

`electricity_pro.get_market_price_forecast` is a response-only Home
Assistant action. It targets one Electricity Pro config entry and returns a
JSON-serializable ordered interval list. Each item contains:

- `start` and `end` as ISO 8601 timestamps with explicit offsets;
- `price` as a finite number in currency per kWh; and
- shared series metadata supplied once at response level: currency, area,
  component scope, VAT treatment, completeness, and publication timestamp.

The response includes the complete bounded series held by the coordinator,
including the current market delivery date and tomorrow when published. Earlier
market dates remain while they contribute to the HA local day. It does not
promise exactly 24 future hours. Before tomorrow is available, the horizon may
end at market midnight; afterwards it may extend beyond 24 hours. An empty series
raises a Home Assistant validation error rather than returning a numeric default.

The action is the authoritative bulk-data interface for automations and future
frontends. It is registered at integration setup and requires an explicit
config-entry target so multiple Electricity Pro installations remain
unambiguous.

### Bounded dashboard bridge

Current Market Price exposes a `forecast` attribute containing the same ordered,
compact interval items. This attribute is a presentation bridge with strict
limits:

- the bounded retained market delivery dates: current, next when available,
  and earlier dates still needed for the HA local day;
- no provider-specific fields;
- no derived supplier or Effective Price values;
- deterministic ordering and serialization; and
- exclusion from Recorder through the entity's unrecorded-attribute contract.

The sensor state and ordinary metadata remain recordable. Excluding only the
forecast payload prevents every interval-sized update from inflating Recorder
while keeping ApexCharts Card able to generate the forward-looking graph.

The bridge is not a replacement for the response action and must not grow into
an unbounded history API.

### Forecast graph behavior

Enhanced and Enhanced Clean consume the normalized `forecast` items in their
Prices view. The presentation design requires that the forecast:

- shows the complete available horizon;
- includes a visible **Now** marker;
- distinguishes today and tomorrow through axis labels or annotations;
- uses local currency per kWh and supports negative prices;
- does not interpolate across missing intervals;
- remains readable on mobile; and
- describes the series as Market Price, not Effective Price.

The live price chart includes Current Market Price as a neutral third
line alongside blue Supplier Price and green Effective Price. Documentation
must state that the lines can have different component and VAT scopes.

The acceptance review (`09730c6`) identified missing gap markers and a fixed
50-hour window. The subsequent presentation follow-up uses explicit null breaks
at missing intervals and the end of the series, retaining each known price up
to its end-exclusive boundary. Both languages of Enhanced Clean
now use a fixed **60-hour** window from the HA local day, scoped to Sweden and
Finland under the current retrieval policy. Dynamic fitting of longer source
horizons remains future work. Automated/presentation checks do not establish
new live HA verification. Enhanced Clean is the maintained dashboard in both
languages; forecasts retain HA-local times.

### Refresh and time behavior

The existing coordinator lifecycle remains responsible for retrieval. It loads
the current delivery date on startup, retries tomorrow after the source's normal
publication period, and refreshes on the existing forecast timer. The current
[retrieval policy](../reference/forecast-retrieval.md) uses CET/CEST market dates and retains
earlier delivery dates while their intervals contribute to the HA local day.

The active interval is selected using absolute timezone-aware instants. Local
dates determine daily-statistic coverage; market dates determine API requests.
A daylight-saving day may contain
23 or 25 hourly intervals, or the corresponding number of sub-hourly intervals;
no fixed interval count is required.

Entity updates occur when the active interval, series content, availability, or
metadata changes. A timer tick with identical content must not manufacture a
new semantic forecast revision.

### Average Market Price Today

The same normalized intervals support the implemented #57 Average Market Price
Today sensor: the duration-weighted mean across the complete HA local calendar
day, unavailable for incomplete coverage. It is a retrospective market-price
statistic, separate from consumption-weighted prices and scheduling advice.

### Forecast Effective Price

A separately published Effective Price forecast series remains outside this
market-series contract. Existing scheduling insights already apply configured
supplier markup, energy tax, VAT and interval-specific grid tariffs, including
their season, weekday and Workday rules. Absolute-threshold and adaptive advice
require complete, comparable live/forecast scopes; partial scheduling prices
retain their limited meaning. These derived values do not replace the raw
market-price action response or dashboard payload.

A future public Effective Price series must declare complete component and VAT
coverage with live-equivalent semantics. The schema must permit a separately
named series without reinterpreting Market Price or treating one constant
addition as a general projection.

## Testing strategy

Pure tests cover current-interval selection, gaps, overlaps, conflicting
duplicates, negative prices, mixed metadata, ordering, and 23-hour and 25-hour
local days.

Coordinator tests cover startup, day-ahead publication, retries, unchanged
refreshes, date retention, and active-interval transitions. Entity tests cover
identity, unit, state, metadata, availability, and Recorder exclusion of the
forecast payload. Action tests cover explicit config-entry targeting,
JSON-serializable responses, multiple entries, and unloaded entries.

Dashboard tests check example structure and native table rendering. Explicit
gap breaks, horizon limits and mobile rendering need their own presentation
checks; the implementation review above does not claim those requirements passed.

## Consequences

### Positive

- Market Price gains stable provider-independent semantics.
- Automations receive a structured series without parsing provider entities.
- The dashboard can show the actual available horizon, not a guessed 24 hours.
- Recorder does not persist a repeated bulk forecast payload.
- Existing normalized intervals and refresh behavior are reused.
- #57 and future price sources can build on the same contract.

### Trade-offs

- The first source adapter remains native Nord Pool even though the public
  contract is provider-independent.
- The dashboard bridge duplicates the action response in Home Assistant state
  memory, although it is bounded and excluded from Recorder.
- Market, supplier, and Effective Price lines may not be directly comparable
  when their VAT or component scopes differ.
- A separate public Effective Price forecast remains deferred; existing
  scheduling projections retain their completeness/comparability guards.

## References

- [Home Assistant sensor entity guidance](https://developers.home-assistant.io/docs/core/entity/sensor/)
- [Home Assistant action response guidance](https://developers.home-assistant.io/docs/dev_101_services/#response-data)
- [ADR-0005: Pricing Sources and Tariff Strategies](0005-pricing-and-tariff-strategies.md)
- [Issue #217](https://github.com/guslund-jpg/electricity-pro/issues/217)
- [Issue #57](https://github.com/guslund-jpg/electricity-pro/issues/57)
