"""Introduce calendar resets without recounting an existing Recorder balance."""

from dataclasses import dataclass
from datetime import date, datetime, time, tzinfo

from .history_storage import stored_record, stored_string


@dataclass(frozen=True, slots=True)
class RecorderPeriodBaseline:
    """Only periods after installation of the reset contract start new cycles."""

    started_on: date
    timezone: tzinfo

    def reset_at(self, period_start: date | None) -> datetime | None:
        if period_start is None or period_start <= self.started_on:
            return None
        return datetime.combine(period_start, time.min, tzinfo=self.timezone)

    def as_dict(self) -> dict[str, str]:
        return {
            "started_on": self.started_on.isoformat(),
            "timezone": str(self.timezone),
        }

    @classmethod
    def from_dict(
        cls, value: object, timezone: tzinfo, today: date
    ) -> "RecorderPeriodBaseline":
        data = stored_record(value)
        started_on = date.fromisoformat(stored_string(data["started_on"]))
        if stored_string(data["timezone"]) != str(timezone) or started_on > today:
            raise ValueError("Invalid Recorder period baseline")
        return cls(started_on, timezone)
