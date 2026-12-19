"""Remember explicitly reviewed registry identities, never live meter values."""

from collections.abc import Mapping

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

type SourceFingerprints = dict[str, dict[str, str | None]]


def source_fingerprints(
    hass: HomeAssistant, values: Mapping[str, object]
) -> SourceFingerprints:
    registry = er.async_get(hass)
    result: SourceFingerprints = {}
    for role, entity_id in values.items():
        if not isinstance(entity_id, str) or not entity_id:
            continue
        entry = registry.async_get(entity_id)
        result[role] = {
            "entity_id": entity_id,
            "registry_id": entry.id if entry else None,
            "unique_id": entry.unique_id if entry else None,
            "device_id": entry.device_id if entry else None,
        }
    return result


def previously_confirmed(saved: object, current: SourceFingerprints) -> bool:
    """An unregistered source cannot prove identity across editing sessions."""
    return (
        bool(current)
        and saved == current
        and all(item["registry_id"] is not None for item in current.values())
    )


def replaced_while_editing(
    shown: SourceFingerprints, current: SourceFingerprints
) -> bool:
    """Reject stale consent when an entity was replaced behind the same ID."""
    return any(
        role in shown
        and shown[role]["entity_id"] == item["entity_id"]
        and shown[role] != item
        for role, item in current.items()
    )
