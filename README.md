# Electricity Pro

![Electricity Pro logo](docs/assets/electricity-pro-icon.svg)

**Understand your electricity use, see what it costs, and find better times to use it.**

Electricity Pro brings live power, energy totals, price insights and cost estimates
together in Home Assistant. It works with compatible sensors you already have
and complements the native Energy Dashboard—you do not need solar panels or a
battery to get started.

[Install with Marketplace / HACS](#marketplace-and-hacs-installation-recommended) ·
[Configure your sources](docs/guides/configuration.md) ·
[Add a dashboard](examples/dashboards/README.md#quick-installation)

**Stable: [latest published release](https://github.com/guslund-jpg/electricity-pro/releases/latest).**
See [release scope](#release-scope)
before installing code or examples from `main`.

[![Enhanced dashboard showing live power, effective price, cost rate and daily and monthly readings](docs/assets/screenshots/enhanced-overview.png)](docs/assets/screenshots/enhanced-overview.png)

*A real, user-configured Enhanced dashboard. It requires Mushroom and ApexCharts
Card; the [Standard dashboard](#dashboard) uses only built-in Home Assistant cards.
This installation retains older labels: “Cost today/month” shows supplier costs,
not total household costs. Current examples distinguish supplier costs from total
cost estimates. Layout, language and readings vary by installation.*

## Who is Electricity Pro for?

For Home Assistant users who want to answer practical questions:

- **What am I using and spending?** See live power, today's and this month's
  energy, and cost estimates based on the sources and charges you configure.
  Partial coverage and excluded charges remain explicit; estimates are not bills.
- **Is now a good time to use electricity?** Use a fixed price threshold or
  opt-in Adaptive Good Time, and compare upcoming cheapest 1h, 2h and 3h windows
  when a native Nord Pool forecast is available.
- **How can I act on this?** Add the sensors to a dashboard or use them in your
  own Home Assistant notifications and automations. Electricity Pro does not
  start appliances or control a battery for you.

## Why Electricity Pro?

Keep the Energy Dashboard for its overview and use Electricity Pro for live
cost context, timing insights and sensors you can build on. Compatible Home
Assistant entities provide the inputs; the calculations are not tied to one
meter or electricity supplier.

Choose **Tibber fast track** when Tibber supplies both your contracted price and
Pulse measurements, or **Custom or mixed sources** for other compatible entities.
Forecast insights use Home Assistant's native Nord Pool integration. Grid fees,
taxes and fixed fees are optional inputs: adding the applicable charges makes
cost estimates more complete.

Have a recent electricity-supplier bill and grid-provider bill available during
configuration. See the [configuration guide](docs/guides/configuration.md) for
source requirements and price-component definitions.

---

## Release scope

Use the [latest published release](https://github.com/guslund-jpg/electricity-pro/releases/latest)
for ordinary installations; **v1.7.2** remains the latest stable release.
[v1.8.0b4](https://github.com/guslund-jpg/electricity-pro/releases/tag/v1.8.0b4)
was published on 29 November 2026 as an opt-in pre-release, with monthly cost
components and charts, four-view dashboards, optional Enhanced Clean in both
languages, a native Standard forecast table and optional fixed-price export
compensation estimates.
See the [beta scope and upgrade notes](docs/releases/1.8.0.md).
**v1.8.0b4**, prepared from `c49d7cd` and published from `119ecc8`, combines the
post-b3 fixes and the Enhanced/Enhanced Clean forecast gaps and 60-hour window.
Its [candidate record](docs/validation/v1.8.md#v180b4-candidate--29-november-2026)
records completed HA lifecycle verification, the separate YAML rollout and
pre-release publication after green GitHub checks.

**Next candidate: v1.8.0b5, not yet published.** It includes the monthly chart
stacking fix and the Recorder period-reset/late-booking fixes, with unchanged
HA minimum and experimental hardware limits. Existing incorrect Recorder
statistics are not repaired. The new candidate's HA lifecycle checks remain
pending while the test server is unreachable. See the
[b5 preparation record](docs/validation/v1.8.md#v180b5-candidate--1-december-2026).

The stable version's [v1.7.2 notes](docs/releases/1.7.2.md) remain
available. **Home Assistant Core 2026.9.0 or newer is required.**

A source version on `main` can precede publication. GitHub releases and their
tags identify what has actually been published; the source version alone does
not make an update available through HACS.

Optional production/export/household sources and compatibility diagnostics remain
**experimental / not hardware-verified**. Synthetic validation does not establish
real solar or battery compatibility. Fixed-price export compensation is a partial
estimate, kept separate from import costs and not reconciled against supplier
bills. Battery control, calculated site balance and demand-charge estimates are
outside this beta.

Documentation on `main` may move ahead of the stable release. Use tagged releases
for ordinary installations and a separate test installation for development code.

## Features

### Live Monitoring

Monitor your home's energy usage in real time.

Current Power represents signed net-grid power: positive means import and
negative means export. Export compensation is not inferred from import prices.

- Current Power
- Energy Today
- Energy This Month
- Current Electricity Price
- Current Market Price when a Nord Pool forecast source is configured
- Average Market Price Today for long-term retrospective market statistics;
  it is not used for recommendations
- Effective Price
- Current Cost Rate
- Cost Today
- Consumption-Weighted Average Price Today
- Cost This Month
- Peak Power Today
- Current L1 / L2 / L3
- Voltage L1 / L2 / L3
- Monthly Peak Hour Consumption
- Monthly Peak Hour Time.

Monthly cost estimates expose known variable components, accrued fixed supplier
and grid fees, earlier unsplit costs, VAT where its basis is known, and rounding
differences. Enhanced includes a stacked monthly variable-cost chart. Historical
component coverage begins when it was recorded; older costs are not reconstructed.

### Fixed export price (experimental)

With a confirmed directional lifetime export-energy source, configure a separate
fixed export price and its currency, VAT and included compensation components.
Daily and monthly estimates retain positive, zero and negative amounts, their
observed/priced energy coverage, and saved history. Negative compensation is a
cost for export. Import costs are not reduced by these separate estimates.
Real nonzero export and supplier settlement remain unverified.
See [configuration and limits](docs/guides/production-export.md#fixed-export-price-beta).

### Insights

- Consumption Timing Score Yesterday compares when electricity was consumed
  with yesterday's relative Effective Prices (available after a sufficiently
  complete day of observations)
- Good Time to Use Electricity using either the existing fixed Effective Price
  threshold or an opt-in adaptive comparison with similar historical hours
- Cheapest upcoming 1h window start (Nord Pool forecast)
- Cheapest upcoming 2h window start (Nord Pool forecast)
- Cheapest upcoming 3h window start (Nord Pool forecast)
- Average scheduling price for each cheapest 1h, 2h and 3h window. This is the
  Nord Pool market price plus the configured supplier markup, variable grid
  fee, and Energy Tax,
  not a complete household Effective Price.
- Next inexpensive 1h window start only when the forecast and live Effective
  Price have comparable, complete component scopes
- Price direction (Nord Pool forecast; two-hour averaged trend)

### Native Home Assistant Integration

- Standard sensor entities
- Recorder compatible
- Long-term statistics compatible
- Automation friendly
- Dashboard friendly

### Built for Reliability

- Native Home Assistant integration
- Automated testing
- Continuous Integration
- Open architecture
- Contributor friendly

---

## Roadmap

Flexible-load recommendations and storage planning are future directions.

See the [roadmap](ROADMAP.md) for scope and validation limits, and the
[changelog](CHANGELOG.md) for released history.

---

## Dashboard

Start with the **Standard dashboard**. It uses only cards included with Home
Assistant and covers live measurements, daily and monthly statistics, Effective
Price, current market-price context, and scheduling and retrospective insights.

| Example            | Recommended for                                | Additional requirements      |
| ------------------ | ---------------------------------------------- | ---------------------------- |
| **Standard**       | Most users and first-time setup                | None                         |
| **Enhanced**       | Richer presentation and forecast charts        | Mushroom and ApexCharts Card |
| **Enhanced Clean** | Enhanced gauges/charts with fewer explanations | Mushroom and ApexCharts Card |

Marketplace / HACS installs the integration but does not add a dashboard automatically. The
[one-minute dashboard guide](examples/dashboards/README.md#quick-installation)
links directly to all three ready-to-copy variants in English and Swedish.

### Explore prices and timing

These real Enhanced dashboard screenshots show two complementary views. Select
an image to open it at full size.

| Recorded power and price comparison | Upcoming prices and cheapest windows |
| ---------------------------------- | ------------------------------------ |
| [![Recorded power above a comparison of market, supplier and effective prices](docs/assets/screenshots/enhanced-trends.png)](docs/assets/screenshots/enhanced-trends.png) | [![Nord Pool market-price forecast and cheapest 1h, 2h and 3h window cards](docs/assets/screenshots/enhanced-forecast.png)](docs/assets/screenshots/enhanced-forecast.png) |

The power chart uses Current Power (net grid import/export), despite the older
“Household power” title; it is not the separate optional household-demand sensor.
The forecast chart shows market prices, while window averages include configured
supplier additions, variable grid fees and energy tax. They need not match the
chart's market-price level. The screenshots show the older individual-interval
Price direction; v1.6.0 changes that entity to a
[two-hour averaged trend](docs/reference/sensors.md#price-trend--next-2-hours).
Screenshots show one installation's readings and
Swedish formatting, not guaranteed costs or savings.

---

## Automation examples

Start with an [opt-in cheapest-window reminder](examples/automations/README.md)
for a 1h, 2h or 3h window. The same separately installed package includes an
explicitly requested appliance-action **dry run**—it only sends a notification
until you deliberately configure a supported device action.

Requests have an average-price ceiling and cancel when the selected window
changes before starting. They do not resume after a restart or silently catch
up on missed starts. Review the guide's freshness limitations and test the dry
run before connecting a real appliance. EV charging control remains future work.
These examples are not installed or enabled by Marketplace / HACS.

Additional [notification and Good Time examples](examples/automations/followups.md)
cover a daily best-currently-available window notice, a next-inexpensive-hour
reminder, and a humidity/dehumidifier simulation with separate start/stop
thresholds and unavailable-input handling. No real-device control is enabled.

## Installation

### Marketplace and HACS installation (recommended)

Electricity Pro v1.7.x and the current `main` branch require
Home Assistant **2026.9.0 or newer**. Upgrade Home Assistant before installing them.
Released v1.6.0 retains its Home Assistant 2025.9.0 minimum; older installations
can remain on that release until Home Assistant is upgraded.

Electricity Pro is included in the default HACS / Marketplace catalog. You do
**not** need to add a custom repository. The [catalog submission](https://github.com/hacs/default/pull/10261)
was merged on 4 November 2026.

Starting with **Home Assistant 2026.11**, HACS is the built-in **Marketplace**
under Settings. On earlier supported Home Assistant versions, use HACS instead.
See the [official Marketplace documentation](https://www.home-assistant.io/integrations/marketplace/)
for setup and migration information.

1. **Home Assistant 2026.11 or newer:** open **Settings → Marketplace**, search
   for **Electricity Pro**, and install it.
   **Earlier supported versions:** open **HACS → Integrations**, search for
   **Electricity Pro**, and download it. HACS must already be installed.
2. Restart Home Assistant.
3. Add **Electricity Pro** from **Settings → Devices & Services → Add integration**.

Existing users do not need to remove or reinstall Electricity Pro just because
it is now in the default catalog. Home Assistant 2026.11 migrates existing HACS
installations to Marketplace. Electricity Pro remains a community integration,
not a Home Assistant Core integration.

Forecast insights additionally require Home Assistant's native Nord Pool
integration to be configured. They do not use the older HACS Nord Pool custom
integration. Electricity Pro inherits the native integration's currency and,
for single-area entries, its price area automatically. It asks for an area only
when the selected Nord Pool entry contains several.

Holiday-aware high/low grid tariffs optionally require Home Assistant's
**Workday** integration. Configure Workday for your country and exclude
holidays, then select its binary sensor in the Electricity Pro options. Workday
is not required when you use a constant grid fee or do not need holiday
exceptions.

### After installation: find your data

Electricity Pro creates Home Assistant entities; it does not replace or modify
your dashboards automatically. Find all available values under **Settings →
Devices & services → Electricity Pro → Entities**. From there, individual
entities can be added to any existing dashboard.

Three optional, ready-to-copy dashboard variants are maintained in
[`examples/dashboards`](examples/dashboards/README.md):

- **Recommended:** [`electricity-pro.yaml`](examples/dashboards/electricity-pro.yaml)
  uses only cards built into Home Assistant.
  [Svensk version](examples/dashboards/electricity-pro-sv.yaml).
- [`electricity-pro-enhanced.yaml`](examples/dashboards/electricity-pro-enhanced.yaml)
  adds Mushroom and ApexCharts Card presentation.
  [Svensk version](examples/dashboards/electricity-pro-enhanced-sv.yaml).
- [`electricity-pro-enhanced-clean.yaml`](examples/dashboards/electricity-pro-enhanced-clean.yaml)
  keeps Enhanced's gauges/charts with compact value cards and fewer explanations.
  [Svensk version](examples/dashboards/electricity-pro-enhanced-clean-sv.yaml).

Dashboard YAML is not installed or imported by Marketplace / HACS. Follow the
[dashboard installation guide](examples/dashboards/README.md#quick-installation) to
create a manual dashboard, copy an example, and verify its entity IDs.

If Home Assistant stores its database on an SD card, you can reduce writes by
excluding duplicate meter readings and live diagnostics from Recorder. Keep
recording Electricity Pro Current Power and the prices used by the example
dashboards. See the [Recorder guide](docs/guides/recorder.md) for an optional
configuration example and what to keep recording.

### Manual installation

1. Copy the `custom_components/electricity_pro` folder into your Home Assistant configuration.
2. Restart Home Assistant.
3. Add **Electricity Pro** from **Settings → Devices & Services**.
4. Choose **Tibber fast track** when Tibber provides both the contract price and
   Pulse measurements. Otherwise choose **Custom or mixed sources**, select the
   compatible Home Assistant entities, and declare the selected price source's
   included components and VAT treatment. VAT-excluded prices and native Nord
   Pool forecasts also need an explicit VAT percentage; see
   [VAT configuration and upgrade guidance](docs/guides/vat-pricing.md).

See the [configuration guide](docs/guides/configuration.md) for source examples,
grid-tariff settings, and optional Nord Pool and Workday features.

Forecast features use the native Home Assistant Nord Pool integration. The
legacy HACS Nord Pool integration is not required or supported as a forecast source.

---

## Documentation

- [Documentation index](docs/README.md)
- [Configuration guide](docs/guides/configuration.md)
- [Optional production, export and household demand (experimental)](docs/guides/production-export.md)
- [Installation and power compatibility diagnostic (experimental)](docs/guides/flow-compatibility.md)
- [v1.6 synthetic test lab and release evidence](examples/testing/README.md)
- [Recorder and database-write guidance](docs/guides/recorder.md)
- [Roadmap](ROADMAP.md)
- [Architecture](docs/development/architecture.md)
- [Contributing](CONTRIBUTING.md)
- [Changelog](CHANGELOG.md)

---

## Project Vision

Electricity Pro aims to turn fragmented household electricity data into one
provider-independent view of usage and cost. It is designed to be:

- **P1/HAN meter and dongle independent.** Electricity Pro consumes compatible
  Home Assistant entities instead of tying its analytics to one meter product.
  Tibber Pulse, P1IB, HomeWizard P1 Meter, and Athom Homey Energy Dongle are
  examples of possible sources when their Home Assistant integrations expose
  measurements with the required meaning and units.
- **Electricity-supplier independent.** Supplier prices, per-kWh markups, and
  fixed supplier fees are treated as explicit inputs rather than assumptions
  about one retailer.
- **Grid-provider independent.** Variable grid charges, time-of-use schedules,
  fixed grid fees, and holiday rules can be described without provider-specific
  calculation branches.
- **Spot-market independent in its data model.** Live market prices can come
  from any compatible Home Assistant price entity. Forecast insights currently
  use Home Assistant's native Nord Pool integration; support for other markets,
  such as EPEX SPOT, requires a compatible forecast source.

The path from meter to electricity bill differs by country and household.
Meters, suppliers, grid operators, and spot markets expose different sensors,
APIs, tariffs, markups, and fixed charges. Regulated taxes and VAT add another
layer. Electricity Pro normalizes these inputs and combines only components
whose meaning is known, aiming to get as close as the available data permits to
the household's true electricity cost.

That cost model supports clearer statistics, better scheduling insights, and
reliable inputs for Home Assistant automations. Most price and tariff details
are optional: Electricity Pro remains useful with a compatible power source and
spot price, which is often the largest time-varying component. Adding the
applicable supplier, grid, and tax information makes cost-based results more
complete. Missing components remain explicit rather than being silently
guessed.

Some capabilities may initially support a narrower source when that allows a
reliable first implementation, but the underlying contracts should remain
provider-independent.

---

## Project Status

See [Release scope](#release-scope) for the published version and validation limits.
The [roadmap](ROADMAP.md) distinguishes the measured flows in v1.6 from future
battery and device-specific work.

---

## Contributing

Contributions, ideas and feedback are always welcome.

Please read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request.

---

## License

This project is released under the MIT License.
