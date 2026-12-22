# CLAUDE.md

Electricity Pro is a custom Home Assistant integration (domain `electricity_pro`,
distributed through HACS). It turns existing meter and price entities into live
cost, energy, forecast and "Good Time" insights, with example dashboards in
English and Swedish. It reads other HA entities; it does not talk to meters.

`docs/development/handover.md` is a dated snapshot (22 December 2026) of status,
open work, key decisions and owner preferences. Read it before planning work, and
recheck Git, GitHub and the evidence it links to. It does not authorize any work.

## Commands

Python 3.14. The environments already exist locally; `./scripts/bootstrap.sh`
recreates `.venv` if needed.

```bash
source .venv/bin/activate
python -m pytest -q --tb=short tests/test_pricing.py   # one file while iterating
python -m pytest -q --tb=short                         # full suite before a PR
python -m ruff check custom_components tests scripts
python -m ruff format custom_components tests scripts
python -m mypy --config-file mypy.ini                  # strict
./scripts/validate.sh                                  # YAML and repository policy
```

Minimum supported Home Assistant (a separate environment and CI job):

```bash
.venv-minimum-2026-9/bin/python -m pytest -q --tb=short
```

`validate.sh` also parses JSON in the ignored `test-results/`, so a broken local
artifact there can stop it with "Expecting value". That is not a source error; do
not delete the artifact. CI runs the script on a clean checkout.

CI also runs HACS, Hassfest, HA configuration validation and markdownlint, and
requires at least 95% line coverage.

## Architecture

```text
HA entities -> provider.py / flow_sources.py -> coordinator.py
            -> calculation and history helpers
            -> ElectricityProData(readings, context, results)
            -> sensor.py / binary_sensor.py
```

- `data.py`: immutable contracts for source readings, context and results.
- `provider.py`: reads HA states and normalizes units, VAT and tariffs.
- `coordinator.py`: HA events, timers, storage I/O and result composition.
- `config_flow.py`, `*_config.py`, `grid_menu.py`: setup and options screens.
- `cost_ledger.py`, `statistics_engine.py`, `statistics_storage.py`: accounting
  and saved checkpoints.

Read the relevant part of `docs/development/architecture.md` before changing an
unfamiliar module; it has a full module map. Decisions are in `docs/adr/`.

## Rules

- **Protect user data.** Do not change `unique_id` values, entity IDs, option keys
  or saved-store formats without an explicit decision and a migration. Never
  reset accumulated totals or Recorder history as a shortcut.
- **Keep the Good Time sensor stable.** Never rename
  `binary_sensor.electricity_pro_good_time_to_use_electricity` or change its
  on/off behaviour. A real summer-house automation controls a dehumidifier with it.
- **Prefer unavailable over misleading.** Missing, stale or incompatible input
  gives no value, never a guess. Known zero is different from missing.
- **Keep provider quirks in the provider layer.** Sensors and calculations must
  not branch on provider names.
- **Keep calculations pure.** Pass in the evaluation time. Test missing data,
  negative values, local midnight and daylight-saving changes.
- **Do not mix prices** with different currency, VAT treatment or components.
- **Keep demand-charge estimates out of cost totals.**
- **Record lasting design decisions** in an ADR before implementing them.

See `docs/development/design-principles.md` for the reasoning.

## Changes that go together

- UI text: `strings.json`, `translations/en.json` and `translations/sv.json`.
- Dashboards: keep both YAML files in `examples/dashboards/` (Enhanced Clean, in
  English and Swedish) in step. Do not put Tibber or Nord Pool entity IDs in them.
  They must work with ApexCharts Card v2 and v3.
- User-visible behaviour: tests, the relevant guide in `docs/guides/`, and
  `CHANGELOG.md` under `[Unreleased]`.
- Minimum HA version: follow the checklist in
  `docs/development/contributing.md`; several files must agree.

## Scope

- `ROADMAP.md` has current direction. Check it before proposing features.
- Eltariff API setup and invoice reconciliation are parked. Do not reintroduce
  them or merge `codex/parked-eltariff-invoice-20261216`; it is frozen evidence.
- `quarter_hour_import.py` is intentionally inactive.

## Working with the owner

- Reply in clear, concise Swedish when the owner writes in Swedish.
- Agree a short plan, then make one small pull request at a time. Explain costs
  and benefits before unfamiliar technical work.
- Do not refactor only because a file is long.

## Git and releases

- Work on a branch from up-to-date `main`, one focused change per pull request.
  Pull requests are squash-merged.
- Ask before pushing, merging, tagging or publishing a release, and before
  deploying to or changing any live Home Assistant instance.
- HA-test and the summer house are separate live targets. Leave both unchanged by
  default, verify which one you are connected to, and treat neither as disposable.
  Approval to merge or publish is not approval to install.
- The release process is in `docs/development/handover.md` ("Release and
  live-installation process"); the minimum-HA release checklist is in
  `docs/development/contributing.md`. Records in
  `docs/validation/` and `docs/releases/` are historical evidence; do not rewrite
  past results. Never report a check as passed or live-verified unless it was run.
- This project is also worked on with Codex, which keeps worktrees in
  `~/.codex/worktrees/`. Check `git status` and `git worktree list` first, and do
  not edit, clean or remove work you did not create.

## Local-only files

`.homeassistant/` (local HA instance), `test-results/` and the virtual
environments are Git-ignored and large. Exclude them from searches, do not delete
them without asking, and never commit or quote secrets, tokens, databases or logs
from them.
