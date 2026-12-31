# Development

```bash
python3.14 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
./scripts/validate.sh
python -m ruff check custom_components tests scripts
python -m ruff format --check custom_components tests scripts
python -m mypy --config-file mypy.ini
python -m pytest -q --tb=short
```

Use Python 3.14 and the dependencies in `requirements-dev.txt`, including the
pinned Home Assistant test harness. Run the full suite before submitting changes;
repository validation alone checks structure, YAML, JSON and syntax, not behaviour.

## Automated checks

The **Python test suite** check runs the complete `tests/` suite on every pull
request, including dependency updates, and on pushes to `main` and `release/**`.
It uses a clean Linux runner and the same development requirements as above.
A test failure, collection error or no collected tests fails the check.
JUnit results are uploaded as `python-test-results` for 14 days, including on test
failure; the job log contains pytest's failure details. An installation failure
can prevent a report from being created but still fails the job.

The **Minimum supported Home Assistant** job also runs the full suite, using
the isolated pin in `requirements-minimum-core.txt`. It asserts the installed Core
version matches `hacs.json` and uploads `minimum-core-test-results` for 14 days.
Both jobs record their Python, Core and test-harness versions. A full development
suite and a full minimum-Core suite remain separate evidence.

### Coverage

The development job measures the existing full-suite run with pinned coverage.py;
it does not run the suite a second time. `.coveragerc` measures every Python module
in `custom_components/electricity_pro`, including modules never imported by tests.
It adds no project-specific exclusions or omissions to coverage.py's defaults.
The minimum-Core full-suite job remains independent and uninstrumented.

CI requires **at least 95% line coverage**, calculated from exact covered-line and
statement counts. It reports branch coverage separately as an informational
baseline, with no branch threshold. Coverage.py's HTML and terminal headline
percentages combine lines and branches; they are not the line-only CI gate.
High coverage does not prove that assertions, lifecycle behaviour or hardware are
correct. Retain outcome-based regression tests and manual verification.

To reproduce the CI measurement and gate locally:

```bash
python -m coverage run -m pytest -q --tb=short --junitxml=test-results/pytest.xml
python -m coverage report
python -m coverage html
python -m coverage xml
python -m coverage json
python scripts/check_coverage.py test-results/coverage/coverage.json
```

Download the `python-coverage` artifact and open `html/index.html` to inspect missed
lines and branches. The artifact also includes XML and JSON reports and is retained
for 14 days, including on test or coverage-gate failure when reports are available.
Local outputs stay under ignored `test-results/`; the existing JUnit artifacts are
unchanged. Missing, invalid or empty coverage reports fail the gate.

### Other checks

Keep **Python test suite** required in the target branch's GitHub protection
settings alongside any existing required checks. The workflow supplies the check;
branch protection controls whether it blocks merging.

Repository quality, HACS, Hassfest and Home Assistant configuration validation
remain separate checks. Configuration validation is not a substitute for the
integration's Python tests. Automated tests also do not replace a smoke test on a
development Home Assistant instance or real solar/battery validation.

For v1.6, use the existing [energy-flow test plan](../validation/energy-flow-test-plan.md#v16-test-system-release-checklist),
[disposable synthetic package](../../examples/testing/README.md) and
[evidence record](../validation/v1.6.md). The package is tested with real HA helpers
and templates in `tests/test_validation_fixture.py`; manual test-system and
hardware results remain separate. Repository YAML checks include
`examples/dashboards/`, `examples/testing/` and `examples/automations/`.
`tests/test_automation_examples.py` executes the
optional one-shot scripts with HA's script engine and simulated timing; it does
not certify appliance hardware. `tests/test_automation_followups.py` exercises
the optional daily notice and humidity simulation with HA automations and helpers.
Manual checks are in the
[automation examples guide](../../examples/automations/README.md#test-before-connecting-a-device).

### CI action references

Version-tagged Actions use full commit SHAs with readable version comments on
the same line. Verify each SHA in its upstream repository and retain the version
comment when reviewing updates. The weekly GitHub Actions Dependabot configuration
remains enabled for version updates. See [GitHub's supported update formats](https://docs.github.com/en/code-security/reference/supply-chain-security/supported-ecosystems-and-repositories#github-actions).

HACS (`hacs/action@main`) and Hassfest (`home-assistant/actions/hassfest@master`)
remain explicit rolling-branch exceptions. Their pinning and update policy needs
separate review under [#502](https://github.com/guslund-jpg/electricity-pro/issues/502).
Action pins do not lock runner images, downloaded tools or Python dependencies;
the existing Core test baselines and dependency constraints remain unchanged.

## Home Assistant support and release review

Electricity Pro v1.7.x, v1.8.x, v1.9.x and `main` require
**Home Assistant 2026.9.0** and Python 3.14.
Released v1.6.0 keeps its original 2025.9.0 minimum. Historical release notes
and validation records describe those releases, not the current development floor.

Review the minimum at **every Electricity Pro release**, including maintenance
releases. This is a review requirement, not an automatic version increase.
Choose the floor based on required Core APIs and dependencies, maintenance cost,
upstream support/security information and the versions we can actually test.
Do not promise indefinite support for older Core versions.

Release checklist:

- [ ] Record the retained or raised minimum and the reason in the release review.
- [ ] Test the exact minimum and review the main test-harness pin against the
  current stable Core release. Record the actual Core/Python versions and results;
  a passing pinned development baseline is not proof of testing current stable.
- [ ] Keep `hacs.json`, `requirements-minimum-core.txt`, CI Python versions,
  `ruff.toml`, the README and release requirements consistent. The minimum-Core
  CI job asserts that installed Core matches the HACS declaration.
- [ ] Audit compatibility adapters, fallback branches and dependency pins.
  Remove only those made obsolete by the new floor, with regression tests.
  Preserve saved-data migrations and user-setting compatibility independently
  of the supported Home Assistant versions.
- [ ] Check upgrade, reload and restart on a test installation: settings, entity
  IDs and accumulated totals must remain intact and readings must continue.
- [ ] Announce a raised floor in the changelog and new release notes, including
  the instruction to upgrade Home Assistant first. Users unable to upgrade can
  remain on the last compatible Electricity Pro release.
- [ ] Attach `electricity_pro.zip` when creating the GitHub release. See
  [the release ZIP](#the-release-zip).
- [ ] Retain historical evidence unchanged and obtain release approval before
  publishing. A minimum-version change alone does not validate a release.

Core 2026.9 provides Probatio, so validation imports it directly rather than
using the older Voluptuous name or an action-schema compatibility adapter.
See the [Home Assistant validation-engine announcement](https://contributors.home-assistant.io/blog/2026/09/30/probatio-validation-engine/).

### The release ZIP

HACS and Marketplace install the ZIP named in `hacs.json`, and GitHub counts its
downloads. **A release or pre-release without it cannot be installed.** Always create
the release with the ZIP attached, never afterwards. After approval to publish, with
`X.Y.Z` as the version:

```bash
git tag -a vX.Y.Z <approved commit> -m "Electricity Pro vX.Y.Z"
git push origin refs/tags/vX.Y.Z
python scripts/build_release_zip.py vX.Y.Z
gh release create vX.Y.Z --verify-tag --title vX.Y.Z --notes-file <notes> \
  test-results/release-vX.Y.Z/electricity_pro.zip
```

Add `--prerelease` for a test version such as `X.Y.Zb1`, so that it is offered only to
installations that ask for pre-releases.

The script uses the committed files of the tag and refuses a tag that does not match the
manifest version. Before the release, run it with the approved commit instead of the tag
and test that ZIP. Afterwards, download the published ZIP and compare its SHA-256.

Count the downloads with:

```bash
gh api --paginate repos/guslund-jpg/electricity-pro/releases \
  --jq '.[] | [.tag_name, (.assets[] | .download_count)] | @tsv'
```

The number includes updates and repeated installations, so it is not the number of
users. Releases up to v1.10.2 have no ZIP and no count.

### v1.10.2 release review — 31 December 2026

Retain the minimum, Python version and harness/Core pairs from the v1.10.0 review
below. The changes add no dependency or data migration and use only APIs covered by
the minimum suite. The newest harness is still 0.13.375 and the current stable Core is
2026.12.4. [Package record](../validation/v1.10.2.md)

### v1.10.1 release review — 24 December 2026

Retain the minimum, Python version and harness/Core pairs from the v1.10.0 review
below. The fix adds no dependency declaration, setting or data migration; it uses
`aiohttp`, which Home Assistant includes. The newest harness is still 0.13.375 and
the current stable Core is 2026.12.3. [Package record](../validation/v1.10.1.md)

### v1.10.0 release review — 23 December 2026

Retain **HA Core 2026.9.0**, Python 3.14 and the harness/Core pairs
**0.13.363 / 2026.9.0** and **0.13.375 / 2026.10.4**. The new action uses only APIs
covered by the minimum suite. There is no new runtime dependency or saved-data
migration.

The newest harness is still 0.13.375, while Core **2026.12.3** is the current stable
release. A full suite on that version is not claimed. Raise the development pin when
a newer harness is available. [Package record](../validation/v1.10.0.md)

### v1.9.0 release review — 20 December 2026

Retain **HA Core 2026.9.0**, Python 3.14 and the existing harness/Core pairs
**0.13.363 / 2026.9.0** and **0.13.375 / 2026.10.4**. Optional report listeners,
atomic hourly storage, demand publication and guided navigation use APIs covered
by the exact minimum suite. No raised floor, new runtime dependency or published
entry/statistics migration is required. Existing pricing/publication contracts
and source IDs are retained; new features are opt-in.

The upstream review finds [Core 2026.12.3](https://github.com/home-assistant/core/releases/tag/2026.12.3)
(published 19 December) and [harness 0.13.375](https://github.com/MatthewFlamm/pytest-homeassistant-custom-component/releases/tag/0.13.375)
(published 25 October). Keep both retained test environments; a full suite on
current upstream Core is not claimed. Earlier live Core 2026.12.2 evidence is
separate from versioned package tests. API-only compatibility paths are removed
because they never shipped, independently of the Core floor; the existing saved
entry/statistics recovery rules remain. The [package record](../validation/v1.9.0.md)
contains exact-byte, new-install and published-v1.8.2 upgrade/reload/restart results.
Release preparation/publication makes no HA-test changes.

### v1.8.2 candidate review — 3 December 2026

Retain **HA Core 2026.9.0**, Python 3.14 and the existing harness/Core pairs
**0.13.363 / 2026.9.0** and **0.13.375 / 2026.10.4**. The bounded calculation
and state-ownership refactors require no new Core API, adapter removal or
saved-data migration. Settings, entity identities, saved formats, dependencies
and all six dashboard YAMLs are unchanged. Keep #508 deferred.

The upstream review still finds [Core 2026.12.0](https://github.com/home-assistant/core/releases/tag/2026.12.0)
and [harness 0.13.375](https://github.com/MatthewFlamm/pytest-homeassistant-custom-component/releases/tag/0.13.375)
as latest. The accepted newer-Core full-suite gap remains: the earlier
`fdde1cc` live lifecycle check used Core 2026.11.3, while final-package suites
and isolated published-v1.8.1 upgrades use the two retained baselines.
See the [release verification and limits](../validation/v1.8.2.md). Release
preparation and publication make no further HA-test changes.

### v1.8.1 candidate review — 2 December 2026

Retain **HA Core 2026.9.0**, Python 3.14 and the existing harness/Core pairs
**0.13.363 / 2026.9.0** and **0.13.375 / 2026.10.4**, as explicitly approved for
this maintenance candidate. Minute publication uses existing HA entity/timer
and Recorder APIs; it requires no raised floor, adapter removal or saved-format
migration. Keep dependency pins unchanged: #508's Coverage update conflicts
with the retained development harness. The newer-Core full-suite gap and real
export/solar/battery/invoice follow-ups remain disclosed and accepted.

The upstream review found [Core 2026.12.0](https://github.com/home-assistant/core/releases/tag/2026.12.0)
published on 2 December and [harness 0.13.375](https://github.com/MatthewFlamm/pytest-homeassistant-custom-component/releases/tag/0.13.375)
still latest. Retaining the approved environments does not establish a full
suite or live verification on that newer Core.

Both full extracted-package suites and the isolated upgrade/lifecycle checks
passed. Subsequent approvals allowed [PR #534](https://github.com/guslund-jpg/electricity-pro/pull/534)
to be squash-merged as `ef0c2d2` and [v1.8.1](https://github.com/guslund-jpg/electricity-pro/releases/tag/v1.8.1)
to be published as latest stable on 2 December after six green main checks.
Published-source hashes matched the candidate; no additional HA deployment was
performed. The earlier #524 live run on Core 2026.11.3 retains its original scope.
[Release and candidate evidence](../validation/v1.8.1.md)

### v1.8.0 stable review — 1 December 2026

Retain **HA Core 2026.9.0**, Python 3.14, harness **0.13.363 / Core 2026.9.0**
and **0.13.375 / Core 2026.10.4**, plus the compatible PyYAML range. The stable
package changes only the manifest version from the tested b5 runtime. The
maintainer explicitly accepted the newer-Core full-suite gap and automated
actual-Recorder daily/monthly boundary evidence. Real export/solar/battery/
invoice follow-ups remain experimental/open. Keep #487 deferred.

Final published b5 (`ecd1ef5`) passed installation/configuration and scoped live
rounding checks on Core 2026.11.3 at 13:37 CET on 1 December. This extends, not
rewrites, the original candidate's lifecycle evidence. Run both full suites and
normal CI on the versioned stable candidate; publication requires six green
release-commit checks. No Core upgrade or HA deployment is part of this task.
[Stable evidence](../validation/v1.8.md#stable-v180--1-december-2026)

### v1.8.0b5 review — 1 December 2026

Retain **HA Core 2026.9.0** and Python 3.14. The Recorder fixes in #491/#492
use supported calendar/Recorder contracts without a newer Core API. The b5
original candidate changed only the manifest relative to runtime `a8dba9f`;
the final #495 display guard also changes `sensor.py`. Neither changes the
Core contract; #493 changes tests only.

The maintainer explicitly retained the existing environments: harness
**0.13.363 / Core 2026.9.0** and **0.13.375 / Core 2026.10.4**, with the newer-Core
full-suite gap accepted for this release. Keep the compatible PyYAML range and
PR #487's dependency-conflict deferral; no harness or dependency upgrade is made.
Automated Recorder daily/monthly boundary evidence is accepted instead of
another live b5 rollover. Real export/solar/battery/invoice checks stay experimental/open.

The final b5 code passed both full suites (**2,828 tests each**) and six main
checks before publication from `ecd1ef5`. The original b5 candidate `35a7f22`
passed upgrade/reload/restart on Core 2026.11.3 after verified recovery copies.
The final display fix subsequently passed live deployment at 13:37 CET on
1 December after access returned. Keep those builds and scopes distinct. See the
[verification record](../validation/v1.8.md#v180b5-candidate--1-december-2026).

### v1.8.0b4 review — 29 November 2026

Retain **Core 2026.9.0** and Python 3.14 for the candidate prepared from
`c49d7cd`. Readback still identifies stable Core
[2026.11.3](https://github.com/home-assistant/core/releases/tag/2026.11.3) and
[harness 0.13.375](https://github.com/MatthewFlamm/pytest-homeassistant-custom-component/releases/tag/0.13.375).
The installed harness requirement is exactly **homeassistant==2026.10.4**;
the isolated minimum baseline remains harness **0.13.363** / Core **2026.9.0**.
Run both full suites on the versioned b4 candidate. Full integration-suite
coverage on current stable Core 2026.11.3 remains unverified; stable-HA
configuration validation is separate evidence.

After saving before-data, the maintainer approved fresh recovery copies,
installation, separate YAML rollout, merge and pre-release publication after
green checks. Candidate `5aeebd8` passed lifecycle and scoped four-example
dashboard checks on Core **2026.11.3**; these manual checks do not replace the
missing full suite on that Core version. PR #484 was squash-merged as `119ecc8`
and b4 published as a pre-release after all six `main` checks passed, retaining
v1.7.2 as latest stable. Package fingerprints, automated outcomes and remaining
HA gates are in the
[b4 record](../validation/v1.8.md#v180b4-candidate--29-november-2026).

### v1.8.0b3 review — 29 November 2026

Retain **Core 2026.9.0** and Python 3.14. The post-b2 refactors preserve saved
settings, entity identities and stored formats; their current API use requires
no higher floor. The approved retirement of two older installation paths does
not remove saved-entry migrations. Ruff **0.17.6** from #425 is development
tooling and introduces no Home Assistant runtime dependency.

Readback on 29 November still identifies stable Core
[2026.11.3](https://github.com/home-assistant/core/releases/tag/2026.11.3)
and [harness 0.13.375](https://github.com/MatthewFlamm/pytest-homeassistant-custom-component/releases/tag/0.13.375),
which targets **2026.10.4**. Keep that development baseline and the isolated
0.13.363 / Core **2026.9.0** baseline. Run both full suites on the versioned b3
candidate. Full integration-suite coverage on current stable Core 2026.11.3
remains unverified; the stable-HA configuration workflow and older manual
Core 2026.11.2 checks are separate evidence.

After before-data was saved, the maintainer separately approved the local
candidate verification. Upgrade/reload/restart checks have completed; detailed
HA readings and recovery records remain private. These checks are separate
from full-suite coverage. Scoped frontend checks are recorded below; unvisited
branches remain unverified. B3 was subsequently merged and published after
separate approvals; its [publication record](../validation/v1.8.md#beta-publication--29-november-2026)
retains the exact tag and green checks.
Candidate results and remaining gates belong in the
[v1.8 record](../validation/v1.8.md#v180b3-candidate--29-november-2026).

### v1.8.0b2 review — 28 November 2026

Retain **Core 2026.9.0** and Python 3.14. Since v1.8.0b1, integration files
change only in the manifest version; the dashboard and documentation changes
introduce no newer required Core API. Keep native Probatio, saved-data migrations,
setting compatibility and existing entity identities. No further adapter removal
or dependency-pin change is justified. The minimum declaration and CI/tooling
remain consistent.

Current stable Core is
[2026.11.3](https://github.com/home-assistant/core/releases/tag/2026.11.3).
The latest [harness release, 0.13.375](https://github.com/MatthewFlamm/pytest-homeassistant-custom-component/releases/tag/0.13.375),
still pins Core **2026.10.4**. Retain that development baseline and the isolated
0.13.363 / Core **2026.9.0** baseline; run both complete suites on the versioned
b2 candidate. A full automated integration suite on current stable Core
2026.11.3 remains unverified. Earlier manual Core 2026.11.2 results do not close
that gap.

The maintainer approved preparing, merging and publishing b2 while leaving the
HA test instance unchanged. No new b2 upgrade/reload/restart smoke test is run;
retain b1 lifecycle results under their original build. Candidate results and
remaining beta gates are recorded in the [v1.8 record](../validation/v1.8.md).

### v1.8.0 beta review — 21 November 2026

Retain **Core 2026.9.0** and Python 3.14. The new fixed-price export, monthly
cost statistics/archive and dashboard scope uses interfaces exercised by the
minimum-Core suite; no newer required API was identified. Retain native
Probatio, saved-setting overlays, source-scoped history migrations and existing
entity identities. This release scope justifies no further compatibility-adapter
removal. `hacs.json`, the minimum pin, CI and tooling keep the existing floor.

Current stable Core is
[2026.11.2](https://github.com/home-assistant/core/releases/tag/2026.11.2).
The latest [harness release, 0.13.375](https://github.com/MatthewFlamm/pytest-homeassistant-custom-component/releases/tag/0.13.375),
still targets Core **2026.10.4**. Retain it and the isolated 0.13.363 / Core
2026.9.0 baseline. The configured test instance runs Core 2026.11.2; its manual
checks are separate from a full automated suite on that version, which remains
unavailable with the current harness pin. Exact candidate test/package results
and remaining gates belong in the [v1.8 record](../validation/v1.8.md).

### Baseline review — 5 November 2026

Retain the Core **2026.9.0** minimum: the scoped consolidation work introduces no
API requiring a newer floor. The switch to native Probatio and removal of the
schema adapter shipped in v1.7.0. Older saved settings, storage formats and flow compatibility
are separate contracts; a newer Core floor alone does not justify removing them.

Current stable Core is [2026.11.0](https://github.com/home-assistant/core/releases/tag/2026.11.0).
The latest [published test harness, 0.13.375](https://github.com/MatthewFlamm/pytest-homeassistant-custom-component/releases/tag/0.13.375),
also listed on [PyPI](https://pypi.org/project/pytest-homeassistant-custom-component/),
still targets Core **2026.10.4**. Retain that development pin and the separate
0.13.363 / Core 2026.9.0 minimum pin until a matching current-Core harness is
available and validated. Do not force an incompatible Core override.

Full automated integration coverage on Core 2026.11 remains pending. The stable
HA configuration workflow validates only the minimal YAML fixture; it does not
load an Electricity Pro entry. The maintainer-reported 2026.11 compatibility check
is recorded in the [v1.7.0 notes](../releases/1.7.0.md#candidate-smoke-review--5-november-2026)
and does not establish a full suite on that version. Recheck the harness and
current stable Core during release preparation.

### v1.7.2 review — 7 November 2026

Retain **Core 2026.9.0** and Python 3.14. The maintenance scope reorganizes
existing configuration and display resources; it introduces no API that requires
a higher floor. Native Probatio is already used. The former setup submission
paths and saved-area/settings fallbacks protect existing callers and saved data,
so the supported-Core floor does not make them obsolete. No additional
HA-version adapter removal is justified by this patch.

The latest stable Core was rechecked as
[2026.11.0](https://github.com/home-assistant/core/releases/tag/2026.11.0).
[PyPI](https://pypi.org/project/pytest-homeassistant-custom-component/) still lists
harness **0.13.375** as the latest release, targeting Core **2026.10.4** in its
[package metadata](https://pypi.org/pypi/pytest-homeassistant-custom-component/json).
Keep that development pin and the isolated 0.13.363 / Core 2026.9.0 minimum pin.
The full suites pass 1,801 tests on each baseline with Python 3.14.6.
Full automated integration coverage on 2026.11 remains a separate gap; the
maintainer's 2026.11 UI/runtime checks and the minimal stable-HA YAML workflow
are different evidence. See the [v1.7.2 record](../releases/1.7.2.md).

### Home Assistant 2025.9 compatibility investigation

The minimum remains **Home Assistant Core 2026.9.0** and Python 3.14.
Lowering it would add a Python runtime and older Core interfaces to maintain
and verify at each release. The following findings are recorded for a future
review of that tradeoff.

- The same `import voluptuous` can use Voluptuous on Core 2025.9 and Probatio on
  Core 2026.9. Home Assistant provides the alias on startup. A shared import
  module can expose Probatio types to mypy while using that alias at runtime.
  See the [Home Assistant validation-engine announcement](https://contributors.home-assistant.io/blog/2026/09/30/probatio-validation-engine/).
- Python 3.13 needs parentheses around the exception types in 25 `except`
  clauses in the reviewed source. This syntax change preserves behavior.
  See [PEP 758](https://peps.python.org/pep-0758/).
- The private storage write method used by `_StatisticsStore` receives
  `path, data` on Core 2025.9 and `data` on Core 2026.9. A compatibility
  change must keep Recorder publication tied to a successful checkpoint write.
- Forecast window sensors need an ID suggestion understood by both Core
  versions. The prototype used the entity's initial `entity_id` so dashboards
  resolve the same IDs, while the entity registry keeps existing IDs.

In a temporary copy of `490083a`, the prototype and test harness adaptations
passed **2,094 tests per baseline** on Core **2025.9.0** (Python **3.13.18**,
harness **0.13.277**) and Core **2026.9.0** (Python **3.14.6**,
harness **0.13.363**). Coverage included Recorder, restart restoration and
entity identity. A separate typed prototype passed mypy and 78 focused tests
on each Core version. The investigation did not include a live upgrade or
dashboard rendering on Core 2025.9.

If the minimum is reconsidered, add both Core baselines to CI and verify an
upgrade from Electricity Pro v1.6.0 on a separate Core 2025.9 installation.
Check history, entity IDs and the cost chart there before changing the
declared minimum.

## Check scope and documentation

`./scripts/validate.sh` checks YAML, JSON, Python syntax, unique IDs and repository
policy. CI additionally runs Markdown lint using the repository's
`.markdownlint.json` settings and Python lint and formatting with the commands above.
The pinned Ruff version is installed from `requirements-dev.txt`; its rules and
Python target are in `ruff.toml`. The local pre-commit hooks run the same full
Python scope. Activate the development environment before committing, and
reinstall requirements after tool-version updates.

### Python lint baseline

The **Repository quality** CI check fails when Ruff reports a violation in
`custom_components/`, `tests/` or `scripts/`. It does not auto-fix files.
The explicit baseline is:

- `E4`: import/statement structure;
- `E7`: statement and comparison mistakes;
- `E9`: runtime/syntax-related errors;
- `F`: Pyflakes checks, including unused imports/locals and undefined names;
- `PLE`: the stable Pylint error category, including invalid special methods and
  logging-format argument mismatches;
- `C901`: function complexity above **20**, configured once through
  `[lint.mccabe] max-complexity = 20` in `ruff.toml`;
- `B`: the stable flake8-bugbear family, including `B905`'s explicit `zip()`
  length contracts;
- `UP017`: use the standard library's `datetime.UTC` alias for `datetime.timezone.utc`;
- `UP035`: replace deprecated standard-library imports for the configured Python target;
- `UP037`: remove unnecessary quotes from type annotations for the Python 3.14 target;
- `SIM102`: combine unnecessarily nested conditions while preserving short-circuit order;
- `SIM117`: combine unnecessarily nested consecutive context managers;
- `S102`/`S307`: flag Python `exec()` and `eval()` calls;
- `S506`: flag unsafe YAML loading;
- `S602`: flag subprocess calls with `shell=True`;
- `RUF001`/`RUF002`/`RUF003`: check ambiguous Unicode in strings, docstrings and comments;
- `RUF005`: use unpacking when combining collection literals with known types;
- `RUF007`: use `itertools.pairwise()` for successive pairs of elements;
- `RUF012`: avoid unintentionally shared mutable class defaults;
- `RUF043`: make regex intent explicit in `pytest.raises(match=...)` patterns; and
- `RUF100`: remove `noqa` directives that do not suppress an enabled rule violation.

The ceiling applies to all three source directories, including test fixtures
and helper functions. The normal local command, pre-commit and Repository quality
CI use the same configuration; no extra CI-only rule selection or threshold is
needed. A function at 20 passes; one at 21 fails the lint check. Lowering the
ceiling further is a separate reviewed change.

PLE uses the same full local, pre-commit and CI scope with preview disabled.
It checks correctness errors, such as a constructor returning a value or a log
message receiving too many arguments. Other Pylint categories remain separately
reviewed selections. See Ruff's
[constructor-return](https://docs.astral.sh/ruff/rules/return-in-init/) and
[logging-argument](https://docs.astral.sh/ruff/rules/logging-too-many-args/) explanations.

PLR0915 remains unselected. Statement count is a separate length heuristic from
the control-flow complexity enforced by C901. Preserve cohesive schema field
assembly and complete Recorder/restart test scenarios. Refactor by responsibility,
including the [coordinator ownership work](https://github.com/guslund-jpg/electricity-pro/issues/476),
then revisit PLR0915 in a separate reviewed change. Keep C901 at 20, without
raising the statement limit or introducing blanket suppressions to meet it. See
[Ruff's PLR0915 explanation](https://docs.astral.sh/ruff/rules/too-many-statements/).

The B family checks common programming pitfalls, such as a mutable default list
that accidentally retains values between calls (`B006`), functions that capture
a loop variable's final value (`B023`), and jumps from `finally` blocks that can
silence exceptions (`B012`). These checks help prevent mistakes; they do not prove
that a flagged construct is unintended or that passing code is correct.
See Ruff's [B006](https://docs.astral.sh/ruff/rules/mutable-argument-default/) and
[B023](https://docs.astral.sh/ruff/rules/function-uses-loop-variable/) explanations.

The same B rules apply to integration code, tests and scripts. Ordinary test
assertions remain allowed; no blanket test exceptions are needed. Use the pinned
Ruff version with preview disabled, and review additional rule families separately.

UP017 applies to the same three source directories. `UTC` and `timezone.utc` refer
to the same timezone object, preserving instants and offset conversions. Keep
other uses of `timezone`, such as the `timezone(timedelta(hours=2))` constructor
used to test matching timestamps with different offsets. See
[Ruff's UP017 explanation](https://docs.astral.sh/ruff/rules/datetime-timezone-utc/).

UP035 uses the same scope. Import `Callable` from `collections.abc`, preserving
the existing callback signatures and `GridFeeAt` alias. Keep unrelated imports,
such as `Literal`, in `typing`. See
[Ruff's UP035 explanation](https://docs.astral.sh/ruff/rules/deprecated-import/).

UP037 relies on the existing Python 3.14 floor, where deferred annotation
evaluation permits factory return types to refer to their own class without
quotes. Python 3.13 would require quotes or postponed evaluation for these forward
references. Keep the existing evaluation mode and factory logic. Verify imports
and `typing.get_type_hints` resolution; raw return annotations become class objects
instead of strings, while saved dictionary formats remain unchanged. See
[Python 3.14's annotation changes](https://docs.python.org/3.14/whatsnew/3.14.html).
Review other UP rules separately.

SIM102 uses the same full local, pre-commit and CI scope. Review condition merges
manually: preserve left-to-right short-circuit evaluation, parentheses and error
precedence. Keep missing-value checks before attribute reads, and retain meter
validation and reset-flag calculations. The pinned Ruff version marks these
autofixes unsafe with preview disabled. See
[Ruff's SIM102 explanation](https://docs.astral.sh/ruff/rules/collapsible-if/).

SIM117 uses the same full local, pre-commit and CI scope. Combine consecutive
context managers in a parenthesized `with` block, preserving their left-to-right
entry and reverse cleanup order. Preserve the existing order of mock patches and
`pytest.raises`, along with the expected exception type, message match and
assertions. See
[Ruff's SIM117 explanation](https://docs.astral.sh/ruff/rules/multiple-with-statements/).
Review other SIM rules separately.

S102/S307/S506/S602 use the same full local, pre-commit and CI scope. Keep YAML
loading safe and subprocess arguments explicit. Ordinary assertions and the
existing argument-list test subprocess helpers remain allowed; S101/S603/S701
are unselected and require contextual review. Review other S and Pylint rules
separately. See Ruff's explanations of
[exec](https://docs.astral.sh/ruff/rules/exec-builtin/),
[eval](https://docs.astral.sh/ruff/rules/suspicious-eval-usage/),
[YAML loading](https://docs.astral.sh/ruff/rules/unsafe-yaml-load/) and
[shell subprocesses](https://docs.astral.sh/ruff/rules/subprocess-popen-with-shell-equals-true/).

RUF001/RUF002/RUF003 use the same full local, pre-commit and CI scope. The only
allowed confusable character is EN DASH (`–`, U+2013), configured through
`lint.allowed-confusables`. It is intentional in time ranges such as
`13:00–13:15`, including DST clock labels. Preserve these display strings and
explanatory text; other confusable characters remain subject to the checks.
Review any further character exception separately. See
[Ruff's allowed-confusables setting](https://docs.astral.sh/ruff/settings/#lint_allowed-confusables).

RUF005 uses the same full local, pre-commit and CI scope. Review replacements
manually: confirm the operands are built-in lists or tuples, and preserve the
result type, element identity and order. Keep test assertions intact. Ruff marks
autofixes unsafe because custom addition and iteration can differ. See
[Ruff's RUF005 explanation](https://docs.astral.sh/ruff/rules/collection-literal-concatenation/).

RUF007 uses the same full local, pre-commit and CI scope. Review replacements
manually: confirm the sequence is a built-in list that is not mutated during
iteration. Preserve pair order, empty/singleton behavior, validation and early
returns. Keep B905's explicit `zip()` contracts for other pairing operations.
Ruff marks these autofixes unsafe for custom slicing and attached comments. See
[Ruff's RUF007 explanation](https://docs.astral.sh/ruff/rules/zip-instead-of-pairwise/).

RUF012 uses the same full local, pre-commit and CI scope. Initialize entity-owned
mutable metadata in `__init__`. Preserve HA's list-based enum options contract,
including the values and order. Reserve `ClassVar` for deliberately shared state
compatible with the base class's type contract. See
[Ruff's RUF012 explanation](https://docs.astral.sh/ruff/rules/mutable-class-default/).

RUF043 uses the same full local, pre-commit and CI scope. For intentional regexes
in `pytest.raises(match=...)`, use raw strings; for literal text containing regex
metacharacters, escape them or use `re.escape()`. Preserve the intended matching
behavior rather than escaping deliberate wildcards. See
[Ruff's RUF043 explanation](https://docs.astral.sh/ruff/rules/pytest-raises-ambiguous-pattern/).

RUF100 uses the same full local, pre-commit and CI scope. Keep applicable
suppressions, explanatory text and other tools' directives when removing stale
comments. `SLF001` remains disabled: tests may continue to inspect internal state.
Check trailing comments before applying fixes. See
[Ruff's RUF100 explanation](https://docs.astral.sh/ruff/rules/unused-noqa/).
Review other RUF rules separately.

After the coordinator/persistence and CostLedger refactors (#455–#457), production
code already met this ceiling. Before enabling C901, the remaining test helpers
were split without changing sensor metadata, fixture arguments or confirmation
order:

| Function | Before | After |
| --- | --- | --- |
| `setup_electricity_pro` | 28 | 19 |
| nested `_setup` | 27 | 18 |
| `configure_settings` | 21 | 17 |

The extracted optional-sensor and follow-up-confirmation helpers have complexity
3 and 5 respectively. No staged exceptions or C901 suppressions are needed.
Any later threshold reduction remains separate work.

B905 uses the same full local, pre-commit and CI scope, without exceptions.
Choose the length contract deliberately rather than applying an unsafe blanket
fix. The initial audit resolved ten production calls and five test calls:

| Calls | Contract |
| --- | --- |
| `base_load`, `cost_ledger`, `export_statistics`, `forecast`, `forecast_insights`, `variable_cost_statistics`; two in `markup_estimate` | `strict=False`: adjacent pairs from a list and its shifted tail. |
| Current and voltage phase descriptions in `sensor` | `strict=True`: each fixed L1/L2/L3 label has one configuration key and reader. |
| Two in `test_base_load`; one each in `test_coordinator`, `test_markup_estimate`, `test_sensor` | `strict=True`: fixed equal-sized day/value or price/market test data. |

The eight adjacent-pair calls intentionally stop at the shorter tail. Empty or
singleton input produces no pairs; the final point supplies the preceding end
without creating a new interval or guessing an end. Existing validation still
decides whether those inputs are acceptable. Phase descriptions must cover all
three phases in order; a length mismatch is a programming error and raises rather
than silently dropping a phase. The markup test's two lists are generated by the
same five-iteration loop; production markup matching still uses exact UTC
boundaries and leaves the final unmatched start unpriced.

No module-wide or test-wide suppressions are configured. Ruff's normal
generated-directory and Git-ignore handling still applies; the three explicit
source directories are checked in full, not just changed lines. Do not hide
tracked source files behind ignore patterns. Any necessary future suppression
must be narrowly scoped and explain its reason.

Review fixes rather than running unsafe automated fixes. In tests, seemingly
unused imports can register fixtures; preserve intentional side effects.
See [Ruff's rule-selection guidance](https://docs.astral.sh/ruff/linter/#rule-selection).
These checks complement, not replace, pytest.

<!-- Preserve incoming links to the former pilot heading. -->
<!-- markdownlint-disable-next-line MD033 -->
<a id="strict-type-checking-pilot"></a>

### Strict type-checking

The **Repository quality** job and local pre-commit hook also run
`python -m mypy --config-file mypy.ini`. The checker is pinned in
`requirements-dev.txt`; use Python 3.14 and run from the repository root.
Do not append file paths to the normal command: `mypy.ini` selects the entire
`custom_components/electricity_pro` package. New modules are discovered
automatically, without updating a file list. Tests and scripts are outside this
type-checking scope.

The current strict scope is:

| Module under `custom_components/electricity_pro/` | Checked contract |
| --- | --- |
| `exceptions.py` | HA-independent known validation failures and explicit action translation keys |
| `statistics.py` | Remaining-cost projection and optional Decimal values |
| `pricing.py` | Price/component/VAT enums and immutable metadata |
| `grid_tariff.py` | Grid tariff fields, date/time boundaries and fee selection |
| `adaptive_price.py` | Live price/scope observations, comparable history, adaptive thresholds and forecast refinement |
| `good_time.py` | Fixed/adaptive decisions over normalized inputs and explicit time |
| `settings.py` | Saved-data/options overlay with explicit clearing and no normalization |
| `base_load.py` | Live base-load observations, duration-weighted power, base-load estimates and bounded power history |
| `timing_score.py` | Live consumption-timing observations, completed-day result ownership, scores, matched intervals and bounded timing history |
| `statistics_engine.py` | Cumulative counters, calendar periods and persisted snapshots |
| `statistics_storage.py` | Ordered checkpoint adapters, scope predicates, narrow invalid-payload handling and dump omission |
| `history_storage.py` | Runtime narrowing of stored history values |
| `flow_compatibility.py` | Normalized power observations and the supported diagnostic result statuses |
| `energy_flows.py` | Directional lifetime counters and their persisted state |
| `export_observation.py` | Accepted export intervals, saved fixed-price selection and transient pricing results |
| `export_compensation.py` | Signed fixed-price valuation of measured export intervals |
| `export_price_config.py` | Validated export declarations and saved price-period boundaries |
| `export_ledger.py` | Scoped export bookings, replay markers and current/closed calendar-period checkpoints |
| `export_statistics.py` | Checkpointed export sensor values, partial coverage and ordered calendar publication |
| `export_tracker.py` | Export runtime ownership, compatible checkpoints and ordered acknowledgement callbacks |
| `flow_sources.py` | Explicit source bindings, normalized readings and freshness checks |
| `cost_ledger.py` | Observed cost allocation, currency resets and validated persisted totals |
| `cost_display.py` | Signed display-rounding reconciliation against the gross total |
| `monthly_cost_archive.py` | Validated monthly cost snapshots, late bookings and durable archive state |
| `recorder_periods.py` | Shared local-period metadata for Recorder resets |
| `variable_cost_statistics.py` | Ordered variable-cost publication periods and validated checkpoints |
| `nordpool.py` | Native action response validation, interval normalization and delivery dates |
| `forecast.py` | Forecast interval validation, delivery-date cache/publication, complete-day averages and serialization |
| `calculations.py` | Supplier/effective pricing, VAT conversion and cost arithmetic |
| `forecast_insights.py` | Continuous price windows and duration-weighted two-hour trend |
| `coordinator.py` | Explicit provider inputs, field-specific result updates, flow metadata and persisted flow scope |
| `__init__.py` | Integration lifecycle and action dispatch to the selected loaded coordinator |
| `binary_sensor.py` | Good Time entity state, explanatory attributes and numeric settings |
| `device.py` | Fresh, entry-scoped Home Assistant device metadata |
| `sensor.py` | Sensor registration, phase readers, availability and entity attributes |
| `provider.py` | Optional source states, unit normalization and configured adjustments |
| `data.py` | Immutable source/context/result contracts and the grouped published snapshot |
| `source_adapters.py` | Registry metadata, per-home Tibber discovery and capability mappings |
| `const.py` | Shared integration constants and defaults |
| `household_cost.py` | Calendar-based fixed-fee accrual and missing-fee metadata |
| `markup_estimate.py` | Matched Tibber/Nord Pool intervals and validated price responses |
| `pricing_config.py` | Saved price semantics and VAT normalization |
| `vat_suggestions.py` | Confirmed VAT assistance shared by setup and options flows |
| `workday.py` | Public Workday action responses and non-working dates |
| `config_flow.py` | Setup/options steps, typed selectors and confirmed forecast estimate navigation |
| `measurement_config.py` | Shared measurement selection, source validation and energy-period confirmation |
| `market_config.py` | Shared native Nord Pool selection, area resolution and inherited metadata display |
| `supplier_config.py` | Shared supplier declarations, fees, explicit clears and VAT/estimate navigation |
| `grid_config.py` | Shared grid tariff selection, clearable charges and schedule validation |
| `production_config.py` | Shared optional-source selection, draft installation review and scoped clears |
| `insight_config.py` | Shared Good Time method review, applicable controls and scoped numeric validation |
| `review_config.py` | Read-only setup/options overview and pricing-contract coverage |

The calculation modules form a pure dependency graph: `good_time.py` uses
`adaptive_price.py`, which uses `pricing.py`. `flow_sources.py` also uses Home
Assistant's typed state API; `nordpool.py` uses its service API and datetime
parser, plus the forecast interval model. `calculations.py` uses Home Assistant's
energy-unit constants. The coordinator and integration setup use Home Assistant's
entry, lifecycle and service APIs. Sensors, the Good Time entity and device metadata helper
use Home Assistant's entity and device APIs. The provider uses typed Home Assistant
states; source discovery accepts a registry-field protocol. The remaining checked modules depend
only on the standard library and each other. Mypy follows
imports normally and does not ignore missing imports or errors. Strict mode,
`disallow_any_unimported` and unused-configuration warnings are enabled; the
checked scope runs without an incremental cache. The extracted Good Time result
uses an explicit attribute-value union; calculation behaviour is unchanged.

The three history/statistics modules accept stored records as
`Mapping[str, object]`. Shared readers check string, decimal, array and record
shapes before the owning model validates dates, finiteness, ranges and consistency.
The base-load history writer has an explicit `TypedDict` result. Storage format
and calculations are unchanged; malformed collection shapes are now rejected
explicitly. Runtime validation and JSON round-trip tests remain necessary:
annotations alone do not validate stored data. Strict mode does not prohibit
explicit `Any` elsewhere in the checked scope.

The Nord Pool boundary builds a validated list of interval mappings before
normalization, then narrows timestamps and numeric prices at runtime. Boolean
prices and invalid inferred area names are rejected explicitly. Valid negative
prices, MWh-to-kWh conversion, configured area/currency selection and native
service errors retain their existing behaviour.

The forecast-insight result limits price direction to `rising`, `falling` or
`stable` with a `Literal` union. The two-hour boundaries, duration weighting,
inclusive symmetric 2% tolerance, missing-coverage handling and window selection
are unchanged. Existing forecast and calculation tests verify runtime behaviour;
the explicit CI scope protects these contracts on future changes.

The flow-compatibility result uses a `Literal` union of supported diagnostic
statuses, so misspelled or newly introduced statuses require an explicit contract
update. Input declarations remain strings: unknown or invalid declarations must
still reach the existing runtime validation. The coordinator's diagnostic payload
also has an explicit `TypedDict`, with a required status and optional explanatory
fields. Its sensor caller is checked without changing availability or calculations.

Directional energy counters also read `Mapping[str, object]` and write an explicit
`TypedDict`. Shared string/decimal readers narrow stored values before existing
period, total, timestamp and reset-generation validation. The eight-field storage
format, accepted numeric scalars, accumulation, rollover and reset behaviour are
unchanged. Tests cover JSON round trips, malformed shapes and missing fields.

The flow-source reader accepts `Mapping[str, object]`, narrowing entity bindings
and unit metadata to strings. Non-string bindings are treated as unconfigured;
non-string units cannot produce measured readings. Compatibility declarations
remain unmodified for the diagnostic's runtime validation. Valid bindings,
unit conversion, receipt-time provenance, and the 300-second power / 900-second
energy freshness limits are unchanged. Tests cover all three channels, malformed
inputs, availability and exact freshness boundaries.

Integration setup now joins the checked scope; there are no `follow_imports = skip`
overrides. Action handlers narrow `runtime_data` to the coordinator after checking
the entry's domain and loaded state. Setup owns that runtime-data assignment.
Action schemas use Probatio directly, provided by Core 2026.9 and newer.
No cross-version schema adapter or separately pinned runtime validator is needed.
Tests exercise the entry guards and schema validation on supported Core versions.
Explicit namespace-package bases keep module names consistent with repository
imports.
See [mypy import handling](https://mypy.readthedocs.io/en/stable/running_mypy.html).

Coordinator result replacements use a field-specific `TypedDict`. Tests check
its exact 30-field match to `IntegrationResults` and independently recorded
pre-migration field types, retaining the ten narrower Decimal update annotations
without losing optional snapshot values. `ElectricityProData` holds explicit
readings/context/results groups; action overlays replace nested results only.
The old 51-field publication fixtures remain unchanged as test-only comparison
oracles, with explicit paths into the grouped model. Production has no flat view,
dynamic field forwarding or compatibility re-export. Flow metadata
and persisted scope are typed without changing saved formats. Compatibility
declarations remain untrusted objects until runtime validation, including
non-string and unhashable values. Public forecast action responses have explicit
`TypedDict` contracts, including their interval rows. A JSON round-trip test and
an exact payload assertion protect their existing wire format. One documented
cast bridges the nested typed lists to Home Assistant's generic `ServiceResponse`;
it is not used to validate untrusted input.

Settings merging preserves the input value type. Pricing metadata accepts
`object` values and validates strings before constructing enums; malformed values
return no metadata. Coordinator source, scope and entity-attribute mappings use
`object` where their values are intentionally heterogeneous.

Sensor registration explicitly accepts the different sensor subclasses. Phase
readers use named snapshot fields rather than dynamic attribute lookup, with
availability bound to the same reader. Tests exercise all six phases independently,
including zero, unavailable readings and recovery. Entity attribute dictionaries
use `object` values rather than `Any`; this does not validate their runtime contents.

The conditional Next inexpensive window entity also listens for coordinator
updates until comparable forecast prices allow its registration. Empty startup
data stays pending; known incompatible pricing keeps the existing migration
policy. Registration happens once per platform setup, preserves user-disabled
choices, and removes its listener on unload. Runtime price calculations stay in
the coordinator. See [forecast recovery](../reference/forecast-retrieval.md#startup-and-entity-recovery).

Provider normalization explicitly checks missing states before reading attributes.
Unit metadata enters as `object` and is narrowed where strings are required;
malformed units cannot become measured readings. Tests cover missing states,
non-string units and discovery entries with missing or unrelated registry metadata.
Valid unit conversions, pricing and per-home discovery behaviour are unchanged.

Supporting helpers retain explicit `Any` for heterogeneous Home Assistant form
and settings dictionaries. The VAT helper shares Home Assistant's base flow
contract, types its navigation state and results, and uses one documented cast
for dispatch back to a named setup/options step. Existing flow tests cover both
paths, confirmation, manual escape and preservation of saved rates. Tibber price
rows enter as objects and must be mappings before their fields are validated.

The main configuration flow is also checked. Selector choices and form fields
use Home Assistant's selector types; estimate steps share its base flow contract.
Missing pending estimate settings return to forecast pricing, while missing
Tibber sources are rejected without requesting an estimate. Registry fields are
read-only protocol properties, matching their use during discovery.
Heterogeneous framework form/settings dictionaries deliberately retain explicit
`Any`; individual values are narrowed where needed.

The remaining explicit `Any` boundaries are deliberate limits of this scope:

- Home Assistant form/settings dictionaries contain heterogeneous framework
  selectors and submitted values. Runtime validation still owns input checking.
- The coordinator's `Store` payload and `_statistics_data` aggregate optional
  snapshots from several persistence schemas, including older saved formats.
  Component restore routines retain their runtime checks; the aggregate is not
  asserted to be a fully validated typed object.
- Adaptive price history serialization/restoration retains dynamic dictionaries
  for its nested persisted scope and observations. Its restore checks and tests,
  rather than these annotations, guard malformed saved data.

These exceptions do not establish that every persisted value is validated. A
complete typed persistence schema would be separate work. Strict checking covers
the entire integration package; explicit `Any` boundaries still require runtime
validation. Passing mypy is not a claim of additional manual Home Assistant testing.

### Python formatting

The **Repository quality** job and local pre-commit hook check formatting across
`custom_components/`, `tests/` and `scripts/` using the pinned Ruff formatter.
The policy in `ruff.toml` uses 88 columns, double quotes, spaces and LF endings.
Its Python 3.14 syntax target matches the minimum supported Home Assistant
environment and the main development environment.
Both checks are read-only: they report formatting differences without changing files.

To apply formatting locally, run:

```bash
python -m ruff format custom_components tests scripts
```

Review the resulting diff and run the full tests. Keep broad mechanical formatting
changes separate from calculation or other behaviour changes. The formatter uses
the same normal generated-directory and Git-ignore handling as the lint check.

### Further typing

The bounded formatting and incremental typing work was completed in
[#287](https://github.com/guslund-jpg/electricity-pro/issues/287).
The agreed module list includes the main configuration flow. The boundary review
and remaining exceptions are documented above. Its completion included formatting,
lint, strict typing, repository validation and behavioural tests on both pinned
Home Assistant environments. This does not establish that every framework-supplied
`Any` was eliminated or that the entire test suite is strictly typed. Further
persistence schema work and unrelated refactoring should be tracked separately.

### Documentation and fixture checks

For documentation-only changes, check relative links and headings, run repository
validation and require the normal CI checks. Update the architecture and sensor
catalogue whenever module ownership or entity semantics change.

The HA configuration workflow validates the minimal `config/` fixture directly.
It does not install example packages or exercise the Python integration's config
flow or runtime. Those behaviours belong to pytest and development-instance tests.
The repository policy check rejects provider-specific entity references in the
maintained `examples/dashboards/`; dashboard templates also have dedicated tests.

`python scripts/check_repository.py` excludes only Git-ignored `test-results/`
verification output; tracked files there are still checked. Forbidden filenames
outside that area are rejected even if ignored. Without a verified Git exclusion,
the check scans all local files. Use `--include-verification` to inspect the local
verification area too. Both modes are read-only: they do not remove artifacts,
and a pass does not establish that local files contain no sensitive data.

## Development instance

Deploy only to a separate development Home Assistant instance. Before every restart:

```bash
ha core check
```

## Defining a capability

Before implementation, document its purpose, inputs, outputs, calculation,
edge cases, architectural ownership, required tests and documentation impact.
Use the [design proposal template](design-proposal-template.md) for substantial
changes and the [ADR index](../adr/README.md) for lasting decisions.
