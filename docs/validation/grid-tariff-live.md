# Unreleased grid-tariff live verification

**Live runs: 5 December 2026, Europe/Stockholm (CET). Updated 6 December.**
These are merged development changes after published v1.8.2, not a new release.
The manifest still says
**1.8.2**. The test instance retained **HA Core 2026.11.3** and its dashboards.

| Installed source | Scope and evidence window |
| --- | --- |
| `a2bb6a5` | #550–#554: before reading, recovery copies, installation, base-price activation/manual return, reload/restart and hour closure; 07:12–08:00 CET |
| `b65bd12` | #555: fresh scoped recovery copy, installation/Core restart and English/Swedish dialog review without saving prices or settings; 08:32–08:39 CET |
| `f208e79` | #561: shared tariff selection, refresh/manual return, reload/restart and preservation; 19:56–20:18 CET |
| `ff3e865` | #563: fresh scoped recovery copies, installation/Core restart, direct manual editing, draft/cancel, save-only switching and restoration; 21:21–21:30 CET |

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
- **No demand amount in current totals:** estimate sensors/dashboard coverage,
  addition exactly once and later billed-charge replacement remain separate.
- **Limited live scope:** Halmstad/Falu and expiry/DST/month/year rollover have
  automated evidence only in this run. Real Pulse/HomeWizard gaps/recovery and
  broader operators, currencies, timezones and dynamic tariff models remain open.
  Future-tariff selection and automatic updates need separate scope decisions.

[Issue #165](https://github.com/guslund-jpg/electricity-pro/issues/165) stays open.
Next: broaden real-installation coverage; release preparation is a separate
decision. Invoice matching remains optional, not a gate for simpler setup.
Issue #312 stays separate backlog work.
Private recovery material and detailed before/after receipts remain Git-ignored;
no HA database, storage payload, credentials or private paths are published.
This documentation follow-up makes no further HA-test changes.
