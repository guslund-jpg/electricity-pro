# Recorder and database writes

When Home Assistant stores its Recorder database on an SD card, excluding
frequently changing entities can reduce database writes. Exclusions stop new
state history and any new statistics for those sensors. Live states, Electricity
Pro calculations, and automations that use live states continue to work.

- **Keep chart inputs.** The Standard and Enhanced dashboards use recorded
  history from `sensor.electricity_pro_current_power` and the configured price
  sensors `sensor.electricity_pro_current_market_price`,
  `sensor.electricity_pro_current_supplier_price`, and
  `sensor.electricity_pro_effective_price`.
- **Keep Energy dashboard inputs.** Retain the energy and cost entities selected
  in Home Assistant's Energy dashboard, including any provider entities it uses.
  Keep other entities used by history-based automations or statistics cards.
- **Start with fast-changing duplicates.** If your charts already use Electricity
  Pro Current Power and you have no separate need for the provider's power
  history, exclude the provider's power entity. Both dashboards show Current
  Cost Rate live, and the Enhanced dashboard also shows live phase current and
  voltage. Exclude their history if you only use those live values.

Merge the relevant entries into `recorder.exclude.entities` in your existing
`configuration.yaml` or Recorder include file. For a new Recorder
configuration, add this block to `configuration.yaml`.

```yaml
recorder:
  exclude:
    entities:
      - sensor.electricity_pro_voltage_l1
      - sensor.electricity_pro_voltage_l2
      - sensor.electricity_pro_voltage_l3
      - sensor.electricity_pro_current_l1
      - sensor.electricity_pro_current_l2
      - sensor.electricity_pro_current_l3
      - sensor.electricity_pro_current_cost_rate

      # Use the actual provider IDs if you only need their live values.
      # - sensor.your_provider_power
      # - sensor.your_provider_voltage_phase1
```

Confirm the entity IDs on each installation. Review broad rules such as an
`update` domain exclusion or a `sensor.*_last_seen` glob separately, since they
affect all matching entities. Check the configuration and restart Home Assistant
to apply the changes. Existing data follows its normal retention policy.

On an SD-card system, you can also set `commit_interval: 30` in the same
`recorder:` block to commit less often. This reduces disk I/O and increases the
time before recent changes are committed to disk. See the
[Home Assistant Recorder documentation](https://www.home-assistant.io/integrations/recorder/).

## Total sensor publication

Electricity Pro still processes every source observation for energy, interval
pricing and accounting. Five public totals coalesce routine changes and publish
the latest complete value once per minute:

- Energy today (`current_energy`, normally `sensor.electricity_pro_energy_today`).
- Energy this month (`energy_this_month`).
- Cost today and Cost this month (`cost_today`, `cost_this_month`).
- Total supplier cost this month (`total_supplier_cost_this_month`).

These entities, their history and state-triggered automations can lag incoming
readings by up to one minute during normal operation. Incoming observations are
not averaged or rounded to reduce writes. Current Power, Effective Price,
Current Cost Rate and Good Time retain their existing live update behavior.
Existing history and entity identities remain intact; future ordinary total
history is less granular. Publication timestamps can move changes into a later
five-minute/hourly statistics bucket; the accumulated totals remain preserved.

The first known value and availability, unit, period or energy-reset/coverage
metadata transitions publish promptly, including a manual reset of an already
zero monthly total. A pending closing value is published with its own metadata
before the new value/reset. Reload flushes totals before removing the entities;
orderly shutdown also flushes pending publication. Abrupt power loss retains
the existing checkpoint recovery limits below. No new historical backfill or
storage format is introduced.

For example, a 6 kW load running for 30 seconds still contributes 0.05 kWh to
the next total, even if it is already off when that total appears. Recorder
commit batching is separate: `commit_interval: 30` changes when transactions
commit, rather than the number of entity history rows. Neither setting predicts
physical disk-write volume or proves a cause of UI latency.

The [2 December 2026 live verification](../validation/recorder-publication.md)
records the observed reduction in Recorder rows, functional checks and limits
for the development build from PR #524.

## Electricity Pro statistics checkpoints

Electricity Pro stores meter baselines, cost totals and recent observations in
its own Home Assistant storage file. The first routine change schedules a write
after 60 seconds. Readings during that minute update the snapshot in memory and
share the same deadline. Reload waits for the latest snapshot to be saved.
Orderly shutdown uses Home Assistant's final write, and midnight rollover and
explicit reset actions request a prompt write.

On the development branch, export compensation bookings use this same checkpoint
for amounts, priced-energy coverage and replay protection. Reload/startup
restores booked totals and starts a fresh pricing baseline. Current and last
closed local day/month summaries are retained independently of Recorder history.
The daily/monthly export-compensation sensors publish acknowledged ledger snapshots.

Continuous power coverage is stored as contiguous ranges. Gaps stay separate,
and older snapshots are compacted when loaded and saved in the same format at
the next checkpoint.

After a power loss, Electricity Pro restores the last successful checkpoint.
With normal storage operation, up to one minute of cost and observation updates
can be missing. A continuing cumulative meter can recover some energy deltas.
Missing historical prices and power observations cannot be recovered from the
meter total. Recorder exclusions apply to database history separately.

## Export compensation history

Keep `sensor.electricity_pro_export_compensation_today` and
`sensor.electricity_pro_export_compensation_this_month` in Recorder when their
history is needed. Both use monetary `total` with local calendar resets, allowing
negative export prices to reduce their signed amounts and statistical sums.
They describe overlapping day/month periods of the same export bookings.

Publication starts after a successful checkpoint write. A closing period is
published before a later reset even when storage was delayed across midnight.
Existing bookings at sensor introduction form the visible start balance;
Recorder sums start with changes after introduction. New first amounts receive
an explicit baseline, including negative and zero values. This creates forward
history from publication timestamps. The `last_reset` attribute identifies the
logical calendar cycle; earlier timestamped samples are not reconstructed.

Reload and restart preserve published currency, amounts and history start.
A new source report establishes the fresh pricing baseline, so gaps remain
partial. Mixed declarations, a changed currency or paused booking/publication
make the amount unavailable. Restoring compatible pricing can resume the series.
See the [sensor reference](../reference/sensors.md#export-compensation-estimates).

## Variable cost component history

When Recorder is loaded and both import energy and a price source are
configured, Electricity Pro exposes monthly monetary sensors for the variable
cost components. A combined source price has its own sensor. A component becomes
available when its rate is known and starts with a zero baseline. Its history
covers newly priced intervals. Costs already in the monthly estimate at upgrade
stay in that estimate and are excluded from the new statistics. Include the
component sensors in Recorder to keep their history.

The sensors use state class `total`, so negative prices can reduce both the
monthly amount and Recorder's running sum. `last_reset` moves to local midnight
on the first of each month. The previous month's pending amount is published
before the new month's value. Statistics are timestamped when the sensor state
is published, which can lag the interval that produced the cost. Calendar month
membership is carried by `last_reset`.

Electricity Pro checkpoints each amount and its period before publishing it.
Reload and restart resume the saved amount and reset timestamp. The first
post-restart meter reading establishes a baseline, so a gap can remain in the
cost history. A change of currency pauses the existing series to avoid combining
unlike amounts. The series resumes if the original currency is restored.

## Import energy and period cost resets

Monthly import energy, daily/monthly supplier costs, total monthly supplier cost
and daily/monthly household cost estimates retain their entity IDs and `total`
state class. Their `last_reset` identifies the local calendar period of the
published value. Signed costs can still decrease within a period. A midnight
reset starts a new statistics cycle instead of subtracting the previous total.

An optional `recorder_period_baseline` section in Electricity Pro's existing
statistics checkpoint records when this contract was introduced, including the
local timezone. The current day/month keeps its existing statistics semantics;
reset metadata starts with the next corresponding calendar period. This avoids
counting the current balance again when upgrading. Reload/restart retains that
baseline; a missing, invalid or differently zoned baseline starts conservatively
from the current local date. Existing saved sections and Recorder history remain
intact. Previously incorrect statistics are not recalculated or repaired.

The monthly archive and component statistics consume the same dated, signed
cost bookings from each observed interval. If an open meter interval spans
midnight, component statistics retain the closing cycle until the interval is
booked or exceeds the existing 15-minute pricing limit. The final previous-month
amount is checkpointed and published before the next reset. Failed writes keep
both snapshots pending; reload/restart replays them in order without rebuilding
old bookings. Longer or unavailable-source gaps remain unpriced. A current-month
component sensor can therefore lag midnight while the closing interval is pending.
Recorder timestamps still follow publication time; the logical month is carried
by `last_reset`. The calendar archive remains the source for monthly charts.
