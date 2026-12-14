# Enhanced dashboard compatibility

**Live run: 14 December 2026, 21:12–21:18 Europe/Stockholm (CET).**
[PR #572](https://github.com/guslund-jpg/electricity-pro/pull/572), merged as
`00abe30`, supplied the presentation changes. These are unreleased dashboard
changes after v1.8.2, not a new integration release.

## Live verification on the retained card version

The test instance ran **HA Core 2026.12.2**, integration manifest **1.8.2** and
**ApexCharts Card 2.5.1**. The card bundle and resource registration were retained.
Protected dashboard recovery copies preceded the update. Only #572's presentation
fields were patched into the existing Swedish/English Enhanced and Enhanced Clean
configurations; all other cards, entity IDs, scales and customizations were kept.
All four saved configurations read back exactly as intended.

Actual logged-in Brave review covered **20 charts** across the four dashboards:

| Check | Live result |
| --- | --- |
| Monthly legend, 4/4 | Classic layout, no series-state header; the four cost components with data remained visible and the two absent combined-price components stayed out of the legend |
| Monthly tooltips, 8/8 | November and December values displayed in all four variants with the matching dashboard language. November component amounts reconciled to the table total; December retained its separate rounding adjustment |
| Time-chart tooltips, 16/16 | Forecast, historical prices and both power charts displayed date and local time. Raw six-hour power included seconds; 24-hour power retained five-minute averages. Current power remained above both power charts |
| Preservation | Only the four intended dashboard storage files changed. Both Standard dashboards, the ApexCharts bundle/resources, all 89 integration files, settings and entity registry were unchanged. Read-only historical fingerprints and the closed-November archive matched |

No unexpected error cards were seen. No integration reload, Core restart,
settings change, history repair or repricing was performed. Private before/after
receipts and recovery configurations remain Git-ignored.

## Separate local evidence and remaining limits

Before merge, #572 rendered the actual edited YAML against the real **2.2.3** and
**3.0.0** web components using synthetic HA state/history interfaces: **40/40**
renderings and **72/72** desktop/narrow-view tooltip checks passed. Separate local
checks covered rounding, local interval times, forecast gaps/the 60-hour horizon,
and v3 legend hide/show with source updates.

The live run above establishes behaviour on **2.5.1**, not a live v3 upgrade or
physical touch-device verification. Its monthly data had four nonzero components
and two absent components; known-zero and legend hide/show/update edge cases
retain local evidence only. A post-hide stack overlap reproduced on **2.2.3**
with both old and new YAML remains a pre-existing library limitation, not a fix
claimed by #572.

Before adopting v3, retain recovery copies, apply the YAML separately from the
card upgrade, reload the browser cache and repeat the bounded live chart review.
See [dashboard upgrade guidance](../../examples/dashboards/README.md#apexcharts-card-v2-and-v3).
Beta remains on hold and broader tariff work remains
[paused](../../ROADMAP.md#paused--awaiting-a-clearer-basis).
This documentation follow-up makes no further HA-test contact or changes.
