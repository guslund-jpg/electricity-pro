"""Prepare net invoice rows from committed hours and active prices, without I/O."""

from calendar import isleap, monthrange
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_EVEN, localcontext
from itertools import pairwise
from zoneinfo import ZoneInfo

from .eltariff_prices import ImportedComponent
from .grid_prices import GridPeriod, GridPrices
from .hourly_import_history import CommittedImportSnapshot, ImportBlockRecord
from .invoice_reconciliation import InvoiceLine, InvoicePeriod

BASE_ROLES = ("fixed", "transfer", "tax")


@dataclass(frozen=True, slots=True)
class GridInvoiceRow:
    line_id: str
    role: str
    period: InvoicePeriod
    currency: str = "SEK"

    def __post_init__(self) -> None:
        InvoiceLine(self.line_id, self.period, None, None, self.currency)
        if not isinstance(self.role, str) or not self.role.strip():
            raise ValueError("An explicit invoice charge role is required")


@dataclass(frozen=True, slots=True)
class GridVatEvidence:
    operator: str
    tariff_id: str
    component_id: str
    period: InvoicePeriod
    rate: Decimal
    reference: str

    def __post_init__(self) -> None:
        if (
            any(
                not isinstance(v, str) or not v.strip()
                for v in (
                    self.operator,
                    self.tariff_id,
                    self.component_id,
                    self.reference,
                )
            )
            or self.rate is None
        ):
            raise ValueError("VAT evidence needs an identified source and known rate")
        InvoiceLine(self.component_id, self.period, Decimal(0), self.rate)


@dataclass(frozen=True, slots=True)
class GridInputIssue:
    reason: str
    period: InvoicePeriod
    component_id: str | None = None


@dataclass(frozen=True, slots=True)
class HourCoverage:
    expected_hours: Decimal
    known_hours: int
    priced_hours: int
    observed_kwh: Decimal
    interpolated_hours: int
    receipt_time_hours: int


@dataclass(frozen=True, slots=True)
class PreparedGridLine:
    line: InvoiceLine
    role: str
    issues: tuple[GridInputIssue, ...]
    measurement: HourCoverage | None = None


@dataclass(frozen=True, slots=True)
class GridInvoiceInput:
    period: InvoicePeriod
    scope: tuple[str, int]
    as_of: datetime
    measurement_revision: int | None
    price_revision: int
    rows: tuple[PreparedGridLine, ...]

    @property
    def invoice_lines(self) -> tuple[InvoiceLine, ...]:
        return tuple(row.line for row in self.rows)

    @property
    def complete(self) -> bool:
        """All declared rows have input, not operator certification."""
        return all(
            row.line.net_amount is not None and row.line.vat_rate is not None
            for row in self.rows
        )


@dataclass(frozen=True, slots=True)
class _PriceSlice:
    period: InvoicePeriod
    selection: GridPeriod | None
    components: tuple[ImportedComponent, ...]
    issue: str | None = None


def _seconds(delta: timedelta) -> Decimal:
    return (
        Decimal(delta.days * 86400 + delta.seconds)
        + Decimal(delta.microseconds) / 1000000
    )


def _price_slices(
    row: GridInvoiceRow,
    prices: GridPrices,
    evidence: Sequence[GridVatEvidence],
    as_of: datetime,
) -> tuple[_PriceSlice, ...]:
    start, stop = row.period.start, min(row.period.end, as_of)
    if start >= stop:
        return ()
    points = {start, stop, *prices.boundaries(start, stop)}
    points.update(
        at
        for e in evidence
        for at in (e.period.start, e.period.end)
        if start < at < stop
    )
    slices = []
    for left, right in pairwise(sorted(points)):
        period = InvoicePeriod(left, right)
        selected = prices.period_at(left)
        terms = selected.terms if selected else None
        issue = None
        if terms is None:
            issue = "manual_net_missing"
        elif (
            not terms.boundary(terms.valid_from)
            <= left
            < right
            <= terms.boundary(terms.valid_until)
        ):
            issue = "price_gap"
        components = (
            tuple(c for c in terms.components if c.role == row.role)
            if terms and not issue
            else ()
        )
        if any(c.currency != row.currency for c in components):
            issue = "currency_mismatch"
        slices.append(_PriceSlice(period, selected, components, issue))
    return tuple(slices)


def _vat_rate(
    row: GridInvoiceRow,
    slices: Sequence[_PriceSlice],
    evidence: Sequence[GridVatEvidence],
) -> tuple[Decimal | None, list[GridInputIssue]]:
    rates: set[Decimal] = set()
    issues = []
    known = bool(slices)
    for part in slices:
        if part.issue:
            known = False
            continue
        assert part.selection is not None and part.selection.terms is not None
        terms = part.selection.terms
        for component in part.components:
            candidates = {
                e.rate
                for e in evidence
                if (e.operator, e.tariff_id, e.component_id)
                == (terms.operator, terms.tariff_id, component.id)
                and e.period.start
                <= part.period.start
                < part.period.end
                <= e.period.end
            }
            reason = None
            if not candidates:
                reason = "vat_missing"
            elif len(candidates) != 1:
                reason = "vat_conflict"
            else:
                rate = next(iter(candidates))
                if component.net * (1 + rate / 100) != component.gross:
                    reason = "vat_price_mismatch"
                else:
                    rates.add(rate)
            if reason:
                known = False
                issues.append(GridInputIssue(reason, part.period, component.id))
    if len(rates) > 1:
        issues.append(GridInputIssue("vat_changed_in_row", row.period))
    return (next(iter(rates)) if known and len(rates) == 1 else None), issues


def _committed_hours(
    snapshot: CommittedImportSnapshot | None,
    scope: tuple[str, int],
    as_of: datetime,
) -> tuple[tuple[ImportBlockRecord, ...], tuple[InvoicePeriod, ...]]:
    if snapshot is None:
        return (), ()
    if type(snapshot.revision) is not int or snapshot.revision < 1:
        raise ValueError("Only acknowledged measurement snapshots are supported")
    seen: dict[datetime, ImportBlockRecord | None] = {}
    for value in snapshot.blocks:
        record = ImportBlockRecord.from_dict(value.as_dict(), as_of)
        block = record.block
        if (block.source, block.meter_epoch) != scope:
            continue
        if block.start in seen and seen[block.start] != record:
            seen[block.start] = None
        else:
            seen.setdefault(block.start, record)
    hours = tuple(r for _, r in sorted(seen.items()) if r is not None)
    conflicts = tuple(
        InvoicePeriod(at, at + timedelta(hours=1))
        for at, r in sorted(seen.items())
        if r is None
    )
    return hours, conflicts


def _daily_net(part: _PriceSlice, local: datetime) -> Decimal:
    assert part.selection is not None
    month_days = Decimal(monthrange(local.year, local.month)[1])
    if part.selection.fixed_accrual_version == 1:
        return (
            sum(
                (c.net / (12 if c.unit == "P1Y" else 1) for c in part.components),
                Decimal(0),
            )
            / month_days
        )
    amounts = {"P1Y": Decimal(0), "P1M": Decimal(0)}
    for component in part.components:
        amounts[component.unit] += component.net
    return (
        amounts["P1Y"] / (366 if isleap(local.year) else 365)
        + amounts["P1M"] / month_days
    )


def _fixed_net(slices: Sequence[_PriceSlice], zone: ZoneInfo) -> Decimal:
    amount = Decimal(0)
    for part in slices:
        if part.issue:
            continue
        at = part.period.start
        while at < part.period.end:
            local = at.astimezone(zone)
            midnight = datetime.combine(local.date(), time.min, zone).astimezone(UTC)
            tomorrow = datetime.combine(
                local.date() + timedelta(days=1), time.min, zone
            ).astimezone(UTC)
            stop = min(tomorrow, part.period.end)
            amount += (
                _daily_net(part, local)
                * _seconds(stop - at)
                / _seconds(tomorrow - midnight)
            )
            at = stop
    return amount


def _variable_net(
    row: GridInvoiceRow,
    slices: Sequence[_PriceSlice],
    hours: Sequence[ImportBlockRecord],
    conflicts: Sequence[InvoicePeriod],
) -> tuple[Decimal | None, HourCoverage, list[GridInputIssue]]:
    selected = [
        r
        for r in hours
        if row.period.start <= r.block.start < r.block.end <= row.period.end
    ]
    issues = []
    at = row.period.start
    net, priced = Decimal(0), 0
    for record in selected:
        block = record.block
        if at < block.start:
            issues.append(
                GridInputIssue("measurement_gap", InvoicePeriod(at, block.start))
            )
        at = block.end
        parts = [
            p
            for p in slices
            if p.period.start < block.end and p.period.end > block.start
        ]
        if not parts or any(p.issue for p in parts):
            continue
        rates = {sum((c.net for c in p.components), Decimal(0)) for p in parts}
        if len(rates) != 1:
            issues.append(
                GridInputIssue(
                    "price_change_within_hour", InvoicePeriod(block.start, block.end)
                )
            )
            continue
        net += block.imported_kwh * next(iter(rates))
        priced += 1
    if at < row.period.end:
        issues.append(
            GridInputIssue("measurement_gap", InvoicePeriod(at, row.period.end))
        )
    issues.extend(
        GridInputIssue("measurement_conflict", p)
        for p in conflicts
        if row.period.start <= p.start < p.end <= row.period.end
    )
    coverage = HourCoverage(
        _seconds(row.period.end - row.period.start) / 3600,
        len(selected),
        priced,
        sum((r.block.imported_kwh for r in selected), Decimal(0)),
        sum(r.block.start_interpolated or r.block.end_interpolated for r in selected),
        sum(r.timestamp_provenance == "ha_receipt" for r in selected),
    )
    return (net if not issues and priced == len(selected) else None), coverage, issues


def prepare_grid_invoice(
    period: InvoicePeriod,
    rows: Sequence[GridInvoiceRow],
    *,
    scope: tuple[str, int],
    snapshot: CommittedImportSnapshot | None,
    prices: GridPrices,
    vat_evidence: Sequence[GridVatEvidence],
    as_of: datetime,
) -> GridInvoiceInput:
    """Read frozen inputs only; no inactive-price adoption, backfill or booking."""
    if (
        not isinstance(scope, tuple)
        or len(scope) != 2
        or not isinstance(scope[0], str)
        or not scope[0].strip()
        or type(scope[1]) is not int
        or scope[1] < 0
        or as_of.utcoffset() is None
    ):
        raise ValueError(
            "A confirmed source/epoch and aware observation time are required"
        )
    as_of = as_of.astimezone(UTC)
    declared, evidence = tuple(rows), tuple(vat_evidence)
    if not declared or len({r.line_id for r in declared}) != len(declared):
        raise ValueError("Expected invoice rows must have unique IDs")
    previous: dict[str, datetime] = {}
    for row in sorted(declared, key=lambda r: r.period.start):
        if (
            not period.start <= row.period.start < row.period.end <= period.end
            or row.currency != declared[0].currency
            or row.period.start < previous.get(row.role, row.period.start)
        ):
            raise ValueError(
                "Invalid, mixed-currency or overlapping same-role invoice rows"
            )
        previous[row.role] = row.period.end
    # Validate selection semantics without changing the original checkpoint.
    prices = GridPrices.from_dict(prices.as_dict(), prices.timezone)
    zone = ZoneInfo(prices.timezone)
    hours, conflicts = _committed_hours(snapshot, scope, as_of)
    prepared = []
    with localcontext() as context:
        context.prec = max(context.prec, 50)
        context.rounding = ROUND_HALF_EVEN
        for row in declared:
            issues = []
            coverage = None
            net = rate = None
            if row.role not in BASE_ROLES:
                issues.append(GridInputIssue("unsupported_role", row.period))
            else:
                slices = _price_slices(row, prices, evidence, as_of)
                issues.extend(
                    GridInputIssue(p.issue, p.period) for p in slices if p.issue
                )
                rate, vat_issues = _vat_rate(row, slices, evidence)
                if row.role == "fixed":
                    net = _fixed_net(slices, zone)
                else:
                    net, coverage, measurement_issues = _variable_net(
                        row, slices, hours, conflicts
                    )
                    issues.extend(measurement_issues)
                if any(p.issue for p in slices):
                    net = None
                issues.extend(vat_issues)
                if row.period.end > as_of:
                    issues.append(
                        GridInputIssue(
                            "open_period",
                            InvoicePeriod(max(row.period.start, as_of), row.period.end),
                        )
                    )
                    net = None
            prepared.append(
                PreparedGridLine(
                    InvoiceLine(row.line_id, row.period, net, rate, row.currency),
                    row.role,
                    tuple(dict.fromkeys(issues)),
                    coverage,
                )
            )
    return GridInvoiceInput(
        period,
        scope,
        as_of,
        snapshot.revision if snapshot else None,
        prices.revision,
        tuple(prepared),
    )
