# Plan a flexible load

Ask Electricity Pro when to run something that can wait:

> This needs to run for 4 hours and be ready by 07:00. When should it start?

It works for a dishwasher, water heater, car charger, pump or heating. The answer
is **advice only**. Electricity Pro does not control the device.

You need a [configured Nord Pool forecast](configuration.md) and its VAT rate.

## Try it

1. Open **Developer tools → Actions**.
2. Choose **Electricity Pro: Plan a flexible load**.
3. Select your configuration, a duration and a deadline.
4. Run the action. Nothing in your home changes.

| Field | Meaning |
| --- | --- |
| Duration | 15 minutes to 24 hours, in steps of 15 minutes |
| Deadline | When the load must be finished |
| Earliest start | Optional. The plan does not start before this |
| Maximum number of periods | Optional. `1` keeps one continuous period. `2` [allows one pause](#allow-one-pause) |

A time without an offset uses Home Assistant's time zone. Starts are planned on
quarter-hours. An earliest start is rounded up and a deadline is rounded down.

## Read the answer

| `status` | Meaning | What to do |
| --- | --- | --- |
| `planned` | Prices are known up to the deadline | Start at `start` |
| `waiting_for_prices` | Prices do not reach the deadline yet | Ask again later. Start at `latest_start` at the latest |
| `not_enough_time` | The duration no longer fits | Start now and finish late, or skip it |

`latest_start` is always given, even without prices. Use it as a safety net so a
missing price never makes you miss the deadline.

Compare `average_scheduling_price` with `latest_start_average_price`. If they are
close, there is little to gain from moving the load.

`continuous_average_price` and the `periods` list matter when you allow a pause.

Tomorrow's prices are normally fetched after 13:00 CET/CEST. Before that, a
deadline tomorrow gives `waiting_for_prices`. See
[forecast retrieval](../reference/forecast-retrieval.md).

## Allow one pause

Some loads may stop and continue later, such as car charging, a water heater or a
pool pump. Set the maximum number of periods (`max_periods`) to `2` for them. Never
do it for a dishwasher, washing machine or anything else that must finish its cycle.

The answer then has one or two items in `periods`. Each has a `start`, an `end` and
an `average_scheduling_price`. This template lists them:

```jinja
{% for period in plan.periods %}
{{ as_datetime(period.start).strftime('%H:%M') }}–{{ as_datetime(period.end).strftime('%H:%M') }}
{% endfor %}
```

- **Follow every item in `periods`.** `start` is the first start and `end` is the
  last end. Running from one to the other also runs through the expensive pause.
- A pause is planned only when it is cheaper. Compare `average_scheduling_price`
  with `continuous_average_price` to see how much it saves.
- Each period and the pause last at least 1 hour. A duration below 2 hours always
  gives one period.
- **Keep both periods when the plan arrives.** Do not ask for the full duration
  again halfway through.
- `latest_start` applies to the full duration without a pause. After the first
  period, the latest start is the deadline minus the time that remains.

A pause often saves little overnight. It helps most when a long run has both a
night and a day to choose from.

## Example: get a notification

This script asks once and shows the answer. It starts nothing. Create a new
script, choose **Edit in YAML** and paste:

```yaml
alias: Plan a flexible load
fields:
  duration:
    required: true
    selector:
      duration:
  deadline:
    required: true
    selector:
      datetime:
sequence:
  - action: electricity_pro.plan_flexible_load
    data:
      config_entry_id: "{{ config_entry_id('sensor.electricity_pro_current_power') }}"
      duration: "{{ duration }}"
      deadline: "{{ deadline }}"
    response_variable: plan
  - action: persistent_notification.create
    data:
      title: Flexible load
      message: >-
        {% if plan.status == 'planned' %}
        Start {{ as_datetime(plan.start).strftime('%Y-%m-%d %H:%M') }}.
        Average {{ plan.average_scheduling_price | round(2) }}
        {{ plan.currency }}/kWh, compared with
        {{ plan.latest_start_average_price | round(2) }} for the latest start.
        {% elif plan.status == 'waiting_for_prices' %}
        Prices are not available up to the deadline. Ask again later. Latest start
        {{ as_datetime(plan.latest_start).strftime('%Y-%m-%d %H:%M') }}.
        {% else %}
        There is not enough time before the deadline.
        {% endif %}
```

Replace the sensor if you have renamed it. It only identifies your configuration.

## Get a reminder when it is time

The [flexible load reminder](../../examples/automations/flexible-load.md) is a
ready-made package. It remembers the plan, asks again while prices are missing and
notifies you at the start. It does not control any device, and it plans one
continuous period.

## Before you automate a device

- **Ask once, then keep the start time.** Electricity Pro does not remember the
  plan. Asking again while the device runs plans a complete new run.
- **Always fall back to `latest_start`** if the action fails or prices are missing.
- **Follow the device's own rules** for safe unattended use. Do not cut the power
  to a device that must finish its cycle.
- **Heating loses heat while it waits.** The plan does not include this. Set an
  earliest start close to the latest start, so heating does not run too early.
- **A demand charge is not included.** Running several loads in the same cheap
  hour can raise your peak.

## What the price includes

The plan uses the same scheduling price as the cheapest-window sensors: market
price with VAT and your configured markup, energy tax and variable grid fee. Fixed
fees are left out, and `price_components` lists what is included. It is not a
promise of the final cost. [VAT and forecast pricing](vat-pricing.md)

The design is described in [ADR-0017](../adr/0017-flexible-load-planning.md) and
[ADR-0018](../adr/0018-split-flexible-load.md).
