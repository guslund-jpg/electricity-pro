"""Forward-only monthly cost snapshots for Home Assistant Recorder."""

from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from itertools import pairwise

from .cost_ledger import VariableCostBooking
from .history_storage import stored_decimal, stored_list, stored_record, stored_string
from .pricing import EffectivePriceBreakdown, VariableCostComponent


@dataclass(frozen=True, slots=True)
class VariableCostStatistics:
    """The signed amounts for one calendar month and one currency."""

    last_reset: datetime
    currency: str
    amounts: tuple[tuple[VariableCostComponent, Decimal], ...] = ()

    def as_dict(self) -> dict[str, object]:
        return {
            "last_reset": self.last_reset.isoformat(),
            "currency": self.currency,
            "amounts": {key.value: str(value) for key, value in self.amounts},
        }

    @classmethod
    def from_dict(cls, value: object) -> VariableCostStatistics:
        data = stored_record(value)
        last_reset = datetime.fromisoformat(stored_string(data["last_reset"]))
        currency = stored_string(data["currency"])
        amounts = tuple(
            (VariableCostComponent(key), stored_decimal(amount))
            for key, amount in stored_record(data["amounts"]).items()
        )
        if (
            last_reset.utcoffset() is None
            or not currency
            or any(not amount.is_finite() for _, amount in amounts)
        ):
            raise ValueError("Invalid variable cost statistics")
        return cls(last_reset, currency, amounts)


class VariableCostHistory:
    """Accumulate new ledger deltas and checkpoint closing periods in order."""

    def __init__(self) -> None:
        self._pending: deque[VariableCostStatistics] = deque()
        self.saved: VariableCostStatistics | None = None

    def restore(self, value: object) -> None:
        periods = [
            VariableCostStatistics.from_dict(period) for period in stored_list(value)
        ]
        if not periods or any(
            following.currency != earlier.currency
            or following.last_reset <= earlier.last_reset
            for earlier, following in pairwise(periods)
        ):
            raise ValueError("Invalid variable cost statistics periods")
        self.saved = periods[0]
        self._pending.extend(periods)

    def as_list(self) -> list[dict[str, object]]:
        return [period.as_dict() for period in self._pending]

    @property
    def checkpoint(self) -> VariableCostStatistics | None:
        return self._pending[0] if self._pending else None

    @property
    def dirty(self) -> bool:
        return len(self._pending) > 1 or self.checkpoint != self.saved

    def update(
        self,
        now: datetime,
        currency: str | None,
        price: EffectivePriceBreakdown | None,
        bookings: tuple[VariableCostBooking, ...],
        *,
        pending_since: datetime | None = None,
    ) -> None:
        """Include only newly booked costs, with a zero for each known rate."""
        current = self._pending[-1] if self._pending else None
        if currency is None or (current is None and price is None and not bookings):
            return
        if current is not None and currency != current.currency:
            return
        last_reset = _month_start(now)
        if current is not None and last_reset < current.last_reset:
            return

        for booking in bookings:
            period = _month_start(booking.start)
            if booking.currency != currency or (
                self._pending and period < self._pending[-1].last_reset
            ):
                continue
            current = self._period(period, currency)
            amounts = dict(current.amounts)
            for key, amount in booking.amounts:
                amounts[key] = amounts.get(key, Decimal(0)) + amount
            self._pending[-1] = VariableCostStatistics(
                period, currency, tuple(amounts.items())
            )

        if pending_since is not None and _month_start(pending_since) < last_reset:
            return
        current = self._period(last_reset, currency)
        amounts = dict(current.amounts)
        if price is not None:
            for key, _ in price.components:
                amounts.setdefault(key, Decimal(0))
        self._pending[-1] = VariableCostStatistics(
            last_reset, currency, tuple(amounts.items())
        )

    def _period(self, last_reset: datetime, currency: str) -> VariableCostStatistics:
        current = self._pending[-1] if self._pending else None
        if current is None or last_reset != current.last_reset:
            # A closing month must reach Recorder before the next reset.
            if current is not None and current == self.saved:
                self._pending.pop()
            current = VariableCostStatistics(last_reset, currency)
            self._pending.append(current)
        return current

    def confirm(self, saved: VariableCostStatistics) -> bool:
        """Retire a closing month only after its latest amounts were written."""
        self.saved = saved
        if len(self._pending) > 1 and self.checkpoint == saved:
            self._pending.popleft()
            return True
        return False


def _month_start(now: datetime) -> datetime:
    return now.replace(
        day=1, hour=0, minute=0, second=0, microsecond=0, fold=0
    ).astimezone(UTC)
