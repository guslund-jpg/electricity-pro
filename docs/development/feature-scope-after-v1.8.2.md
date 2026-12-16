# Feature scope after v1.8.2

**Decision: 16 December 2026.** Simplify the next release around manual setup.
Beta remains on hold; this decision does not change the HA test installation.
The features below were developed after v1.8.2 and have not been released.
Existing released functionality is unaffected.

## Retained and parked features

| Feature | Decision/status | Main modules | Saved state | Settings |
| --- | --- | --- | --- | --- |
| Manual grid charges | Retain | `grid_config.py`, `grid_tariff.py`, `grid_prices.py` | Config entry/options and statistics checkpoint | Grid → manual charges |
| Hourly import | Retain, opt-in experimental | `hourly_import.py`, `import_blocks.py`, `hourly_import_source.py`, `hourly_import_storage.py` | Independent hourly-import store | Grid → measurements and demand charge → measurements |
| Demand estimate | Retain, opt-in experimental; pause expansion | `demand_tariff.py`, `demand_tariff_config.py`, `demand_preview.py`, `demand_publication.py` | Config entry/options; committed hours | Grid → measurements and demand charge → tariff |
| Quarter-hour calculation | Retain pure foundation, inactive | `quarter_hour_import.py`, shared `import_blocks.py` | No HA collection/store | None |
| Eltariff API setup | Parked | Acquisition, normalization and dialogs on reference branch | Existing import evidence remains untouched | No fetch, operator/tariff, import or activation screens |
| Confirmed development prices | Retain data-preservation path | `saved_grid_prices.py`, `saved_grid_tariff.py`, `grid_prices.py` | Existing statistics checkpoint; same format | Read-only summary; switch only by saving manual charges |
| Invoice reconciliation | Parked in this change | Archived `invoice_reconciliation.py`, `grid_invoice_input.py`, `invoice_action.py` | No own store; response only | Removed `reconcile_grid_invoice` HA action |

Store names use the configuration entry ID:
`electricity_pro.<entry_id>.statistics`, `.hourly_import` and `.eltariff_imports`.
They are HA integration stores, separate from Recorder history. No store, entity,
closed-month amount or Recorder row is deleted or repriced by parking these features.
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

## Saved development prices after API parking

No released API compatibility promise is needed. The development installation
has used imported prices, however, so removal must preserve acknowledged price
boundaries, booked costs and fixed-fee accrual for months containing price changes.
Switching to manual entry alone does not remove that dependency: earlier annual
fee segments still contribute to the current month.

The detached reader and calculator retain the existing component/period format,
original annual/monthly accrual versions, source identity and ledger scope. No
network endpoints or normalization profiles remain on the runtime path. Existing
import-evidence files are neither read nor changed. Previously confirmed initial
setup drafts can finish their acknowledged statistics checkpoint once; they
cannot create new imports. Invalid/expired drafts fail closed and allow explicit
manual replacement in options. Retrying after a committed write cannot replay it.

Existing valid prices stay in use until their actual expiry or a successful
manual save. Expired prices remain missing; dormant manual amounts never become
an automatic fallback. Back/Cancel and failed writes retain the prior source and
settings. Earlier price boundaries, booked variable amounts, closed archives and
fixed-fee accrual survive manual saving and restart. New installations use the
existing manual forms directly, creating no imported-price draft or evidence file.

This is a bounded data-preservation path, not ongoing API compatibility. Remove
it only after a separately verified transition can preserve all affected data.
Any live installation or transition requires separate approval. Beta stays on hold.

Reconsider API setup after the April 2027 review when operator coverage and tariff
selection offer a clear benefit over manual entry. More providers alone do not
prove a simpler setup; require usable tariff names, complete fee evidence and
explicit validity. Reconsider invoices only for a concrete comparison need.
Keep [#165](https://github.com/guslund-jpg/electricity-pro/issues/165) open.

## Local verification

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
