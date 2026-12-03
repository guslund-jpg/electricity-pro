"""Own independent flow state while the coordinator orders HA and export I/O."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, tzinfo
from decimal import Decimal
from functools import partial
from typing import Any, Literal, NotRequired, TypedDict

from .energy_flows import FlowCounter, FlowCounterState
from .flow_sources import CHANNELS, FlowReading
from .flow_compatibility import (
    CONF_GENERATION,
    CONF_STORAGE,
    CompatibilityStatus,
    PowerInput,
    check_power_compatibility,
)
from .statistics_storage import Checkpoint, StatisticsComponent, restore_components


class FlowCompatibilityAttributes(TypedDict):
    """Entity diagnostic payload; declarations remain untrusted until checked."""

    status: CompatibilityStatus | Literal["disabled"]
    problem_channels: NotRequired[list[str]]
    generation: NotRequired[object]
    storage: NotRequired[object]
    checked_sources: NotRequired[dict[str, str]]
    source_reasons: NotRequired[dict[str, str]]
    phase_conventions: NotRequired[dict[str, object]]
    timestamp_provenance: NotRequired[str]
    quality: NotRequired[str]
    assessment_scope: NotRequired[str]
    complete_balance_available: NotRequired[bool]


class FlowScope(TypedDict):
    """Persisted identity of an independently accumulated register."""

    source: str | None
    channel: str
    counter_kind: str
    boundary: str
    timezone: str
    revision: int


@dataclass(frozen=True, slots=True)
class FlowEnergyObservation:
    """Keep the updated counter available to export before publishing its values."""

    counter: FlowCounter
    before: FlowCounterState
    accepted: bool
    attributes: dict[str, str | int | None]
    meter_present: bool

    @property
    def changed(self) -> bool:
        return self.before != self.counter.as_dict()


class DirectionalFlowTracker:
    """Own counters, source scope, transient values and compatibility diagnostics."""

    def __init__(self, timezone: tzinfo, bindings: Mapping[str, str | None]) -> None:
        self._timezone = timezone
        self._bindings = bindings
        self._counters = {channel: FlowCounter() for channel in CHANNELS}
        self.values: dict[str, tuple[Decimal | None, dict[str, str | int | None]]] = {}
        self.compatibility: FlowCompatibilityAttributes = {"status": "disabled"}
        self._checkpoint_components = tuple(
            StatisticsComponent(
                (channel,),
                partial(self._restore_counter, channel),
                warning=f"Ignoring invalid {channel} counter state",
                scope=partial(self._matches_checkpoint, channel),
            )
            for channel in CHANNELS
        )

    def counter(self, channel: str) -> FlowCounter:
        """Return the existing counter for explicit reset and export handoff."""
        return self._counters[channel]

    def scope(self, channel: str) -> FlowScope:
        """Scope each independently accumulated AC lifetime register."""
        return {
            "source": self._bindings[f"{channel}_energy_entity"],
            "channel": channel,
            "counter_kind": "lifetime",
            "boundary": "site_ac",
            "timezone": str(self._timezone),
            "revision": 1,
        }

    def _matches_checkpoint(self, channel: str, stored: Checkpoint) -> bool:
        saved = stored.get(channel)
        return isinstance(saved, dict) and saved.get("scope") == self.scope(channel)

    def _restore_counter(self, channel: str, stored: Checkpoint) -> None:
        self._counters[channel] = FlowCounter.from_dict(stored[channel]["counter"])

    def restore(self, stored: Checkpoint, warn: Callable[[str], None]) -> None:
        flow_state = stored["directional_flows"]
        if isinstance(flow_state, dict):
            restore_components(flow_state, self._checkpoint_components, warn)

    def as_dict(self) -> dict[str, Any]:
        return {
            "directional_flows": {
                channel: {
                    "scope": self.scope(channel),
                    "counter": counter.as_dict(),
                }
                for channel, counter in self._counters.items()
                if self.scope(channel)["source"]
            }
        }

    @staticmethod
    def _attributes(channel: str, reading: FlowReading) -> dict[str, str | int | None]:
        attrs: dict[str, str | int | None] = {
            "source_entity": reading.source,
            "channel": channel,
            "boundary": "site_ac",
            "origin": "measured",
            "timestamp_provenance": "ha_receipt",
            "original_unit": reading.original_unit,
            "reason": reading.reason,
        }
        return attrs

    def observe_power(
        self,
        channel: str,
        reading: FlowReading,
        *,
        compatibility_enabled: bool,
        settings: Mapping[str, object],
    ) -> PowerInput | None:
        """Publish measured power; supply only opted-in diagnostic inputs."""
        self.values[f"{channel}_power"] = (
            reading.value,
            self._attributes(channel, reading),
        )
        if reading.source and compatibility_enabled:
            return PowerInput(
                channel=channel,
                source=reading.source,
                value=reading.value,
                received_at=reading.observed_at,
                reason=reading.reason,
                phase_convention=settings.get(f"{channel}_power_phase_convention")
                or "unknown",
            )
        return None

    def observe_energy(
        self, channel: str, reading: FlowReading, now: datetime
    ) -> FlowEnergyObservation:
        """Update the counter before export receives the accepted increment."""
        attrs = self._attributes(channel, reading)
        counter = self._counters[channel]
        before = counter.as_dict()
        # Old-day receipt data cannot establish today's meter baseline.
        meter = reading.value
        if (
            reading.observed_at
            and reading.observed_at.astimezone(self._timezone).date() != now.date()
        ):
            meter = None
            attrs["reason"] = "previous_day_reading"
        valid = counter.update(meter, now)
        return FlowEnergyObservation(counter, before, valid, attrs, meter is not None)

    def publish_energy(self, channel: str, observation: FlowEnergyObservation) -> None:
        """Publish partial totals after the coordinator's export handoff."""
        counter = observation.counter
        valid = observation.accepted
        attrs = observation.attributes
        attrs.update(
            {
                "origin": "derived",
                "counter_kind": "lifetime",
                "coverage": "partial",
                "tracking_started_at": counter.started,
                "meter_generation": counter.generation,
                "reason": counter.reason
                if observation.meter_present
                else attrs["reason"],
            }
        )
        for period, value in (
            ("today", counter.today),
            ("this_month", counter.this_month),
        ):
            period_id = counter.day if period == "today" else counter.month
            self.values[f"{channel}_{period}"] = (
                value if valid else None,
                {**attrs, "period": period_id},
            )

    def assess_compatibility(
        self,
        power_inputs: list[PowerInput],
        settings: Mapping[str, object],
        now: datetime,
    ) -> None:
        """Keep compatibility diagnostic state separate from independent totals."""
        generation = settings.get(CONF_GENERATION) or "unknown"
        storage = settings.get(CONF_STORAGE) or "unknown"
        result = check_power_compatibility(
            tuple(power_inputs),
            generation,
            storage,
            now,
        )
        self.compatibility = {
            "status": result.status,
            "problem_channels": list(result.problem_channels),
            "generation": generation,
            "storage": storage,
            "checked_sources": {p.channel: p.source for p in power_inputs},
            "source_reasons": {p.channel: p.reason for p in power_inputs},
            "phase_conventions": {p.channel: p.phase_convention for p in power_inputs},
            "timestamp_provenance": "ha_receipt",
            "quality": "receipt_time_estimate"
            if result.status == "aligned"
            else "not_assessed",
            "assessment_scope": "configured_optional_power_only",
            "complete_balance_available": False,
        }
