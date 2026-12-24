# Architecture decision records

Statuses below describe recorded decision status, not release or hardware
validation status. An accepted design can include unimplemented capabilities.
See [architecture](../development/architecture.md) for current ownership and
[roadmap](../../ROADMAP.md) for release scope.

| Record | Recorded status / interpretation |
| --- | --- |
| [0001: provider normalization](ADR-0001-provider-normalization.md) | Accepted |
| [0005: pricing and tariffs](0005-pricing-and-tariff-strategies.md) | Accepted |
| [0006: daily power statistics](0006-provider-independent-daily-power-statistics.md) | Accepted |
| [0007: timing score](0007-consumption-timing-score.md) | Accepted |
| [0008: base load](0008-base-load-estimation.md) | Accepted |
| [0009: average power](0009-average-power-today.md) | Accepted |
| [0010: signed values](0010-signed-power-and-negative-values.md) | Accepted |
| [0011: market-price series](0011-market-price-series-contract.md) | Accepted on 29 November 2026 after explicit maintainer approval and implementation review; public series implemented, presentation follow-ups recorded |
| [0012: adaptive classification](0012-adaptive-good-price-classification.md) | Accepted |
| [0013: energy flows](0013-production-and-bidirectional-energy-flows.md) | Accepted design; measured-channel foundation released in v1.6.0, broader balance work deferred |
| [0014: source readings and integration results](0014-source-readings-and-integration-results.md) | Accepted design; implementation and recorded manual verification complete in #288, including explicitly skipped checks |
| [0015: fixed export compensation](0015-fixed-export-compensation.md) | Fixed-rate scope implemented for the v1.8.0 beta; automated and known-zero manual evidence, real export/settlement pending |
| [0016: hourly import and demand calendar](0016-hourly-import-and-demand-calendar.md) | Implemented in v1.9.0; operator billing-month and summer-boundary verification pending |
| [0017: flexible-load planning](0017-flexible-load-planning.md) | Accepted on 22 December 2026; calculation and response-only action implemented; not yet verified on a live system |
| [0018: split flexible load](0018-split-flexible-load.md) | Accepted on 23 December 2026; calculation and action field implemented; not yet verified on a live system |

Numbers 0002–0004 were unused placeholders and have been removed; existing
records retain their numbers. Do not infer decisions from numbering gaps. Formal
acceptance or a superseding design should be recorded in a reviewed change,
with implementation and validation limits kept separate.
