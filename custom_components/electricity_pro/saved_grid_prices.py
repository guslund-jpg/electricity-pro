"""Decode confirmed development price evidence; no API, import UI or new store."""

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

ROLES = ("fixed", "transfer", "tax")
# Frozen identities accepted by existing development checkpoints, not API endpoints.
SAVED_GRID_OPERATORS = {
    "goteborg": "Göteborg Energi Nät",
    "halmstad": "Halmstads Energi och Miljö Nät",
    "falu": "Falu Elnät",
}
SAVED_API_VERSIONS = {"0.2.0", "0.3.1", "0.3.2", "0.4.0"}


def _text(value: object) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 500:
        raise ValueError("Invalid imported price text")
    return value


def _decimal(value: object) -> Decimal:
    amount = Decimal(_text(value))
    if not amount.is_finite() or amount < 0:
        raise ValueError("Invalid imported price amount")
    return amount


def _date(value: object) -> date:
    return date.fromisoformat(_text(value))


def _instant(value: object) -> datetime:
    at = datetime.fromisoformat(_text(value))
    if at.utcoffset() is None:
        raise ValueError("Imported price times require an offset")
    return at.astimezone(UTC)


def _record(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("Invalid imported price record")
    return value


@dataclass(frozen=True, slots=True)
class ImportedComponent:
    role: str
    id: str
    valid_from: date
    valid_until: date
    net: Decimal
    gross: Decimal
    unit: str
    currency: str = "SEK"

    def __post_init__(self) -> None:
        _text(self.id)
        _text(str(self.net))
        _text(str(self.gross))
        if (
            self.role not in ROLES
            or self.currency != "SEK"
            or self.valid_from >= self.valid_until
            or not self.net.is_finite()
            or not self.gross.is_finite()
            or not Decimal(0) <= self.net <= self.gross
            or self.unit not in ({"P1M", "P1Y"} if self.role == "fixed" else {"kWh"})
        ):
            raise ValueError("Invalid imported component")

    def as_dict(self) -> dict[str, str]:
        return {
            "role": self.role,
            "id": self.id,
            "valid_from": self.valid_from.isoformat(),
            "valid_until": self.valid_until.isoformat(),
            "net": str(self.net),
            "gross": str(self.gross),
            "unit": self.unit,
            "currency": self.currency,
        }

    @classmethod
    def from_dict(cls, value: object) -> ImportedComponent:
        row = _record(value)
        return cls(
            _text(row["role"]),
            _text(row["id"]),
            _date(row["valid_from"]),
            _date(row["valid_until"]),
            _decimal(row["net"]),
            _decimal(row["gross"]),
            _text(row["unit"]),
            _text(row["currency"]),
        )


@dataclass(frozen=True, slots=True)
class ImportedTerms:
    operator: str
    api_version: str
    tariff_id: str
    product: str
    timezone: str
    tariff_from: date
    tariff_until: date
    valid_from: date
    valid_until: date
    components: tuple[ImportedComponent, ...]
    name: str = field(compare=False)
    fetched_at: datetime = field(compare=False)

    def __post_init__(self) -> None:
        for value in (
            self.operator,
            self.api_version,
            self.tariff_id,
            self.product,
            self.name,
        ):
            _text(value)
        ZoneInfo(self.timezone)
        object.__setattr__(
            self,
            "components",
            tuple(sorted(self.components, key=lambda c: (c.role, c.id))),
        )
        if (
            self.fetched_at.utcoffset() is None
            or not self.tariff_from
            <= self.valid_from
            < self.valid_until
            <= self.tariff_until
            or not 3 <= len(self.components) <= 100
            or {c.role for c in self.components} != set(ROLES)
            or len({c.id for c in self.components}) != len(self.components)
            or any(
                not c.valid_from <= self.valid_from < self.valid_until <= c.valid_until
                for c in self.components
            )
        ):
            raise ValueError("Invalid imported tariff terms")

    def boundary(self, day: date) -> datetime:
        return datetime.combine(day, time.min, ZoneInfo(self.timezone)).astimezone(UTC)

    def gross_amounts(self) -> dict[str, Decimal]:
        """Resolve saved VAT-inclusive fees, with annual fees normalized for display."""
        return {
            role: sum(
                (
                    c.gross / (12 if c.unit == "P1Y" else 1)
                    for c in self.components
                    if c.role == role
                ),
                Decimal(0),
            )
            for role in ROLES
        }

    def as_dict(self) -> dict[str, Any]:
        return {
            "operator": self.operator,
            "api_version": self.api_version,
            "tariff_id": self.tariff_id,
            "product": self.product,
            "timezone": self.timezone,
            "tariff_from": self.tariff_from.isoformat(),
            "tariff_until": self.tariff_until.isoformat(),
            "valid_from": self.valid_from.isoformat(),
            "valid_until": self.valid_until.isoformat(),
            "name": self.name,
            "fetched_at": self.fetched_at.isoformat(),
            "components": [c.as_dict() for c in self.components],
        }

    @classmethod
    def from_dict(cls, value: object) -> ImportedTerms:
        row = _record(value)
        components = row["components"]
        if not isinstance(components, list) or len(components) > 100:
            raise ValueError("Invalid imported components")
        return cls(
            _text(row["operator"]),
            _text(row["api_version"]),
            _text(row["tariff_id"]),
            _text(row["product"]),
            _text(row["timezone"]),
            _date(row["tariff_from"]),
            _date(row["tariff_until"]),
            _date(row["valid_from"]),
            _date(row["valid_until"]),
            tuple(ImportedComponent.from_dict(c) for c in components),
            _text(row["name"]),
            _instant(row["fetched_at"]),
        )
