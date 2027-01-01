# Documentation

**New to Electricity Pro?** Start with [what it does and installation](../README.md),
then [configure your sources](guides/configuration.md) and
[choose a dashboard](../examples/dashboards/README.md).

## Setup and troubleshooting

| You want to… | Read |
| --- | --- |
| Connect a meter, supplier price or Nord Pool forecast | [Configuration](guides/configuration.md) |
| Understand your cost estimate and included fees | [Costs and pricing](guides/costs-and-pricing.md) |
| Check VAT and price scopes | [VAT and forecast pricing](guides/vat-pricing.md) |
| Keep useful history with fewer unnecessary writes | [Recorder](guides/recorder.md) |
| Check missing energy, a meter reset or an outage | [Meter protection](guides/meter-reading-protection.md), [energy/cost recovery](guides/monthly-energy-recovery.md) |
| Find the cheapest time to run something before a deadline | [Flexible loads](guides/flexible-loads.md) |
| Confirm that totals and period changes behave as expected | [Installation verification](guides/installation-verification.md) |
| Add optional production, export or household sources | [Production/export](guides/production-export.md), [compatibility diagnostics](guides/flow-compatibility.md) |

Costs depend on the configured sources and charges. Optional energy flows and
export compensation remain experimental; see each guide's coverage limits.

## Examples

- [Dashboards](../examples/dashboards/README.md): Enhanced Clean in English and Swedish;
  requires Mushroom and ApexCharts Card.
- [Energy flow card](../examples/cards/README.md): optional example in English and Swedish;
  requires Power Flow Card Plus.
- [Automations](../examples/automations/README.md): start with a notification or
  a separately installed dry run.

## Reference

Look up a specific question in the [sensor catalogue](reference/sensors.md),
[source contract](reference/source-contract.md) or
[forecast retrieval reference](reference/forecast-retrieval.md).

## Development and decisions

- [Development and tests](development/contributing.md) and the
  [synthetic test system](../examples/testing/README.md).
- [Architecture](development/architecture.md) and
  [architecture decisions](adr/README.md).
- [Feature scope after v1.8.2](development/feature-scope-after-v1.8.2.md):
  retained features, parked work and the reference branch.
- [Product vision](development/vision.md), [design principles](development/design-principles.md)
  and the [proposal template](development/design-proposal-template.md).

Guides describe maintained behaviour on `main`; the
[latest published release](https://github.com/guslund-jpg/electricity-pro/releases/latest)
identifies released functionality. See the [roadmap](../ROADMAP.md) for direction.

## Validation and releases

### Active verification

- [v1.10.2 release-package verification](validation/v1.10.2.md):
  final source package and published-v1.10.1 upgrade/lifecycle checks.

- [v1.10.1 release-package verification](validation/v1.10.1.md):
  final source package and published-v1.10.0 upgrade/lifecycle checks.

- [v1.10.0 release-package verification](validation/v1.10.0.md):
  final source package, new installation and published-v1.9.0 upgrade/lifecycle checks.

- [Grid-tariff development/live evidence](validation/grid-tariff-live.md):
  historical Göteborg selection/dialog checks and retained accounting/history.
  API setup and invoice reconciliation are now parked; see the scope decision above.
- [Enhanced Clean dashboard compatibility](validation/dashboard-compatibility.md):
  both languages live-verified on ApexCharts Card 2.5.1 and after upgrading to
  3.0.0, with normal/narrow-view results and remaining limits.
- [English/Swedish wording and guided-flow review](validation/translation-review-sv.md)
  and its [remaining frontend coverage](validation/translation-review-sv.md#efter-avvecklingen-av-äldre-installationsflöden--28-november-2026).
- [Energy-flow test plan](validation/energy-flow-test-plan.md); real export and
  hardware follow-ups remain in [#241](https://github.com/guslund-jpg/electricity-pro/issues/241)
  and [#335](https://github.com/guslund-jpg/electricity-pro/issues/335).
- [Support and per-release review checklist](development/contributing.md#home-assistant-support-and-release-review).

### Historical evidence

- Parked invoice reconciliation: [action reference](reference/invoice-reconciliation.md)
  and [comparison contract](development/invoice-reconciliation.md).
- [v1.9.0 release-package and live verification](validation/v1.9.0.md)
- [v1.8.2 release-package verification](validation/v1.8.2.md)
- [v1.8.1 package verification and stable publication](validation/v1.8.1.md)
- [Recorder publication: live comparison and limits](validation/recorder-publication.md)
- [v1.8.0 release and beta observations](validation/v1.8.md)
- [ADR-0014 continuity and tariffs](validation/adr-0014.md)
- [Post-v1.7 consolidation](validation/post-v1.7.md)
- [v1.6 validation](validation/v1.6.md)

These records keep their original paths, builds, outcomes, skipped checks and
accepted gaps. An accepted design or a published release does not establish that
every scenario or real hardware configuration was verified.

### Release notes

Versioned scope and upgrade guidance:
[v1.10.2](releases/1.10.2.md), [v1.10.1](releases/1.10.1.md), [v1.10.0](releases/1.10.0.md),
[v1.9.0](releases/1.9.0.md), [v1.8.2](releases/1.8.2.md), [v1.8.1](releases/1.8.1.md), [v1.8.0](releases/1.8.0.md),
[v1.7.2](releases/1.7.2.md),
[v1.7.1](releases/1.7.1.md), [v1.7.0](releases/1.7.0.md),
[v1.6.0](releases/1.6.0.md), [v1.5.2](releases/1.5.2.md),
[v1.5.1](releases/1.5.1.md). See the [changelog](../CHANGELOG.md) for delivered changes.
