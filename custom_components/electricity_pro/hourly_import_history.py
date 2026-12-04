"""Bounded hour blocks and their matching calculation checkpoint, without I/O."""

from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
import re
from typing import Any

from .history_storage import stored_list, stored_record, stored_string
from .hourly_import import HourlyImportBlock, HourlyImportCalculator, ImportReading

MAX_BLOCKS = 2160
RETENTION = timedelta(days=90)


def _integer(value: object) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("A nonnegative stored integer is required")
    return value


def _time(value: object) -> datetime:
    result = datetime.fromisoformat(stored_string(value))
    if result.utcoffset() is None:
        raise ValueError("An aware stored timestamp is required")
    return result.astimezone(UTC)


@dataclass(frozen=True, slots=True)
class ImportBinding:
    entity_id: str
    source: str
    timestamp_attribute: str | None
    revision: int

    def as_dict(self) -> dict[str, object]:
        return {
            "entity_id": self.entity_id,
            "timestamp_attribute": self.timestamp_attribute,
            "revision": self.revision,
            "source": self.source,
        }

    @classmethod
    def from_dict(cls, value: object) -> ImportBinding:
        data = stored_record(value)
        entity = stored_string(data["entity_id"])
        stamp = data["timestamp_attribute"]
        source = stored_string(data["source"])
        if (
            re.fullmatch(r"sensor\.[a-z0-9_]+", entity) is None
            or (stamp is not None and (not isinstance(stamp, str) or not stamp.strip()))
            or not (source == entity or source.startswith(f"{entity}:"))
        ):
            raise ValueError("Inconsistent stored import binding")
        return cls(entity, source, stamp, _integer(data["revision"]))


@dataclass(frozen=True, slots=True)
class ImportBlockRecord:
    block: HourlyImportBlock
    timestamp_provenance: str

    @property
    def key(self) -> tuple[str, int, datetime]:
        return self.block.source, self.block.meter_epoch, self.block.start

    def as_dict(self) -> dict[str, object]:
        block = self.block
        return {
            "source": block.source,
            "meter_epoch": block.meter_epoch,
            "start": block.start.isoformat(),
            "end": block.end.isoformat(),
            "imported_kwh": str(block.imported_kwh),
            "start_interpolated": block.start_interpolated,
            "end_interpolated": block.end_interpolated,
            "timestamp_provenance": self.timestamp_provenance,
        }

    @classmethod
    def from_dict(cls, value: object, now: datetime) -> ImportBlockRecord:
        data = stored_record(value)
        start, end = _time(data["start"]), _time(data["end"])
        amount = Decimal(stored_string(data["imported_kwh"]))
        source = stored_string(data["source"])
        provenance = stored_string(data["timestamp_provenance"])
        if (
            not source.strip()
            or start != start.replace(minute=0, second=0, microsecond=0)
            or end != start + timedelta(hours=1)
            or end > now
            or not amount.is_finite()
            or amount < 0
            or type(data["start_interpolated"]) is not bool
            or type(data["end_interpolated"]) is not bool
            or provenance not in ("ha_receipt", "source_attribute")
        ):
            raise ValueError("Invalid stored import hour")
        return cls(
            HourlyImportBlock(
                source,
                _integer(data["meter_epoch"]),
                start,
                end,
                amount,
                data["start_interpolated"],
                data["end_interpolated"],
            ),
            provenance,
        )


@dataclass(frozen=True, slots=True)
class CommittedImportSnapshot:
    """Immutable archive/binding from one successful write or validated load."""

    binding: ImportBinding
    epoch: int
    revision: int
    blocks: tuple[ImportBlockRecord, ...]


class HourlyImportHistory:
    """One revision owns both the archive and the pending calculator state."""

    def __init__(self, binding: ImportBinding, *, started_at: datetime) -> None:
        self.binding = binding
        self.epoch = 0
        self.revision = 1
        self.calculator = HourlyImportCalculator(started_at=started_at)
        self._blocks: dict[tuple[str, int, datetime], ImportBlockRecord] = {}

    @property
    def blocks(self) -> tuple[ImportBlockRecord, ...]:
        return tuple(self._blocks.values())

    def bind(self, binding: ImportBinding, now: datetime) -> bool:
        if binding == self.binding:
            return False
        self.binding = binding
        self.epoch += 1
        self.calculator = HourlyImportCalculator(started_at=now)
        self.revision += 1
        return True

    def observe(self, reading: ImportReading) -> bool:
        """Return whether a new known boundary/closed hour merits prompt saving."""
        before = self.calculator.as_dict()
        block = self.calculator.observe(replace(reading, meter_epoch=self.epoch))
        after = self.calculator.as_dict()
        if before == after:
            return False
        if block is not None:
            self.append(
                ImportBlockRecord(
                    block,
                    "source_attribute"
                    if self.binding.timestamp_attribute
                    else "ha_receipt",
                )
            )
        self.prune(reading.at)
        self.revision += 1
        return block is not None or (
            after["boundary"] is not None and before["boundary"] != after["boundary"]
        )

    def append(self, record: ImportBlockRecord) -> None:
        """Exact replay is idempotent; conflicting history is never overwritten."""
        if previous := self._blocks.get(record.key):
            if previous != record:
                raise ValueError("Conflicting import hour")
            return
        if any(row.block.start == record.block.start for row in self.blocks):
            raise ValueError("Overlapping import hour scopes")
        self._blocks[record.key] = record
        self._blocks = dict(sorted(self._blocks.items(), key=lambda item: item[0][2]))

    def prune(self, now: datetime) -> None:
        self._blocks = {
            key: row
            for key, row in self._blocks.items()
            if row.block.end > now - RETENTION
        }
        self._blocks = dict(list(self._blocks.items())[-MAX_BLOCKS:])

    def as_dict(self) -> dict[str, Any]:
        """Create a detached JSON snapshot safe to serialize off the event loop."""
        return {
            "schema": 1,
            "binding": self.binding.as_dict(),
            "epoch": self.epoch,
            "revision": self.revision,
            "calculator": self.calculator.as_dict(),
            "blocks": [row.as_dict() for row in self.blocks],
        }

    @classmethod
    def from_dict(cls, value: object, *, now: datetime) -> HourlyImportHistory:
        data = stored_record(value)
        if type(data["schema"]) is not int or data["schema"] != 1:
            raise ValueError("Unsupported import history schema")
        result = cls(ImportBinding.from_dict(data["binding"]), started_at=now)
        result.epoch = _integer(data["epoch"])
        result.revision = _integer(data["revision"])
        if result.revision == 0:
            raise ValueError("An import snapshot needs a positive revision")
        checkpoint = stored_record(data["calculator"])
        result.calculator = HourlyImportCalculator.from_dict(checkpoint, started_at=now)
        for key in ("previous", "latest"):
            if checkpoint[key] is not None:
                reading = stored_record(checkpoint[key])
                if (reading["source"], reading["meter_epoch"]) != (
                    result.binding.source,
                    result.epoch,
                ):
                    raise ValueError("Checkpoint belongs to another import source")
        rows = stored_list(data["blocks"])
        if len(rows) > MAX_BLOCKS:
            raise ValueError("Import history exceeds retention limit")
        for row in rows:
            record = ImportBlockRecord.from_dict(row, now)
            if record.block.meter_epoch > result.epoch:
                raise ValueError("Import hour belongs to a future meter epoch")
            if record.block.meter_epoch == result.epoch:
                latest = checkpoint["latest"]
                if (
                    record.block.source != result.binding.source
                    or latest is None
                    or record.block.end > _time(stored_record(latest)["at"])
                ):
                    raise ValueError("Import archive is ahead of its checkpoint")
            result.append(record)
        result.prune(now)
        if len(result.blocks) != len(rows):
            result.revision += 1
        return result
