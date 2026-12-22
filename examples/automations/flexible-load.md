# Flexible load reminder

Say how long something must run and when it must be finished. You get a
notification when it is time to start. The example asks Electricity Pro once,
remembers the start time and survives a Home Assistant restart.

**It only sends notifications.** It does not control any device.

It uses the [plan a flexible load action](../../docs/guides/flexible-loads.md), so
you need a configured Nord Pool forecast and its VAT rate. The action is newer
than Electricity Pro 1.9.0.

## Install

1. Back up your Home Assistant configuration.
2. Copy [`flexible_load_reminder.yaml`](flexible_load_reminder.yaml) to
   `/config/packages/ep_flexible_load.yaml`. If you have not used packages before,
   see [how to enable them](README.md#install-separately).
3. Check the configuration and restart.

There is nothing to edit. Nothing is planned until you make a request.

## Use it

Run **EP Load request** from **Developer tools → Actions**, a dashboard or your own
automation:

```yaml
action: script.ep_load_request
data:
  duration:
    hours: 4
  deadline: "2026-12-23 07:00:00"
```

Add `earliest_start` if it must not start too early. Run **EP Load cancel** to
cancel. There is one reminder at a time, and a new plan replaces the old one.

To plan the same load every evening, call it from an automation:

```yaml
alias: Plan tonight's load
triggers:
  - trigger: time
    at: "20:00:00"
actions:
  - action: script.ep_load_request
    data:
      duration:
        hours: 4
      deadline: "{{ (now() + timedelta(days=1)).strftime('%Y-%m-%d') }} 07:00:00"
```

## What happens

| Situation | Result |
| --- | --- |
| Prices are known up to the deadline | You get the planned start now and a reminder at that time |
| Prices are missing | It asks again every 15 minutes. If they never arrive, you are reminded at the latest start |
| Electricity Pro fails while waiting | The reminder at the latest start remains |
| The time no longer fits | You are told. An earlier reminder is kept |
| The request is invalid, or Electricity Pro cannot answer it | It stops with an error and sets no reminder. An earlier one is kept |
| Prices change after planning | The planned start is kept |
| Home Assistant was off at the start | You get a late reminder after the restart, or a notice if the deadline has passed |

Reminders depend on Home Assistant running. Do not use this for anything that must
not be missed.

## Get it on your phone

Every message goes through the script **EP Load notify**. Add your phone at the end
of its `sequence` in the package file and use your own notify action:

```yaml
      - action: notify.mobile_app_your_phone
        data:
          title: "{{ title }}"
          message: "{{ message }}"
```

## Before you connect a device

Try it with notifications first. Then read
[before you automate a device](../../docs/guides/flexible-loads.md#before-you-automate-a-device).
A late reminder is harmless, but a late device start may not be.

To uninstall, cancel any reminder, remove the package file and restart.

Automated tests run this package with Home Assistant's own scripts and a simulated
clock. It has not been verified on a live installation.
