"""Coherent public snapshots, separate from full-frequency total accounting."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from .const import DOMAIN

BUFFERED_TOTAL_KEYS = frozenset(
    {
        "current_energy",
        "energy_this_month",
        "cost_today",
        "cost_this_month",
        "total_supplier_cost_this_month",
    }
)


def total_publication_signal(entry_id: str) -> str:
    """Flush totals before the entry's entities are removed."""
    return f"{DOMAIN}_{entry_id}_flush_totals"


@dataclass(frozen=True, slots=True)
class TotalSnapshot:
    """Keep a total paired with the metadata from the same observation."""

    value: Decimal | datetime | None
    unit: str | None
    available: bool
    last_reset: datetime | None
    period: date | None
    attributes: dict[str, object] | None

    def needs_transition(self, previous: TotalSnapshot, key: str) -> bool:
        """Do not coalesce across gaps, unit/cycle changes or energy resets."""
        return (
            self.available != previous.available
            or self.unit != previous.unit
            or self.period != previous.period
            or self.last_reset != previous.last_reset
            or (
                key in {"current_energy", "energy_this_month"}
                and (
                    self.attributes != previous.attributes
                    or (
                        isinstance(self.value, Decimal)
                        and isinstance(previous.value, Decimal)
                        and self.value < previous.value
                    )
                )
            )
        )
