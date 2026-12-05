"""Pure invoice comparison from declared net lines; never booking or HA I/O."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, ROUND_HALF_EVEN, ROUND_HALF_UP, localcontext
import re
from typing import Literal


def _decimal(value: Decimal | None) -> None:
    if value is not None and (not isinstance(value, Decimal) or not value.is_finite()):
        raise ValueError("An exact finite Decimal or missing value is required")


def _currency(value: str) -> None:
    if not isinstance(value, str) or re.fullmatch(r"[A-Z]{3}", value) is None:
        raise ValueError("An explicit three-letter currency is required")


def _utc(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError("Invoice boundaries require aware timestamps")
    return value.astimezone(UTC)


@dataclass(frozen=True, slots=True)
class InvoicePeriod:
    """An inclusive start and exclusive end supplied in the billing timezone."""

    start: datetime
    end: datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "start", _utc(self.start))
        object.__setattr__(self, "end", _utc(self.end))
        if self.start >= self.end:
            raise ValueError("An invoice period must have positive duration")


@dataclass(frozen=True, slots=True)
class InvoiceLine:
    """One actual billing row, aggregated exactly before this helper rounds it.

    Missing net or VAT stays unknown. The caller must declare every expected
    row and use missing net for incomplete measurement/price coverage.
    """

    line_id: str
    period: InvoicePeriod
    net_amount: Decimal | None
    vat_rate: Decimal | None
    currency: str = "SEK"

    def __post_init__(self) -> None:
        if (
            not isinstance(self.line_id, str)
            or not self.line_id.strip()
            or not isinstance(self.period, InvoicePeriod)
        ):
            raise ValueError("An identified invoice line and period are required")
        _decimal(self.net_amount)
        _decimal(self.vat_rate)
        _currency(self.currency)
        if self.vat_rate is not None and not 0 <= self.vat_rate <= 100:
            raise ValueError("VAT must be between zero and 100 percent")


@dataclass(frozen=True, slots=True)
class InvoiceRoundingProfile:
    """Explicit candidate policy, not certification of an operator's rules."""

    rounding: Literal["half_up", "half_even"]
    vat_basis: Literal["line", "rate"]
    decimal_places: int = 2

    def __post_init__(self) -> None:
        if (
            self.rounding not in ("half_up", "half_even")
            or self.vat_basis not in ("line", "rate")
            or type(self.decimal_places) is not int
            or not 0 <= self.decimal_places <= 6
        ):
            raise ValueError("Unsupported invoice rounding profile")

    def round(self, value: Decimal) -> Decimal:
        quantum = Decimal((0, (1,), -self.decimal_places))
        mode = ROUND_HALF_UP if self.rounding == "half_up" else ROUND_HALF_EVEN
        rounded = value.quantize(quantum, rounding=mode)
        return rounded if rounded else rounded.copy_abs()


@dataclass(frozen=True, slots=True)
class RoundedInvoiceLine:
    source: InvoiceLine
    net: Decimal | None


@dataclass(frozen=True, slots=True)
class InvoiceVatGroup:
    rate: Decimal
    net: Decimal
    vat: Decimal


@dataclass(frozen=True, slots=True)
class InvoiceComparison:
    period: InvoicePeriod
    currency: str
    profile: InvoiceRoundingProfile
    lines: tuple[RoundedInvoiceLine, ...]
    vat_groups: tuple[InvoiceVatGroup, ...]
    missing_lines: tuple[str, ...]
    net: Decimal | None
    vat: Decimal | None
    gross: Decimal | None
    vat_rounding_difference: Decimal | None
    invoice_gross: Decimal | None
    difference: Decimal | None

    @property
    def complete(self) -> bool:
        """Known values for the declared rows, not independent meter coverage."""
        return not self.missing_lines


def _vat_groups(
    rows: Sequence[tuple[Decimal, Decimal]], profile: InvoiceRoundingProfile
) -> tuple[InvoiceVatGroup, ...]:
    groups: dict[Decimal, list[Decimal]] = {}
    for rate, net in rows:
        groups.setdefault(rate, []).append(net)
    result = []
    for rate, amounts in sorted(groups.items()):
        net = sum(amounts, Decimal(0))
        vat = (
            profile.round(net * rate / 100)
            if profile.vat_basis == "rate"
            else sum((profile.round(n * rate / 100) for n in amounts), Decimal(0))
        )
        result.append(InvoiceVatGroup(rate, net, vat))
    return tuple(result)


def reconcile_invoice(
    period: InvoicePeriod,
    lines: Sequence[InvoiceLine],
    profile: InvoiceRoundingProfile,
    *,
    currency: str = "SEK",
    invoice_gross: Decimal | None = None,
) -> InvoiceComparison:
    """Compare supplied service-cost lines; no tariff reconstruction or writes.

    Rows may overlap (for example fixed fees and tax); their IDs must be unique
    and their intervals contained in the invoice. Do not pass previously rounded
    sensor/month totals or payment credits as exact service-cost inputs.
    Difference is calculated gross minus supplied invoice gross. The separate
    VAT-rounding difference is chosen VAT minus the row-wise VAT reference.
    """
    if not isinstance(period, InvoicePeriod) or not isinstance(
        profile, InvoiceRoundingProfile
    ):
        raise ValueError("An invoice period and explicit profile are required")
    _currency(currency)
    _decimal(invoice_gross)
    snapshot = tuple(lines)
    if not snapshot or len({line.line_id for line in snapshot}) != len(snapshot):
        raise ValueError("Nonempty invoice lines with unique IDs are required")
    if any(
        line.currency != currency
        or not period.start <= line.period.start < line.period.end <= period.end
        for line in snapshot
    ):
        raise ValueError("Line currencies and periods must match the invoice")
    values = [line.net_amount for line in snapshot if line.net_amount is not None]
    rate_digits = max(
        (
            len(line.vat_rate.as_tuple().digits)
            for line in snapshot
            if line.vat_rate is not None
        ),
        default=1,
    )
    integers = max(
        (v.adjusted() + 1 for v in (*values, invoice_gross) if v is not None), default=1
    )
    with localcontext() as context:
        # Candidate rounding is explicit; ambient context must not change zeros.
        context.rounding = ROUND_HALF_EVEN
        context.prec = max(
            context.prec,
            integers
            + profile.decimal_places
            + rate_digits
            + len(str(len(snapshot)))
            + 4,
        )
        if invoice_gross is not None and profile.round(invoice_gross) != invoice_gross:
            raise ValueError("Invoice gross exceeds the profile's monetary precision")
        rounded = tuple(
            RoundedInvoiceLine(
                line,
                profile.round(line.net_amount) if line.net_amount is not None else None,
            )
            for line in snapshot
        )
        missing = tuple(
            row.source.line_id
            for row in rounded
            if row.net is None or row.source.vat_rate is None
        )
        known = [
            (row.source.vat_rate, row.net)
            for row in rounded
            if row.net is not None and row.source.vat_rate is not None
        ]
        groups = () if missing else _vat_groups(known, profile)
        net = (
            sum((row.net for row in rounded if row.net is not None), Decimal(0))
            if len(values) == len(snapshot)
            else None
        )
        vat = None if missing else sum((g.vat for g in groups), Decimal(0))
        gross = net + vat if net is not None and vat is not None else None
        vat_difference = (
            vat - sum((profile.round(n * r / 100) for r, n in known), Decimal(0))
            if vat is not None
            else None
        )
        difference = (
            gross - invoice_gross
            if gross is not None and invoice_gross is not None
            else None
        )
    return InvoiceComparison(
        period,
        currency,
        profile,
        rounded,
        groups,
        missing,
        net,
        vat,
        gross,
        vat_difference,
        invoice_gross,
        difference,
    )
