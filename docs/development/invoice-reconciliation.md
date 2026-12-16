# Read-only invoice reconciliation

**Parked before release, 16 December 2026.** This is historical documentation
for the unreleased implementation; the action and its helpers are no longer
shipped on `main`. The complete code, tests and documentation are preserved on
[the reference branch](https://github.com/guslund-jpg/electricity-pro/tree/codex/parked-eltariff-invoice-20261216).
The examples below require that archived implementation. No invoice results
were booked or stored by the action. Existing accounting and history are retained.
See the [feature scope decision](feature-scope-after-v1.8.2.md).

`invoice_reconciliation.py` compares explicitly supplied net billing rows with
a service-cost invoice total. It is a pure developer helper for [#165](https://github.com/guslund-jpg/electricity-pro/issues/165),
not an HA action, configuration option, sensor, invoice importer or booking path.
It performs no I/O and changes no ledger, checkpoint, history or display policy.

## Input contract

- Supply `InvoicePeriod` with aware timestamps: inclusive start, exclusive end.
  For a September–November bill, supply local midnight 1 September through
  local midnight 1 December. Boundaries normalize to UTC without guessing a zone.
- Supply every expected `InvoiceLine` with a unique ID, its service period,
  exact net subtotal, explicit VAT percentage and matching currency label.
  Components may overlap in time; each row must fit inside the invoice period.
- Aggregate exact price-change segments into the actual billing row before
  comparison. Keep separate rows when the invoice does so. Do not feed rounded
  daily/monthly sensor totals or reconstruct net from gross with an assumed VAT.
- Use `None` for net when measurement/price coverage is incomplete, and `None`
  for unknown VAT. Zero and negative credit lines are known amounts. Empty rows,
  duplicate IDs, invalid numbers and mixed currency labels are rejected.

## Explicit candidate profile

Pass `InvoiceRoundingProfile` explicitly. It selects `half_up` (ties away from
zero) or `half_even`, `line` or `rate` VAT grouping and 0–6 decimal places
(default 2). Round net once per declared billing row. Calculate VAT either per
rounded row or on the sum of rounded net rows for each VAT rate. No currency
conversion or automatic operator-policy selection is performed.

Example: `1968 × 91/365` net becomes **490.65**, VAT at 25% becomes **122.66**,
gross **613.31**, with two decimal places and `half_up`. The supplied three-month
invoice also reproduces **3331.06 net + 832.77 VAT = 4163.83 gross**. Both VAT
groupings match that invoice, so it does not establish which the operator uses.
Two net rows of **0.02** at 25% instead give VAT **0.02 per line** or **0.01 per
rate**. Net precision, tie handling and grouping still require operator evidence.

## Result and limits

The immutable result contains original/rounded net rows, VAT-rate groups and
net/VAT/gross totals. `vat_rounding_difference` is chosen VAT minus the row-wise
VAT reference; `difference` is calculated gross minus supplied `invoice_gross`.
Neither difference is booked or used to force a match. Payment rounding and
previous payments are separate from the service-cost reference.

Missing inputs withhold VAT/gross, groups and differences; net is available only
if every declared net is known. `complete` means the declared rows have known net
and VAT, not independent proof of meter coverage or that every bill row was
provided. The helper does not retrieve tariffs, rebuild earlier measurements or
certify operator rules. Historical bookkeeping and current HA totals remain
unchanged. The [read-only HA action](../reference/invoice-reconciliation.md)
supplies captured snapshots to the pure preparation helper below.

## Read-only grid input adapter

`grid_invoice_input.prepare_grid_invoice` prepares fixed, transfer and energy-tax
net rows for the comparison helper. It has no HA, Store, Recorder, ledger or
network calls. It does not activate tariffs, save results, alter retention or
add an action/UI. Supply frozen inputs:

- An invoice period and every expected `GridInvoiceRow`, with an explicit charge
  role and service period. A supported row includes all active components of its
  role; overlapping rows of the same role are rejected to prevent double counting.
  Split rows explicitly when the bill does, including VAT changes. Unsupported
  expected rows, such as demand charges, remain missing rather than disappear.
- One acknowledged `CommittedImportSnapshot` and an explicitly confirmed
  `(source, meter_epoch)` scope. Other sources/epochs are not combined. Identical
  duplicate hours count once; conflicting duplicates are reported as missing.
  Pass `None` when there is no measurement snapshot.
- The active `GridPrices` checkpoint and an aware `as_of` timestamp. Saved but
  inactive source prices are not adopted. Manual periods with only gross amounts,
  expired prices and currency mismatches cannot supply net values. Open service
  periods are withheld rather than extrapolated.
- Explicit `GridVatEvidence` identifying the operator, tariff, component, service
  interval, VAT percentage and evidence reference. Its rate must agree with the
  saved net/gross prices. No country default or gross/net ratio supplies VAT;
  zero amounts still need a declaration. Missing/conflicting evidence leaves VAT
  unknown while preserving any independently known net amount.

Variable net is measured imported kWh multiplied by the applicable original net
rate. Only whole committed hours within the declared row are used. Hour-aligned
price changes use each hour's rate. A rate change inside an hour leaves that row
incomplete unless the net rate is unchanged: time-proportional allocation would
invent consumption. Partial-hour invoice boundaries similarly remain gaps.
Fixed net follows the selected period's original `P1Y`/`P1M` units and calculation
version, including preserved version-1 periods. New annual periods use calendar
year days; monthly periods use calendar month days. Fractions use the actual
23/24/25-hour local day. Neither path rounds to invoice cents; comparison applies
the separately chosen rounding profile once per billing row.

The immutable result supplies `invoice_lines`, input revisions, `as_of`, scope,
per-row issues and measurement quality: expected/known/priced hours, observed kWh,
interpolated boundaries and HA-receipt timestamp counts. A known zero differs
from a missing hour. Missing energy does not invalidate independently known
fixed fees. Existing 90-day / 2,160-hour retention can leave a gap in a quarterly
invoice; this adapter neither extends it nor reconstructs discarded measurements.
`complete` describes only declared rows with known net and VAT. It does not
certify operator meter accuracy, prove a full bill was supplied or settle the
operator's rounding policy. `invoice_action.py` parses bounded action requests
and serializes detached JSON responses. The coordinator only captures saved
inputs; the response-only action in `__init__.py` validates a loaded owned entry
and translates errors. Discovery exposes saved scopes and grid-price metadata;
comparison requires explicit source/epoch, rows, VAT evidence and profile.
Neither path requests a refresh/save or publishes state. During grid-price
activation it returns a retry error. Live-source/operator coverage and any
dashboard integration remain separate work.
