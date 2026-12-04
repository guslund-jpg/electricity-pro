"""Pure UTC quarter-hour import calculation; not activated or saved by HA."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from .import_blocks import _ImportBlock, _ImportBlockCalculator


@dataclass(frozen=True, slots=True)
class QuarterHourImportBlock(_ImportBlock):
    """A closed 15-minute interval with imported kWh and mean power in kW."""

    @property
    def mean_kw(self) -> Decimal:
        return self.imported_kwh * 4


class QuarterHourImportCalculator(_ImportBlockCalculator[QuarterHourImportBlock]):
    """Use actual reports at UTC quarter boundaries without splitting old hours."""

    def __init__(self, *, started_at: datetime) -> None:
        super().__init__(
            started_at=started_at,
            interval_minutes=15,
            block_type=QuarterHourImportBlock,
        )

    def as_dict(self) -> dict[str, Any]:
        return {"version": 1, "interval_minutes": 15, **self._checkpoint()}

    @classmethod
    def from_dict(
        cls, value: Mapping[str, object], *, started_at: datetime
    ) -> QuarterHourImportCalculator:
        if (
            type(value["version"]) is not int
            or value["version"] != 1
            or type(value.get("interval_minutes")) is not int
            or value["interval_minutes"] != 15
        ):
            raise ValueError("Unsupported quarter-hour import state")
        result = cls(started_at=started_at)
        result._restore_checkpoint(value)
        return result
