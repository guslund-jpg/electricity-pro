"""Read-only Eltariff price previews; no settings, accounting or storage I/O."""

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .eltariff_prices import ImportedTerms
from .tariff_normalization import (
    CHARGE_STATUSES as CHARGE_STATUSES,
    ChargePreview as ChargePreview,
    EltariffError as EltariffError,
    MAIN_TAX_PROFILE,
    BasePriceSupport,
    NormalizedGroup,
    RoleProfile,
    active_components,
    assess_base_prices,
    date_interval as _dates,
    normalize_group,
    record as _object,
    text as _text,
)


@dataclass(frozen=True, slots=True)
class GridOperator:
    name: str
    base_url: str
    org_no: str
    role_profile: RoleProfile | None = None


OPERATORS = {
    "goteborg": GridOperator(
        "Göteborg Energi Nät",
        "https://api.goteborgenergi.cloud/gridtariff/v0",
        "556379-2729",
        MAIN_TAX_PROFILE,
    ),
    "halmstad": GridOperator(
        "Halmstads Energi och Miljö Nät",
        "https://api-corp.hem.se/common-information/v1/grid-tariff",
        "556330-3980",
        MAIN_TAX_PROFILE,
    ),
    "falu": GridOperator(
        "Falu Elnät",
        "https://api.grid-tariff.bitv.is/pub/falu-elnat/v0",
        "556002-8473",
        MAIN_TAX_PROFILE,
    ),
}
VERSIONS = {"0.2.0", "0.3.1", "0.3.2", "0.4.0"}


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
    fixed = normalize_group("fixedPrice", row.get("fixedPrice"), day)
    energy = normalize_group("energyPrice", row.get("energyPrice"), day)
    support = assess_base_prices(fixed, energy, operator.role_profile)
    terms = (
        _import_terms(row, operator, info, at, day, zone, support)
        if support.status == "supported"
        else None
    )
    return TariffPreview(
        _text(row.get("id")),
        _text(row.get("name")),
        _text(row.get("product")),
        start,
        end,
        zone,
        day,
        support.fixed,
        support.transfer,
        support.tax,
        _excluded_components(energy, row.get("powerPrice"), day, operator.role_profile),
        terms,
    )


def _import_terms(
    row: dict[str, Any],
    operator: GridOperator,
    info: dict[str, Any],
    at: datetime,
    day: date,
    zone: str,
    support: BasePriceSupport,
) -> ImportedTerms | None:
    """Retain source evidence and the constant-price window, including future changes."""
    key = next(
        (key for key, registered in OPERATORS.items() if registered == operator), None
    )
    if key is None:
        return None
    try:
        start, end = _dates(row["validPeriod"])
        boundaries = {start, end, *support.boundaries}
        if support.components is None:
            return None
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
            support.components,
            _text(row["name"]),
            at,
        )
    except ValueError, KeyError, TypeError, ArithmeticError:
        return None


def _excluded_components(
    energy: NormalizedGroup,
    power: object,
    day: date,
    profile: RoleProfile | None,
) -> int | None:
    """Count omitted facts without treating a free reference as an economic role."""
    if energy.boundaries is None:
        return None
    try:
        power_rows = (
            active_components(_object(power), day)[0] if power is not None else []
        )
        return sum(
            profile is None or profile.energy_role(c.reference) is None
            for c in energy.components
        ) + len(power_rows)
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
