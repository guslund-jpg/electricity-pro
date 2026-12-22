# Maintainer handover

**Snapshot: 22 December 2026, `main` at `1e6834c` (PR #599).**
This is a starting point for another contributor or assistant, not a new work
authorization. Recheck Git status, GitHub and the relevant evidence before acting.
No credentials are included. Local recovery files are private and are not part
of this handover.

## Current status

- **Published:** [v1.9.0](../releases/1.9.0.md), released 20 December as the latest
  stable version. The manifest on main still says 1.9.0. Publication, main and
  an installed development checkout are different states.
- **Live integration:** published v1.9.0 was installed on the HA test instance
  running Core 2026.12.2. Settings, entity identities, completed hourly blocks
  and compared historical records were preserved. Read the
  [verification record](../validation/v1.9.0.md) for the actual scope and limits.
- **Dashboard direction:** maintain only **Enhanced Clean in Swedish and
  English**, requiring **Mushroom and ApexCharts Card**. Other variants have
  been removed from current examples; older release records remain historical.
  See the [dashboard guide](../../examples/dashboards/README.md).
- **Since v1.9.0:** focused tests/documentation, repository-check improvements,
  the Energy and costs redesign, Clean-only examples and the two-column layout
  in [PR #599](https://github.com/guslund-jpg/electricity-pro/pull/599).
  The latest layout moves the 2-hour window to Prices only and changes the
  6-hour power chart to one-minute averages. The 24-hour chart uses five-minute
  averages; this presentation does not change energy accounting.
- **Installed dashboards:** the latest recorded cleanup left only Swedish and
  English Clean on HA-test, preserving their existing configurations. It does
  **not** establish that #599's new YAML is installed. Integration updates do
  not automatically replace dashboard YAML. Verify before copying anything.
- **No release or deployment is authorized by this document.** The current
  [Unreleased changelog](../../CHANGELOG.md#unreleased) is the release-scope
  starting point, not a promise to publish immediately.

## Open work and sensible priorities

At this snapshot there are ten open issues and one open Dependabot PR. Recheck
their latest comments before proposing work; old reviews contain resolved items.

| Work | Status / next decision |
| --- | --- |
| [#165: tariff and demand follow-up](https://github.com/guslund-jpg/electricity-pro/issues/165) | Keep open. Manual grid charges, opt-in hourly collection and a separate demand estimate are shipped. Broader tariff/API work is paused; complete billing-period and summer-calendar evidence remains open. |
| [#584: focused packages](https://github.com/guslund-jpg/electricity-pro/issues/584) | Low priority, design first. Consider a bounded hourly-import/demand package, preserving imports, storage and behaviour. No general file-shuffling project is approved. |
| [#502: security/dependency policy](https://github.com/guslund-jpg/electricity-pro/issues/502) | First step completed in #530–#532. Remainder is explicitly low-priority backlog, not an urgent unresolved vulnerability. |
| [#335: hardware verification](https://github.com/guslund-jpg/electricity-pro/issues/335) | Real production/export/battery evidence and deferred scenarios; synthetic and known-zero results do not settle this. |
| [#241: export contracts](https://github.com/guslund-jpg/electricity-pro/issues/241) | Broader export-price/settlement support; retain the existing fixed-price foundation. |
| [#242: EV](https://github.com/guslund-jpg/electricity-pro/issues/242), [#243: heat pump](https://github.com/guslund-jpg/electricity-pro/issues/243), [#244: battery/whole home](https://github.com/guslund-jpg/electricity-pro/issues/244) | Later advice/planning work, requiring actual constraints and measured inputs before device control. |
| [#175: tariff catalogue](https://github.com/guslund-jpg/electricity-pro/issues/175), [#312: monthly peak statistics](https://github.com/guslund-jpg/electricity-pro/issues/312) | Paused; do not silently resume as part of maintenance. |
| [Dependabot #596](https://github.com/guslund-jpg/electricity-pro/pull/596) | Open dependency group. Review compatibility and exact-head CI before recommending a merge; do not assume generated updates are harmless. |

The ownership refactors in #476/#477 and the recent #587/#588/#589 follow-ups are
complete. Do not create duplicates from earlier code-review notes. Use the
[roadmap](../../ROADMAP.md) for planning horizons and
[architecture](architecture.md) for ownership, rather than treating file size
alone as a reason to refactor.

## Key decisions and data contracts

- **Independent inputs:** the application should not depend on a particular
  P1/HAN reader, dongle, electricity supplier, grid company or spot market.
  Compatible HA entities provide readings; source integrations own connectivity.
  The Tibber setup path is a convenience, not the general data model. See
  [design principles](design-principles.md).
- **Calculation boundary:** normalize inputs into `SourceReadings` and
  calculation context; publish shared `IntegrationResults` to entities.
  `CostLedger`, `ExportTracker` and `DirectionalFlowTracker` own their respective
  bookkeeping. The coordinator retains HA listeners, timers, retrieval and
  persistence orchestration. Forecast refresh state deliberately stays there.
  Current effective price is shared; future intervals still use their own prices.
  See [ADR-0014](../adr/0014-source-readings-and-integration-results.md) and
  [ADR-0011](../adr/0011-market-price-series-contract.md), which is Accepted.
- **Authoritative state:** HA Store files
  `electricity_pro.<entry_id>.statistics` and
  `electricity_pro.<entry_id>.hourly_import` live under HA's `.storage` directory.
  Recorder is separate: commonly `home-assistant_v2.db`, or the user's configured
  database. Do not rebuild accounting from Recorder, delete `.storage`, reset
  totals or remove `_monthly_energy_legacy` merely because its name looks old;
  it protects previously stored energy data.
- **Hourly collection:** use differences in confirmed cumulative lifetime
  import energy, independently of P1IB, Tibber Pulse or another compatible
  reader. An instantaneous maximum or Tibber monthly maximum is not equivalent.
  Preserve gaps, source epochs and startup freshness; cached readings and lost
  boundaries must not become invented complete hours or zeros. Atomic writes,
  successful-write acknowledgements and bounded retention are intentional.
  [ADR-0016](../adr/0016-hourly-import-and-demand-calendar.md) records the
  five-minute routine save coalescing and 90-day archive limit.
- **Demand estimate:** opt-in and separate from all existing cost totals and
  the stacked cost chart. The initial model averages the three highest daily
  hour peaks on distinct days, using fixed UTC+1 billing days **and months**,
  including summer. This is a particular tariff assumption, not a universal
  billing engine. Coverage and provisional results matter. Do not add a demand
  segment to the cost chart without a separately agreed accounting design.
- **Quarter hours:** retain the small pure calculator and shared block code.
  HA does not activate or persist quarter-hour collection. Keeping this
  foundation was an explicit choice, not unfinished runtime wiring to complete.
- **API and invoices:** Eltariff setup/import and invoice reconciliation were
  never officially released and are parked on the frozen
  [reference branch](https://github.com/guslund-jpg/electricity-pro/tree/codex/parked-eltariff-invoice-20261216)
  at `63514e2`. Manual entry currently offers a clearer setup than limited
  provider coverage and ambiguous tariff selection. Invoice precision distracted
  from the main goal: easy configuration for a new user. The remaining
  development-price reader was removed in #578; HA-test now uses manual fees.
  The owner accepted a changed monthly estimate for that specific transition,
  while preserving energy, completed hours and history. That consent is not a
  general migration exception. See the [scope decision](feature-scope-after-v1.8.2.md).
  Reassess after the April 2027 report, prioritizing Mölndal if a usable API
  appears. April is a review trigger, not a guarantee of harmonized APIs.
  Resume from current main and port selected code; do not merge the frozen branch
  wholesale. API and invoice work can be reconsidered independently.
- **Recorder writes:** five energy/supplier-cost totals publish at minute
  cadence while accounting still processes full-frequency measurements. Live
  power, price and Good Time remain responsive. Short loads are not discarded;
  total-based displays/automations can lag up to one minute. Avoid unnecessary
  writes, especially for the summer-house Raspberry Pi's microSD installation.
  [Recorder contract](../guides/recorder.md)
- **Good Time identity:** preserve
  `binary_sensor.electricity_pro_good_time_to_use_electricity` and its on/off
  behaviour. A real summer-house automation uses it to control a dehumidifier.
- **Frontend contracts:** keep forecast gaps visible, retain valid zero/negative
  prices and the 60-hour forecast window. Preserve supported v2/v3 chart
  behaviour and the separate demand/export sections. Missing values must not be
  presented as measured zeros.

## Run and test locally

This is a Home Assistant custom integration, not a standalone web application.
Use **Python 3.14**. The development harness is pinned to HA **2026.10.4**;
the minimum-supported suite uses **2026.9.0** in a separate environment. Do not
upgrade these baselines incidentally because the live server runs a newer Core.

```bash
PYTHON_COMMAND=python3.14 ./scripts/bootstrap.sh
source .venv/bin/activate
./scripts/validate.sh
python -m ruff check custom_components tests scripts
python -m ruff format --check custom_components tests scripts
python -m mypy --config-file mypy.ini
python -m pytest -q --tb=short
```

`validate.sh` checks repository/YAML/JSON structure, IDs, syntax and whitespace;
it does not replace pytest, Ruff or mypy. Start with relevant tests while editing,
then run the complete suite for a code PR. Use Node.js for chart-generator
regression tests; do not mistake skipped JavaScript checks for rendering evidence.
For Markdown changes, use `npx markdownlint-cli2 "**/*.md"` and check local links.
See [contributing](contributing.md) for the maintained commands and dependency pins.

```bash
# Coverage uses the same full-suite run, not another required duplicate run.
python -m coverage run -m pytest -q --tb=short
python -m coverage report
python -m coverage json
python scripts/check_coverage.py test-results/coverage/coverage.json

# Keep the minimum-Core harness isolated from .venv.
python3.14 -m venv .venv-minimum
.venv-minimum/bin/python -m pip install -r requirements-minimum-core.txt
.venv-minimum/bin/python -m pytest -q --tb=short
```

CI requires **95% integration line coverage**; branch coverage is informational.
Coverage is evidence of execution, not proof of correct assertions or hardware
behaviour. Both requirements files include `markdown-it-py`; an older minimum
venv missing it needs repair before claiming a complete run. Retain the
`habluetooth<10` test-harness compatibility constraint unless deliberately reviewed.

For interactive testing, use a separately authorized development HA instance.
The [synthetic lab](../../examples/testing/README.md) is for disposable setups;
never initialize/reset it on an installation with accounting history to preserve.
Private results belong in ignored `test-results/`, not Git. The repository checker
normally skips that directory only when Git confirms it is ignored;
`python scripts/check_repository.py --include-verification` audits it explicitly.
A normal policy pass does not make the entire project folder safe to share.

## Release and live-installation process

1. Agree a short scope and exact candidate base. Prepare a separate release PR
   with manifest version, user-facing changelog and release notes. Default new
   PRs to draft. Use the [v1.9.0 package record](../validation/v1.9.0.md) as a
   verification template, not as evidence for a new package.
2. Verify the frozen final package: inventory/CRC/extracted bytes and repeatable
   build, full development and minimum-Core suites, coverage and quality checks.
   For runtime changes, test new installation, published-version upgrade,
   reload/restart and preserved identities/checkpoints/history in isolated HA.
   Record exact versions, source and limitations.
3. Require all six GitHub checks on the actual PR head: full Python suite,
   minimum Core, repository quality, HACS, Hassfest and HA configuration. With
   merge authorization, mark ready, squash-merge and synchronize local main
   without overwriting concurrent work.
4. With publication authorization, wait for checks on the exact merged main
   commit. Tag that approved commit, match tag/manifest/package and publish as
   stable/latest or pre-release as explicitly agreed. Verify downloaded published
   source against the tested inventory. The current HACS flow uses GitHub source;
   a dedicated ZIP asset solely to obtain download counts was deferred.
5. Publication does **not** authorize installation. For an approved live upgrade,
   agree the target and preservation scope, save before-readings, the forecast
   action response/screenshots and an appropriate recovery copy. Prefer scoped
   recovery over repeated large full-Recorder copies; obtain consent for sensitive
   copies. Install the tested source, then verify the agreed lifecycle, values,
   settings/entities, stores, historical samples and logs.
6. Update issues and concise verification documentation when requested. Distinguish
   automated, technical live and visual evidence. Dashboard YAML and frontend
   dependency updates are separate changes requiring their own checks.

## Known limits and things not to mistake for bugs

- Automated HA 2026.9.0/2026.10.4 suites and live Core 2026.12.2 checks are
  different evidence. Do not claim a full suite on newer HA from a successful
  installation alone.
- #599 reports Swedish desktop checks for all views and English mobile checks
  except Energy and costs, using ApexCharts 3.2.0/Mushroom 5.5.0. It does not
  report a v2 rendering check. Earlier all-view results do not certify every
  subsequent layout revision. See the
  [dashboard evidence](../validation/dashboard-compatibility.md).
- Retained `EVAL:` chart callbacks can produce v3 deprecation warnings; their
  presence also serves v2 compatibility. Review both versions before replacing
  them. Chart rendering, mobile emulation and a real touch-device test differ.
- Some startup results, including the weighted average price and remaining daily
  cost, may need their normal five-minute update. The five total sensors have
  their separate minute publication contract.
- Incomplete hourly coverage, unsupported tariff calendars and real nonzero
  export/solar/battery scenarios remain verification limits. No promise of exact
  invoice matching or universal demand tariffs is made.
- Ignored recovery/evidence files can contain real HA configuration and history.
  Never commit them or share the whole checkout as though Git ignoring were
  sanitization. Do not copy tokens/passwords into commands, reports or this file.

## Owner's working preferences

- Use clear, concise Swedish when the conversation is Swedish; English is fine
  when requested. Explain practical costs/benefits before unfamiliar technical
  work. The owner wants control over scope, not a growing list of automatic tasks.
- Prefer a short plan and one small PR at a time. Present design decisions before
  broad changes. Preserve behaviour, bookkeeping and saved formats unless a
  particular change has been approved. Avoid refactoring just because a file is long.
- Squash-merge when authorized and checks are green, then sync local main. Do not
  repeatedly request the same permission, but do not infer a new deployment,
  release or destructive cleanup from an earlier merge approval.
- Default to leaving **both HA environments unchanged**. HA-test and the
  summer-house semi-test are separate targets; the latter runs useful automations.
  Resolve connection details from approved local configuration, verify the target
  and never treat either as disposable. Use logged-in Brave for visual checks
  only with the owner's current permission and respect simultaneous browser use.
- Preserve custom entity IDs, user choices, history and dashboards during upgrades.
  Take appropriate recovery copies unless explicitly waived. Request approval
  before a precisely listed cleanup. Keep useful rollback/evidence, avoid large
  duplicate files, and do not impose a workflow tied to a fixed Codex folder;
  periodic approved cleanup is preferred over a mandatory retention routine.
- Keep introductory documentation short and useful to a new user. The roadmap
  uses **Next / Later / Longer term / Paused**, not a second changelog. Keep dated
  verification and limitations in linked records; preserve existing file/anchor
  links and historical truth. The user declined an additional experimental banner
  for demand settings; retain the existing coverage/provisional limitations.
- Keep the dashboard focus on English/Swedish Enhanced Clean and prioritize
  simple manual setup. Do not resume parked API/invoice work without a new decision.
- Check the working tree before changing it, particularly with another assistant
  involved. Do not delete/overwrite local reviews, `CLAUDE.md`, evidence or other
  untracked work, and do not use blanket staging or cleanup commands.

For the next session: check current main, installed-versus-proposed scope and open
issues, then agree one useful step. This handover creates no new release plan.
