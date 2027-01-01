# Energy flow card

An optional card that shows live power from the grid to your home and selected
devices, with the current price and cost rate. It uses
[Power Flow Card Plus](https://github.com/flixlix/power-flow-card-plus), which is a
separate project. Electricity Pro and the Enhanced Clean dashboards do not need it.

| English | Svenska |
| --- | --- |
| [Energy flow YAML](power-flow-card-plus.yaml) | [Energiflöde YAML](power-flow-card-plus-sv.yaml) |

**Svenska:** Installera Power Flow Card Plus, kopiera den svenska filen till ett
manuellt kort och byt de två exempelapparaterna mot dina egna effektsensorer.

## Add the card

1. Install **Power Flow Card Plus** from Marketplace or HACS, then reload the page.
2. Open your dashboard, select **Edit dashboard → Add card → Manual**.
3. Paste the YAML from one of the files above.
4. Replace `sensor.heat_pump_power` and `sensor.dishwasher_power` with your own power
   sensors in W or kW. An energy sensor in kWh does not work here. Without device
   meters, delete the whole `individual` section.
5. If your Electricity Pro entities have other names, change those too. Nothing is
   shown when Home Assistant cannot find the Current Power entity.

The card has room for four devices.

## What the values mean

| Place | Value | Source |
| --- | --- | --- |
| Grid, top | Price per kWh | Effective Price |
| Grid, bottom | Power to or from the grid | Current Power |
| Home, top | Cost per hour right now | Current Cost Rate |
| Home, bottom | Power used by the home | Calculated by the card |

`/kWh` and `/h` are in your configured currency. The full unit, such as `SEK/kWh`, does
not fit in the circle.

## Missing readings

Power Flow Card Plus shows a missing reading as `0 W`, which looks like a real zero.
The example therefore:

- replaces the whole card with a short message while Current Power is missing;
- hides a device while its sensor is missing. A device at a real zero stays visible.

Keep the `visibility` sections when you adapt the card.

## Add solar or a battery

**Experimental.** This has been tested with simulated values only, not with a real solar
or battery installation.

Current Power is positive for import and negative for export when your meter reports
both directions. The card uses the same rule, so one grid sensor is enough. Do not
also add Grid Export Power, because export would then be counted twice.

If Current Power only reports import, use both sensors instead:

```yaml
grid:
  entity:
    consumption: sensor.electricity_pro_current_power
    production: sensor.electricity_pro_grid_export_power
```

Add the sources you have under `entities`. Production Power requires the optional
[production source](../../docs/guides/production-export.md). Battery sensors come from
your battery integration:

```yaml
solar:
  entity: sensor.electricity_pro_production_power
  name: Solar
battery:
  entity: sensor.battery_power
  state_of_charge: sensor.battery_state_of_charge
  name: Battery
```

The card expects battery power to be positive when discharging and negative when
charging. Add `invert_state: true` under `battery` if yours is the other way around.

The card calculates home power from the grid, solar and battery readings, so one missing
source makes the home value wrong. Protect each source you add. On the flow card,
add one more condition per power sensor:

```yaml
visibility:
  - condition: state
    entity: sensor.electricity_pro_current_power
    state_not: [unavailable, unknown]
  - condition: state
    entity: sensor.electricity_pro_production_power
    state_not: [unavailable, unknown]
```

On the message, show it when any of them is missing:

```yaml
visibility:
  - condition: or
    conditions:
      - condition: state
        entity: sensor.electricity_pro_current_power
        state: [unavailable, unknown]
      - condition: state
        entity: sensor.electricity_pro_production_power
        state: [unavailable, unknown]
```

Add `sensor.electricity_pro_grid_export_power` and your battery power sensor in the same
way if you use them.

## Tested with

Power Flow Card Plus v0.6.2 and Home Assistant 2026.12.4, on a real installation with
grid power only. Solar, battery, export and missing device readings were simulated.
