# Read-only grid invoice action

**Parked before release, 16 December 2026.** This is historical documentation
for the unreleased implementation; the action and its helpers are no longer
shipped on `main`. The complete code, tests and documentation are preserved on
[the reference branch](https://github.com/guslund-jpg/electricity-pro/tree/codex/parked-eltariff-invoice-20261216).
The examples below require that archived implementation. No invoice results
were booked or stored by the action. Existing accounting and history are retained.
See the [feature scope decision](../development/feature-scope-after-v1.8.2.md).

`electricity_pro.reconcile_grid_invoice` returns a comparison of explicitly
declared invoice rows against saved import hours and active grid-price periods.
It runs only on request, creates no entities and neither books differences nor
saves data. It does not retrieve tariffs, refresh meters, flush checkpoints or
change Recorder history. Labels and identified validation errors are available
in English and Swedish.

## Discover saved inputs

In **Developer tools → Actions**, select **Reconcile grid invoice (read-only)**
and the Electricity Pro configuration. Omit the optional `invoice` field to
return saved source/epoch pairs and grid-price metadata. An empty object is an
invalid invoice, not discovery. In a script:

```yaml
- action: electricity_pro.reconcile_grid_invoice
  data:
    config_entry_id: YOUR_ENTRY_ID
  response_variable: invoice_sources
```

The response contains `sources` (including retained older scopes),
`measurement_revision`, `measurement_status`, `as_of` and `grid_prices` with
selection boundaries, source/component IDs, exact net/gross prices and validity.
Copy the full opaque source identity and epoch; do not strip a registry suffix.
`available` means a saved snapshot exists, not full-period measurement coverage.
Missing or paused collection returns no usable measurement snapshot. No automatic
source selection or combination is made.

## Supply a comparison request

This example compares **one transfer row**, not a whole network invoice. Replace
the source/epoch, operator, tariff and component IDs using discovery. Establish
VAT from your contract/invoice; the example's `25` is not an inferred default.
Use the invoice's actual service periods and grouping, adding every expected row.

```yaml
- action: electricity_pro.reconcile_grid_invoice
  data:
    config_entry_id: YOUR_ENTRY_ID
    invoice:
      start: "2026-12-01T00:00:00+01:00"
      end: "2026-12-02T00:00:00+01:00"
      source: sensor.YOUR_SAVED_SOURCE_ID
      meter_epoch: 0
      currency: SEK
      rows:
        - line_id: transfer
          role: transfer
          start: "2026-12-01T00:00:00+01:00"
          end: "2026-12-02T00:00:00+01:00"
      vat_evidence:
        - operator: YOUR_OPERATOR_KEY
          tariff_id: YOUR_TARIFF_ID
          component_id: YOUR_TRANSFER_COMPONENT_ID
          start: "2026-12-01T00:00:00+01:00"
          end: "2026-12-02T00:00:00+01:00"
          rate: "25"
          reference: "VAT declaration from my network contract"
      profile:
        rounding: half_up
        vat_basis: rate
        decimal_places: 2
  response_variable: invoice_check
```

Supported roles are `fixed`, `transfer` and `tax`; a row includes all active
components of that role. Declare an expected unsupported row (such as `demand`)
to keep it visibly missing. IDs must be unique; same-role rows cannot overlap.
Rows must fit inside the inclusive-start/exclusive-end invoice period. Times
require explicit UTC offsets. Currency must match the source prices.

`vat_evidence` may be `[]`, yielding unknown VAT. Each declaration identifies the
operator, tariff and component and supplies its validity, reference and exact
percentage. It must agree with the saved net/gross prices. Declare every included
component, including zero-rated/zero-price components. Split actual billing rows
when VAT rates change; missing or conflicting declarations withhold VAT/gross.

`profile` explicitly requires `rounding` (`half_up` or `half_even`), `vat_basis`
(`line` or `rate`) and `decimal_places` (0–6). Optional `invoice_gross` is the
service-cost reference **for the declared rows**, as a decimal string at the
chosen precision. Payment rounding and prior payments are separate.

Money and VAT must be decimal strings: `"0"` is valid; floats, booleans,
non-finite numbers and more than 18 fractional places are rejected. Absolute
amounts are limited to 10^18, decimal input length to 96 characters, other strings
to 1,024 characters, invoice duration to 366 elapsed days, rows to 32 and VAT
declarations to 128. Unknown request fields are rejected rather than ignored.

## Read the response

- `schema_version: 1`, `status: sources|complete|incomplete` and `complete` describe
  this response. `comparison_scope: declared_rows` always applies; a complete
  result does not certify that every bill row was supplied or operator accuracy.
- `prepared` contains original net rows, explicit VAT, measurement coverage and
  issues with their affected periods. `comparison` contains original/rounded
  net rows, VAT-rate groups, net/VAT/gross totals, missing row IDs, the VAT-rounding
  difference and optional difference against `invoice_gross` (calculated minus
  supplied). Known zero is numeric text; missing values are JSON `null`.
- `as_of` and input revisions identify captured snapshots. UTC ISO timestamps,
  decimal strings, lists and JSON primitives are used throughout; responses are
  detached from integration state. Save a response yourself if you need a record.

The action captures the last acknowledged hour snapshot and active price
selection in one event-loop turn, without reading their mutable working state.
These are independently saved snapshots, not a new combined checkpoint. A grid
price activation in progress returns a translated retry error. Reload/restart
uses the restored acknowledged inputs; it does not manufacture fresh readings.

Partial-hour boundaries, changed net rates inside an hour, price gaps and manual
gross-only periods remain incomplete. Independently known fixed fees can still
be prepared when energy is missing. Existing **90-day / 2,160-hour retention**
may not cover a quarterly bill; no history is reconstructed. No action result
changes ongoing totals, publication cadence or the shared rounding policy.
Operator policy and matching live-source/invoice verification remain separate.
HA may record normal `call_service` events (including the supplied request) under
its Recorder configuration, just as for other actions. The action adds no state
or statistics writes and does not persist its response.
See the [calculation contract](../development/invoice-reconciliation.md).
