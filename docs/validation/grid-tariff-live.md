# Unreleased grid-tariff live verification

**Scope update, 19 December 2026:** API setup, saved API-price readers and invoice
reconciliation are parked before release. The approved one-time manual transition
is live-verified below, accepting a changed test-month estimate while retaining
energy, hour blocks and compared Recorder history. Earlier API records retain
their original builds, selections, outcomes and limitations; their former next
steps are superseded by the current manual-setup scope.
See the [feature scope decision](../development/feature-scope-after-v1.8.2.md).

**Live runs: 5, 7 and 19 December 2026, Europe/Stockholm (CET). Updated 19 December.**
These are merged development changes after published v1.8.2, not a new release.
The manifest still says **1.8.2**. The #578 run used **HA Core 2026.12.2**;
the earlier 5/7 December runs used **2026.11.3**. The #567 run separately updated
all six then-distributed dashboards; #578 retained their configurations. **Beta remains on hold.**
Earlier runs below retain their own scope and final-state records.

| Installed source | Date | Scope and evidence window (CET) |
| --- | --- | --- |
| `a2bb6a5` | 5 December | #550–#554: before reading, recovery copies, installation, base-price activation/manual return, reload/restart and hour closure; 07:12–08:00 |
| `b65bd12` | 5 December | #555: fresh scoped recovery copy, installation/Core restart and English/Swedish dialog review without saving prices or settings; 08:32–08:39 |
| `f208e79` | 5 December | #561: shared tariff selection, refresh/manual return, reload/restart and preservation; 19:56–20:18 |
| `ff3e865` | 5 December | #563: fresh scoped recovery copies, installation/Core restart, direct manual editing, draft/cancel, save-only switching and restoration; 21:21–21:30 |
| `e952c25` | 7 December | #567: recovery copies, installation, all six then-distributed dashboards, reload/restart, demand estimate, Recorder and real hour closure; 07:26–08:01 |
| `dbebbdf` | 19 December | #578: scoped recovery, manual-price transition, installation, Core stop/start, integration reload and preservation; 17:16–17:19 |

## PR #578: manual-price transition live verification

Installed merged [PR #578](https://github.com/guslund-jpg/electricity-pro/pull/578)
from `dbebbdf`, removing the remaining saved API-price runtime. Scoped recovery
copies covered Electricity Pro code, the selected entry/entity metadata and its
own stores. No Recorder database was exported. All **78 installed files** matched
the merged package: nine replaced files and three removed API-price modules.

| Check | Observed result for #578 |
| --- | --- |
| Manual charges | Constant transfer **0.23 SEK/kWh**, tax **0.45 SEK/kWh** and fixed **205 SEK/month**, including VAT; the former 2460/year fee becomes 2460/12. Saved API-price metadata was removed and the ledger's configuration scope updated without clearing booked amounts. A changed current-month fixed-fee estimate was explicitly accepted |
| Startup and reload | Core configuration checks passed before installation, after installation and at final check. Core stop/start and integration reload passed; all **48 previously available entities** recovered |
| Settings dialogs | Real HA options-flow requests verified editable manual fields, correct summary amounts, a successful unchanged Save and Back/Cancel without saving. English/Swedish labels were checked; **no browser visual review** was performed |
| Energy and hours | Energy totals advanced without reset; all **351 completed hour blocks**, source/epoch, closed-month archives, Recorder period baseline and retained store formats were preserved |
| Entities and frontend | All **54 entity identities/user choices**, dashboard/YAML and frontend hashes were retained. HA filled three previously empty registry-unit fields during reload (kWh or SEK/kWh), with normal modified timestamps; other registry fields were unchanged |
| Prices and health | **192 forecast intervals** remained available. Demand tariff/source settings and its separate estimate were retained. No unexpected Electricity Pro errors/warnings appeared beyond the usual custom-integration loader notice |

Read-only Recorder fingerprints matched **59,748 long-term statistic rows**,
**86,435 short-term rows**, **86,762 older state rows' economic values** and
**35,264 attribute rows**, with matching historical metadata. Normal
`last_reported_ts` updates are excluded from state-byte equality. This was a
bounded history comparison, not a whole-database byte comparison or a physical
disk-write/latency measurement. No history repair or repricing was performed.

The internal adaptive price cache restarted for the new price configuration
(315 earlier observations); the configured fixed-threshold Good Time mode was
unchanged. This cache reset is separate from preserved Recorder history and hour
blocks. The dormant import-evidence file remained untouched.

Separate automated evidence for #578: **3,498 full-suite tests passed on each
retained Core baseline** (2026.10.4 / 2026.9.0), **97.68% line coverage**,
**93.26% branch coverage**, clean Ruff/format/mypy (71 modules), repository checks
and all six PR CI checks. The copied live checkpoint also passed an offline
restoration check with the manual-only candidate before deployment.

This verifies the approved one-time test transition, not a general migration for
released API installations. The current-month estimate may change; installation
measurement gaps are not filled with invented hours. Complete billing-period and
summer-boundary agreement remain open. Next: bounded manual-workflow user testing
and separately approved beta-package verification. Keep
[#165 open](https://github.com/guslund-jpg/electricity-pro/issues/165#issuecomment-7870469397)
and **beta on hold**. This documentation follow-up makes no HA-test contact or
changes; private recovery material remains Git-ignored.

## PR #567: demand estimate live verification

Installed [PR #567](https://github.com/guslund-jpg/electricity-pro/pull/567) from
`e952c25`, also deploying the retained #565 normalization foundation. This does
not establish live support for additional operators or tariff models.

A fresh full HA backup succeeded. All **102 scoped recovery files** passed hash
checks; a consistent Recorder export restored locally with gzip integrity and
SQLite `quick_check` passing. All **87 installed component files** matched the
pinned candidate. No existing backups were deleted.

| Check | Observed result for #567 |
| --- | --- |
| Upgrade/reload/restart | Upgrade, integration reload and a further Core restart passed. All 52 existing entity identities/user choices, runtime units/classes and 46 previously available entities were preserved/recovered; two demand-display sensors were added |
| Six dashboards | Actual Brave review of all three then-available layouts in Swedish and English showed 159.80 SEK, the localized provisional/measurement-gap status and an explicit exclusion from total cost. The layouts with explanatory notes showed coverage; Clean stayed compact. More info/history and detailed source, tariff, coverage and peaks worked in both languages; profile language restored to Swedish |
| Saved dialog/calculation | The unchanged P1IB source and 49 SEK/kW including VAT from 2026-12 gave a three-day peak mean of approximately 3.261301 kW and 159.80 SEK, matching independent arithmetic and the read-only settings dialog. Day/month totals still equalled variable cost plus accrued fixed fees, excluding demand |
| Real hour closure | At 08:00, one 07:00–08:00 block of approximately 1.937965 kWh was saved: 71 → 72 blocks, coverage 71/151 → 72/152. Original source/epoch and all older blocks retained. The selected peaks did not change, so 159.80 SEK correctly remained unchanged |
| Recorder | In 17.42 stable minutes, the two demand sensors added zero history rows despite ongoing reports and routine checkpoints. Each checked energy/cost total added 17 rows, retaining approximately minute publication. Each demand sensor added two expected attribute updates at the hour boundary: calendar count, then acknowledged saved hour. Neither generated statistical metadata/long-term sums |
| Preservation/health | Settings, saved API evidence/price periods, storage formats, accounting and closed-November archive preserved; all 96 forecast intervals unchanged. `ha core check` passed; no new unexpected Electricity Pro warnings/errors beyond usual loader notices. Maintainer confirmed normal values and good responsiveness |

The five existing dashboard configurations kept their earlier cards and
customizations; only the new group was added. The missing English native-card dashboard
was created separately. All six configurations survived Core restart.

Checked historical economic values and statistics matched: **51,182 long-term
statistic rows**, **83,983 short-term rows**, **86,726 state rows' economic values**
and **34,495 attribute rows**, with matching historical metadata. Normal HA
report-time metadata advanced. No history repair or repricing was performed.
Recorder sampling does not measure physical disk writes/wear or objective UI
latency.

Live scope was **partial coverage with a nonzero amount**. Known zero,
disabled/missing-data reasons, source/storage failures and month rollover retain
separate automated evidence: #567 passed **3,849 tests per retained Core baseline**
(2026.10.4 / 2026.9.0), with **97.36% line coverage**. Live settings were not changed
to force those scenarios. The provisional three-day/fixed-UTC+1 model does not
establish final invoice accuracy or summer billing-calendar agreement.

Next: bounded user testing of the existing API/manual setup and demand view.
Keep broader tariff work [paused](../../ROADMAP.md#paused--awaiting-a-clearer-basis),
[#165 open](https://github.com/guslund-jpg/electricity-pro/issues/165#issuecomment-7474584447)
and **beta on hold**. Broader live hardware/rollover coverage, demand billing and
optional invoice work retain the limits below. This documentation update makes
no HA-test contact or changes; private recovery material remains Git-ignored.

## PR #563: direct manual editing live verification

Installed [PR #563](https://github.com/guslund-jpg/electricity-pro/pull/563) from
`ff3e865`. Verification used the **real HA options-flow REST endpoints**, with
independent SSH readback of stored settings, price periods and entity states,
and read-only Recorder comparisons. This was **not a new browser-rendered
Swedish/English visual review**.

A new full HA backup was refused by Supervisor because free space was too low.
Instead, fresh scoped code/configuration/registry/integration-store copies passed
all **102 file hash checks**. A consistent Recorder export restored locally with
gzip integrity and SQLite `quick_check` passing. No existing backups were deleted.
All **84 installed component files** matched the candidate inventory.

| Check | Observed result for #563 |
| --- | --- |
| Direct editing | Grid → Enter charges manually opened editable amount, schedule and Workday fields directly while the Göteborg API tariff stayed active; original manual values were offered |
| Draft/cancel | Changing tariff type and transfer amount in the draft left API selection, saved settings, effective price, revision and price-period count unchanged. Aborting preserved them; reopening offered the original manual values |
| Save-only switch | Saving transfer 0.125 → 0.126 SEK/kWh created exactly one manual period, starting inside the save request/response window. Effective price matched independent arithmetic using the new manual amount |
| Restoration | Reselected the exact previous Göteborg tariff from existing evidence, then restored dormant manual values through Advanced while API prices stayed active. Final settings matched the before-reading exactly; saved API evidence was unchanged |
| Preservation | All 52 identities, 46 previously available entities, dashboard/YAML fingerprints, source/epoch bindings and 37 before-reading hour blocks retained. Closed-month archives and ledger carryover offsets preserved |
| Startup/configuration/logs | Core restart loaded the candidate with the original API selection; normal five-minute-dependent sensors recovered. `ha core check` passed before/after installation and at final check. No new unexpected Electricity Pro warnings/errors, only the usual custom-integration loader notice |

The checked historical fingerprints matched exactly: **50,196 long-term statistic
rows**, **88,797 short-term rows**, **86,903 state rows**, **34,970 attribute rows**
and associated metadata. No historical repair or repricing was performed.

Final state for this run: **original settings and Göteborg API selection restored**.
The manual test interval **21:28:57.112–21:29:44.811 CET (47.7 seconds)** remains
booked. Price periods **7 → 8 → 9**, revision **6 → 7 → 8**, represent only the
manual switch and API return. Draft/cancel and restoring dormant manual values
added no price period. The older runs below retain their own final-state records.

Separate automated evidence for #563: **16 new cases**, **73 focused tests**,
**3,711 full tests on each retained baseline**, HA Core **2026.10.4** and minimum
**2026.9.0**, **97.38% integration line coverage** and all six PR CI checks green.
Write failures, interrupted saves and stale-runtime guards have automated evidence;
no faults were injected into the live instance.

Next: continue bounded user testing and review the new edit screen in Swedish and
English in the browser. Release preparation is a separate decision. This run adds
no new live installation/operator, completed-hour, rollover or Recorder-cadence
evidence; the [remaining limits](#automated-evidence-and-remaining-limits) still
apply. Storage capacity before another full backup is separate operational work.
[Issue #165](https://github.com/guslund-jpg/electricity-pro/issues/165) stays open;
invoice-cent matching remains optional, not a prerequisite for simpler setup.
This documentation update makes no HA-test contact or changes; private recovery
material remains Git-ignored.

## PR #561: shared setup live verification

Installed [PR #561](https://github.com/guslund-jpg/electricity-pro/pull/561) from
`f208e79`. The shared operator → tariff → review → confirm path supplies supported
base charges without manual amount entry, hour collection or invoice input.

Fresh full and scoped recovery copies preceded installation. All **98 scoped
backup files** passed hash checks; the consistent Recorder export restored locally
with SQLite `quick_check` passing. All **84 installed files** matched the candidate.
Its **28 targeted tests** passed in isolated local HA instances with mocked API
fixtures, including new installation; no extra live integration was created.

| Check | Observed result for #561 |
| --- | --- |
| Swedish/English dialogs | Göteborg GNM63 review showed 2,460 SEK/year, comparison 205.00 SEK/month, transfer 0.23 SEK/kWh and tax 0.45 SEK/kWh, including VAT. Validity/timezone displayed; demand fees explicitly excluded. Swedish review cancelled; English review activated with one confirmation. Swedish profile language restored |
| Refresh and persistence | Same tariff preselected; repeated confirmation added no duplicate. Original activation time/revision survived reload and Core restart. The single pre-existing evidence file remained unchanged |
| Prices and totals | Effective price, cost rate and cheapest 1/2/3-hour prices matched independent arithmetic from live readings and the returned 192-interval forecast. Grid fees/tax counted once; displayed variable/fixed/VAT/rounding lines reconciled to gross totals |
| Fixed accrual | New annual-fee segment accrued by source period; earlier segments kept their original rules and booked amounts. Mixed manual/API accrual matched independent calendar arithmetic |
| Preservation | All 52 identities, 46 previously available entities, live units/classes, settings and dashboard/YAML fingerprints retained. Closed-November archive and ledger carryover offsets preserved. Average price recovered after its normal five-minute update |
| Hour blocks | All 35 before-reading blocks retained; 36 at final readback, same source/epoch. This is retention evidence, not a newly completed post-upgrade hour test |
| Recorder and feedback | In 222 stable seconds, each of five checked energy/cost totals had four numeric rows about 60 seconds apart; Current Power had 187 rows. Maintainer confirmed normal values and good perceived responsiveness |
| Configuration/logs | `ha core check` passed; no new unexpected Electricity Pro warnings/errors, only normal custom-integration loader notices |

The checked historical prefix retained **50,167 long-term statistic rows**,
**88,333 short-term rows**, **86,804 state rows' economic values** and
**34,920 attribute rows**, with matching metadata. Only normal `last_reported_ts`
updates differed. No history repair was performed. Recorder sampling does not
measure physical writes/wear or objective UI latency.

Final state: **previous manual base-fee selection and settings restored**. The
API interval **20:06:22–20:16:54 CET** (about 10.5 minutes) remains booked.
Price periods **3 → 4 → 5**, revision **2 → 3 → 4**, represent one activation and
one manual return; refresh/reload/restart added none. HA version, dashboards,
MQTT configuration and meter sources were retained.

Live scope is Göteborg on an existing installation. New installation,
Halmstad/Falu and failure/expiry cases retain automated evidence. The read-only
invoice action, invoice-cent accuracy, runtime quarters and demand amounts in
totals were not verified here. Earlier installed-source records below retain
their historical scope; this candidate has not been published as a new release.

## Changes covered

The morning #550–#555 run covered these increments:

- [#550](https://github.com/guslund-jpg/electricity-pro/pull/550): pure quarter-hour
  calculation and proposed storage design; no runtime quarter collection.
- [#551](https://github.com/guslund-jpg/electricity-pro/pull/551): grouped Grid and
  Demand charge menus in English and Swedish.
- [#552](https://github.com/guslund-jpg/electricity-pro/pull/552): on-demand tariff
  preview for Göteborg, Halmstad and Falu.
- [#553](https://github.com/guslund-jpg/electricity-pro/pull/553): separately
  confirmed, persistent base-price evidence and validity periods.
- [#554](https://github.com/guslund-jpg/electricity-pro/pull/554): explicit
  activation/manual return and prospective fixed-grid-fee periodization.
- [#555](https://github.com/guslund-jpg/electricity-pro/pull/555): frontend-language
  manual labels, neutral saved status and separate-activation save wording.

## Live results

| Check | Observed result |
| --- | --- |
| Recovery/package checks | Initial full HA backup plus protected code/settings/registry copies; read-only Recorder SQL export restored locally with gzip CRC and SQLite `quick_check` passing. Fresh scoped copy before #555. All 80 installed component hashes matched each source inventory |
| Göteborg GNM63 preview/readback | VAT-inclusive 205.00 SEK/month (2,460 SEK/year), 0.23 SEK/kWh transfer and 0.45 SEK/kWh tax; source validity and local times displayed |
| Confirmed save and duplicate | One evidence period saved. Identical reimport kept its original start/count and the import file's hash/mtime; saving alone did not activate prices |
| Activation/manual return | Imported base charges replaced matching manual charges. Current effective price, cost rate and cheapest 1/2/3-hour prices matched selected rates without duplicate grid charges/tax. Explicit return restored manual high/low settings |
| Fixed accrual/gross totals | Under #554's original monthly-equivalent rule, 600 SEK/month accrued until activation and 205 afterward, preserving elapsed days. Itemized VAT/variable rows reconciled to the variable subtotal; variable/fixed/rounding lines matched the gross monthly total to the cent. The short test interval remains booked |
| Reload/Core restart | Active selection, original activation time, evidence and accounting survived. All 52 identities/user choices and 46 previously available entities recovered; ordinary one-/five-minute sensors were allowed their normal updates |
| P1IB hour/storage | Real 07:00–08:00 CET hour persisted at 08:00:08, about 1.811 kWh. All 23 older blocks retained: 24 total, same source/epoch. Boundary values were interpolated from HA receipt-time reports; the register delta matched block energy |
| Routine writes | Hour-store checkpoints observed about every five minutes; the completed hour saved promptly. Five selected energy/supplier-cost totals retained approximately 60-second Recorder publication while live power updated more frequently |
| Preservation/feedback | Settings, configuration/dashboard hashes and closed-month archives preserved. Maintainer confirmed normal values and good perceived UI response. `ha core check` passed; no new unexpected Electricity Pro warnings/errors beyond normal custom-integration loader notices |

Recorder samples were **250 seconds** each: five numeric rows per checked total
with imported prices, four with manual prices; Current Power had **226/218** rows.
These are bounded publication observations, not physical disk-write, microSD-wear
or objective UI-latency measurements. The first historical comparison preserved
economic values, attributes and statistics with only normal `last_reported_ts`
changes allowed. The #555 historical fingerprints matched exactly. No historical
cost/statistic repairs were applied.

## Corrected dialogs in both languages

The #555 browser review verified **Manuell/Manual** in the source picker, current
selection and proposed manual selection, even with an English user interface
and Swedish HA system language. Saved status now reads **Sparade prisperioder /
Saved price periods** without claiming whether the separate selection is active.
The save switch explicitly says activation is separate.

Main, Grid and Demand charge menus had populated labels in both languages.
Previously blank menus resolved after a full page reload of cached translations;
menu routing was unchanged. All save/price-change switches stayed off during
the #555 review, including fresh Göteborg previews. No new evidence, selection
period or settings were saved. Swedish profile language was restored.

Morning final state: **manual base charges selected**, one saved Göteborg evidence
period, the existing demand/source settings retained (49 SEK/kW including VAT from
2026-12), all 24 hour blocks preserved, and dashboards unchanged.

## Automated evidence and remaining limits

For the morning run, the #554 full suites passed **3,486 tests** on HA 2026.10.4
and minimum 2026.9.0.
PR #555 passed **81 focused / 3,492 full local tests**, with **97.47% line coverage**
(95% gate; 92.96% informational branches) and all six PR CI checks, including
both full Core baselines. These results remain separate from the live checks.

- **No runtime quarter collection or persistence:** #550 supplies arithmetic and
  a proposed design. Rotation/recovery, retention and actual write counts/bytes
  need verification before enabling quarter-based tariffs.
- **Optional invoice follow-up:** this live run does not establish invoice-cent
  accuracy or verify the read-only invoice action. Further operator comparisons
  need explicit coverage of gaps and partial periods. Confirm
  summer billing-month assignment in the provisional fixed-UTC+1 demand model.
- **No demand amount in current totals:** the separate estimate sensors and dashboard
  views are live-verified above. Addition exactly once and later billed-charge
  replacement remain separately scoped/paused.
- **Limited live scope:** Halmstad/Falu and expiry/DST/month/year rollover have
  automated evidence only in this run. Real Pulse/HomeWizard gaps/recovery and
  broader operators, currencies, timezones and dynamic tariff models remain open.
  Future-tariff selection and automatic updates need separate scope decisions.

[Issue #165](https://github.com/guslund-jpg/electricity-pro/issues/165) stays open.
Next: bounded user testing of today's supported API/manual setup and demand view;
beta remains on hold. Broader tariff work follows the
[roadmap pause](../../ROADMAP.md#paused--awaiting-a-clearer-basis). Invoice matching
remains optional, not a gate for simpler setup.
Issue #312 stays separate backlog work.
Private recovery material and detailed before/after receipts remain Git-ignored;
no HA database, storage payload, credentials or private paths are published.
This documentation follow-up makes no further HA-test changes.
