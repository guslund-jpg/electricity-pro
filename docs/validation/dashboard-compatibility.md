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
| Preservation | Only the four intended dashboard storage files changed. Both native-card dashboards, the ApexCharts bundle/resources, all 89 integration files, settings and entity registry were unchanged. Read-only historical fingerprints and the closed-November archive matched |

No unexpected error cards were seen. No integration reload, Core restart,
settings change, history repair or repricing was performed. Private before/after
receipts and recovery configurations remain Git-ignored.

## Live upgrade to ApexCharts Card v3.0.0

**14 December 2026, 21:36–21:51 Europe/Stockholm (CET).** On the same Core
2026.12.2 installation, protected copies of the old card bundle and all six
saved dashboards/resource metadata preceded the Marketplace upgrade from
**2.5.1 to 3.0.0**. The installed bundle matched the official release SHA256;
its gzip copy matched the JavaScript. After a browser cache reload, Brave's
console confirmed **APEXCHARTS-CARD v3.0.0**.

The existing #572 configurations were retained. Actual logged-in Brave review
covered Swedish/English Enhanced and Enhanced Clean:

| Check | Live v3 result |
| --- | --- |
| Normal view, 20 charts | All rendered; 8 monthly and 16 time-chart tooltips passed. November components matched the 3741.55 SEK table total; December's separate rounding remained visible. Local dates/times, raw six-hour seconds, five-minute averages and both current-power headers were retained |
| Monthly legends, 4/4 | Classic layout, no N/A state headers; four populated components shown, two absent components hidden. Hide/restore worked in normal and narrow views |
| Narrow view, 400 CSS pixels | All four variants passed monthly/forecast tooltip checks (8 total) without clipping; both power charts rendered |
| Preservation | All six saved dashboards, all 89 integration files, settings, entity registry/IDs, Mushroom and Core were unchanged. Bounded read-only Recorder fingerprints and the closed-November archive matched; no previously available integration entity became unavailable |

Only the ApexCharts bundle and its resource URL changed. No integration reload,
Core restart, repricing or history repair was performed. Recovery files and
before/after receipts remain private and Git-ignored. No unexpected JavaScript
errors or error cards were seen. The known `EVAL:` deprecation warning remains:
these callbacks still work and are retained for v2/v3 compatibility.

## Energy and cost layout live verification

**22 December 2026, 13:26–13:38 Europe/Stockholm (CET).**
[PR #594](https://github.com/guslund-jpg/electricity-pro/pull/594) (`478b955`)
reorganized Energy and costs; [PR #595](https://github.com/guslund-jpg/electricity-pro/pull/595)
(`aa5b6d1`) corrected Jinja control-line whitespace so monthly cost rows render
as one complete Markdown table. These dashboard changes are unreleased after
v1.9.0. The test instance retained **Core 2026.12.2**, integration **1.9.0**,
**ApexCharts Card 3.2.0** and **Mushroom 5.5.0**.

Protected recovery configurations preceded the dashboard-only update. Logged-in
Brave review covered Swedish/English Enhanced and Enhanced Clean on desktop and
in an emulated **390 × 844 CSS-pixel** mobile viewport: **eight layout checks**.

| Check | Live result |
| --- | --- |
| Day/month value cards | Two-by-two grids within each period; sections stack vertically on mobile, with values visible |
| Monthly cost table | All rows render together in all four variants after #595; displayed lines reconcile to the rounded total, retaining fixed fees and rounding adjustments |
| History | Monthly chart and populated legend render; Enhanced retains its history table and Clean omits it |
| Demand and export | Separate demand estimate/status/coverage and daily/monthly export blocks remain outside import cost totals |
| Preservation | Only the four intended dashboard storage files changed. The other three views, chart configurations, both native-card dashboards, resources, integration code, settings, entity identities, completed hourly blocks, closed-month archive and bounded Recorder fingerprints matched the before-read |

The initial live render exposed blank lines between table rows; #595's HTML-table
regression check reproduced the failure in all four templates and passed after
the correction. The 93 dashboard checks and both complete local test suites
passed (3,568 tests per HA environment); #595 merged after six green CI checks.

Physical phones were not tested. Long Mushroom card labels may use ellipsis on a
narrow screen; numeric values and table amounts remained visible. Native entity
translations and number/date formats follow the HA profile, which was Swedish
also when reviewing the English templates. The existing `EVAL:` deprecation
warning remained; no chart rendering errors were observed. Export review used
existing zero readings and adds no real-hardware or settlement evidence.

No integration reload, Core restart, settings change, history repair or frontend
upgrade was performed. The semi-test environment was not accessed. Recovery files and
before/after receipts remain private and Git-ignored; this documentation update
makes no further contact with either HA environment.

## Separate local evidence and remaining limits

Before merge, #572 rendered the actual edited YAML against the real **2.2.3** and
**3.0.0** web components using synthetic HA state/history interfaces: **40/40**
renderings and **72/72** desktop/narrow-view tooltip checks passed. Separate local
checks covered rounding, local interval times, forecast gaps/the 60-hour horizon,
and v3 legend hide/show with source updates.

The two live runs establish behaviour on **2.5.1 and 3.0.0**, with four nonzero
monthly components and two absent components. Physical touch devices were not
tested; narrow power charts were checked visually and their tooltips in normal
view. The live forecast had no internal gaps; its empty tail remained intact.
Known-zero, internal-gap and legend hide/show during source-update edge cases
retain local evidence only. A post-hide stack overlap reproduced on **2.2.3**
with both old and new YAML remains a pre-existing library limitation, not a fix
claimed by #572. History comparisons are bounded fingerprints, not a byte-for-byte
comparison of a running database.

For subsequent upgrades, retain recovery copies, apply YAML changes separately
from card upgrades, reload the browser cache and repeat the bounded chart review.
See [dashboard upgrade guidance](../../examples/dashboards/README.md#apexcharts-card-v2-and-v3).
Beta remains on hold and broader tariff work remains
[paused](../../ROADMAP.md#paused--awaiting-a-clearer-basis).
This documentation follow-up makes no further HA-test contact or changes.
