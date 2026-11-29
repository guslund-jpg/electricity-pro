# Example dashboards

Electricity Pro includes Standard, Enhanced and the optional Enhanced Clean.
All three are presentation choices using the same integration entities and
calculations. Standard uses native Home Assistant cards; both Enhanced variants
use Mushroom and ApexCharts Card.

Standard and Enhanced include context notes about priced consumption, fixed
fees, missing components and partial/unverified monthly energy. Enhanced Clean
keeps gauges, value cards and charts, with compact estimate/partial labels and
details available through More info instead of explanatory text cards.

To see these presentation changes in an existing manually copied dashboard,
update its YAML from the appropriate example. Updating the integration alone
does not rewrite that dashboard. Sensor entity IDs and calculations are unchanged.

## Choose a dashboard

Household cost estimates are shown before the supplier-only breakdown.
They include observed effective variable costs plus accrued fixed fees.
Standard and Enhanced's notes identify partial periods, missing settings and
excluded demand charges; Clean keeps compact estimate labels.
See [household cost estimates](../../docs/guides/costs-and-pricing.md#household-cost-estimates).

| Example | Choose it when | Dependencies |
| ------- | -------------- | ------------ |
| **Standard — recommended** | You want a reliable first setup using native Home Assistant cards | None |
| **Enhanced** | You want richer cards, combined price charts, and the forward-price chart | Mushroom and ApexCharts Card |
| **Enhanced Clean** | You prefer the Enhanced charts and gauges with fewer explanations and compact day/month value grids | Mushroom and ApexCharts Card |

Begin with Standard unless the enhanced presentation is important to you and
its two frontend dependencies are already installed. All variants use the same
Electricity Pro entities and can coexist as separate dashboards.

## Language versions

All three variants are available in English and Swedish:

| Example | English | Svenska |
| ------- | ------- | ------- |
| Standard | [English YAML](electricity-pro.yaml) | [Svensk YAML](electricity-pro-sv.yaml) |
| Enhanced | [English YAML](electricity-pro-enhanced.yaml) | [Svensk YAML](electricity-pro-enhanced-sv.yaml) |
| Enhanced Clean | [English YAML](electricity-pro-enhanced-clean.yaml) | [Svensk YAML](electricity-pro-enhanced-clean-sv.yaml) |

Choose the YAML language explicitly. Hard-coded dashboard labels do not switch
when you change your Home Assistant profile language. Both versions use the same
entity IDs, card dependencies, conditions, chart data and example thresholds.
The Swedish versions also translate the advice, partial-coverage notes and known
missing-cost components. Their dates use `YYYY-MM-DD HH:MM`.

Swedish cost tiles use **Total kostnad (ca)** under the day/month heading, and
**Effektivt snittpris** for the consumption-weighted average Effective Price.
These compact dashboard labels retain the existing estimate/price definitions;
full entity names and coverage attributes remain available through More info.
Forecast pairs use **Billigaste 1h period** and **Snittpris 1h period** (also
2h/3h): the average price belongs to the paired cheapest period.
**Pristrend 2h** retains the same two-hour trend.

The sensor's price-direction states have English/Swedish frontend translations;
raw states remain `rising`, `falling` and `stable` for existing automations.
Entity state presentation follows the Home Assistant profile language, separately
from the chosen dashboard YAML. State translations require Electricity Pro
1.7.2 or newer and a restart. Other dashboard labels only require copying the
selected YAML.

**Svenska:** Välj svensk YAML ovan och följ installationsstegen nedan. Standard
använder enbart inbyggda kort; Enhanced och Enhanced Clean kräver Mushroom och
ApexCharts Card. Enhanced Clean visar färre förklaringar och kompaktare värdekort.
Använd svenska som profilspråk för svenska sensortillstånd. Kopiera YAML-filen
på nytt för att uppdatera en befintlig dashboard.
**Konsumptionspoäng** i Standard beskriver gårdagens förbrukningsmönster i
förhållande till elpriserna.

Keep the English and Swedish examples together when changing operational
settings. Automated parity checks protect entity references, conditions,
numeric/chart settings, JavaScript and template state reads/branches. Template
rendering tests cover both languages; visual layout still needs a frontend check.

## Quick installation

HACS installs the Electricity Pro integration but does not create or modify
Home Assistant dashboards. Install any variant as a separate dashboard:

1. Open the chosen source file and use GitHub's **Copy raw file** button:
   - Standard: [English](electricity-pro.yaml) / [Svenska](electricity-pro-sv.yaml)
   - Enhanced: [English](electricity-pro-enhanced.yaml) / [Svenska](electricity-pro-enhanced-sv.yaml)
   - Enhanced Clean: [English](electricity-pro-enhanced-clean.yaml) / [Svenska](electricity-pro-enhanced-clean-sv.yaml)
2. In Home Assistant, open **Settings → Dashboards → Add dashboard**.
3. Choose **New dashboard from scratch**, give it a title such as
   **Electricity Pro**, enable **Show in sidebar**, and create it.
4. Open the dashboard, select **Edit dashboard**, and take control when
   prompted.
5. Open the three-dot menu and select **Raw configuration editor**.
6. Replace the editor contents with the copied YAML, then save and exit edit
   mode.
7. Confirm that the entity IDs match the Electricity Pro entities in your
   installation.

If a card reports that an entity does not exist, open **Settings → Devices &
services → Electricity Pro → Entities** and replace that entity ID in the
dashboard YAML. Home Assistant may assign an alternative suffix when an entity
name was already in use.

## Standard dashboard

The English and Swedish Standard examples use four views:

- **Overview / Översikt** — current power, Effective Price, current cost rate,
  Good Time and cheapest 1/2/3-hour windows with their average Effective Prices.
- **Prices / Priser** — a native spot-price forecast table, the same cheapest
  windows, further scheduling insights and recent price history.
- **Energy and costs / Energi och kostnader** — today's energy, costs and
  remaining-cost estimate, followed by this month's energy and cost breakdown
  and yesterday's Consumption Timing Score. Optional production, grid export,
  household energy and separate export compensation appear in their day/month
  groups.
- **Electrical Details / Eldetaljer** — phase measurements first, then average
  and peak power, monthly peak hour and optional power channels, with power
  history last, with separate 24-hour and six-hour native history graphs.

The monthly peak-hour heading follows its optional values: it hides when both
are absent, `unknown` or `unavailable`, and stays visible for a known zero.
Standard uses only native Home Assistant cards; it requires neither Mushroom
nor ApexCharts Card.

The forecast uses HA's built-in [Markdown card](https://www.home-assistant.io/dashboards/markdown/).
Expand it to see the published current/upcoming intervals, their local dates,
times in Home Assistant's configured time zone and spot prices in the source
currency per kWh. Ordinary periods use `HH:MM–HH:MM`; only the repeated autumn
hour adds a time-zone abbreviation, such as `CEST` or `CET`, to distinguish the
two occurrences. It keeps the supplied intervals, including quarter-hour
periods, and shows four decimal
places, known zero and negative prices. Completed intervals disappear as time
advances. Missing periods are not filled or converted into zero.

The table declares the source's VAT treatment. Spot prices exclude supplier
markup, energy tax and grid fees; they are separate from the Effective Prices
on the cheapest-window cards. A missing/unknown forecast source hides the card;
an unavailable source or exhausted forecast shows a missing-data note.
This is a table of forecast data. The native
[history graph](https://www.home-assistant.io/dashboards/history-graph/) reads
recorded history and does not plot this future interval list. Standard adds
no helper entities or Recorder writes for the table.

After copying the updated YAML, replace old `trends` bookmarks/navigation links
with `prices` for price planning or `energy` for energy/cost statistics.
The `overview` and `details` paths stay the same. Published v1.8.0b1 retains the
earlier three-view examples.

The Overview translates the Good Time binary state into actionable wording:
**Good time to use electricity** or **Wait for a better price**. Its tile shows
the current Effective Price rather than the localized `on` or `off` text.

![Illustrative Electricity Pro standard dashboard](electricity-pro-preview.svg)

The preview is illustrative and predates the four-view layout. Values, language,
and visible optional cards depend on the entities configured in your Home
Assistant installation.

### Set the live gauge scales

The built-in gauges in Overview use fixed example settings in Standard and
Enhanced. Use the units shown by your sensors.

| Gauge | Unit | Example range | Yellow from | Red from |
| ----- | ---- | ------------- | ----------- | -------- |
| Current Power | W | 0–10,000 | 4,000 | 7,000 |
| Effective Price | Currency/kWh | 0–3 | 1 | 1.5 |
| Current Cost Rate | Currency/h | 0–20 | 5 | 10 |

- **Current Power.** Choose a scale from your power history. For example, a
  home that usually imports under 2,000 W might use a 3,000 W maximum. A home
  that regularly charges an EV or uses electric heating might need a 12,000 W
  maximum. Set the color boundaries around the loads you want to notice.
- **Effective Price.** Choose a range that leaves room for expensive hours in
  your currency. In Fixed mode, the configured **Good price threshold** can
  guide your choice of yellow boundary. In Adaptive mode, use the separate
  **Good time to use electricity** indicator to see the current price assessment.
- **Current Cost Rate.** Choose `severity.red` independently in currency per
  hour, based on the hourly rate you want to notice. Then choose a lower
  `severity.yellow` and a `max` above the red boundary. At 6 kW and 1.50 SEK/kWh,
  the rate is 9 SEK/h. At 2 kW and 4.50 SEK/kWh it is also 9 SEK/h, even though
  the power and price gauges tell different stories.

Edit the card in Home Assistant or change `min`, `max`, and `severity` in the
dashboard YAML. Set `severity.green` to `min` and put yellow and red in
ascending order below `max`. These are display settings. The card still shows the sensor's
numeric value when it falls outside the selected scale.

Lower `min` below zero if you want the needle to cover export on Current Power
or negative values on Effective Price and Current Cost Rate. A negative price
can produce a negative cost rate during import. During export, Current Cost
Rate is unavailable because it uses the import price. See
[signed power and cost rates](../../docs/reference/sensors.md#current-power-and-signed-flow).

Ändra `min`, `max` och `severity` i kortet eller i dashboardens
YAML. Välj en egen röd gräns (`severity.red`) för **Kostnad per timme just nu** i
din valuta per timme. Lägg gulgränsen under den och skalans max över den.

## Requirements

### Optional production, export and household demand (experimental)

Independent Production, Grid export and Household demand groups use built-in
cards. Daily and monthly energy belong to Energy and costs;
Electrical Details keeps power readings. Power-only and energy-only
configurations are supported independently in their respective views.
Energy tiles explicitly say **partial**. Standard and Enhanced link to
[source and coverage details](../../docs/guides/production-export.md); Clean
keeps the compact label and More info action. Export is not
labelled solar export, household consumption, savings or revenue.

Household demand is shown only from explicitly selected non-storage load sources.
Standard and Enhanced's notes distinguish it from grid import and explain that
battery charging is excluded. Clean keeps the same source definitions.
These tiles do not substitute household energy for imported energy or alter
costs, existing statistics or recommendations.

The groups and their individual tiles hide absent or `unknown` entities.
Valid zero readings stay visible. `unavailable` readings also remain visible,
so an outage is not mistaken for no production/export. Tap a tile for history
and diagnostic attributes. A retained unavailable entity from a removed
configuration will still appear until that obsolete entity or its card is
removed. No additional frontend dependency is needed.

As with other [conditional cards](https://www.home-assistant.io/dashboards/conditional/),
exit dashboard edit mode before checking visibility. The existing SVG preview
illustrates an import-only home, so it does not include these optional groups.

### Existing optional measurements

Configure only the optional source sensors relevant to your home.
Outside the production/export groups, built-in conditional cards hide optional
entities whose state is `unknown` or `unavailable`. Home Assistant always shows
conditional cards while editing, so exit edit mode when verifying their visibility.

If Home Assistant assigned a different entity ID, replace that ID throughout
the YAML. Cards and complete views can be removed or reordered without changing
the integration.

### Export compensation estimates (experimental)

All variants show separate export estimates under **Today** and **This month**
in Energy and costs, next to the corresponding measured export-energy tile.
They use the
[saved compensation sensors](../../docs/reference/sensors.md#export-compensation-estimates)
in their own currency. Import costs and the stacked variable-cost chart stay
separate; compensation is not subtracted from them. The daily amount is part of
the monthly amount, so do not add the two together.

Standard and Enhanced name this card **Export compensation (est.)** /
**Exportersättning (ca)**. Clean uses **Export value (est.)** /
**Exportersättning (ca)** with the same sensor and its More info action.

Known zero amounts stay visible. Negative compensation is a cost for export:
2 kWh at −0.20 SEK/kWh gives **−0.40 SEK**. In Standard and Enhanced, the adjacent
note shows observed and priced export energy with **partial coverage**, even if
all observed energy was
priced. This does not establish complete calendar-period coverage or agreement
with a supplier bill. A saved amount remains visible with a status note if the
source cannot be confirmed or fixed export pricing is off.

Standard and Enhanced's notes show **Data unavailable** / **Underlag saknas**
for missing/unknown/unavailable amounts. Clean hides the unavailable amount card
and adds no replacement text. None substitutes zero or the previous day's amount.
A new day can temporarily lack an amount while waiting for its first saved
priced interval. Tap an amount
for history and attributes.

Each group appears when its export-energy or compensation entity is neither
absent nor `unknown`; `unavailable` keeps the group visible. Export power alone
does not enable it. If both anchor entities are absent/unknown the group hides;
a retained unavailable entity from a removed configuration can keep it visible.
Standard uses native Tile cards; Enhanced and Clean use Mushroom cards.
**Replace the YAML of existing dashboards** to get these additions. The existing
SVG previews do not show the new optional cards. On 21 November 2026 the
maintainer checked known-zero daily/monthly amounts, coverage notes and More info
with history in all four variants on Core 2026.11.2. Nonzero/signed and missing-data
UI states remain automated evidence. See the [beta validation record](../../docs/validation/v1.8.md).

## Card requirements

The example uses built-in Home Assistant cards, including headings, gauges,
tiles, conditional cards and history graphs. No HACS frontend cards are required.

## Enhanced dashboard

The English and Swedish Enhanced examples use the same four views:

- **Overview / Översikt** — live power, price and cost-rate gauges, Good Time,
  and cheapest 1/2/3-hour windows with their average Effective Prices.
- **Prices / Priser** — the spot-price forecast, scheduling insights and recent
  price comparison; the cheapest-window cards remain available here as well.
- **Energy and costs / Energi och kostnader** — daily energy and cost figures,
  followed by monthly energy, the cost breakdown and optional stacked cost chart.
  Configured daily/monthly production, grid export, household energy and separate
  export compensation appear with their matching period.
- **Electrical Details / Eldetaljer** — phase measurements first, then average
  and peak readings and optional power channels. The 24-hour and six-hour power charts
  are at the bottom. The monthly peak-hour heading hides when neither value is
  available, preserving known zero.

![Illustrative Electricity Pro enhanced dashboard](electricity-pro-enhanced-preview.svg)

This illustration predates the four-view layout; the list above describes the
maintained examples. Enhanced retains its existing cards; Standard's remaining
daily cost and Consumption Timing Score cards are not added by this reordering.

### Required frontend dependencies

Install both optional dashboard packages through HACS before copying the
enhanced YAML:

1. [Mushroom](https://github.com/piitaya/lovelace-mushroom) — compact entity,
   title, and insight cards (`custom:mushroom-*`).
2. [ApexCharts Card](https://github.com/RomRider/apexcharts-card) — recorded
   power and price charts and the monthly variable cost chart (`custom:apexcharts-card`).

**Energy and costs** includes an optional stacked variable cost chart with priced kWh and
coverage for the last twelve local calendar months. It appears after the
integration archives its first priced interval. To remove it, delete the
conditional block for `sensor.electricity_pro_monthly_variable_cost_history`.

HACS itself is not part of Electricity Pro. If either card is missing, Home
Assistant reports a custom element error; use the standard dashboard instead
until both dependencies are installed and their frontend resources are loaded.

### Enhanced dashboard installation

1. Install HACS according to the HACS documentation if it is not already
   available.
2. In HACS, open **Frontend**, find and install **Mushroom** and
   **ApexCharts Card**, then refresh the browser when prompted.
3. Create a new manual dashboard and open its raw configuration editor.
4. Replace its contents with `electricity-pro-enhanced.yaml` and save.
5. Exit edit mode and verify **Overview**, **Prices**, **Energy and costs** and
   **Electrical Details**.

The enhanced example displays recorded Electricity Pro entity history and the
forecast insights calculated by the integration. It does not create forecasts,
modify prices, or contain provider-specific calculations. Optional cards are
wrapped in built-in conditional cards and are hidden when their entities are
`unknown` or `unavailable`.

When a Nord Pool forecast source is configured, the price comparison chart adds the
raw spot price alongside the contracted supplier price and Electricity Pro's
effective price. These lines deliberately represent different scopes: spot
price is the underlying exchange price, supplier price includes VAT and supplier
markup, and effective price adds configured costs such as grid fees and energy
tax. The supplier line uses `sensor.electricity_pro_current_supplier_price`.
Its history starts when that sensor is installed. Update an existing manually
copied dashboard to use this entity instead of `sensor.electricity_pro_current_price`.
If the input includes inseparable grid charges or lacks VAT/markup information,
the supplier sensor is unavailable instead of showing the source as supplier price.

The forecast chart plots retained spot-price intervals within a **60-hour**
window from local midnight, with a red **Now** marker. This covers the current
today/tomorrow retrieval policy for Sweden and Finland, including daylight-saving
transitions. Before Nord Pool publishes tomorrow's prices, normally around 13:00
local market time, the unpublished part remains blank; 60 hours is a display
window, not a promise of price data. Missing intervals break the line, and it
stops at the last published interval's end. Known zero and negative prices remain
visible. Enhanced and Enhanced Clean use the same behavior in both languages.

Copy the updated YAML to existing dashboards to receive the gap handling and
60-hour window. No additional frontend card or integration setting is required.

The forward chart uses ApexCharts Card's `data_generator` support and its default
source-entity-driven updates. It deliberately omits `update_interval`: interval
polling can leave ApexCharts Card 2.2.3 stuck on **Loading** during initialization
([upstream report](https://github.com/RomRider/apexcharts-card/issues/1120)).
If you copied an earlier Enhanced example, remove `update_interval: 1min` from
the **Spot price forecast** card; updating the integration alone does not
change a manually copied dashboard. Keep the other chart settings unchanged.
The **Now** marker advances when the chart updates, not on a separate
one-minute timer.

On 2026-11-03, the maintainer reported that removing this setting resolved
loading on the semi-production installation and also tested successfully on
mobile. This is a configuration workaround, not an upstream library fix.
The regression test checks that interval polling stays absent; it does not
exercise browser rendering. Further horizon/update checks are tracked in
[#224](https://github.com/guslund-jpg/electricity-pro/issues/224).

Its Overview view uses the same built-in gauges and
[editable scales](#set-the-live-gauge-scales) as the standard dashboard.

Electrical Details presents Current L1, L2, and L3 as comparable gauges. The
example assumes a 20 A main fuse: green below 14 A, yellow from 14 A, and red
from 18 A. All three gauges deliberately use the same scale so phase imbalance
is easy to see. Change each gauge's `max` and `severity` values together if the
installation has a different main-fuse rating.

The six-hour Power Detail chart retains the
individual recorded power readings instead of averaging them into five-minute
groups. Use it to inspect whether a high reading is a brief transient or a
sustained load. The 24-hour power chart uses five-minute averages for a
clearer overview, so short peaks can appear lower or be hidden there. Its title
identifies that averaging in both languages. Both charts show the sensor's
latest Current Power reading in the header, independently of graph averaging.
Copy the updated YAML into existing dashboards to apply these changes.

## Enhanced Clean dashboard

Enhanced Clean is an additional option for comparing a quieter interface during
the v1.8.0 beta. Standard and Enhanced remain available with their context notes.
Create a separate dashboard from the Clean YAML in the
[language table](#language-versions) to compare the two Enhanced variants.

Clean uses the same four views, source entities, conditional visibility,
gauge scales and five ApexCharts charts as Enhanced. The changes are:

- Remove the fourteen explanatory Markdown cards and section subtitles,
  including the long monthly cost breakdown and the table beneath its chart.
- Group today's and this month's value cards into two-column grids with short
  names. Optional energy tiles and export estimates use a vertical layout.
- Retain the stacked monthly chart, component tooltip, rounding line, legend
  filtering, forecast and six-hour/24-hour power charts. The 24-hour title still
  identifies five-minute averaging, and both power headers show current power.
- Keep **(est.) / (ca)** on total-cost/export estimates and **(partial) /
  (delvis)** on optional measured-energy tiles. More info exposes history,
  original entity names and available coverage/source attributes.

Clean omits the adjacent explanations of missing fees, calendar coverage,
itemized VAT, unavailable export sources and disabled fixed export pricing.
A booked export amount can remain visible during a source gap or with pricing
off; its status attributes remain available through More info. Use Standard or
Enhanced when you want these explanations displayed alongside the values.
Amounts, stored history and integration settings have the same meaning in all
variants; Clean creates no helpers or additional Recorder writes.

Both languages require the same [Mushroom and ApexCharts resources](#required-frontend-dependencies)
as Enhanced. Copy the selected Clean YAML into a new dashboard's raw editor,
retain any local entity IDs/scales and exit edit mode before checking optional
card visibility. An integration upgrade does not install or replace dashboards.

## Customization

For any variant, replace entity IDs if Home Assistant assigned different
names. You can remove cards for features you do not configure, adjust graph
spans and grouping intervals, or reorder views without changing Electricity
Pro itself.
