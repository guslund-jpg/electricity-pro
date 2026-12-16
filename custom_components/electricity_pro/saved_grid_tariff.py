"""Read confirmed development selections and show their unchanged price summary."""

from datetime import datetime
from typing import Any
from homeassistant.util import dt as dt_util

from .saved_grid_prices import ImportedTerms, SAVED_GRID_OPERATORS
from .grid_prices import GridPriceError

INITIAL_GRID_TARIFF = "initial_grid_tariff"


def initial_terms(values: dict[str, Any]) -> ImportedTerms | None:
    value = values.get(INITIAL_GRID_TARIFF)
    return ImportedTerms.from_dict(value["terms"]) if value is not None else None


def validate_selection(terms: ImportedTerms, at: datetime, timezone: str) -> None:
    if terms.timezone != timezone:
        raise GridPriceError("activation_invalid")
    if terms.fetched_at > at or not terms.boundary(
        terms.valid_from
    ) <= at < terms.boundary(terms.valid_until):
        raise GridPriceError("expired")


def summary_values(terms: ImportedTerms) -> dict[str, str]:
    amounts = terms.gross_amounts()
    values = {
        "operator": SAVED_GRID_OPERATORS[terms.operator],
        "tariff": f"{terms.name} ({terms.product})",
        "fixed": f"{amounts['fixed']:.2f} SEK",
        "transfer": f"{amounts['transfer']} SEK/kWh",
        "tax": f"{amounts['tax']} SEK/kWh",
        "validity": f"{terms.valid_from}–{terms.valid_until} ({terms.timezone})",
    }
    annual = [
        c.gross for c in terms.components if c.role == "fixed" and c.unit == "P1Y"
    ]
    monthly = [
        c.gross for c in terms.components if c.role == "fixed" and c.unit == "P1M"
    ]
    if annual:
        values["annual_fixed"] = f"{sum(annual)} SEK"
        if monthly:
            values["monthly_component"] = f"{sum(monthly)} SEK"
    status = (
        "active"
        if terms.boundary(terms.valid_from)
        <= dt_util.utcnow()
        < terms.boundary(terms.valid_until)
        else "expired"
    )
    values["tariff_status"] = status
    return values
