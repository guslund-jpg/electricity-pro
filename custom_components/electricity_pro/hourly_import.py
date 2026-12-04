"""UTC import hours with the original version-1 checkpoint contract.

Shared arithmetic also supports quarters, but hour collection, its archive and
all runtime callers retain their existing interval and saved representation.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from .import_blocks import (
    ImportReading as ImportReading,
    _ImportBlock,
    _ImportBlockCalculator,
)


@dataclass(frozen=True, slots=True)
class HourlyImportBlock(_ImportBlock):
    """A closed UTC hour with observed or interpolated register boundaries."""

    @property
    def mean_kw(self) -> Decimal:
        """Each emitted block lasts exactly one elapsed hour."""
        return self.imported_kwh


class HourlyImportCalculator(_ImportBlockCalculator[HourlyImportBlock]):
    """Keep the existing hour calculation API and version-1 checkpoint shape."""

    def __init__(self, *, started_at: datetime) -> None:
        super().__init__(
            started_at=started_at, interval_minutes=60, block_type=HourlyImportBlock
        )

    def as_dict(self) -> dict[str, Any]:
        return {"version": 1, **self._checkpoint()}

    @classmethod
    def from_dict(
        cls, value: Mapping[str, object], *, started_at: datetime
    ) -> HourlyImportCalculator:
        if (
            type(value["version"]) is not int
            or value["version"] != 1
            or "interval_minutes" in value
        ):
            raise ValueError("Unsupported hourly-import state version")
        result = cls(started_at=started_at)
        result._restore_checkpoint(value)
        return result
