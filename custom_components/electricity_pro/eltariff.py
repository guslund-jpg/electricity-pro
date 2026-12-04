"""Read-only Eltariff price previews; no settings, accounting or storage I/O."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .eltariff_prices import ImportedComponent, ImportedTerms


@dataclass(frozen=True, slots=True)
class GridOperator:
    name: str
    base_url: str
    org_no: str


OPERATORS = {
    "goteborg": GridOperator(
        "Göteborg Energi Nät",
        "https://api.goteborgenergi.cloud/gridtariff/v0",
        "556379-2729",
    ),
    "halmstad": GridOperator(
        "Halmstads Energi och Miljö Nät",
        "https://api-corp.hem.se/common-information/v1/grid-tariff",
        "556330-3980",
    ),
    "falu": GridOperator(
        "Falu Elnät",
        "https://api.grid-tariff.bitv.is/pub/falu-elnat/v0",
        "556002-8473",
    ),
}
VERSIONS = {"0.2.0", "0.3.1", "0.3.2", "0.4.0"}
CHARGE_STATUSES = ("known", "missing", "unsupported", "invalid", "vat_missing")


class EltariffError(ValueError):
    """A bounded, translated failure; never expose response bodies in the UI."""


@dataclass(frozen=True, slots=True)
class ChargePreview:
    status: str
    amount: Decimal | None = None
    published: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class TariffPreview:
    id: str
    name: str
    product: str
    valid_from: date
    valid_to: date
    timezone: str
    evaluated_on: date
    fixed: ChargePreview
    transfer: ChargePreview
    tax: ChargePreview
    excluded_components: int | None
    import_terms: ImportedTerms | None = None

    def valid_at(self, at: datetime) -> bool:
        day = at.astimezone(ZoneInfo(self.timezone)).date()
        return day == self.evaluated_on and self.valid_from <= day < self.valid_to


def _object(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise EltariffError("invalid_response")
    return value


def _text(value: object) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 500:
        raise EltariffError("invalid_response")
    return value


def _dates(value: object) -> tuple[date, date]:
    interval = _object(value)
    start = date.fromisoformat(_text(interval.get("fromIncluding")))
    end = date.fromisoformat(_text(interval.get("toExcluding")))
    if start >= end:
        raise EltariffError("invalid_response")
    return start, end


def _amount(value: object) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        raise EltariffError("invalid_response")
    amount = Decimal(str(value))
    if not amount.is_finite() or amount < 0:
        raise EltariffError("invalid_response")
    return amount


def _gross(component: dict[str, Any]) -> Decimal:
    price = _object(component.get("price"))
    if price.get("currency") != "SEK":
        raise EltariffError("unsupported")
    if price.get("priceIncVat") is None:
        raise EltariffError("vat_missing")
    gross = _amount(price["priceIncVat"])
    if _amount(price.get("priceExVat")) > gross:
        raise EltariffError("invalid_response")
    return gross


def _components(group: dict[str, Any], day: date) -> list[dict[str, Any]]:
    rows = group.get("components")
    if not isinstance(rows, list) or len(rows) > 100:
        raise EltariffError("invalid_response")
    result, seen = [], set()
    for raw in rows:
        row = _object(raw)
        identity = _text(row.get("id"))
        if identity in seen:
            raise EltariffError("invalid_response")
        seen.add(identity)
        start, end = _dates(row.get("validPeriod"))
        if start <= day < end:
            result.append(row)
    return result


def _simple_amount(row: dict[str, Any], *, fixed: bool) -> tuple[Decimal, str | None]:
    if (
        row.get("recurringPeriods") not in (None, [])
        or row.get("url") is not None
        or row.get("spotPriceSettings") not in (None, {})
    ):
        raise EltariffError("unsupported")
    if fixed:
        period = row.get("pricedPeriod")
        if row.get("type") != "public" or period not in ("P1M", "P1Y"):
            raise EltariffError("unsupported")
        gross = _gross(row)
        return gross / (12 if period == "P1Y" else 1), f"{gross} SEK / {period}"
    if row.get("type") != "fixed" or row.get("unit") != "kWh":
        raise EltariffError("unsupported")
    return _gross(row), None


def _charge(value: object, day: date, reference: str | None = None) -> ChargePreview:
    if value is None:
        return ChargePreview("missing")
    try:
        group = _object(value)
        rows = _components(group, day)
        fixed = reference is None
        function = "".join(_text(group.get("costFunction")).split())
        expected = "sum(price(c))" if fixed else "sum(energy(c)*price(c))"
        single_fixed = fixed and len(rows) == 1 and function == rows[0].get("reference")
        if function != expected and not single_fixed:
            return ChargePreview("unsupported")
        chosen = rows if fixed else [r for r in rows if r.get("reference") == reference]
        if not chosen:
            return ChargePreview("missing")
        amounts = [_simple_amount(row, fixed=fixed) for row in chosen]
        return ChargePreview(
            "known",
            sum((amount for amount, _ in amounts), Decimal(0)),
            tuple(source for _, source in amounts if source is not None),
        )
    except EltariffError as error:
        status = str(error)
        return ChargePreview(status if status in CHARGE_STATUSES else "invalid")
    except ValueError, TypeError, InvalidOperation:
        return ChargePreview("invalid")


def _preview(
    raw: object, operator: GridOperator, info: dict[str, Any], at: datetime
) -> TariffPreview | None:
    row = _object(raw)
    if (
        row.get("direction") != "consumption"
        or row.get("companyOrgNo") != operator.org_no
    ):
        return None
    start, end = _dates(row.get("validPeriod"))
    zone = _text(row.get("timeZone") or info.get("timeZone"))
    day = at.astimezone(ZoneInfo(zone)).date()
    if not start <= day < end:
        return None
    energy = row.get("energyPrice")
    fixed, transfer, tax = (
        _charge(row.get("fixedPrice"), day),
        _charge(energy, day, "main"),
        _charge(energy, day, "tax"),
    )
    terms = None
    if all(c.status == "known" for c in (fixed, transfer, tax)):
        terms = _import_terms(row, operator, info, at, day, zone)
    return TariffPreview(
        _text(row.get("id")),
        _text(row.get("name")),
        _text(row.get("product")),
        start,
        end,
        zone,
        day,
        fixed,
        transfer,
        tax,
        _excluded_components(row, day),
        terms,
    )


def _import_terms(
    row: dict[str, Any],
    operator: GridOperator,
    info: dict[str, Any],
    at: datetime,
    day: date,
    zone: str,
) -> ImportedTerms | None:
    """Retain source evidence and the constant-price window, including future changes."""
    key = next(
        (key for key, registered in OPERATORS.items() if registered == operator), None
    )
    if key is None:
        return None
    try:
        start, end = _dates(row["validPeriod"])
        boundaries = {start, end}
        components = []
        for group_name in ("fixedPrice", "energyPrice"):
            group = _object(row[group_name])
            active = _components(group, day)
            for source in group["components"]:
                boundaries.update(_dates(source["validPeriod"]))
            for source in active:
                role = (
                    "fixed"
                    if group_name == "fixedPrice"
                    else {"main": "transfer", "tax": "tax"}.get(
                        _text(source.get("reference"))
                    )
                )
                if role is None:
                    return None
                before, until = _dates(source["validPeriod"])
                price = _object(source["price"])
                components.append(
                    ImportedComponent(
                        role,
                        _text(source["id"]),
                        before,
                        until,
                        _amount(price["priceExVat"]),
                        _gross(source),
                        _text(
                            source["pricedPeriod"]
                            if role == "fixed"
                            else source["unit"]
                        ),
                    )
                )
        return ImportedTerms(
            key,
            _text(info["apiVersion"]),
            _text(row["id"]),
            _text(row["product"]),
            zone,
            start,
            end,
            max(b for b in boundaries if b <= day),
            min(b for b in boundaries if b > day),
            tuple(components),
            _text(row["name"]),
            at,
        )
    except ValueError, KeyError, TypeError, ArithmeticError:
        return None


def _excluded_components(row: dict[str, Any], day: date) -> int | None:
    """Count applicable omitted components; malformed groups are not a known zero."""
    try:
        energy = (
            _components(_object(row["energyPrice"]), day)
            if row.get("energyPrice") is not None
            else []
        )
        power = (
            _components(_object(row["powerPrice"]), day)
            if row.get("powerPrice") is not None
            else []
        )
        return sum(c.get("reference") not in ("main", "tax") for c in energy) + len(
            power
        )
    except ValueError, TypeError:
        return None


def tariff_previews(
    operator: GridOperator, info: object, response: object, at: datetime
) -> tuple[TariffPreview, ...]:
    """Select current consumption tariffs, using the API's explicit local calendar."""
    if at.utcoffset() is None:
        raise EltariffError("invalid_response")
    metadata = _object(info)
    if _text(metadata.get("apiVersion")) not in VERSIONS:
        raise EltariffError("unsupported_version")
    rows = _object(response).get("tariffs")
    if not isinstance(rows, list) or len(rows) > 500:
        raise EltariffError("invalid_response")
    try:
        previews = tuple(
            preview
            for raw in rows
            if (preview := _preview(raw, operator, metadata, at)) is not None
        )
    except (ValueError, TypeError, ZoneInfoNotFoundError) as error:
        raise EltariffError("invalid_response") from error
    if len({p.id for p in previews}) != len(previews):
        raise EltariffError("invalid_response")
    if not previews:
        raise EltariffError("no_tariffs")
    return previews
