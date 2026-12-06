"""Pure base-price normalization and support assessment, with declared role semantics."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from .eltariff_prices import ImportedComponent

CHARGE_STATUSES = ("known", "missing", "unsupported", "invalid", "vat_missing")


class EltariffError(ValueError):
    """A bounded failure shared by normalization and the public tariff client."""


@dataclass(frozen=True, slots=True)
class RoleProfile:
    """Reviewed reference conventions, not inferred economic roles or algorithms."""

    name: str
    energy_roles: tuple[tuple[str, str], ...]

    def __post_init__(self) -> None:
        if (
            not self.name
            or len({reference for reference, _ in self.energy_roles})
            != len(self.energy_roles)
            or any(
                not reference or role not in ("transfer", "tax")
                for reference, role in self.energy_roles
            )
        ):
            raise ValueError("Invalid tariff role profile")

    def energy_role(self, reference: str | None) -> str | None:
        return next(
            (role for source, role in self.energy_roles if source == reference), None
        )


# Explicitly reviewed for the three registered sources, not an API-wide default.
MAIN_TAX_PROFILE = RoleProfile(
    "constant-main-tax-v1", (("main", "transfer"), ("tax", "tax"))
)


@dataclass(frozen=True, slots=True)
class ChargePreview:
    status: str
    amount: Decimal | None = None
    published: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ComponentPrice:
    net: Decimal
    gross: Decimal
    comparison: Decimal
    published: str | None = None


@dataclass(frozen=True, slots=True)
class NormalizedComponent:
    id: str
    reference: str | None
    pricing_type: str | None
    unit: str | None
    valid_from: date
    valid_until: date
    status: str
    price: ComponentPrice | None
    scheduled: bool
    external: bool
    spot_settings: bool


@dataclass(frozen=True, slots=True)
class NormalizedGroup:
    kind: str
    status: str
    components: tuple[NormalizedComponent, ...] = ()
    # None means that identities/intervals could not be established safely.
    boundaries: tuple[date, ...] | None = ()
    function: str | None = None


@dataclass(frozen=True, slots=True)
class BasePriceSupport:
    status: str
    fixed: ChargePreview
    transfer: ChargePreview
    tax: ChargePreview
    components: tuple[ImportedComponent, ...] | None
    boundaries: tuple[date, ...]
    reasons: tuple[str, ...]


def record(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise EltariffError("invalid_response")
    return value


def text(value: object) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 500:
        raise EltariffError("invalid_response")
    return value


def date_interval(value: object) -> tuple[date, date]:
    interval = record(value)
    start = date.fromisoformat(text(interval.get("fromIncluding")))
    end = date.fromisoformat(text(interval.get("toExcluding")))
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


def active_components(
    group: dict[str, Any], day: date
) -> tuple[list[dict[str, Any]], tuple[date, ...]]:
    rows = group.get("components")
    if not isinstance(rows, list) or len(rows) > 100:
        raise EltariffError("invalid_response")
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    boundaries: set[date] = set()
    for raw in rows:
        row = record(raw)
        identity = text(row.get("id"))
        if identity in seen:
            raise EltariffError("invalid_response")
        seen.add(identity)
        start, end = date_interval(row.get("validPeriod"))
        boundaries.update((start, end))
        if start <= day < end:
            result.append(row)
    return result, tuple(sorted(boundaries))


def _price(row: dict[str, Any], *, fixed: bool) -> ComponentPrice:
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
    elif row.get("type") != "fixed" or row.get("unit") != "kWh":
        raise EltariffError("unsupported")
    price = record(row.get("price"))
    if price.get("currency") != "SEK":
        raise EltariffError("unsupported")
    if price.get("priceIncVat") is None:
        raise EltariffError("vat_missing")
    gross, net = _amount(price["priceIncVat"]), _amount(price.get("priceExVat"))
    if net > gross:
        raise EltariffError("invalid_response")
    return ComponentPrice(
        net,
        gross,
        gross / (12 if row.get("pricedPeriod") == "P1Y" else 1) if fixed else gross,
        f"{gross} SEK / {row['pricedPeriod']}" if fixed else None,
    )


def _component(row: dict[str, Any], *, fixed: bool) -> NormalizedComponent:
    status, price = "known", None
    try:
        price = _price(row, fixed=fixed)
    except EltariffError as error:
        status = str(error) if str(error) in CHARGE_STATUSES else "invalid"
    except ValueError, TypeError, InvalidOperation:
        status = "invalid"
    before, until = date_interval(row["validPeriod"])
    unit = row.get("pricedPeriod" if fixed else "unit")
    return NormalizedComponent(
        text(row["id"]),
        row.get("reference") if isinstance(row.get("reference"), str) else None,
        row.get("type") if isinstance(row.get("type"), str) else None,
        unit if isinstance(unit, str) else None,
        before,
        until,
        status,
        price,
        row.get("recurringPeriods") not in (None, []),
        row.get("url") is not None,
        row.get("spotPriceSettings") not in (None, {}),
    )


def normalize_group(kind: str, value: object, day: date) -> NormalizedGroup:
    """Detach active component facts without interpreting their reference as a role."""
    if kind not in ("fixedPrice", "energyPrice"):
        raise ValueError("Unknown base-price group")
    if value is None:
        return NormalizedGroup(kind, "missing")
    try:
        group = record(value)
        rows, boundaries = active_components(group, day)
    except ValueError, TypeError:
        return NormalizedGroup(kind, "invalid", boundaries=None)
    fixed = kind == "fixedPrice"
    components = tuple(_component(row, fixed=fixed) for row in rows)
    # Older sources may declare the energy unit on the group as well. Never
    # accept contradictory units or use a group unit to guess a missing one.
    if not fixed and group.get("unit") not in (None, "kWh"):
        return NormalizedGroup(kind, "unsupported", components, boundaries)
    try:
        function = "".join(text(group.get("costFunction")).split())
    except ValueError, TypeError:
        return NormalizedGroup(kind, "invalid", components, boundaries)
    expected = "sum(price(c))" if fixed else "sum(energy(c)*price(c))"
    single_fixed = fixed and len(rows) == 1 and function == rows[0].get("reference")
    status = "known" if function == expected or single_fixed else "unsupported"
    return NormalizedGroup(kind, status, components, boundaries, function)


def _preview(
    group: NormalizedGroup, profile: RoleProfile | None, role: str
) -> ChargePreview:
    if group.status != "known":
        return ChargePreview(group.status)
    if role != "fixed" and profile is None:
        return ChargePreview("unsupported")
    chosen = [
        c
        for c in group.components
        if role == "fixed"
        or (profile is not None and profile.energy_role(c.reference) == role)
    ]
    if not chosen:
        return ChargePreview("missing")
    for component in chosen:
        if component.status != "known":
            return ChargePreview(component.status)
        if component.price is None:
            return ChargePreview("invalid")
    prices = [c.price for c in chosen if c.price is not None]
    return ChargePreview(
        "known",
        sum((p.comparison for p in prices), Decimal(0)),
        tuple(p.published for p in prices if p.published is not None),
    )


def assess_base_prices(
    fixed: NormalizedGroup, energy: NormalizedGroup, profile: RoleProfile | None
) -> BasePriceSupport:
    """Gate canonical base-price evidence; unknown additive energy is never omitted."""
    previews = (
        _preview(fixed, profile, "fixed"),
        _preview(energy, profile, "transfer"),
        _preview(energy, profile, "tax"),
    )
    reasons = [
        f"{role}:{p.status}"
        for role, p in zip(("fixed", "transfer", "tax"), previews, strict=True)
        if p.status != "known"
    ]
    if profile is None:
        reasons.append("role_profile_missing")
    elif any(profile.energy_role(c.reference) is None for c in energy.components):
        reasons.append("unmapped_energy_reference")
    components = None
    if not reasons:
        try:
            components = (
                tuple(
                    ImportedComponent(
                        "fixed"
                        if group.kind == "fixedPrice"
                        else profile.energy_role(c.reference) or "",
                        c.id,
                        c.valid_from,
                        c.valid_until,
                        c.price.net,
                        c.price.gross,
                        c.unit or "",
                    )
                    for group in (fixed, energy)
                    for c in group.components
                    if c.price is not None
                )
                if profile is not None
                else ()
            )
            if not 3 <= len(components) <= 100 or len(
                {c.id for c in components}
            ) != len(components):
                raise ValueError("Invalid combined base-price components")
        except ValueError, ArithmeticError:
            components = None
            reasons.append("invalid_base_components")
    status = "supported"
    if reasons:
        if (
            any(p.status == "invalid" for p in previews)
            or "invalid_base_components" in reasons
        ):
            status = "invalid"
        elif any(p.status == "unsupported" for p in previews) or any(
            reason in reasons
            for reason in ("role_profile_missing", "unmapped_energy_reference")
        ):
            status = "unsupported"
        else:
            status = "incomplete"
    boundaries = tuple(
        sorted(set(fixed.boundaries or ()) | set(energy.boundaries or ()))
    )
    return BasePriceSupport(status, *previews, components, boundaries, tuple(reasons))
