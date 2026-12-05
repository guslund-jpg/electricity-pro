# Read-only invoice reconciliation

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
unchanged; automatic data preparation and any UI integration need separate scope.
