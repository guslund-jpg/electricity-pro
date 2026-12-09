# Configuration

Electricity Pro uses existing Home Assistant sensor entities as data sources.

## Start with the essentials

Follow the setup screens in this order; return to the detailed descriptions
below when you need help with a field.

1. **Measurements:** select grid power and, if available, imported energy.
   Confirm whether the energy value resets daily or is a lifetime register.
2. **Market prices:** select native Nord Pool if you want forecasts and cheapest
   windows. You can continue without it.
3. **Electricity supplier:** review the live price, its included components and
   VAT. Add supplier fees from your agreement or bill where appropriate.
4. **Grid charges:** on unreleased `main`, choose your grid operator and tariff,
   review the fetched charges and confirm. Manual entry and Configure later
   remain available. Released versions retain the earlier manual setup screen.
5. **Production and export / Usage insights:** configure only the optional
   sources and advice relevant to your home.

After setup, open **Configure → Overview** to review the selected sources and
settings. You can edit one section at a time. Then
[add a dashboard](../../examples/dashboards/README.md#quick-installation).

On unreleased `main`, **Configure → Grid** (**Elnät**) is a clickable menu.
Its summary shows saved API rates and validity, manual charges or missing setup;
expired API prices are clearly marked. Choose a row to fetch/review a tariff,
edit manual charges or open advanced settings. **Back** (**Tillbaka**) is last
and returns directly without saving. Choosing a tariff still requires review
and explicit confirmation; manual edits still take effect only when saved.

On unreleased `main`, every configuration sub-screen offers **Back** (**Tillbaka**).
In forms, select it under **Navigation** and submit; in menus, choose **Back**.
It returns to the previous displayed screen without saving or activating the
current edits, even when required fields are empty or invalid. Earlier setup
entries remain available as drafts. Changes explicitly saved before navigating
back remain saved. The first screen still uses the close button to exit.

Before choosing an unfamiliar sensor, use the
[source checklist](#verify-a-source-before-selecting-it). Requirements for each
feature are listed under [required and optional inputs](#required-and-optional-inputs).

## Measurements screen

On `main`, both setup paths start with a shared Measurements screen. Review
the current grid-power source and optionally select imported energy. A single
supported Tibber meter is suggested automatically, including when it has no
contract-price source. Several detected Tibber homes are offered for selection.

For a generic energy source, confirm whether the value resets daily or is a
lifetime import register. Known Tibber counters and existing configured periods
are retained. The collapsed Advanced measurements section contains the phase
current/voltage inputs, an energy-period override and optional external monthly
peak-hour readings.

The Configure menu offers Measurements, Market prices (Nord Pool), Electricity
supplier, Grid, Production and export, Usage insights and Overview. **Grid**
(**Elnät**) groups **Grid charges** and **Demand charge**. The latter offers
**1. Measurements** and **2. Tariff and estimate**. Save the measurement source
before opening the tariff form; collection and estimation are enabled separately.
Each form saves only its own edits. The remaining settings retain the existing
measurement, market, supplier, grid and optional-source bindings.
The new screens have English and Swedish text. Publication remains tracked by
the [changelog](../../CHANGELOG.md).

After an integration update, reload the whole HA page if configuration menus
appear blank or retain older text. An already open tab can retain cached
translations; reopening only the Configure dialog may not refresh them.

## Optional hourly grid import

On `main`, **Configure → Grid → Demand charge → 1. Measurements**
(**Elnät → Effektavgift → 1. Mätunderlag**) enables optional hour-block collection.
It is off by default. Select a lifetime active
grid-import counter in Wh/kWh and explicitly confirm its meaning when saving.
This selection is independent of the existing energy/cost source. Daily totals,
export and net power are not suitable. Existing offline bindings can be retained.

Leave the timestamp attribute blank for HA report time, or specify an aware
timestamp accompanying each actual energy report. Cached values and separate
heartbeats cannot establish fresh import measurements. See [#165](https://github.com/guslund-jpg/electricity-pro/issues/165)
for source-specific verification status.

The independent HA storage file retains up to 90 days / 2,160 closed UTC hours.
Routine changes save every five minutes; known hour boundaries and orderly
shutdown save promptly. A hard crash can lose unsaved boundaries and leave gaps.
Disabling collection preserves saved hours; changing or re-enabling a source
starts a new measurement scope. Collection alone enables no demand display.

## Optional demand charge estimate

On `main`, **Configure → Grid → Demand charge → 2. Tariff and estimate**
(**Elnät → Effektavgift → 2. Tariff och estimat**) offers a separate,
off-by-default tariff preview. First save the measurement source in step 1;
then confirm the current source, enter the monthly price in SEK/kW,
its VAT treatment/rate and its first applicable month (`YYYY-MM`). Zero is a
valid price. Saving changes only this section. Disable the estimate to retain
the saved tariff periods and hour archive without calculating an amount.

The first model uses all hours: choose the highest completed hour on each day,
then average the three highest daily peaks. Two peaks from the same day cannot
both count. Only hours acknowledged by successful storage writes are used.
Missing hours stay missing; fewer than three observed days gives no monetary
amount. Three observed zero peaks can give zero. Coverage counts and boundary
interpolation counts accompany the result; even full coverage so far is an
estimate, not a final bill. Save and reopen the section to refresh the preview.

For example, daily peaks of 8, 7 and 6 kW average 7 kW. At 49 SEK/kW including
VAT, the estimate is **343.00 SEK**. VAT is added only when the entered price
excludes it. Current-month corrections and future price periods are supported;
closed historical price periods cannot be changed. Future prices do not reprice
earlier months. A source change requires explicit confirmation and never mixes
the new source's hours with the previous measurement scope.

This model is informed by Göteborg Energi's ordinary villa tariff: three peaks
on distinct days and prices of 49 SEK/kW in 2026 or 53 in 2027, including 25% VAT.
See the operator's [price list](https://www.goteborgenergi.se/privat/elnat/elnatspriser)
and [normal-time explanation](https://www.goteborgenergi.se/privat/elnat/effekt).
Days use fixed normal time (UTC+1) throughout the year. The initial model also
uses that clock for month boundaries; summer billing-month assignment still
needs comparison with the operator's records. It does not implement the
operator's optional time-of-use tariff or retrieve billing data from its API.

On unreleased `main`, configured demand settings also expose a separate amount
and status sensor. All six dashboard examples show them under **Energy and costs**,
after the monthly summary, while the feature is enabled. Known zero remains
numeric; missing input never becomes zero. More info shows the source, selected
peaks, VAT-inclusive price, coverage and fixed-UTC+1 model. Clean keeps a compact
status and the explicit **Not included in total cost** note.

Only changed committed-input/calendar results publish history. There is no
statistical sum or new Store format; the display contributes to neither existing
daily/monthly costs nor the stacked cost chart. Invoice reconciliation and adding
the estimate to totals remain separate, paused follow-up work.

## Market prices screen

Both setup paths continue from Measurements to **Market prices (Nord Pool)**
(**Spotpriser (Nord Pool)** in Swedish), before the supplier price inputs.
Select a native Nord Pool entry or leave it empty to continue without market
prices and forecasts. If no entry is available, first set up Home Assistant's
Nord Pool integration. During new setup, a single enabled entry is suggested;
opening Configure never enables a source you previously cleared.

The screen shows the source's bidding area, configured currency and country
inferred from the area. A single area is inherited without another question.
For several areas, select one on the screen. A valid saved choice remains
editable there. When switching to another Nord Pool entry, its areas are
resolved before continuing; a previous entry's area is not silently reused.

Country and currency are displayed rather than requested again. Currency does
not determine the country. The subsequent pricing form prefills an unset VAT
rate when the selected area has a current verified standard suggestion. Saving
the supplier form confirms the editable rate. Existing rates, including zero,
are retained; regional exceptions and unsupported countries still need review.
See [VAT guidance](vat-pricing.md#country-and-regional-vat-suggestions).

In Configure, a market save changes only the forecast source and its area. It
does not change supplier prices, VAT or grid fees. Clear the source field to
disable Nord Pool market prices and forecasting. Canceling either screen leaves
the saved settings intact. If an older configuration has several areas but no
valid saved choice, opening the supplier settings resolves the area first. That
correction remains a draft until the supplier flow is saved. If adding forecasting
to an existing installation
without a VAT rate, review **Electricity supplier** afterward to confirm
the rate used for calculated forecast prices. Raw market prices do not include VAT.

## Supplier screen

Both setup paths review **Electricity supplier** (**Elhandel** in Swedish) after
Market prices and before Grid charges. The same supplier section is
available from Configure. It groups the optional live price and its declared
contents, VAT treatment/rate, supplier markup, fixed monthly supplier fee and
optional daily supplier-cost source.

For standard or mixed sources, declare the strategy, included components and
VAT treatment when selecting a live price. Include market energy in the
components. Mark every component already contained in the source to avoid
adding it twice. Live price is optional; leave it empty for measurement-only
operation or independent Nord Pool forecasts. The price-choice labels have
English and Swedish translations.

The known Tibber contract shows its detected price and daily-cost sources
without asking for its components or VAT treatment again. Its live price
already includes supplier markup and VAT. Forecast VAT, markup and the optional
reviewed estimate appear only when Nord Pool forecasting is selected. When
forecasting is disabled, saved forecast pricing values are retained. Tibber
meters without a contract-price source use the standard supplier form and do
not silently select a supplier cost source.

Supplier fees are separate from grid fees. Enter a monthly supplier fee
including VAT, or leave it empty if it is unknown or already accounted for by
an authoritative total. The optional daily-cost source must represent supplier
cost since midnight; a fixed monthly fee is not a daily-cost sensor. Without a
daily-cost source, local supplier estimates can use compatible prices and
energy. See [cost sources and estimates](costs-and-pricing.md).

Saved values are editable suggestions. Clearing a visible source or amount
overrides its original setup value, while explicit zero remains a configured
value. Canceling saves nothing. A supplier save retains meter sources, Nord Pool
selection, grid charges, optional flow sources and insights. Saving Grid charges, Production and export or Usage insights likewise retains
the supplier configuration.

## Grid screen

Both setup paths continue from Supplier to **Grid charges** (**Elnät** in
Swedish). Configure offers the same separate screen. The saved amounts select
one of three tariff types automatically; zero counts as a configured amount,
while an old schedule without any amounts does not enable charges.

- **Unconfigured** leaves grid charges unknown. Saving clears the owned grid
  amounts and schedule; it does not assume that charges are zero.
- **Single rate** offers the variable grid fee, energy tax and fixed monthly
  grid fee. Enter at least one known amount; leave the others blank if unknown.
- **High/low tariff** additionally requires both variable rates and a valid
  daily/seasonal schedule. The ordinary variable fee is the low-period rate.
  The high-period fee is the full rate, not an addition. Workday is optional.

When changing tariff type, confirm once to display its applicable fields, then
review them and confirm to save. Choosing Unconfigured saves the explicit clear
immediately. Canceling any draft leaves the entry untouched. Switching from
high/low to a single rate clears the inactive high rate, schedule and Workday
source. An unchanged high/low save retains the existing rates and schedule,
including overnight periods and seasons spanning New Year.

All amounts include VAT and use the price source's currency. Use your agreement
or bill; grid rates and energy tax are not inferred from the Nord Pool area.
Blank means unknown and 0 means an actual zero charge. Clearing a visible amount
overrides its original setup value. Components declared as already included
under Supplier are not added twice to live prices, while the configured rates
can still be needed for raw Nord Pool forecasts. A grid save preserves supplier,
market, meter, optional-flow and insight settings. Optional sources and advice
have their own **Production and export** and **Usage insights** sections.

The Swedish help text's 0.45 SEK/kWh example is the ordinary **2026** energy
tax including VAT, not a default or a regional rate. See
[Skatteverket's 2026 rate](https://www.skatteverket.se/elskatt)
(0.36 SEK/kWh before VAT) and
[Energimarknadsbyrån's VAT-inclusive amount](https://www.energimarknadsbyran.se/el/dina-elavtal-och-kostnader/fakturering-och-betalning/elrakningen/energiskatt/).
The example does not set or change the configured amount.

## Production and export screen

Both setup paths continue from Grid charges to **Production and export**
(**Produktion och export** in Swedish), before Usage insights. Configure offers
this section directly; optional sources are no longer a detour from insights.

The optional-source switch is inferred from existing bindings. Leave it off for
ordinary import monitoring. Enabling it and confirming displays the six existing
AC production, directional export and non-storage household selectors. Select
only verified whole-site sources; power and lifetime energy are independent.
Confirm their meanings before continuing. See the
[source requirements](production-export.md#what-this-increment-provides).

Any selected source requires installation review. Generation and battery
presence stay Unknown unless explicitly declared; missing sensors never imply
absence. Phase questions appear only for selected power channels, not for
energy-only sources. Replacing or clearing a power binding resets only that
channel's phase convention. The compatibility diagnostic remains a separate
opt-in and does not establish a site balance. Unknown facts are valid.

Clearing all selectors or turning the switch off explicitly clears the six
bindings and disables the diagnostic. Remembered generation/storage-presence
answers remain; turning off measurements does not declare equipment absent.
Canceling either screen saves nothing. A successful section save preserves all
other sections, entity identities and unaffected energy tracking. Saving Usage
insights retains optional bindings and does not validate or repair them.
Fresh setup follows the same review rules for Custom and Tibber.

In Configure, confirm a lifetime grid-export register and select **Configure
fixed export price** during installation review. The optional form saves the
price per kWh, currency, VAT treatment and included compensation components.
The price applies from the time you save. See the
[fixed export price design](../adr/0015-fixed-export-compensation.md#configuration).

These navigation changes add no balance, battery attribution or export revenue.
Real solar/battery validation remains outstanding in
[#335](https://github.com/guslund-jpg/electricity-pro/issues/335).

## Usage insights screen

Both setup paths finish their inputs with **Usage insights**
(**Användarpreferenser för el** in Swedish) after Production and export. Configure
opens the same shared section directly. The four existing Good Time settings keep
their keys and meaning; calculations and history collection are unchanged.

- **Fixed threshold** compares the current Effective Price with the optional
  fixed limit. At or below the limit is good. Zero is a real zero limit.
  With no limit, there is no fixed assessment. Saving a new or previously
  unconfigured fixed rule does not create a default Good Time entity merely
  because the threshold was left unset.
- **Adaptive** uses complete, comparable prices from historical local hours.
  Its target percentile defaults to 25% of the cheapest comparable historical
  observations, weighted by duration and recency. Choose a value from 1 to 100.
  A compatible Nord Pool forecast can refine the result if a better price is
  expected. The history and forecast algorithms retain their existing rules.

The fixed limit stays visible as the optional fallback in Adaptive mode. When
comparable history is insufficient, that fallback uses the fixed limit; without
one, there is no assessment until sufficient comparable history exists. The
optional **adaptive price ceiling** applies when a valid historical cohort is
available. It does **not** constrain the fixed fallback during warm-up. Use a
suitable fixed fallback limit as well if you configure one. This describes
existing runtime behavior, not a new ceiling rule.

All amounts use the Effective Price currency per kWh. A blank ceiling means
no adaptive ceiling; zero and finite negative ceilings are supported. The
percentile and ceiling appear only in Adaptive. Switching method displays its
controls before saving and retains the other method's values. Invalid displayed
inputs must be corrected before hiding them with a method change. Canceling
saves nothing, and clearing a visible optional amount overrides setup data.

A save changes only the four insight settings. Meter sources, Nord Pool,
supplier/grid charges and optional source/declaration settings are preserved.
An insight-only save does not validate or repair unrelated source settings.
Existing entity identities, comparable price history and accumulated totals
retain their contracts.

## Configuration overview

Both setup paths continue from Usage insights to **Overview** (**Översikt** in
Swedish). Expand the groups to check measurements, Nord Pool context, supplier
price declarations, grid charges, optional sources and usage insights. Confirming
this final screen creates the entry from the draft assembled on the earlier
screens. Closing it cancels setup without creating an entry.

Existing installations have the same read-only overview in **Configure**.
Confirming returns to the section menu; opening, closing or confirming this
screen does not save settings or reload the integration. Use the relevant menu
section to edit values. Each section still saves independently.

The price summary describes **configured variable components**, separately for
the current price and raw Nord Pool forecast. It follows the existing pricing
model: declared included components are not added twice, while raw forecasts
need their own configured additions and VAT rate. An unavailable live sensor or
incomplete historical cost coverage must still be checked on the entities.
Unknown fixed fees are listed separately; zero is a known configured amount.
An incomplete declaration or incompatible extra additions are shown for review,
without repairing the saved settings or assuming missing charges are zero.

A single bidding area and the currency come from the selected Nord Pool entry;
a selection among several areas is marked configured. The country is derived
from the bidding area, never guessed from currency. The VAT rate is shown as
configured/confirmed: older stored rates have no separate input-provenance record.
A missing high/low schedule field is identified as using a runtime default;
explicitly cleared or invalid values remain unknown and can trigger a warning.
Installation-presence answers remain unknown unless declared, independently of
whether optional measurement sources have been selected. This summary does not
establish a household balance or solar/battery hardware validation.

## Guided Tibber setup

Choose **Tibber fast track** when the official Home Assistant Tibber integration
provides both the electricity contract price and Tibber Pulse measurements.
Electricity Pro discovers compatible entities from Home Assistant's entity and
device registries. Renaming an entity does not prevent discovery. Review the
detected home and add only grid-side values Tibber cannot provide: the variable
grid fee and Swedish energy tax. Enter both including VAT, using the rates from
your grid agreement or bill. Energy-tax rates can change and reduced regional
rates may apply, so Electricity Pro does not prefill a national default. The
optional native Nord Pool selection enables future-price insights such as the
cheapest 1h, 2h, and 3h windows; it is not required for live measurements or
consumption and power statistics.

When Nord Pool is selected, Electricity Pro also exposes Current Market Price
and Average Market Price Today. The daily average is a complete-local-day,
duration-weighted value intended for long-term retrospective market-price
statistics. It is not used for Good Time or any other recommendation.
The `electricity_pro.get_market_price_forecast` action returns the normalized
bounded interval series for dashboards and automations. Select the Electricity
Pro configuration explicitly when calling the action. Before tomorrow's prices
are available, the returned horizon may end at midnight; it is not guaranteed
to contain exactly 24 future hours.

## Custom or mixed sources

Choose **Custom or mixed sources** to combine a meter, price provider, and
forecast source independently. Typical fields are:

| Electricity Pro field         | Expected source                                                        | Expected unit or class                     |
| ----------------------------- | ---------------------------------------------------------------------- | ------------------------------------------ |
| Nord Pool forecast            | Native Nord Pool config entry                                          | Configured area and currency are inherited |
| Current power                 | Signed whole-home net grid exchange (import positive, export negative) | Power, normally W                          |
| Electricity price             | Current variable electricity price                                     | Currency/kWh                               |
| Accumulated energy            | Consumption since local midnight or a total accumulated meter reading  | Energy, Wh or kWh                          |
| Cost today                    | Cost accumulated since local midnight                                  | Monetary                                   |
| Monthly peak hour consumption | Highest hourly energy value this month                                 | Energy, normally kWh                       |
| Monthly peak hour time        | Time of that monthly peak                                              | Timestamp                                  |
| Current L1–L3                 | Instantaneous phase currents                                           | Current, normally A                        |
| Voltage L1–L3                 | Instantaneous phase voltages                                           | Voltage, normally V                        |

For Tibber Pulse, representative source names include **Power**,
**Accumulated consumption**, **Accumulated cost**,
**Current L1–L3**, and **Voltage phase 1–3**. Names can differ with language,
Home Assistant version, device capabilities, or user customisation. Treat these
as examples rather than fixed entity IDs.

For the accumulated-energy source, declare whether its value represents the
current local day or the meter's total accumulated import reading. Electricity
Pro uses a daily value directly. For a total accumulated reading, it persists a
baseline and publishes the increase observed during the local day as **Energy
today**. The first day starts at zero when the integration is configured, so it
represents only consumption observed from that point. A subsequent day can have
full coverage when the midnight baseline and source readings are valid; a
restart across midnight or rejected readings can leave it partial. This calculation does not require Recorder,
and excluding the source from Recorder does not break it. The Energy today
attributes expose `source_type` and `period_complete`. Locally estimated average
prices use only consumption with matching price coverage, so they can be
available during a partial day; they do not represent the missing hours.

For a meter such as P1IB that provides power and lifetime import energy but no
daily cost, leave **Today's accumulated cost sensor** empty. Do not select a
fixed monthly fee or an Electricity Pro output as that source. Electricity Pro
derives daily energy and estimates costs locally when the required prices are
configured. See [local cost estimates](costs-and-pricing.md#supplier-cost-estimates) and
[household totals and fixed fees](costs-and-pricing.md#household-cost-estimates).

Backward lifetime readings are rejected rather than counted again on recovery.
Only a genuine meter replacement/reset requires explicit confirmation; ordinary
outages do not. See [meter reading protection](meter-reading-protection.md),
[energy and cost recovery policy](monthly-energy-recovery.md), and the
[installation verification checklist](installation-verification.md).

## Verify a source before selecting it

In Home Assistant, open **Developer Tools → States**, select the candidate
entity, and verify:

- the current value is plausible;
- `unit_of_measurement` matches the expected unit;
- `device_class` matches power, energy, monetary, current, voltage, or
  timestamp where applicable; and
- the value has the required meaning, especially *instantaneous*, *today*, or
  *this month*.

The entity details under **Settings → Devices & services → Entities** also show
its integration and device. Entity IDs and display names alone are not reliable
evidence of a sensor's meaning.

## Required and optional inputs

Current power is required by the custom path. Price and accumulated values are
optional, but features that depend on missing inputs remain unavailable. When
a price entity is selected, declare its source type, included components, and
VAT treatment to prevent double counting. Phase-current and phase-voltage
sensors are optional diagnostics and appear at the bottom of the form.

For a market-only source such as Nord Pool, optionally enter the electricity
supplier's per-kWh markup, including VAT and in the same currency per kWh as the
price source. Electricity Pro adds it to live Effective Price and to market-only
forecast scheduling prices. If the selected live price already includes the
supplier markup, declare that component as included; the configured amount is
then not added to the live value, preventing double counting.

## Grid-tariff fees

### Assisted setup and settings

On unreleased `main`, **Grid / Elnät** uses the same journey in new installations
and **Configure → Grid**: **operator → tariff → review → confirm**. Supported
operators are Göteborg, Halmstad and Falu. Choose the tariff matching your
agreement; the app does not infer a contract from the cheapest price.

The review shows VAT-inclusive fixed, transfer and energy-tax fees, original
annual/monthly fixed units, a monthly comparison amount, validity/timezone and
the number of additional excluded components. Demand charges and other special
fees remain separate. Supported charges need no manual amount entry, hourly
import source, invoice data or Developer tools. No extra VAT is applied to
already gross prices or grid components already included by the supplier source.

**Use these charges** is one confirmation. In new installations the choice stays
a draft until final setup confirmation; cancellation creates no tariff files.
Prices are initialized before the first cost reading. In settings, one
confirmation saves the reviewed evidence and activates a prospective price
period through the existing guarded write path. Old booked amounts and manual
values are retained. The API amounts are not copied into manual settings.

When API prices are selected, the Grid screen shows the current tariff, amounts
and validity, with **Fetch current charges**, **Change operator or tariff** and
**Enter charges manually**. Refresh preselects the same tariff ID if still
offered; changed prices need review and confirmation. There is no background
polling. Expired prices become incomplete; they do not silently revert to manual.

**Enter charges manually** opens editable fields with your saved manual amounts.
Choosing a tariff type or editing values remains a draft while API prices stay
active. Saving valid values switches to manual charges from that point, after
the price checkpoint is acknowledged. Cancel or a failed save retains the API
selection and saved settings; a failed save keeps the draft available for retry.
Earlier booked amounts and price periods are retained. The separate Advanced
tools still allow explicit return to saved manual prices or editing dormant
manual values without activating them.

Unavailable or unsupported tariffs offer retry, another selection or manual
entry. The existing active source stays in use if a new activation fails; saved
evidence may remain inactive for a retry. **Configure later** retains explicit
unknown charges. A failed initial setup keeps its confirmed draft for retry or
an explicit replacement/manual choice; it never prices with a half-saved source.

**Advanced and demand charge** holds the separate demand controls and raw
preview/saved-period tools. The read-only invoice action is an optional
[diagnostic tool](../reference/invoice-reconciliation.md), not a setup requirement.

### Public tariff preview (Eltariff)

Under **Configure → Grid → Advanced and demand charge → Preview grid tariff (Eltariff)**, select Göteborg
Energi Nät, Halmstads Energi och Miljö Nät or Falu Elnät, then your current
consumption tariff. Match its product and fuse size to your agreement.
Only these three reviewed public endpoints are offered in this first step.

The read-only preview shows known VAT-inclusive transfer and energy-tax rates,
the fixed fee as published, its monthly equivalent and tariff validity/timezone.
Annual (`P1Y`) fixed fees are divided by twelve for this comparison only;
monthly (`P1M`) fees are not.
The displayed monthly equivalent is rounded to cents; per-kWh prices retain
their precision. Known zero is an amount; missing prices, unspecified VAT,
unsupported units/schedules and invalid data are marked explicitly.

Requests run only after selecting an operator, with no background polling.
Future, expired, export and other operators' tariffs are excluded. Reopen after
a local date change to fetch a fresh preview. Demand charges and dynamic price
curves are outside this preview; additional applicable components are counted
without calculating them (an unknown count is shown as a dash).

### Confirmed import and activation

When all three supported base charges are known, the preview offers an unchecked
**Confirm saving these prices** box. Compare the displayed manual charges,
review the price validity and explicitly check it to save. Without confirmation,
returning or canceling writes no import. Unsupported or incomplete price evidence
cannot be saved. Only current tariffs can be selected in this first step.

Saved evidence retains exact net/gross component amounts, original annual/monthly
units, operator/product/tariff IDs, API version, timezone, retrieval/confirmation
times and component validity. Its constant-price window ends at the earliest
tariff/component boundary, including the start of a future price component.
Repeated identical evidence keeps its first confirmation/start and writes no
new period. A changed price/contract closes an overlapping previous saved period
at the new confirmation time; expired periods and gaps are retained.

**Saving evidence does not activate prices.** Use **Grid → Activate saved grid
prices**, select a saved snapshot, compare the rates and explicitly confirm.
The selection begins at confirmation, never at the earlier import date. Imported
VAT-inclusive transfer, energy tax and fixed grid fees replace the corresponding
manual charges, including the manual high/low transfer schedule. They are never
added twice to components already included in the base electricity price, and VAT
is not added to gross rates again. Supplier fees and demand settings are separate.
Manual amounts/schedules remain saved for an explicit return to Manual.

This first activation supports SEK and the same IANA timezone as HA's cost
calendar. Each selected snapshot is detached from the import-history periods;
saving new evidence does not change it. After its actual price-validity end,
missing rates are marked as incomplete, with no silent manual fallback. Current
prices, cost rate, local cost accounting and forecast calculations use the same
selection. Forecast windows cannot extend into an unpriced imported segment.

Already booked variable costs are retained. On a new confirmed activation,
annual (`P1Y`) fixed components accrue as annual price / calendar-year days
(365 or 366) × elapsed local calendar days. Monthly (`P1M`) components and
manual fees retain monthly rate / month days × elapsed local-day fraction.
Mixed annual/monthly components accrue separately, including fractions of
23/25-hour days. The displayed monthly equivalent is a comparison amount.
For a 31-day month changing from 310 to 620 SEK/month at the start of day 15,
the month's fee is `14 × 10 + 17 × 20 = 480 SEK`, not 620 SEK. Returning to manual
prices and later manual fixed-fee edits retain the earlier segments too. Unknown
earlier fixed fees remain partial; no zero-valued history is invented.

Existing saved selections retain the earlier monthly-normalized calculation
until explicitly reactivated, even if the source price is unchanged. Reactivation
starts a new calculation segment; it never reprices earlier days or closed months.
Reload/restart preserves both methods and their exact cutover. Repeating an
already-current activation is a no-op. New source-period selections use grid-price
checkpoint version 2; version 1 remains readable with its original meaning.

Accrual retains full Decimal precision and the existing display rounding.
For example, 2,460 SEK/year over 91 days in 2026 accrues 613.315068… SEK,
displayed as 613.32. The supplied Göteborg invoice shows 613.31, reproducible by
rounding the net line before VAT. Provider-specific invoice rounding remains a
separate reconciliation rule; this estimate does not promise invoice-cent equality.
The 365-day basis matches that invoice; the 366-day leap-year model has automated
coverage and still needs operator billing verification.

Selection and fixed-fee segments share one versioned statistics checkpoint with
the cost ledger. The new source is published only after an acknowledged atomic
write. Routine checkpoint delays and Recorder publication rates are unchanged.
On restart, saved selections and booked amounts are restored; unobserved variable
consumption during downtime remains unpriced, as before. The initial bound is
120 selection/fee segments; further changes are rejected without deleting data.

Under **Grid → Saved Eltariff prices**, inspect retained periods in tariff-local
time and the latest saved amounts, also after reload/restart without API access.
This separate per-entry Store is written atomically only on a new explicit
confirmation, with no background polling or Recorder publication. Failed writes
are not acknowledged; unreadable/unsupported history is not replaced with an
empty history. The initial limit is 120 periods; reaching it rejects new imports
without deleting earlier evidence. Automatic updates and future-tariff selection
remain separate work.

### Manual charges

The grid-fee fields model variable charges per consumed kWh, including VAT.
Use the single grid fee when the rate is constant. If the grid operator uses a
weekday high/low tariff, use the ordinary grid fee as the low-period rate and
add the high-period rate, local hours, and recurring seasonal dates.

If high rates apply only on working weekdays, first add Home Assistant's
**Workday** integration under **Settings → Devices & services → Add
integration**. Configure the relevant country (for example Sweden), include the
applicable working weekdays, and exclude **Holidays**. You can then select its
binary sensor under **Public holidays (Home Assistant Workday)** in Electricity
Pro. Dates reported as non-working use the low fee. If the Workday source is
temporarily unavailable, the ordinary weekday schedule remains active as a
conservative fallback. Workday is optional and is not needed for a constant
grid fee or a tariff without holiday exceptions.

Do not enter fixed monthly subscription fees or capacity/peak-demand charges
in these fields. Those costs do not vary directly with each consumed kWh and
need separate models.

An optional **fixed monthly electricity supplier fee** can be configured
separately, including VAT. Electricity Pro exposes that amount as **Fixed
supplier fee this month** and combines it with the consumption-based **Cost
this month** in **Total supplier cost this month**. The full monthly fee is
represented once; it is not prorated and does not affect Effective Price,
Current Cost Rate, Good Time, or forecast scheduling. Do not use this field for
grid-company fixed fees or capacity charges, and leave it empty when an
authoritative monthly cost source already includes the same fee.

The optional **fixed monthly grid-provider fee** is configured and exposed as
a separate component. It is intentionally not added to **Total supplier cost
this month**, because that sensor covers the electricity supplier only.
The separate **Total cost estimate today/this month** sensors combine locally
observed effective variable costs with fixed supplier and grid fees accrued
since the start of the day/month. These are partial estimates, not complete
bills. They exclude demand charges and other unconfigured charges; energy and
cost coverage may differ. See [household cost estimates](costs-and-pricing.md#household-cost-estimates).

Depending on the enabled capabilities, configuration may therefore include:

- Current power sensor
- Current electricity price sensor
- Accumulated energy sensor, either daily or a total accumulated reading
- Accumulated cost today sensor

Optional sources may be added or changed through the integration options flow.
