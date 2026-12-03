"""HA report adapter for optional lifetime-import hour collection.

The caller selects a confirmed lifetime active-import register. State class or
unit alone cannot establish that meaning. No device API, MQTT subscription,
entity publication, Store I/O or tariff logic belongs here.
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from homeassistant.const import (
    EVENT_HOMEASSISTANT_STOP,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    EventStateReportedData,
    HomeAssistant,
    State,
    callback,
    valid_entity_id,
)
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_state_report_event,
    async_track_time_interval,
)
from homeassistant.util import dt as dt_util

from .hourly_import import ImportReading

_MAX_AGE = timedelta(seconds=60)
_WATCHDOG_INTERVAL = timedelta(seconds=15)


def import_source_identity(hass: HomeAssistant, entity_id: str) -> str:
    """Keep selected entity and registry replacement identities in one contract."""
    entry = er.async_get(hass).async_get(entity_id)
    return f"{entity_id}:{entry.id}" if entry else entity_id


class HourlyImportSource:
    """Forward fresh reports from one selected source, including unchanged zero.

    Startup/return from an outage requires two advancing reports; only the
    second is forwarded. A cached initial state or a lone replay cannot arm
    the source. Receipt times remain estimates, not verified meter times.
    The sink must be a fast, synchronous callback (for example a calculator).
    """

    def __init__(
        self,
        hass: HomeAssistant,
        entity_id: str,
        on_reading: Callable[[ImportReading], None],
        *,
        meter_epoch: int = 0,
        timestamp_attribute: str | None = None,
    ) -> None:
        if (
            not isinstance(entity_id, str)
            or not valid_entity_id(entity_id)
            or not entity_id.startswith("sensor.")
        ):
            raise ValueError("An explicitly selected sensor entity is required")
        if type(meter_epoch) is not int or meter_epoch < 0:
            raise ValueError("A nonnegative integer meter epoch is required")
        if timestamp_attribute is not None and (
            not isinstance(timestamp_attribute, str) or not timestamp_attribute.strip()
        ):
            raise ValueError("A report timestamp attribute must have a name")
        self._hass = hass
        self.entity_id = entity_id
        self._on_reading = on_reading
        self._meter_epoch = meter_epoch
        self._timestamp_attribute = timestamp_attribute
        self._unsubscribers: list[CALLBACK_TYPE] = []
        self._stop_listener: CALLBACK_TYPE | None = None
        self._not_before = dt_util.utcnow()
        self._last_at: datetime | None = None
        self._source: str | None = None
        self._confirmed = False
        self.status = "stopped"

    @property
    def last_report_at(self) -> datetime | None:
        """The latest qualifying source time; re-reading HA never advances it."""
        return self._last_at

    @property
    def timestamp_provenance(self) -> str:
        return "source_attribute" if self._timestamp_attribute else "ha_receipt"

    @callback
    def start(self) -> None:
        """Subscribe once without treating HA's cached value as a fresh report."""
        if self._unsubscribers:
            return
        self._reset("waiting_for_reports", dt_util.utcnow())
        self._unsubscribers = [
            async_track_state_change_event(self._hass, self.entity_id, self._changed),
            async_track_state_report_event(self._hass, self.entity_id, self._reported),
            async_track_time_interval(
                self._hass,
                self._watchdog,
                _WATCHDOG_INTERVAL,
                cancel_on_shutdown=True,
            ),
        ]
        self._stop_listener = self._hass.bus.async_listen_once(
            EVENT_HOMEASSISTANT_STOP, self._stopping
        )

    @callback
    def stop(self) -> None:
        """Release listeners and timer on unload, rebinding or HA shutdown."""
        unsubscribers, self._unsubscribers = self._unsubscribers, []
        for unsubscribe in unsubscribers:
            unsubscribe()
        if self._stop_listener is not None:
            self._stop_listener()
            self._stop_listener = None
        self._reset("stopped", dt_util.utcnow())

    @callback
    def _stopping(self, _event: Event) -> None:
        self._stop_listener = None
        self.stop()

    def _reset(self, status: str, now: datetime) -> None:
        self.status = status
        self._confirmed = False
        self._last_at = None
        self._not_before = now

    @callback
    def _watchdog(self, now: datetime) -> None:
        if self._last_at is not None:
            if now < self._last_at:
                self._reset("future_report", now)
            elif now - self._last_at > _MAX_AGE:
                self._reset("stale", now)

    @callback
    def _changed(self, event: Event[EventStateChangedData]) -> None:
        state = event.data["new_state"]
        old = event.data["old_state"]
        if (
            state is not None
            and old is not None
            and state.state == old.state
            and state.attributes != old.attributes
            and state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN)
            and self._timestamp_attribute is None
            and state.attributes.get("restored") is not True
        ):
            # A renamed/icon-updated entity does not prove a new meter report.
            return
        # A State object's last_reported can mutate before a callback runs.
        # last_updated belongs to this specific changed-state publication.
        self._consume(state, state.last_updated if state else event.time_fired)

    @callback
    def _reported(self, event: Event[EventStateReportedData]) -> None:
        # Use the event's timestamp, not the shared State.last_reported.
        self._consume(event.data["new_state"], event.data["last_reported"])

    def _report_time(self, state: State, received_at: datetime) -> datetime:
        if self._timestamp_attribute is None:
            return received_at
        raw: object = state.attributes.get(self._timestamp_attribute)
        if isinstance(raw, str):
            raw = dt_util.parse_datetime(raw)
        if not isinstance(raw, datetime) or raw.utcoffset() is None:
            raise ValueError("An aware source report timestamp is required")
        return raw.astimezone(UTC)

    def _identity(self) -> str:
        return import_source_identity(self._hass, self.entity_id)

    def _consume(self, state: State | None, received_at: datetime) -> None:
        if not self._unsubscribers:
            return
        now = dt_util.utcnow()
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            self._reset("unavailable", now)
            return
        if state.attributes.get("restored") is True:
            self._reset("waiting_for_reports", now)
            return
        unit = state.attributes.get("unit_of_measurement")
        if unit not in ("Wh", "kWh"):
            self._reset("unsupported_unit", now)
            return
        try:
            at = self._report_time(state, received_at)
            source = self._identity()
            reading = ImportReading.from_value(
                source, at, Decimal(state.state), unit, meter_epoch=self._meter_epoch
            )
        except ValueError, ArithmeticError:
            self._reset("invalid_report", now)
            return
        if at > received_at or received_at > now:
            self._reset("future_report", now)
            return
        if now - at > _MAX_AGE or now - received_at > _MAX_AGE:
            self._reset("stale", now)
            return
        if at <= self._not_before:
            return
        if source != self._source:
            self._reset("waiting_for_reports", self._not_before)
            self._source = source
        previous_at = self._last_at
        if previous_at is not None and at <= previous_at:
            return
        if previous_at is not None and at - previous_at > _MAX_AGE:
            self._reset("waiting_for_reports", self._not_before)
        self._last_at = at
        if previous_at is None or not self._confirmed:
            # The first report may be a replay. Do not use it as an energy or
            # interpolation baseline, even after the second report arrives.
            self._confirmed = previous_at is not None and at - previous_at <= _MAX_AGE
            if not self._confirmed:
                self.status = "waiting_for_reports"
                return
        self.status = "fresh"
        self._on_reading(reading)
