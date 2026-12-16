# Feature scope after v1.8.2

**Decision: 16 December 2026.** Simplify the next release around manual setup.
Beta remains on hold; this decision does not change the HA test installation.
The features below were developed after v1.8.2 and have not been released.
Existing released functionality is unaffected.

## Retained and parked features

| Feature | Decision/status | Main modules | Saved state | Settings |
| --- | --- | --- | --- | --- |
| Manual grid charges | Retain | `grid_config.py`, `grid_tariff.py`, `grid_prices.py` | Config entry/options and statistics checkpoint | Grid → manual charges |
| Hourly import | Retain, opt-in experimental | `hourly_import.py`, `import_blocks.py`, `hourly_import_source.py`, `hourly_import_storage.py` | Independent hourly-import store | Grid → demand measurements |
| Demand estimate | Retain, opt-in experimental; pause expansion | `demand_tariff.py`, `demand_tariff_config.py`, `demand_preview.py`, `demand_publication.py` | Config entry/options; committed hours | Grid → demand charge |
| Quarter-hour calculation | Retain pure foundation, inactive | `quarter_hour_import.py`, shared `import_blocks.py` | No HA collection/store | None |
| Eltariff API setup | Agreed for parking; separate PR pending | `eltariff*.py`, `tariff_normalization.py`, `grid_selection.py`, `grid_menu.py` | Import evidence and active price periods | Operator, tariff, preview and activation screens pending removal |
| Invoice reconciliation | Parked in this change | Archived `invoice_reconciliation.py`, `grid_invoice_input.py`, `invoice_action.py` | No own store; response only | Removed `reconcile_grid_invoice` HA action |

Store names use the configuration entry ID:
`electricity_pro.<entry_id>.statistics`, `.hourly_import` and `.eltariff_imports`.
They are HA integration stores, separate from Recorder history. No store, entity,
closed-month amount or Recorder row is deleted or repriced by parking invoices.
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

## Next boundary: API removal

No released API compatibility promise is needed. The development installation
has used imported prices, however, so removal must preserve acknowledged price
boundaries, booked costs and fixed-fee accrual for months containing price changes.
Switching to manual entry alone does not remove that dependency: earlier annual
fee segments still contribute to the current month.

Resolve that transition before removing the saved-period reader/calculator.
Do not silently enable dormant manual amounts, extend expired API prices, delete
saved evidence or activate quarter-hour collection. The invoice change leaves
all current API pricing and storage behaviour untouched. Any live transition is
a separate approved installation step.

Reconsider API setup after the April 2027 review when operator coverage and tariff
selection offer a clear benefit over manual entry. More providers alone do not
prove a simpler setup; require usable tariff names, complete fee evidence and
explicit validity. Reconsider invoices only for a concrete comparison need.
Keep [#165](https://github.com/guslund-jpg/electricity-pro/issues/165) open.

## Verification of the invoice removal

Local HA Core 2026.10.4: **3,772 tests passed**, with **97.23% line coverage**
(95% required) and **92.73% branch coverage**. Action registration confirms the
forecast and three meter/reset actions remain available. Existing automated
checks still cover hourly import, demand estimates, quarter-hour calculations,
price changes, restart, period rollover and stored accounting. Ruff, typing,
repository policy, Markdown and local documentation-path checks passed. No live
HA connection, deployment or new live-verification claim was made.
