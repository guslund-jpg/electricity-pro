# Roadmap

This document owns upcoming release direction, not release history.
See the [changelog](CHANGELOG.md) for delivered changes and the
[product vision](docs/development/vision.md) and
[design principles](docs/development/design-principles.md) for project boundaries.

The [latest published release](https://github.com/guslund-jpg/electricity-pro/releases/latest)
identifies the stable version. Work on `main` is not
automatically released or hardware-validated. Release scope and priorities may
change as testing and source availability improve.

## After v1.8.0 — Recorder publication

[PR #524](https://github.com/guslund-jpg/electricity-pro/pull/524) is merged on
`main` and live-verified on Core 2026.11.3; #523 is closed. The five totals
produced 2,830 rows before and 50 after in equal ten-minute windows, with source
activity differences and evidence limits recorded in the
[verification note](docs/validation/recorder-publication.md). Settings, dashboards
and checked history were preserved. Carry the minute-publication contract and
its consumer delay into the next release; this development build is not a new
published release. Physical disk I/O and UI-latency improvements are unmeasured.

<!-- markdownlint-disable-next-line MD033 -->
<a name="v180--beta-testing"></a>

## v1.8.0 — Stable release scope

Stable **v1.8.0** retains the runtime and all six dashboard files of published
[v1.8.0b5](https://github.com/guslund-jpg/electricity-pro/releases/tag/v1.8.0b5)
(`ecd1ef5`), with a manifest-only version change. The stable publication is
explicitly approved after final package checks and green release CI. The
[latest release](https://github.com/guslund-jpg/electricity-pro/releases/latest)
and [v1.8.0 tag](https://github.com/guslund-jpg/electricity-pro/releases/tag/v1.8.0)
identify the published artifact; source preparation alone is not publication.

The final b5 package passed installation, configuration checks and live
rounding verification on **Core 2026.11.3 at 13:37 CET on 1 December**. All 59
integration hashes matched the published package. Four monthly updates
reconciled, including the case missed by the old Decimal guard. Original b5
upgrade/reload/restart and earlier dashboard checks retain their own scopes.
Daily/monthly Recorder boundaries use accepted automated evidence.
[Stable outcomes and limits](docs/validation/v1.8.md#stable-v180--1-december-2026)

Retain HA minimum **2026.9.0**, Python 3.14 and the current Core/harness/PyYAML
baselines, with the newer-Core full-suite gap explicit. Real export, solar,
battery and invoice evidence stays open and experimental in #241/#335. Existing
incorrect Recorder history is not repaired. #312, #165 demand-charge work and
PR #487 remains deferred; #476–#478 are after-stable backlog work.

The remaining release execution is package/CI verification, squash merge,
publication as latest stable and closure of #443. The maintainer has authorized
these steps. No HA installation, settings or dashboard change is part of this
release preparation.

**v1.8.0b4**, prepared from `c49d7cd`, combines
the retained Next inexpensive window activation choices (#472), removal of
unused internal wrappers/aliases (#480), the shared current Effective Price
result (#481), and forecast gaps/60-hour windows in Swedish/English Enhanced
and Enhanced Clean (#483). ADR-0011 is Accepted through #482. All eleven
original review issues and the three bounded b3 follow-ups are closed in
[#443](https://github.com/guslund-jpg/electricity-pro/issues/443), which remains
open for release verification.

The b4 preparation changed only the manifest version and release documentation;
its runtime files and all six packaged dashboard YAML examples match `c49d7cd`.
The four Enhanced/Clean examples require a separate YAML update to receive #483;
Standard is unchanged from b3. See the
[b4 candidate evidence and pending checks](docs/validation/v1.8.md#v180b4-candidate--29-november-2026).
Before-data and fresh off-instance recovery copies are saved. The approved
candidate `5aeebd8` passed configuration, upgrade, reload and restart checks on
Core **2026.11.3**. The separately updated four Enhanced/Clean examples passed
agent rendering, local-time, Now-marker and natural source-refresh checks.
Standard and settings are retained. PR #484 is squash-merged; publication followed
six green checks on `119ecc8`. The planned
**30 November–1 December** live month boundary now has read-only before/after
evidence on b4. It exposed Recorder period-reset and late closing-booking
issues. The reset metadata and dated closing-booking fixes have local
Recorder coverage, accepted as month-boundary evidence on 1 December. A later
candidate's recorded lifecycle evidence and final-package limits are linked above. Existing incorrect
statistics will not be repaired.
[Findings and scope](docs/validation/v1.8.md#recorder-month-boundary-findings--1-december-2026)

[PR #488](https://github.com/guslund-jpg/electricity-pro/pull/488), merged as
`112a86e`, fixes monthly stacked-column heights while retaining the filtered
legend in Swedish/English Enhanced and Enhanced Clean. All four passed scoped
agent checks with live November values on **30 November / Core 2026.11.3**:
the components stack correctly, tooltip amounts reconcile with the Enhanced
table, and the two combined-price entries remain hidden without data.
That dashboard-only verification retained the **v1.8.0b4 integration**
with separately updated YAML; the fix is not in the published b4 examples. Existing dashboards
need updated YAML with local customizations retained. Integration code/settings
and Standard are unchanged. Keep #165 open with demand-charge work paused;
the later month-boundary findings and automated-evidence decision are linked
above.
[Live and local verification record](docs/validation/v1.8.md#monthly-chart-stacking-and-legend--30-november-2026)

[PR #486](https://github.com/guslund-jpg/electricity-pro/pull/486), merged as
`495b5a8` after six refreshed green checks, updates only the CI Markdown lint
action. [PR #487](https://github.com/guslund-jpg/electricity-pro/pull/487) remains
open: PyYAML >=6.0.4 conflicts with the pinned development Core **2026.10.4**
requirement for **PyYAML==6.0.3**. Retain the compatible dependency range and
current test-environment pins; revisit #487 with the planned harness/Core review.
Integration files and HA minimum **2026.9.0** are unchanged.
[Dependency decisions and evidence](docs/validation/v1.8.md#dependabot-review--30-november-2026)

The [b3 upgrade/reload/restart and scoped visual checks](docs/validation/v1.8.md#v180b3-candidate--29-november-2026)
retain their original build and coverage. They do not verify b4. Unvisited
frontend branches, real export/hardware evidence and the newer-stable-Core
full-suite gap remain open.

The beta series includes the following stable-release scope:

- Completed #288 source/result separation, monthly cost components,
  Recorder statistics, the monthly archive and Enhanced chart from #165.
- Standard/Enhanced dashboards in both languages, fixed gauge scales, rounding
  notes, itemized VAT and the refined monthly chart legend. The four-view
  follow-up separates price planning from energy/cost history; published
  v1.8.0b1 retains its earlier three-view YAML.
- Optional fixed export pricing, saved interval booking and separate
  daily/monthly compensation estimates from #241. Keep them experimental and
  retain real-export and settlement validation as open follow-up in #335/#241.
- The Nord Pool startup/late-forecast recovery fix from #429.
- Keep #312 parked in the backlog. Demand-charge invoices, hourly-import source
  collection and tariff estimates from #414–#416 were reverted by #417; they
  remain outside v1.8.0. Battery control and site-balance analytics are deferred.

Known-zero export compensation cards and More info/history were manually checked
for day and month in all four dashboard variants on Core **2026.11.2**. Earlier
runtime/lifecycle and Recorder evidence is recorded separately. The exact
versioned **v1.8.0b1** package passed its approved upgrade/reload/restart smoke test on
Core **2026.11.2**, preserving configured identities, settings and checked
history. The b2 release changes only the integration's manifest version and
does not install, reload or restart HA. A new b2 lifecycle smoke test remains
unperformed; earlier b1 results are retained as historical evidence.
[Beta validation record](docs/validation/v1.8.md)

A direct **Marketplace upgrade from published v1.7.2 to v1.8.0b1** was reported
successful on a separate **Core 2026.11.2** system. The maintainer saw correct
settings, entities and history, with no new Electricity Pro warnings. This is
inspection-level evidence; detailed before/after comparisons were not supplied.
[Upgrade report](docs/validation/v1.8.md#marketplace-upgrade-report--21-november-2026)

The Enhanced power-chart fix in
[PR #434](https://github.com/guslund-jpg/electricity-pro/pull/434) was
live-verified in Swedish and English on **27 November 2026 / Core 2026.11.2**:
the 24-hour averaging labels and both charts' current-power headers were correct.
This dashboard revision follows v1.8.0b1 and needs updated YAML in existing
dashboards. [Verification record](docs/validation/v1.8.md#enhanced-power-chart-verification--27-november-2026)

The approved Swedish Enhanced preview became the four-view layout in
[PR #436](https://github.com/guslund-jpg/electricity-pro/pull/436). All four
Swedish/English Standard and Enhanced test dashboards received the new grouping
on **27 November 2026 / Core 2026.11.2**. Saved-configuration readback and live
template rendering passed, preserving existing metric/graph cards and sensor
references.

[PR #437](https://github.com/guslund-jpg/electricity-pro/pull/437) clarified the
monthly spot-cost rows and explains their separate VAT coverage. On **28 November
2026**, the maintainer confirmed the new names and explanation with live values
in all four dashboard variants. Integration code and settings stayed unchanged;
Electricity Pro remained **1.8.0b1**. These revisions follow the first published beta
and need updated YAML in existing dashboards.
[Rollout and verification record](docs/validation/v1.8.md#four-view-dashboards-and-spot-costs--28-november-2026)

[PR #439](https://github.com/guslund-jpg/electricity-pro/pull/439), squash-merged
as `60acee3`, adopts the reviewed Swedish Enhanced alternative in both languages
and variants. Overview focuses on live readings, usage advice and cheapest
1/2/3-hour windows; Prices retains those windows. Energy and costs collects
daily/monthly statistics, and the optional monthly peak-hour heading follows
its available values. Standard adds six-hour power history alongside its
24-hour graph and a collapsible native spot-price forecast table using HA's
local time zone, without Mushroom or ApexCharts dependencies.

On **28 November 2026 / Core 2026.11.2**, agent browser checks covered all four
layouts and both Standard forecast tables, including expansion, local-time
formatting and the native power graphs. Recovery copies, separate-session
readbacks and live template rendering passed. Maintainer visual layout approval
covers the Swedish Enhanced alternative; the other checks retain their agent
or automated provenance. Electricity Pro remained **1.8.0b1**, with integration
code/settings unchanged and no restart. Existing dashboards need updated YAML;
the published b1 YAML is unchanged. The planned **30 November–1 December**
live month rollover remains outstanding.
[Scope and verification record](docs/validation/v1.8.md#dashboard-layout-and-native-standard-forecast--28-november-2026)

**v1.8.0b2** also includes optional **Enhanced Clean** examples in Swedish
and English, preserving Enhanced's data/visibility while reducing explanatory
text and grouping day/month value cards. Both Enhanced variants use Mushroom
and ApexCharts; Standard and the existing Enhanced remain available. The Swedish
Clean layout was reviewed on the test instance; English Clean now has the
29 November agent browser checks on the b3 candidate, distinct from the Swedish
maintainer layout approval. Additional live cases remain follow-ups. Choose and
copy its
YAML through the [dashboard guide](examples/dashboards/README.md#enhanced-clean-dashboard).

Stable **v1.8.0** decisions:

- Code-review follow-ups and blocking b4/b5 defects are resolved; use the tested
  b5 runtime for stable, with the final version-only package checked separately.
- Retain each build's actual observations and accepted automated Recorder
  evidence. Hardware/settlement deferrals remain experimental and open.
- Final stable publication and closure of #443 are authorized, conditional on
  successful package and release checks. #312 and demand-charge work stay paused.

See the [stable release evidence](docs/validation/v1.8.md#stable-v180--1-december-2026)
and [completed release decisions](docs/validation/v1.8.md#before-stable-v180).

## After v1.7.0 — Maintenance direction

The validation/type-checking improvements and Enhanced forecast chart fix shipped
in v1.7.0, with Home Assistant Core 2026.9.0 as the minimum. Review the minimum
and test baselines at each release; do not raise them automatically.

The [v1.7.1 patch](docs/releases/1.7.1.md) preserves the selected Nord Pool
area and improves statistics checkpoints and coverage storage. The consolidation
also included the following work.

- Reviewed the current Core baseline and ran the full test suite on the minimum
  supported version.
- Shared Nord Pool area-resolution logic across standard/Tibber setup and options
  as one behaviour-preserving increment of #288.
- Recorded targeted catalogue-install, HACS-upgrade, Tibber options and
  forecast-chart refresh checks in #118, #335 and #224.

The [targeted validation record](docs/validation/post-v1.7.md) covers the
development build. The [v1.7.1 notes](docs/releases/1.7.1.md) record the
versioned package's Home Assistant smoke test.
The scope does not include flexible-load recommendations, battery
control, new accounting or completion of every architecture follow-up.

## v1.7.2 — Configuration and Swedish-language maintenance

The **1.7.2** maintenance scope groups existing configuration into shared
Custom/Tibber sections and a read-only overview, adds reviewed Swedish
entity/configuration text and
Standard/Enhanced dashboard examples, and uses Spot price consistently in the
English examples. Existing algorithms, accounting and persisted data contracts
remain unchanged. See the [release notes](docs/releases/1.7.2.md).

The configuration work in #373 and entity translation work in #289 are complete.
Real solar and battery hardware evidence is tracked in #335. The Core minimum
remains 2026.9.0 after review.
Versioned-package verification and publication approval are tracked in the
release-preparation PR; the published-release link above distinguishes source
changes from an actual release.

Post-v1.7.2 source maintenance completed the
[ADR-0014 source/result separation](docs/adr/0014-source-readings-and-integration-results.md)
and the follow-up refactors in #395–#399. Providers return normalized inputs,
and the coordinator publishes one grouped input/context/result snapshot for
entities. [Issue #288](https://github.com/guslund-jpg/electricity-pro/issues/288)
is closed. On the configured Core 2026.11.0 instance, the earlier `31d7fa6` run
passed overnight rollover and tariff checks. The combined `c3982e5` run verified
entity, history and forecast continuity across upgrade, reload and restart.
The maintainer skipped separate checks of live Nord Pool publication and
retries, overnight rollover on the combined build, and Adaptive Good Time.
[Manual verification record](docs/validation/adr-0014.md)

Live checks of the dashboard changes on `main` used Home Assistant Core
2026.11.0. The Swedish Enhanced preview confirmed the new tab layout and card
order in Electrical Details. The monthly variable cost legend showed only
components with recorded amounts in both Swedish and English Enhanced.
[Layout verification (#419)](https://github.com/guslund-jpg/electricity-pro/issues/419)
and [legend verification (#165)](https://github.com/guslund-jpg/electricity-pro/issues/165).

To apply these changes to an existing dashboard created from an example, copy
the updated YAML for its language and variant into the dashboard's raw
configuration editor. Carry over any local customizations.
[Dashboard installation guide](examples/dashboards/README.md#quick-installation)

## Energy-flow follow-up after v1.6 🔭

The [v1.6.0 release notes](docs/releases/1.6.0.md) describe the delivered
measured-channel foundation and its validation limits. Follow-up work builds on
independent AC production/export/household channels, protected partial counters
and opt-in power compatibility diagnostics.

Calculated site balances, self-consumption/self-sufficiency and supplier/market
export pricing remain future work. The v1.8.0 beta scope adds only the separate
fixed-price partial export estimates described above. Solar/battery
hardware validation is still outstanding; track release evidence in
[#335](https://github.com/guslund-jpg/electricity-pro/issues/335) and the
[validation plan](docs/validation/energy-flow-test-plan.md).

### Goal

Extend Electricity Pro from consumption-oriented net-grid analysis to explicit,
provider-independent production, import and export energy flows.

The delivered v1.6 scope is the measured-channel foundation above. Broader
energy-flow work includes separate import/export contracts, self-consumption
and self-sufficiency, explicit export-price/revenue contracts, and use of gross
household demand in suitable analytics. These are follow-up directions, not
promises for a particular release.

The v1.6 foundation must work without solar, a battery or an EV and must not
infer missing flows. Device control and vendor-specific integrations remain out
of scope.

Historical foundation issues:
[energy-flow contract #239](https://github.com/guslund-jpg/electricity-pro/issues/239)
and [measured production channels #240](https://github.com/guslund-jpg/electricity-pro/issues/240).
They do not establish delivery of the broader analytics above. Open design work
includes [export pricing and revenue #241](https://github.com/guslund-jpg/electricity-pro/issues/241).

---

## Future — Flexible-Load Recommendations 🔭

### Goal

Build advisory, explainable scheduling recommendations for flexible household
loads after price forecasts and energy-flow semantics are reliable.

Candidate capabilities:

- EV charging windows that account for required energy, departure time and
  charging-power constraints;
- heat-pump operating windows that respect comfort boundaries, minimum run
  times and user-defined constraints; and
- reusable load definitions for appliances with duration and energy needs.

Recommendations come before automatic control. Electricity Pro must degrade
safely when a device, forecast or price component is unavailable and must not
assume that a recommended device can be controlled.

Tracked work: [EV charging recommendations #242](https://github.com/guslund-jpg/electricity-pro/issues/242)
and [heat-pump recommendations #243](https://github.com/guslund-jpg/electricity-pro/issues/243).

---

## Future — Storage & Whole-Home Optimisation 🔭

### Goal

Use the production foundation and complete import/export price semantics to
plan storage and coordinate flexible household energy use.

Candidate capabilities:

- battery charge and discharge scheduling using state of charge, usable
  capacity, power limits and round-trip efficiency;
- comparison of self-consumption, export and later grid import;
- coordination with solar forecasts, EV requirements and flexible loads; and
- transparent fallback behaviour when forecasts or device data are incomplete.

Battery scheduling is deliberately later than the production foundation. A
safe schedule cannot be derived from net power and an import price alone.

Tracked work: [battery scheduling and whole-home optimisation #244](https://github.com/guslund-jpg/electricity-pro/issues/244).

---

## Longer-term possibilities

Potential later capabilities include appliance-specific models, richer solar
forecast integration, automatic control behind explicit opt-in safeguards, and
broader whole-home energy intelligence.

---

## Maintenance alongside feature work

Reliability, documentation and compatibility fixes can proceed independently
of new capabilities. [Meter-derived monthly peak-hour statistics (#312)](https://github.com/guslund-jpg/electricity-pro/issues/312)
remain a separately designed feature candidate, with no committed release date.
The maintainer parked #312 during v1.8.0 preparation; it remains open and is
excluded from the beta and stable release scope.
The [recovery policy (#313)](https://github.com/guslund-jpg/electricity-pro/issues/313)
is complete and documented in the [energy and cost recovery guide](docs/guides/monthly-energy-recovery.md);
it does not add automatic historical repair.

v1.7.0 raised the Home Assistant minimum to **2026.9.0** and removed the obsolete
schema adapter and minimum-test dependency workaround. Review the minimum at
every release without automatically increasing it.

Use the [support and release-review checklist](docs/development/contributing.md#home-assistant-support-and-release-review)
when evaluating release readiness. The completed
[v1.6 release checklist](docs/releases/1.6.0.md) and
[validation evidence](docs/validation/v1.6.md) remain historical records.
