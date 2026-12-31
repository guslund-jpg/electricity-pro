# Roadmap

**From understanding electricity use to making better energy decisions.**

Electricity Pro starts with the meter and price sources in your Home Assistant
installation. The direction is to make costs clearer, timing choices more useful,
and eventually help coordinate flexible loads and storage.

Three ideas guide that work:

- **Useful from a small setup.** A home without solar or a battery should still
  get clear live readings, cost context and practical price insights.
- **Independent inputs.** Meter, supplier, grid and market data have clear
  meanings and units, so the calculations can serve different homes.
- **Explainable decisions.** Show what the data supports, including gaps and
  partial coverage. Develop advice before adding device control.

## Planning horizons

These horizons describe the proposed sequence and readiness of the work. They
are not promised release numbers or delivery dates.

| Horizon | Main idea | What it brings |
| --- | --- | --- |
| **Next** | Strengthen the everyday experience | Clearer setup/documentation, efficient history, dependable calculations and better validation |
| **Later** | Broaden prices and planning | Richer export-price contracts, assisted tariff setup and advice for flexible loads |
| **Longer term** | Coordinate the whole home | Storage and household planning using comparable prices, measured flows and explicit constraints |
| **Paused** | Revisit only with a clearer basis | Broader demand-charge billing and meter-derived monthly peak-hour statistics |

<!-- Retain links to earlier roadmap sections without repeating release history. -->
<!-- markdownlint-disable MD033 -->
<a id="v180--beta-testing"></a>
<a id="v180--stable-release-scope"></a>
<a id="v172--configuration-and-swedish-language-maintenance"></a>
<!-- markdownlint-enable MD033 -->

## Available today

The [latest release](https://github.com/guslund-jpg/electricity-pro/releases/latest)
provides live power and price context, daily/monthly costs, Good Time advice,
cheapest-window planning, planning before a deadline and dashboard entities. **Enhanced Clean** is the
maintained dashboard in English and Swedish, requiring **Mushroom and ApexCharts
Card**. Optional measured energy flows and fixed-price export estimates are
available experimentally; real hardware and settlement evidence remains open.

[v1.10.2](docs/releases/1.10.2.md) fixes monthly totals that grew too much and freezes
with adaptive Good Time, and accepts prices with more than three decimals. A planned
load can also be divided over two cheap periods.
[Package verification](docs/validation/v1.10.2.md)

[v1.10.1](docs/releases/1.10.1.md) fixed network errors when fetching Nord Pool
prices, which could stop the integration from loading.
[Package verification](docs/validation/v1.10.1.md)

[v1.10.0](docs/releases/1.10.0.md) added planning of one flexible load before a
deadline, an optional reminder example and a clearer Enhanced Clean layout.
[Package verification](docs/validation/v1.10.0.md)

[v1.9.0](docs/releases/1.9.0.md) added opt-in hourly import, a separate demand-charge
estimate, simpler Grid navigation/source confirmations and Enhanced chart support
for ApexCharts v2/v3. Demand estimates remain outside cost totals; use only a
matching tariff model. [Package and live verification](docs/validation/v1.9.0.md)

Minute publication reduces history for five energy/cost totals while preserving
full-frequency accounting and live power/price/Good Time. Totals and their consumers can lag by
one minute. [Publication contract](docs/guides/recorder.md#total-sensor-publication)

[Get started](README.md#installation) or read the [release notes](docs/README.md#release-notes)
for the scope of a particular version.

<!-- markdownlint-disable MD033 -->
<a id="after-v180--recorder-publication"></a>
<a id="after-v170--maintenance-direction"></a>
<a id="maintenance-alongside-feature-work"></a>
<a id="energy-flow-follow-up-after-v16-"></a>
<a id="goal"></a>
<!-- markdownlint-enable MD033 -->

## Next — strengthen the everyday experience

Make the current experience easier to understand, maintain and trust:

- **Follow upgrades.** Keep settings, history and the everyday experience
  dependable as homes upgrade. Published [v1.9.0](docs/releases/1.9.0.md) passed
  live installation and restart checks, preserving settings, entity identities,
  completed hours, compared history and dashboard files. Earlier lifecycle
  evidence remains available in the versioned verification records.
  [Live verification and limits](docs/validation/v1.9.0.md#published-v190-live-verification)
- **Keep dashboard charts dependable.** Enhanced Clean in both
  languages passed live monthly stacking, legend and tooltip checks on ApexCharts
  Card 2.5.1 and after upgrading to 3.0.0. The v3 review also covered narrow views.
  The updated Energy and costs layout is live-verified in both languages on
  retained Card 3.2.0: day/month value cards, a readable cost table and separate
  demand/export sections work on desktop and in emulated mobile view.
  [Layout verification](docs/validation/dashboard-compatibility.md#energy-and-cost-layout-live-verification)
  Retain v2/v3 compatibility and repeat bounded frontend checks as dependencies
  change; physical touch-device and synthetic edge-case limits remain explicit.
  [Dashboard verification and limits](docs/validation/dashboard-compatibility.md)
- **Keep grid setup simple.** Use manual charges and a compact Grid menu.
  API setup and invoice reconciliation are parked on the reference branch;
  the remaining development-price reader is removed. The test installation's
  manual transition, reload and restart are live-verified, preserving energy
  totals, completed hours and compared Recorder history. Continue bounded manual
  workflow feedback; the earlier test-only price transition accepted a changed
  month estimate.
  [Feature scope and data preservation](docs/development/feature-scope-after-v1.8.2.md),
  [manual-transition verification and limits](docs/validation/grid-tariff-live.md#pr-578-manual-price-transition-live-verification),
  [tariff follow-up #165](https://github.com/guslund-jpg/electricity-pro/issues/165)
- **Make optional demand estimates understandable.** v1.9.0 has a
  separate monthly view in both dashboard languages, now live-verified. Continue bounded
  usability checks while broader billing stays paused.
  [Live evidence and limits](docs/validation/grid-tariff-live.md#pr-567-demand-estimate-live-verification)
- **Evidence from real homes.** Gather consented beta results for actual production,
  export and battery measurements. Existing automated and known-zero checks retain
  their limits. [Hardware validation #335](https://github.com/guslund-jpg/electricity-pro/issues/335)

The introductory documentation and bounded calculation/coordinator ownership
reviews are complete ([#478](https://github.com/guslund-jpg/electricity-pro/issues/478),
[#477](https://github.com/guslund-jpg/electricity-pro/issues/477),
[#476](https://github.com/guslund-jpg/electricity-pro/issues/476)). Forecast refresh
state stays with HA orchestration in the coordinator; no further extraction is
planned under those issues.

The first security-reporting and CI-hardening step is complete. Further
[security/dependency policy work #502](https://github.com/guslund-jpg/electricity-pro/issues/502)
remains low-priority backlog.

<!-- markdownlint-disable MD033 -->
<a id="future--flexible-load-recommendations-"></a>
<a id="goal-1"></a>
<!-- markdownlint-enable MD033 -->

## Later — broaden prices and planning

- **More useful export pricing.** Extend the current fixed-price estimate toward
  supplier-provided or market-based compensation. Clear VAT/component declarations,
  signed prices and real settlement evidence are prerequisites.
  [Export pricing #241](https://github.com/guslund-jpg/electricity-pro/issues/241)
- **Advice for flexible loads.** Move beyond generic cheapest windows toward EV
  charging deadlines and energy targets, and heat-pump comfort/run-time constraints.
  Start with explainable recommendations; device control requires a separate design.
  A first general step, planning one continuous period before a deadline, is
  available from v1.10.0 as an advice-only action. Allowing one pause between two
  cheap periods is implemented for the next release.
  [Guide](docs/guides/flexible-loads.md)
  [EV planning #242](https://github.com/guslund-jpg/electricity-pro/issues/242),
  [heat-pump planning #243](https://github.com/guslund-jpg/electricity-pro/issues/243)
- **Price forecasts from more markets.** Planning currently needs Home Assistant's
  Nord Pool integration. Investigate other market price sources without tying the
  project to one supplier or country. Low priority.
  [Other markets #604](https://github.com/guslund-jpg/electricity-pro/issues/604)

<!-- markdownlint-disable MD033 -->
<a id="future--storage--whole-home-optimisation-"></a>
<a id="goal-2"></a>
<a id="longer-term-possibilities"></a>
<!-- markdownlint-enable MD033 -->

## Longer term — coordinate the whole home

Compare using electricity now, storing it, importing later or exporting it.
Bring flexible loads and storage into one explainable plan once import/export
prices, measured flows and household requirements are reliable enough.

Battery planning needs state of charge, usable capacity, power limits, efficiency
and reserves. Production-aware planning also needs suitable production and load
forecasts. The existing measured-channel foundation does not provide that complete
balance. [Storage and whole-home planning #244](https://github.com/guslund-jpg/electricity-pro/issues/244)

## Paused — awaiting a clearer basis

- **Broader assisted tariff setup:** pause additional operators and tariff models.
  API setup and invoice reconciliation are parked; retain manual setup. Reassess
  regulatory and API readiness after Ei's report, due **12 April 2027**; that is a
  proposal deadline, not a promise of final rules or a harmonized API. Prioritize
  **Mölndal Energi Nät** if a documented tariff API becomes available and passes
  support review. No saved API-price reader or reactivation path remains on
  `main`; reintroduction starts from current code and verified requirements.
  [Ei's project and timetable](https://ei.se/om-oss/projekt/pagaende/regeringsuppdrag-om-effektavgifter),
  [tariff follow-up #165](https://github.com/guslund-jpg/electricity-pro/issues/165),
  [assisted tariffs #175](https://github.com/guslund-jpg/electricity-pro/issues/175)
- **Invoice reconciliation:** park the unreleased action and helpers on the
  reference branch. Reconsider only with a concrete need; no invoice matching is
  required to configure manual charges or use the existing demand estimate.
  [Feature scope and preserved work](docs/development/feature-scope-after-v1.8.2.md)
- **Broader demand-charge billing:** keep expansion and invoice replacement
  gated on clearer tariff rules and billing calendars. v1.9.0 has
  hourly collection and a provisional demand estimate, shown separately in
  both dashboard languages; it adds no demand amount to current cost totals. Runtime quarter
  collection/persistence also stays paused; retain existing hourly collection and
  the pure quarter-hour foundation.
  [Demand-charge follow-up #165](https://github.com/guslund-jpg/electricity-pro/issues/165)
- **Meter-derived monthly peak hours:** wait for a concrete use case and a practical
  measured-hour source. This remains separate from instantaneous peak power and
  tariff billing. [Peak-hour statistics #312](https://github.com/guslund-jpg/electricity-pro/issues/312)

## Follow the work

Ideas move through a scoped design, a small implementation and verification before
release. The [open issues](https://github.com/guslund-jpg/electricity-pro/issues)
hold detailed proposals. The [changelog](CHANGELOG.md) records delivered changes;
[validation records](docs/README.md#validation-and-releases) retain actual test
outcomes, and the [design principles](docs/development/design-principles.md)
explain the project's boundaries.
