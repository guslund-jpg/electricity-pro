"""Validated opt-in hour-source settings shared by UI and runtime."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from homeassistant.core import valid_entity_id

HOURLY_IMPORT_ENTITY = "hourly_import_entity"
HOURLY_IMPORT_TIMESTAMP = "hourly_import_timestamp_attribute"
HOURLY_IMPORT_REVISION = "hourly_import_revision"
HOURLY_IMPORT_CONFIRMED = "hourly_import_confirmed"
HOURLY_IMPORT_CONFIRMATION = "hourly_import_confirmation"


@dataclass(frozen=True, slots=True)
class HourlyImportSettings:
    entity_id: str
    timestamp_attribute: str | None
    revision: int

    @classmethod
    def from_settings(cls, values: Mapping[str, Any]) -> HourlyImportSettings | None:
        entity = values.get(HOURLY_IMPORT_ENTITY)
        if not entity:
            return None
        stamp = values.get(HOURLY_IMPORT_TIMESTAMP)
        revision = values.get(HOURLY_IMPORT_REVISION, 0)
        if (
            not isinstance(entity, str)
            or not valid_entity_id(entity)
            or not entity.startswith("sensor.")
            or values.get(HOURLY_IMPORT_CONFIRMED) is not True
            or type(revision) is not int
            or revision < 0
            or (stamp is not None and (not isinstance(stamp, str) or not stamp.strip()))
        ):
            raise ValueError("Invalid hourly import source configuration")
        return cls(entity, stamp, revision)
