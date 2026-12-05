# Unreleased grid-tariff live verification

**5 December 2026, Europe/Stockholm (CET).** These are merged development
changes after published v1.8.2, not a new release. The manifest still says
**1.8.2**. The test instance retained **HA Core 2026.11.3** and its dashboards.

| Installed source | Scope and evidence window |
| --- | --- |
| `a2bb6a5` | #550–#554: before reading, recovery copies, installation, base-price activation/manual return, reload/restart and hour closure; 07:12–08:00 CET |
| `b65bd12` | #555: fresh scoped recovery copy, installation/Core restart and English/Swedish dialog review without saving prices or settings; 08:32–08:39 CET |

## Changes covered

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
| Fixed accrual/gross totals | 600 SEK/month accrued until activation and 205 afterward, preserving elapsed days. Itemized VAT/variable rows reconciled to the variable subtotal; variable/fixed/rounding lines matched the gross monthly total to the cent. The short test interval remains booked |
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

Final state: **manual base charges selected**, one saved Göteborg evidence period,
the existing demand/source settings retained (49 SEK/kW including VAT from
2026-12), all 24 hour blocks preserved, and dashboards unchanged.

## Automated evidence and remaining limits

The #554 full suites passed **3,486 tests** on HA 2026.10.4 and minimum 2026.9.0.
PR #555 passed **81 focused / 3,492 full local tests**, with **97.47% line coverage**
(95% gate; 92.96% informational branches) and all six PR CI checks, including
both full Core baselines. These results remain separate from the live checks.

- **No runtime quarter collection or persistence:** #550 supplies arithmetic and
  a proposed design. Rotation/recovery, retention and actual write counts/bytes
  need verification before enabling quarter-based tariffs.
- **No invoice reconciliation:** compare Göteborg fees and hour boundaries with
  agreement/operator/billing data, including gaps and partial periods. Confirm
  summer billing-month assignment in the provisional fixed-UTC+1 demand model.
- **No demand amount in current totals:** estimate sensors/dashboard coverage,
  addition exactly once and later billed-charge replacement remain separate.
- **Limited live scope:** Halmstad/Falu and expiry/DST/month/year rollover have
  automated evidence only in this run. Real Pulse/HomeWizard gaps/recovery and
  broader operators, currencies, timezones and dynamic tariff models remain open.
  Future-tariff selection and automatic updates need separate scope decisions.

[Issue #165](https://github.com/guslund-jpg/electricity-pro/issues/165) stays open.
Next: a read-only operator-hour/base-fee reconciliation plan before extending
monetary displays or tariff profiles. #312 stays separate backlog work.
Private recovery material and detailed before/after receipts remain Git-ignored;
no HA database, storage payload, credentials or private paths are published.
This documentation follow-up makes no further HA-test changes.
