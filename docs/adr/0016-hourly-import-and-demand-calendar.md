# ADR-0016: Hourly import storage and demand calendar

## Status

Implemented in **v1.9.0**. This records the existing decisions, not a new storage
format or a claim of billing accuracy. Full billing-month and summer-boundary
verification remains open in [#165](https://github.com/guslund-jpg/electricity-pro/issues/165).

## Decision

Collect closed UTC hours from a confirmed lifetime active-import source, keeping
measurement time separate from tariff calendars. Store the archive, calculator
checkpoint, source binding, epoch and revision together in the independent
version-1 HA Store `electricity_pro.<entry_id>.hourly_import`, with atomic writes.
This keeps resumable measurements separate from cost checkpoints and Recorder.

Only a successful file-write callback acknowledges the written revision;
reports arriving during that write remain dirty. Demand previews use an immutable
snapshot from a successful write or validated load, matching the confirmed
binding/epoch, never unsaved working state.

Keep the first five-minute save deadline for routine changes. Newly known hour
boundaries, closed hours and source changes save promptly; unload and orderly
shutdown flush changes. Retain at most **90 elapsed days / 2,160 blocks**. Source
changes retain completed rows under their old epoch and break continuity.

Restore the last coherent snapshot, require fresh startup reports and preserve
gaps after lost boundaries. Failed writes retain pending changes for retry after
five minutes; invalid or unsupported stored data pauses collection without
overwriting it. Neither cached readings nor missing hours become invented zeros.

The initial demand model uses fixed **UTC+1** days **and months**, including
summer, independently of HA's local daylight-saving clock. From committed hours
in the confirmed scope, select each day's highest hour and average the three
highest daily peaks on distinct days. Known zeros count; fewer than three days
gives no amount. Config-entry options hold price/VAT periods and confirmed scope.
The estimate is opt-in, carries coverage information and remains outside cost
totals and the stacked cost chart.

## Consequences and verification

A separate bounded snapshot pairs completed hours with their resume cursor
while coalescing routine disk writes. Explicit UTC measurement intervals avoid
repeated-hour ambiguity; the fixed tariff clock remains an initial profile
assumption, not verified operator billing behaviour.

Existing [storage/lifecycle tests](../../tests/test_hourly_import_storage.py)
and [demand tests](../../tests/test_demand_tariff.py) cover atomic failures,
concurrent reports, restart, source epochs and calendar boundaries. They do not
replace operator comparisons. See the [implementation map](../development/architecture.md#hourly-import-foundation-165)
and [v1.9.0 evidence and limits](../validation/v1.9.0.md).
