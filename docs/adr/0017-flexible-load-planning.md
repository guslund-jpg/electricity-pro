# ADR-0017: Flexible-load planning before a deadline

## Status

**Accepted — 22 December 2026.** The maintainer approved the four decisions
below. The calculation in `load_planning.py` and the response-only action are
implemented. Neither has been verified on a live system.

## Context

Good Time tells whether electricity is cheap now, and three sensors give the
cheapest 1, 2 and 3 hours. None of them accepts a deadline or another duration,
so they cannot answer:

> This needs to run for 4 hours and be ready by 07:00. When should it start?

The question is the same for a water heater, an EV, a dishwasher or heating.

## Decisions

1. **Start with a response-only action**, `electricity_pro.plan_flexible_load`.
   It needs no new entities, settings or stored data. Loads configured in the
   interface may follow after real use.
2. **Plan one continuous period.** Splitting the running time is a later step.
3. **Wait for prices.** Without comparable prices up to the deadline, recommend
   no start instead of the best hours known so far.
4. **Choose the earliest of equally cheap periods**, leaving more margin.

Electricity Pro gives advice only. The user's automation controls the device,
stores the chosen start and follows it.

## Contract

The request has a configuration entry, a `duration` of 15 minutes to 24 hours in
quarter-hours, a `deadline` and an optional `earliest_start`.

| Status | Meaning | Returned times |
| --- | --- | --- |
| `planned` | Comparable prices cover the time up to the deadline | `start`, `end`, `latest_start` |
| `waiting_for_prices` | Prices are missing, too short or not comparable | `latest_start` |
| `not_enough_time` | The duration no longer fits | `latest_start` |

- A request without a configured forecast or forecast VAT rate is an error, since
  waiting would not resolve it. So is an invalid duration, deadline or start.
- Times without an offset use Home Assistant's time zone, as do returned times.
- `latest_start` needs no prices. An automation uses it when no plan arrives, so
  a price problem never costs the user the deadline.
- `average_scheduling_price` and `latest_start_average_price` show what moving
  the load is worth. They are absent unless the status is `planned`.
- `prices_until` is the end of the known comparable prices, never later than the
  deadline.
- Currency, area, components and VAT treatment accompany every known price.

## Calculation rules

- Periods start on UTC quarter-hours. The earliest start rounds up and the
  deadline rounds down. Up to 15 minutes at each end can therefore be unused.
- Durations are elapsed time, including on daylight-saving days.
- Prices are the existing scheduling prices, with configured markup, tax, grid
  fees and VAT. A tariff change inside a quarter-hour is weighted by time.
- The price trend and the planner share one strict pricing step. A gap, overlap
  or change of currency, area, VAT treatment or components stops the series.
- A consistently partial component scope is allowed and labelled. Leaving out a
  constant fee does not change which period is cheapest. Leaving out a
  time-varying fee can.
- Negative prices are valid.

## Consequences

- One calculation serves many devices without brand, supplier or device logic.
- Waiting can miss cheap hours that pass before tomorrow's prices are published.
- The only forecast adapter today is Home Assistant's Nord Pool integration.
  Another source would need its own adapter, but no change to this calculation.
- Heat loss while waiting is not modelled. `earliest_start` can limit how early a
  heating load may run.
- Avoiding a new hourly peak, solar, batteries and export are out of scope.

## Verification

[Calculation tests](../../tests/test_load_planning.py) cover an exhaustive
comparison, ties, negative prices, gaps, mixed scope, tariff changes, rounding
and 23- and 25-hour days. [Action tests](../../tests/test_plan_flexible_load_action.py)
cover the response, errors, time zones, translations and the guide's example. No live system or device has been tested.
