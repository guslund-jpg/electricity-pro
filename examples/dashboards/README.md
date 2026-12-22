# Example dashboards

**Choose a view of your electricity that suits you.** Standard, Enhanced and
Enhanced Clean use the same Electricity Pro entities and calculations. Start
with Standard for native Home Assistant cards, or choose an Enhanced variant
for richer charts and presentation.

## Choose a dashboard

| Variant | Choose it for | Additional cards |
| --- | --- | --- |
| **Standard** | A straightforward first setup with native cards and a forecast table | None |
| **Enhanced** | Interactive charts, gauges and explanations alongside the values | Mushroom and ApexCharts Card |
| **Enhanced Clean** | The Enhanced charts with a quieter layout and compact value cards | Mushroom and ApexCharts Card |

All three have four views:

| View | What you find |
| --- | --- |
| **Overview / Översikt** | Current power, Effective Price, cost rate, Good Time and cheapest 1h/2h/3h windows |
| **Prices / Priser** | Upcoming spot prices, cheapest windows and recorded price comparisons |
| **Energy and costs / Energi och kostnader** | Daily/monthly energy and cost estimates, plus configured optional flows |
| **Electrical Details / Eldetaljer** | Phase measurements, average/peak power, optional power channels and six-/24-hour power history |

## Language versions

| Variant | English | Svenska |
| --- | --- | --- |
| Standard | [English YAML](electricity-pro.yaml) | [Svensk YAML](electricity-pro-sv.yaml) |
| Enhanced | [English YAML](electricity-pro-enhanced.yaml) | [Svensk YAML](electricity-pro-enhanced-sv.yaml) |
| Enhanced Clean | [English YAML](electricity-pro-enhanced-clean.yaml) | [Svensk YAML](electricity-pro-enhanced-clean-sv.yaml) |

Choose the YAML language explicitly; dashboard labels follow that file.
Translated entity states follow your Home Assistant profile language. The two
languages use the same sources, settings and conditions.

**Svenska:** Välj svensk YAML ovan och svenska som profilspråk för svenska
sensortillstånd. Standard använder inbyggda kort; båda Enhanced-varianterna kräver
Mushroom och ApexCharts Card. **Snittpris 1h period** avser den parade billigaste
perioden; **Konsumptionspoäng** beskriver gårdagens förbrukningsmönster relativt
elpriserna.

## Quick installation

Install and configure Electricity Pro first. For Enhanced or Enhanced Clean,
also install the [required frontend cards](#required-frontend-dependencies).

1. Open a YAML file from the language table and use GitHub's **Copy raw file**.
2. In HA, open **Settings → Dashboards → Add dashboard → New dashboard from scratch**.
3. Give it a name, enable **Show in sidebar**, and create it.
4. Open **Edit dashboard**, take control if prompted, then select
   **Raw configuration editor** from the three-dot menu.
5. Paste the YAML, save and exit edit mode.
6. Match any missing entity IDs to **Settings → Devices & services → Electricity
   Pro → Entities**. HA may have assigned a different suffix.

You can keep several variants as separate dashboards while choosing a favourite.
Marketplace/HACS installs the integration; dashboard YAML is copied separately.

**Updating an existing dashboard:** copy the new YAML when you want its changes,
retaining your local entity IDs and scales. An integration upgrade leaves your
saved dashboard unchanged. Older `trends` links should use `prices` for planning
or `energy` for statistics; `overview` and `details` keep their paths.

## Standard dashboard

Standard uses built-in headings, gauges, tiles, conditional cards and history
graphs. It includes a native spot-price forecast table and separate six-hour
and 24-hour power graphs.

The forecast table expands to show source intervals in HA's local time zone,
including quarter-hours. Repeated autumn hours include `CET`/`CEST` or the
applicable zone abbreviation. Known zero and negative prices stay visible;
completed intervals disappear and missing periods stay missing. A source outage
or exhausted forecast shows a missing-data note.

The table declares its source's VAT treatment. Spot prices exclude supplier
markup, energy tax and grid fees; cheapest-window averages include configured
additions and may differ. The native history graphs show recorded values, while
the table presents future intervals. It creates no extra helper entities or
Recorder history for the forecast.

![Illustrative Electricity Pro standard dashboard](electricity-pro-preview.svg)

*Illustration of an earlier layout. The four-view table above describes the
current examples; visible values depend on your configured sources.*

### Set the live gauge scales

Choose scales that fit your home and currency. Example values are:

| Gauge | Unit | Range | Yellow from | Red from |
| --- | --- | --- | --- | --- |
| Current Power | W | 0–10,000 | 4,000 | 7,000 |
| Effective Price | Currency/kWh | 0–3 | 1 | 1.5 |
| Current Cost Rate | Currency/h | 0–20 | 5 | 10 |

Edit `min`, `max` and `severity` in the cards or YAML. Put the green boundary at
`min`, yellow below red, and `max` above red. Use your observed power range and
prices; choose the cost-rate limit independently. Both 6 kW at 1.50/kWh and 2 kW
at 4.50/kWh give a rate of 9/hour.

Lower `min` to display signed values where relevant. During export, Current Cost
Rate is unavailable because its calculation uses the import price. The numeric
value still displays when it falls outside the gauge scale.
[Signed-power details](../../docs/reference/sensors.md#current-power-and-signed-flow)

**Svenska:** Välj en egen röd gräns för **Kostnad per timme just nu**, i valuta per
timme. Lägg gulgränsen under den och skalans max över den.

## Requirements

Use compatible sources for the cards you want. Forecast features need native
Nord Pool; missing optional measurements do not prevent the core dashboard
from working. [Configure your sources](../../docs/guides/configuration.md).

### Optional production, export and household demand (experimental)

Power readings belong in Electrical Details; daily/monthly energy appears in
Energy and costs. Power and energy sources can be configured independently.
Optional energy is labelled **partial**, with source/coverage details in More info.
Household demand uses selected non-storage load sources and excludes battery
charging. These readings do not replace grid import in cost calculations.
[Source meanings and limits](../../docs/guides/production-export.md)

These groups hide absent or `unknown` entities but keep valid zero and
`unavailable` readings visible. An outage can therefore remain visible. A retained
entity from removed configuration can also keep a group visible.

### Existing optional measurements

Other optional cards generally hide `unknown`/`unavailable` entities. HA shows
conditional cards while editing: exit edit mode before checking visibility.
Replace entity IDs throughout the YAML if yours differ. Remove cards you do not
need without changing the integration.

### Export compensation estimates (experimental)

Separate export estimates appear under Today and This month. The daily amount
is included in the monthly amount, so do not add them together. Import costs and
the stacked variable-cost chart remain separate from compensation.

Zero amounts remain visible; negative compensation means a cost for export.
Amounts describe saved observed/priced energy with partial coverage, including
when every observed interval was priced. They do not establish complete
calendar coverage or supplier-bill agreement. A saved amount can remain visible
during a source gap or with fixed export pricing off; inspect its status in More info.

Standard and Enhanced show coverage/missing-data notes. Clean uses the compact
**Export compensation (est.)** label in English and hides unavailable amount cards,
without substituting zero or a previous amount. The export group itself can
remain visible during an outage. Export power alone does not enable these groups.
[Estimate details](../../docs/reference/sensors.md#export-compensation-estimates)

Known-zero manual checks and the remaining nonzero/hardware gaps are retained in
the [v1.8 verification record](../../docs/validation/v1.8.md).

<!-- markdownlint-disable-next-line MD033 -->
<a id="demand-charge-estimate-unreleased-experimental"></a>

### Demand charge estimate (optional)

With demand settings enabled, all six examples show a separate provisional group
after the monthly summary in **Energy and costs**. The amount and status use the
existing three-day hourly peak estimate, with an explicit **Not included in total
cost** note. Missing amounts are hidden while their status stays visible; known
zero remains visible. More info exposes peaks, price, coverage and the UTC+1 model.
The entire group hides when disabled. Both Enhanced variants include a compact
coverage note; Standard needs no extra cards.
[Setup and limits](../../docs/guides/configuration.md#optional-demand-charge-estimate)

## Card requirements

Standard needs no extra frontend cards. Both Enhanced variants need the same
Mushroom and ApexCharts resources below.

## Enhanced dashboard

Enhanced adds interactive forecast and price charts, richer value cards and a
stacked monthly variable-cost chart. It keeps explanatory notes alongside costs
and optional flows.

- **Price comparison:** market, supplier and Effective Price have different
  component scopes. The supplier line includes VAT/markup only when those can be
  identified; inseparable or unknown components can make it unavailable.
- **Forecast:** a 60-hour display window from local midnight shows retained source
  intervals. Unpublished periods and gaps stay blank, the line ends at the last
  supplied interval, and zero/negative prices remain numeric. The red Now marker
  advances when the chart updates. The window does not promise 60 hours of data.
- **Monthly costs:** up to twelve local cost months from the archive, with
  components, a reconciled tooltip and coverage table. Earlier unrecorded costs
  are not reconstructed. [Cost/chart definitions](../../docs/guides/costs-and-pricing.md#monthly-chart-data)
- **Power:** the six-hour detail chart uses individual recorded readings; the
  24-hour chart uses five-minute averages, so brief peaks may appear lower.
  Both headers show the latest Current Power independently of that averaging.

![Illustrative Electricity Pro enhanced dashboard](electricity-pro-enhanced-preview.svg)

*Illustration of an earlier layout; current examples use the four views above.*

### Required frontend dependencies

Install both packages through Marketplace/HACS and refresh the browser so their
resources load:

1. [Mushroom](https://github.com/piitaya/lovelace-mushroom) — value and insight cards.
2. [ApexCharts Card](https://github.com/RomRider/apexcharts-card) — charts.

A missing package/resource produces a custom-element error. Standard is available
with built-in cards while you set up the optional packages.

### ApexCharts Card v2 and v3

The v1.9.0 Enhanced and Enhanced Clean examples were locally rendered with
ApexCharts Card **2.2.3** and **3.0.0**, in both languages and narrow browser views.
Their monthly charts keep the classic layout and filtered legend, without the
extra series states introduced by v3. Time charts use an explicit local date/time
format to retain ApexCharts' own tooltip in both versions; the raw six-hour power
chart includes seconds. Current Power remains above both power charts.

Copy these YAML changes separately before upgrading the frontend card; a card
upgrade does not update saved dashboards. Retain your entity IDs and scales, then
reload the browser with its cache cleared. Standard has no ApexCharts dependency.
The examples keep `EVAL:` callbacks for v2 compatibility; v3 accepts them with a
deprecation warning. These local checks use synthetic HA data, not a live
HA/frontend or physical touch-device test.
[Upstream migration guide](https://romrider.github.io/apexcharts-card/stable/v3/migration/)

### Enhanced dashboard installation

After installing those resources, follow [Quick installation](#quick-installation)
with the Enhanced YAML in your chosen language. Check all four views outside
edit mode. The same steps apply to Enhanced Clean.

For phase-current gauges, the example assumes a 20 A main fuse with yellow at
14 A and red at 18 A. Adjust all three phase scales together for your installation.

If an older copied spot-price forecast stays on **Loading**, remove
`update_interval: 1min` from that forecast card and keep source-driven updates.
This [ApexCharts configuration workaround](https://github.com/RomRider/apexcharts-card/issues/1120)
was reported working on the maintainer's semi-production installation and mobile
on 3 November 2026; it is not an upstream library fix. Automated checks protect
its absence, while later browser evidence is recorded in
[post-v1.7 validation](../../docs/validation/post-v1.7.md).

## Enhanced Clean dashboard

Both Enhanced variants organize **Energy and costs** into daily/monthly value
cards, a monthly cost table and variable-cost history. Native
[Sections](https://www.home-assistant.io/dashboards/sections/) use up to two columns
and stack on smaller screens. Demand charges and optional energy flows have
separate sections; export compensation is not deducted from import totals.
The cost table reuses the total estimate's existing component, VAT and rounding
amounts, independently of any external supplier-cost card.

Clean keeps Enhanced's four views, gauges and charts, including the cost table
and short cost/coverage notes. It omits extended flow explanations and the history
table beneath the monthly chart. Estimate/partial labels and More info remain.
Choose Standard or Enhanced for explanations of the optional flows beside their
values. Sources and stored history retain their meanings. Clean creates no
helper entities or extra Recorder history.

## Customization

Adjust entity IDs, gauge scales, card order and views in your saved dashboard.
Keep your edits when copying a later YAML revision. Calculations and source
settings remain in the integration, independent of the chosen layout.
