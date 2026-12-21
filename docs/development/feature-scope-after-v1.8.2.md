# Feature scope after v1.8.2

**Historical decision: 16 December; development-price removal approved 19 December 2026.**
The table and transition plan below record the pre-release scope. Retained
runtime features shipped in [v1.9.0](../releases/1.9.0.md) on 20 December;
quarter-hour calculation remains inactive and API/invoice work remains parked.
The earlier beta hold is historical. See the [roadmap](../../ROADMAP.md) for
current plans and the [release verification](../validation/v1.9.0.md) for results.

## Retained and parked features

| Feature | Decision/status | Main modules | Saved state | Settings |
| --- | --- | --- | --- | --- |
| Manual grid charges | Retain | `grid_config.py`, `grid_tariff.py`, `grid_menu.py` | Config entry/options and statistics checkpoint | Grid → manual charges |
| Hourly import | Retain, opt-in experimental | `hourly_import.py`, `import_blocks.py`, `hourly_import_source.py`, `hourly_import_storage.py` | Independent hourly-import store | Grid → measurements and demand charge → measurements |
| Demand estimate | Retain, opt-in experimental; pause expansion | `demand_tariff.py`, `demand_tariff_config.py`, `demand_preview.py`, `demand_publication.py` | Config entry/options; committed hours | Grid → measurements and demand charge → tariff |
| Quarter-hour calculation | Retain pure foundation, inactive | `quarter_hour_import.py`, shared `import_blocks.py` | No HA collection/store | None |
| Eltariff API setup | Parked | Acquisition, normalization and dialogs on reference branch | Existing import evidence remains untouched | No fetch, operator/tariff, import or activation screens |
| Confirmed development prices | Removed before beta; never released | Code retained on the reference branch | Remove API-only test metadata once; retain other checkpoint sections | Manual charges only |
| Invoice reconciliation | Parked in this change | Archived `invoice_reconciliation.py`, `grid_invoice_input.py`, `invoice_action.py` | No own store; response only | Removed `reconcile_grid_invoice` HA action |

The retained stores are `electricity_pro.<entry_id>.statistics` and
`.hourly_import`, separate from Recorder history. Removing development prices
is a targeted operation on the one test installation, not a general migration or
a statistics reset. Existing entity identities and closed-month variable amounts
are retained. Dormant `.eltariff_imports` evidence may remain as an unused file;
the integration does not read or write it.
Demand estimates remain separate from cost totals and retain their existing
measurement-gap and provisional billing-calendar limits.

## Preserving the work

[Reference branch: `codex/parked-eltariff-invoice-20261216`](https://github.com/guslund-jpg/electricity-pro/tree/codex/parked-eltariff-invoice-20261216)
preserves the complete implementation, tests and documentation at `63514e2`.
Keep it frozen as evidence; it is not a second maintained product or a merge
target. Resume from then-current `main`, reuse the relevant code and verify it
against current dependencies and requirements. API and invoice work can be
reintroduced independently.

The [historical invoice action](../reference/invoice-reconciliation.md) and
[comparison contract](invoice-reconciliation.md) retain their original file
addresses and evidence; their examples no longer describe an available action.

## Development-price exit decision

The API and invoice work never shipped in an official release. Remove the
remaining `saved_grid_prices.py`, `saved_grid_tariff.py` and `grid_prices.py`
readers, confirmed-draft recovery, imported-price filters and coordinator
transaction. Normal manual high/low pricing, fixed monthly accrual, hourly
collection, demand estimates and the inactive quarter calculation remain.
No general compatibility layer or month/year closing wait is required.

For the test installation, confirm the active values, take a limited recovery
copy and replace the saved API selection with manual transfer, tax and monthly
fixed fees. The agreed starting values are 0.23/kWh, 0.45/kWh and 205/month,
including VAT (2460/year divided by 12). Remove only API-specific entry and
checkpoint metadata. Keep booked variable costs and their manual configuration
scope coherent; an older API segment must not reset unrelated state on restart.
The current month's fixed-fee estimate may change to normal monthly accrual.

Preserve energy totals, lifetime-counter baselines, completed hour blocks and
their source/epoch, closed archives, entities and Recorder history. Do not delete
or rebuild the statistics store or database. Verify offline transformation and
manual startup/reload, then compare live preservation evidence after deployment.
The transition is authorized separately from release; beta remains on hold.

Reconsider API setup after the April 2027 review when operator coverage and tariff
selection offer a clear benefit over manual entry. More providers alone do not
prove a simpler setup; require usable tariff names, complete fee evidence and
explicit validity. Reconsider invoices only for a concrete comparison need.
Keep [#165](https://github.com/guslund-jpg/electricity-pro/issues/165) open.

## Historical parking verification

HA Core 2026.10.4, Python 3.14; GitHub CI is checked separately:

| Change | Tests | Line / branch coverage |
| --- | --- | --- |
| Invoice removal | 3,772 full-suite tests | 97.23% / 92.73% |
| API parking | 3,594 full-suite tests; 11 focused menu checks including retained Markdown escaping | 97.48% / 92.95% |

Tests cover manual custom/Tibber setup without API calls, read-only summaries in
both languages, cancel/save/write failure, confirmed-draft/crash recovery,
unchanged dormant evidence, saved price changes, restart and month rollover.
Existing hourly/demand/quarter and accounting tests remain. Ruff, typing (73
source files after API parking), repository, Markdown and local-path checks passed.
No live HA contact, deployment, history rewrite or beta publication was performed.
