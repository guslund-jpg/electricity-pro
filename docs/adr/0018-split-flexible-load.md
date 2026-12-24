# ADR-0018: Split a flexible load over two cheap periods

## Status

**Accepted — 23 December 2026.** The maintainer approved the four decisions
below. The calculation in `load_planning.py` and the action's `max_periods` field
are implemented. Neither has been verified on a live system. It extends
[ADR-0017](0017-flexible-load-planning.md), decision 2.

## Context

ADR-0017 plans one continuous period. Some loads may pause, such as EV charging,
water heaters and pool pumps. They could use two separate cheap periods.

The benefit was measured on 15-minute Swedish spot prices for 2026: 7 days per
month in all four areas, 336 cases per row. Prices include 25% VAT but no grid fee,
tax or markup. Each period lasts at least one hour. Values are average öre/kWh.

| Time available | Running time | Gain from moving the load | Extra from two periods | Extra from three |
| --- | ---: | ---: | ---: | ---: |
| 17:00–07:00 | 4 h | 12.5 | 1.5 | 1.6 |
| 17:00–07:00 | 8 h | 4.1 | 1.5 | 1.6 |
| 14:00–24:00 next day | 4 h | 55.2 | 2.7 | 2.8 |
| 14:00–24:00 next day | 6 h | 59.0 | 4.8 | 5.1 |
| 14:00–24:00 next day | 8 h | 54.1 | 6.7 | 7.3 |

"Gain from moving" compares the cheapest continuous period with the latest start.
Splitting adds little overnight. It helps long loads with a long time available.

## Decisions

1. **Support it**, as a small step toward EV charging
   ([#242](https://github.com/guslund-jpg/electricity-pro/issues/242)).
2. **Use at most two periods.** A third added almost nothing.
3. **Each period and the pause last at least one hour**, which limits switching.
   In the sample, the pause rule cost at most 0.1 öre/kWh compared with a
   15-minute pause.
4. **Stay continuous by default.** A pause is planned only when the user allows it.

## Contract

The optional request field is `max_periods`: `1` by default, or `2`. The
v1.10.0 response fields stay, and two are added:

| Field | Meaning |
| --- | --- |
| `periods` | `start`, `end` and `average_scheduling_price` for each period, in time order. Empty without a plan |
| `continuous_average_price` | Average for the cheapest continuous period |

With two periods, `start` is the first start and `end` is the last end.
`average_scheduling_price` covers only the running time. `latest_start` still
describes one continuous run.

## Calculation rules

- The lowest total scheduling cost wins. A pause must be strictly cheaper than the
  cheapest continuous period.
- Equal divided plans choose the earliest start, then the earliest second start,
  then the longest first period.
- A running time below two hours always gives one period.
- There is no minimum saving. The two averages let an automation decide without a
  currency-dependent limit.
- All other rules in ADR-0017 apply unchanged.

## Consequences

- An automation that allows two periods must read `periods`. Running from `start`
  to `end` would also run through the pause.
- If the second period is missed, the safety net is the deadline minus the
  **remaining** running time, not `latest_start`.
- An automation must keep both periods, not ask for the full time again halfway.
- Restart losses and heat loss during the pause are not modelled.
- Required energy, state of charge, charging power, fuse limits, demand charges,
  solar and batteries remain out of scope.

## Verification

[Calculation tests](../../tests/test_load_planning.py) cover an exhaustive
comparison, ties, the minimum lengths, negative prices, tariff changes, missing
prices and 23- and 25-hour days.
[Action tests](../../tests/test_plan_flexible_load_action.py) cover the field, the
response, translations and the guide's template. No live system or device has been tested.
