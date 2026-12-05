"""Bounded request parsing and JSON responses for read-only invoice actions."""

from collections.abc import Mapping
from dataclasses import asdict, dataclass, is_dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Literal, cast

from .exceptions import ActionValidationError
from .grid_invoice_input import GridInvoiceRow, GridVatEvidence, prepare_grid_invoice
from .grid_prices import GridPrices
from .history_storage import stored_record
from .hourly_import_history import CommittedImportSnapshot
from .invoice_reconciliation import (
    InvoicePeriod,
    InvoiceRoundingProfile,
    reconcile_invoice,
)


def _record(
    value: object, required: tuple[str, ...], optional: tuple[str, ...] = ()
) -> Mapping[str, object]:
    row = stored_record(value)
    if not set(required) <= row.keys() or row.keys() - {*required, *optional}:
        raise ValueError("Invalid invoice request fields")
    return row


def _text(value: object) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 1024:
        raise ValueError("An explicit bounded string is required")
    return value


def _time(value: object) -> datetime:
    at = datetime.fromisoformat(_text(value))
    if at.utcoffset() is None:
        raise ValueError("Invoice times need an explicit UTC offset")
    return at


def _period(row: Mapping[str, object]) -> InvoicePeriod:
    return InvoicePeriod(_time(row["start"]), _time(row["end"]))


def _integer(value: object, maximum: int) -> int:
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError("An integer in range is required")
    return value


def _decimal(value: object) -> Decimal:
    if not isinstance(value, str) or not 1 <= len(value) <= 96:
        raise ValueError("Amounts and percentages must be decimal strings")
    number = Decimal(value)
    exponent = number.as_tuple().exponent
    if (
        not number.is_finite()
        or abs(number) > Decimal("1e18")
        or not isinstance(exponent, int)
        or exponent < -18
    ):
        raise ValueError("Invalid invoice decimal or excessive precision")
    return number


def _items(value: object, maximum: int) -> list[object]:
    if not isinstance(value, list) or len(value) > maximum:
        raise ValueError("An invoice array exceeds its limit or is invalid")
    return value


def _invoice_row(value: object, currency: str) -> GridInvoiceRow:
    row = _record(value, ("line_id", "role", "start", "end"))
    return GridInvoiceRow(
        _text(row["line_id"]), _text(row["role"]), _period(row), currency
    )


def _vat(value: object) -> GridVatEvidence:
    row = _record(
        value,
        ("operator", "tariff_id", "component_id", "start", "end", "rate", "reference"),
    )
    return GridVatEvidence(
        _text(row["operator"]),
        _text(row["tariff_id"]),
        _text(row["component_id"]),
        _period(row),
        _decimal(row["rate"]),
        _text(row["reference"]),
    )


@dataclass(frozen=True, slots=True)
class _Request:
    period: InvoicePeriod
    source: str
    epoch: int
    currency: str
    rows: tuple[GridInvoiceRow, ...]
    vat: tuple[GridVatEvidence, ...]
    profile: InvoiceRoundingProfile
    gross: Decimal | None


def _request(value: object) -> _Request:
    row = _record(
        value,
        (
            "start",
            "end",
            "source",
            "meter_epoch",
            "currency",
            "rows",
            "vat_evidence",
            "profile",
        ),
        ("invoice_gross",),
    )
    profile = _record(row["profile"], ("rounding", "vat_basis", "decimal_places"))
    currency = _text(row["currency"])
    period = _period(row)
    if period.end - period.start > timedelta(days=366):
        raise ValueError("Invoice periods are limited to 366 elapsed days")
    return _Request(
        period,
        _text(row["source"]),
        _integer(row["meter_epoch"], 2**31 - 1),
        currency,
        tuple(_invoice_row(v, currency) for v in _items(row["rows"], 32)),
        tuple(_vat(v) for v in _items(row["vat_evidence"], 128)),
        InvoiceRoundingProfile(
            cast(Literal["half_up", "half_even"], _text(profile["rounding"])),
            cast(Literal["line", "rate"], _text(profile["vat_basis"])),
            _integer(profile["decimal_places"], 6),
        ),
        _decimal(row["invoice_gross"]) if "invoice_gross" in row else None,
    )


def _json(value: object) -> Any:
    """Return detached JSON primitives, preserving decimals and aware instants."""
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime):
        return value.isoformat()
    if is_dataclass(value) and not isinstance(value, type):
        return _json(asdict(value))
    if isinstance(value, Mapping):
        return {key: _json(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_json(item) for item in value]
    if value is None or isinstance(value, (str, bool, int)):
        return value
    raise ValueError("Unsupported invoice response value")


def _scopes(snapshot: CommittedImportSnapshot | None) -> list[dict[str, Any]]:
    scopes = (
        {(snapshot.binding.source, snapshot.epoch)}
        | {(r.block.source, r.block.meter_epoch) for r in snapshot.blocks}
        if snapshot is not None
        else set()
    )
    return [
        {"source": source, "meter_epoch": epoch} for source, epoch in sorted(scopes)
    ]


def invoice_action_response(
    request: object,
    *,
    snapshot: CommittedImportSnapshot | None,
    prices: GridPrices,
    as_of: datetime,
    collection_paused: bool,
) -> dict[str, Any]:
    """Use only captured snapshots; never refresh, flush, fetch or book anything."""
    metadata: dict[str, Any] = {
        "schema_version": 1,
        "comparison_scope": "declared_rows",
        "as_of": as_of.isoformat(),
        "measurement_revision": snapshot.revision if snapshot else None,
        "measurement_status": "paused"
        if collection_paused
        else "available"
        if snapshot is not None
        else "missing",
        "sources": _scopes(snapshot),
        "grid_prices": prices.as_dict(),
    }
    if request is None:
        return {**metadata, "status": "sources", "complete": False}
    try:
        parsed = _request(request)
        scope = {"source": parsed.source, "meter_epoch": parsed.epoch}
        if snapshot is not None and scope not in metadata["sources"]:
            raise ActionValidationError(
                "Select one of the saved import source/epoch pairs",
                translation_key="invoice_source_invalid",
            )
        prepared = prepare_grid_invoice(
            parsed.period,
            parsed.rows,
            scope=(parsed.source, parsed.epoch),
            snapshot=snapshot,
            prices=prices,
            vat_evidence=parsed.vat,
            as_of=as_of,
        )
        comparison = reconcile_invoice(
            parsed.period,
            prepared.invoice_lines,
            parsed.profile,
            currency=parsed.currency,
            invoice_gross=parsed.gross,
        )
    except ActionValidationError:
        raise
    except (ValueError, ArithmeticError) as error:
        raise ActionValidationError(
            "Invalid invoice request; check periods, rows, VAT and rounding profile",
            translation_key="invoice_request_invalid",
        ) from error
    return {
        **metadata,
        "status": "complete" if comparison.complete else "incomplete",
        "complete": comparison.complete,
        "prepared": _json(prepared),
        "comparison": _json(comparison),
    }
