# Electricity Pro

<!-- markdownlint-disable-next-line MD033 -->
<img src="docs/assets/electricity-pro-icon.svg" alt="Electricity Pro logo" width="96" height="96">

**Understand your electricity use, see what it costs, and find better times to use it.**

Electricity Pro brings live readings, cost estimates and price planning together
in Home Assistant. Use compatible sensors you already have, start with the data
available in your home, and add more detail when you need it. Solar panels and a
battery are optional.

**Independent of your meter, providers and spot market.** A core purpose of
Electricity Pro is to bring together data from different P1/HAN readers and
dongles, electricity suppliers, grid providers and spot markets. Use compatible
Home Assistant sensors for measurements and live prices, and enter supplier and
grid fees from your agreements. Forecast features currently use native Nord Pool.

**A simpler start with Tibber.** If you use Tibber contract prices and a Pulse,
the **Tibber fast track** discovers compatible sources automatically. Other
setups use **Custom or mixed sources** to select measurement and price sources
separately.

[Get started](#prerequisites) · [Dashboard guide](#dashboard) ·
[Explore the roadmap](ROADMAP.md) · [Latest release](https://github.com/guslund-jpg/electricity-pro/releases/latest)

[![Enhanced Clean overview with the current price, gauges, today's cost, cheapest periods and charts](docs/assets/screenshots/enhanced-clean-overview.png)](docs/assets/screenshots/enhanced-clean-overview.png)

*Enhanced Clean on a real installation, in Swedish and dark mode. The dashboard is
also available in English. Readings and visible cards depend on your installation.*

<!-- Existing section links remain valid after the overview was shortened. -->
<!-- markdownlint-disable MD033 -->
<a id="who-is-electricity-pro-for"></a>
<a id="features"></a>
<a id="live-monitoring"></a>
<a id="insights"></a>
<a id="native-home-assistant-integration"></a>
<a id="built-for-reliability"></a>
<!-- markdownlint-enable MD033 -->

## What you get

- **See what is happening now.** Follow current power, Effective Price and the
  hourly cost rate, alongside daily and monthly energy use.
- **Understand the cost.** See estimates built from your configured prices,
  supplier fees, grid fees and taxes, with monthly components and coverage.
- **Plan electricity use.** Check Good Time advice and the cheapest upcoming
  1h, 2h and 3h windows when a native Nord Pool forecast is available.
- **Be ready on time.** Say "this needs 4 hours and must be finished by 07:00", and
  get the cheapest start and the latest safe start. An optional example reminds
  you when it is time. [Plan a flexible load](docs/guides/flexible-loads.md)
- **Make it your own.** Use ordinary Home Assistant entities in dashboards,
  notifications and your own automations. Keep the native Energy Dashboard for
  its overview and add Electricity Pro's live cost and timing context.

The [sensor catalogue](docs/reference/sensors.md) explains individual values.

## Prerequisites

You need **Home Assistant Core 2026.9.0 or newer** and compatible Home Assistant
source entities. A power source provides live readings; energy and price sources
enable the corresponding totals, costs and insights. See the
[source checklist](docs/guides/configuration.md#required-and-optional-inputs).

- **Nord Pool — for forecasts and cheapest periods.** For the Nordic market,
  configure Home Assistant's [native Nord Pool integration](https://www.home-assistant.io/integrations/nordpool/)
  with your bidding area and currency. It is currently the supported forecast
  source; live readings and costs can use other compatible price sensors without it.
- **Workday — for holiday-aware high/low grid tariffs.** Configure Home
  Assistant's [Workday integration](https://www.home-assistant.io/integrations/workday/)
  for your country, exclude **Holidays**, then select its binary sensor in
  Electricity Pro. It is not needed for a constant grid fee or a time-based
  tariff without holiday exceptions. See the [grid-tariff guide](docs/guides/configuration.md#grid-tariff-fees).
- **Mushroom and ApexCharts Card — for the supplied dashboard.** Install both
  frontend packages through Marketplace/HACS before adding Enhanced Clean.
  They provide its value cards and charts. See the [dashboard prerequisites](examples/dashboards/README.md#required-frontend-dependencies).

## Installation

### Marketplace and HACS installation (recommended)

1. Find **Electricity Pro** in Marketplace or **HACS → Integrations** and
   install it. It is included in the default catalogue.
2. Restart Home Assistant.
3. Open **Settings → Devices & services → Add integration → Electricity Pro**.
4. Follow the setup screens. Use **Tibber fast track** for Tibber contract prices
   and Pulse measurements, or **Custom or mixed sources** for other combinations.

Electricity Pro is a community integration. See the
[Marketplace setup documentation](https://www.home-assistant.io/integrations/marketplace/)
if Marketplace or HACS is not yet available on your installation.

### Configure your sources

Start with your meter and price sources. Have your supplier and grid-provider
bills available when adding fees and taxes. Native Nord Pool adds price forecasts;
Workday is optional for holiday-aware high/low grid tariffs. Optional production,
export and household-demand sources can be left unconfigured.

[Follow the configuration guide](docs/guides/configuration.md) for the setup
sequence and the meaning of each source and price component.

### Manual installation

Copy `custom_components/electricity_pro` from the chosen release into your Home
Assistant configuration, restart, then add Electricity Pro under **Devices &
services**. Use the same configuration guide afterward.

Releases after v1.10.2 also have `electricity_pro.zip`. Extract it into
`custom_components/electricity_pro`, not directly into `custom_components`.

<!-- markdownlint-disable-next-line MD033 -->
<a id="after-installation-find-your-data"></a>

## Dashboard

**Enhanced Clean** is the maintained Electricity Pro dashboard, available in
[English](examples/dashboards/electricity-pro-enhanced-clean.yaml) and
[Swedish](examples/dashboards/electricity-pro-enhanced-clean-sv.yaml). It combines
value cards, gauges and interactive charts with short cost and coverage notes.
Both language versions require **Mushroom and ApexCharts Card**.

It has four views: **Overview**, **Prices**, **Energy and costs**, and
**Electrical Details**. [Copy the YAML](examples/dashboards/README.md#quick-installation)
into a separate dashboard. Integration upgrades leave existing dashboards in
place; copy new YAML when you want layout updates and retain your customizations.

Find the entities themselves under **Settings → Devices & services → Electricity
Pro → Entities**. They can also be added to your existing dashboards.

### Explore prices and timing

| Prices | Energy and costs |
| --- | --- |
| [![Cheapest 1h, 2h and 3h periods above price history and spot prices for today and tomorrow](docs/assets/screenshots/enhanced-clean-prices.png)](docs/assets/screenshots/enhanced-clean-prices.png) | [![Daily and monthly cost cards above a monthly cost table and chart](docs/assets/screenshots/enhanced-clean-energy.png)](docs/assets/screenshots/enhanced-clean-energy.png) |

The spot-price chart excludes VAT, while the averages for the cheapest periods
include configured supplier, grid and tax additions. Costs are estimates, and
demand charges are not included. The pictures show one home, with no guaranteed
cost or saving. See the [dashboard guide](examples/dashboards/README.md) for all
four views.

An optional [energy flow card](examples/cards/README.md) shows live power from the grid
to your home and devices.

<!-- markdownlint-disable MD033 -->
<a id="why-electricity-pro"></a>
<a id="project-vision"></a>
<!-- markdownlint-enable MD033 -->

## Design ideas

**Use your own sources.** Meter, supplier and grid-provider inputs meet through
compatible Home Assistant entities. Live prices can use compatible price sensors;
forecast insights currently use native Nord Pool.

**Make costs understandable.** Add only components whose meaning is known.
Coverage and missing charges remain visible as you build a more complete setup.

**Turn understanding into useful choices.** Measurements support statistics,
price planning and explainable advice. The [product vision](docs/development/vision.md)
and [design principles](docs/development/design-principles.md) describe this direction.

<!-- markdownlint-disable-next-line MD033 -->
<a id="project-status"></a>

## Release scope

Use the [latest published release](https://github.com/guslund-jpg/electricity-pro/releases/latest)
for normal installations. Documentation and examples on `main` can include work
awaiting release. [Release notes](docs/README.md#release-notes) describe versioned
changes and upgrade details.

Costs are estimates based on configured charges and observed consumption. Optional
production/export/household flows and fixed-price export compensation remain
**experimental**, with real hardware and supplier-settlement verification still
open. Export estimates stay separate from import costs.

<!-- markdownlint-disable-next-line MD033 -->
<a id="fixed-export-price-experimental"></a>

For those optional features, read [source requirements and limits](docs/guides/production-export.md)
before configuring them. Electricity Pro provides advice and entities; it does
not automatically control appliances or batteries.

## Automation examples

Start with a [cheapest-window reminder](examples/automations/README.md), plan a
[load before a deadline](examples/automations/flexible-load.md) or explore
[Good Time and notification examples](examples/automations/followups.md). These
are separately installed examples. Appliance-action examples begin as
notification-only dry runs and need deliberate device-specific configuration.

## Roadmap

The [roadmap](ROADMAP.md) follows the main product ideas through **Next**, **Later**,
**Longer term** and **Paused**. It explains what each direction needs before it
can move forward. Released changes belong in the [changelog](CHANGELOG.md).

## Documentation

| You want to… | Start here |
| --- | --- |
| Set up or troubleshoot your installation | [User guides](docs/README.md#setup-and-troubleshooting) |
| Understand a measurement or calculation | [Sensor catalogue](docs/reference/sensors.md) |
| Keep useful history while reducing unnecessary writes | [Recorder guide](docs/guides/recorder.md) |
| Explore the design or contribute | [Development and decisions](docs/README.md#development-and-decisions) |
| Review releases and test evidence | [Validation and releases](docs/README.md#validation-and-releases) |

## Contributing

Ideas, bug reports and contributions are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md)
for the development workflow and checks.
For suspected security vulnerabilities, follow the [security policy](SECURITY.md).

## License

Electricity Pro is released under the [MIT License](LICENSE).
