# Recorder total publication — 2 December 2026

[PR #524](https://github.com/guslund-jpg/electricity-pro/pull/524), merged as
`9885717`, passed separately approved live verification on **HA Core 2026.11.3**.
The test installation uses mechanical hard disks. It was upgraded from published
**v1.8.0** after verified off-instance full and targeted recovery copies.
All 60 component files matched the commit; configuration checks and Core restart
passed. The manifest remains **1.8.0**, but this development build is not a new
published release. [Issue #523](https://github.com/guslund-jpg/electricity-pro/issues/523)
is closed after the completed verification.

## Recorder history comparison

Read-only SQLite queries compared two ten-minute windows on 2 December, in
**Europe/Stockholm (CET)**: **11:16:31–11:26:31 before** and
**11:42:48–11:52:48 after**. The first precedes backup activity; the second starts
more than two minutes after the completed restart. A 35-second readout margin
allowed the unchanged `commit_interval: 30` to commit the final rows.

| Entity | Before rows | After rows |
| --- | ---: | ---: |
| Energy today | 566 | 10 |
| Energy this month | 566 | 10 |
| Cost today | 566 | 10 |
| Cost this month | 566 | 10 |
| Total supplier cost this month | 566 | 10 |
| **Five totals combined** | **2,830** | **50** |
| Current Power | 500 | 440 |
| Original power source | 500 | 440 |
| Original cumulative import-energy source | 566 | 133 |

The five totals produced **98.23% fewer history rows** in these windows, with
exactly ten publications each. Source activity differed: mean rows per changed
meter state, per selected total, fell from **1.0 to 0.0752**, a **92.48% reduction**.
These are observed row-count ratios under different loads, not a controlled
physical disk-I/O measurement or a percentage for the whole Recorder database.
Each of the three cost totals referenced 566 distinct attribute records before
and ten after; each energy total referenced one per window. Recorder deduplicates
attributes, so logical payload reductions do not measure on-disk bytes.

## Functional checks and limits

- All 20 daily/monthly energy publications matched actual meter observations
  using the preserved daily baseline and monthly offset. All ten sets of cost
  publications retained their daily/monthly offset and included the configured
  49 SEK supplier fee exactly once in the supplier total.
- Current Power retained its source's live history count. The after snapshot's
  Current Cost Rate matched power × Effective Price / 1,000; prices and Good Time
  remained available. The monthly estimate's displayed lines reconciled to its
  total on the öre, and all 96 forecast intervals matched the before response.
- All 52 entity registry records, Recorder statistic metadata, settings, root
  YAML and dashboards were unchanged. Compared prefixes of 47,789 hourly and
  85,172 short-term statistic rows had unchanged digests; the closed November
  archive was also unchanged. No history was repaired, backfilled or deleted.
- Known-zero export compensation, coverage and history starts were preserved.
  The export mirror remained fresh and excluded from Recorder. No new relevant
  Electricity Pro/template warnings, errors or tracebacks appeared.
- The maintainer confirmed correct visible values and good UI responsiveness.
  UI latency, physical disk writes and microSD wear were not measured; this does
  not establish the cause of the earlier perceived slowdown.

Routine totals and consumers can still lag by up to one minute. Accounting
processes every observation; future ordinary history is less granular and
publication can move increments into a later statistics bucket. See the
[publication contract](../guides/recorder.md#total-sensor-publication).
This documentation follow-up makes no further change to the HA installation.
