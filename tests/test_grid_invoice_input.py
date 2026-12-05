"""Read-only preparation from committed hours, selected rates and declared VAT."""

from copy import deepcopy
from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D, localcontext
import json

import pytest

from custom_components.electricity_pro.grid_invoice_input import (
    GridInvoiceRow,
    GridVatEvidence,
    prepare_grid_invoice,
)
from custom_components.electricity_pro.grid_prices import GridPeriod, GridPrices
from custom_components.electricity_pro.hourly_import import HourlyImportBlock
from custom_components.electricity_pro.hourly_import_history import (
    CommittedImportSnapshot,
    ImportBinding,
    ImportBlockRecord,
)
from custom_components.electricity_pro.invoice_reconciliation import (
    InvoicePeriod,
    InvoiceRoundingProfile,
    reconcile_invoice,
)
from tests.test_grid_prices import annual_tariff, local, tariff, ZONE

START = local(1).astimezone(UTC)
PERIOD = InvoicePeriod(START, START + timedelta(hours=2))
SCOPE = ("sensor.import", 0)
BINDING = ImportBinding("sensor.import", "sensor.import", None, 1)


def hour(
    at=START,
    amount="1",
    *,
    scope=SCOPE,
    interpolated=False,
    provenance="source_attribute",
):
    at = at.astimezone(UTC)
    return ImportBlockRecord(
        HourlyImportBlock(
            scope[0],
            scope[1],
            at,
            at + timedelta(hours=1),
            D(amount),
            interpolated,
            False,
        ),
        provenance,
    )


def evidence(source, rate="25", period=None):
    period = period or InvoicePeriod(
        source.boundary(source.valid_from), source.boundary(source.valid_until)
    )
    return tuple(
        GridVatEvidence(
            source.operator,
            source.tariff_id,
            c.id,
            period,
            D(rate),
            "explicit-fixture-declaration",
        )
        for c in source.components
    )


DEFAULT_HOURS = (hour(), hour(START + timedelta(hours=1)))


def prepare(
    *,
    hours=DEFAULT_HOURS,
    rows=None,
    prices=None,
    vat=None,
    period=PERIOD,
    as_of=None,
    scope=SCOPE,
    revision=7,
):
    prices = prices or GridPrices(str(ZONE)).change(period.start, annual_tariff(), None)
    vat = (
        tuple(e for p in prices.periods if p.terms for e in evidence(p.terms))
        if vat is None
        else vat
    )
    rows = (GridInvoiceRow("transfer", "transfer", period),) if rows is None else rows
    snapshot = (
        CommittedImportSnapshot(BINDING, 0, revision, tuple(hours))
        if hours is not None
        else None
    )
    return prepare_grid_invoice(
        period,
        rows,
        scope=scope,
        snapshot=snapshot,
        prices=prices,
        vat_evidence=vat,
        as_of=as_of or period.end,
    )


def reasons(result, index=0):
    return {i.reason for i in result.rows[index].issues}


def test_constant_net_prices_feed_the_invoice_helper_without_gross_conversion():
    rows = tuple(
        GridInvoiceRow(role, role, PERIOD) for role in ("transfer", "tax", "fixed")
    )
    result = prepare(
        hours=(hour(amount="10"), hour(START + timedelta(hours=1), "20")), rows=rows
    )
    assert result.complete
    assert [r.line.net_amount for r in result.rows[:2]] == [D("5.520"), D("10.80")]
    assert result.rows[2].line.net_amount.quantize(D(".000000000001")) == (
        D(1968) / 365 / 12
    ).quantize(D(".000000000001"))
    assert all(r.line.vat_rate == 25 and r.issues == () for r in result.rows)
    assert result.measurement_revision == 7 and result.price_revision == 1
    comparison = reconcile_invoice(
        PERIOD, result.invoice_lines, InvoiceRoundingProfile("half_up", "rate")
    )
    assert comparison.complete and comparison.gross == D("20.96")
    assert result.rows[2].measurement is None


def test_expected_unsupported_demand_line_prevents_a_false_complete_invoice():
    rows = [
        GridInvoiceRow("transfer", "transfer", PERIOD),
        GridInvoiceRow("demand", "demand", PERIOD),
    ]
    result = prepare(rows=rows)
    assert not result.complete
    assert result.rows[0].line.net_amount == D(".368")
    assert reasons(result, 1) == {"unsupported_role"}
    comparison = reconcile_invoice(
        PERIOD, result.invoice_lines, InvoiceRoundingProfile("half_up", "line")
    )
    assert comparison.missing_lines == ("demand",) and comparison.gross is None


def test_missing_hour_is_not_zero_and_does_not_invalidate_known_fixed_fees():
    rows = [
        GridInvoiceRow("transfer", "transfer", PERIOD),
        GridInvoiceRow("fixed", "fixed", PERIOD),
    ]
    result = prepare(hours=(hour(amount="3"),), rows=rows)
    assert result.rows[0].line.net_amount is None
    assert result.rows[0].measurement.known_hours == 1
    assert result.rows[0].measurement.expected_hours == 2
    assert result.rows[0].measurement.observed_kwh == 3
    gap = next(i for i in result.rows[0].issues if i.reason == "measurement_gap")
    assert gap.period == InvoicePeriod(START + timedelta(hours=1), PERIOD.end)
    assert result.rows[1].line.net_amount > 0 and result.rows[1].issues == ()
    assert not result.complete


@pytest.mark.parametrize("hours", [(), None])
def test_no_measurement_snapshot_withholds_variable_rows_but_keeps_fixed_net(hours):
    result = prepare(
        hours=hours,
        rows=[
            GridInvoiceRow("fixed", "fixed", PERIOD),
            GridInvoiceRow("tax", "tax", PERIOD),
        ],
    )
    assert result.rows[0].line.net_amount is not None
    assert result.rows[1].line.net_amount is None
    assert result.rows[1].measurement.observed_kwh == 0
    assert "measurement_gap" in reasons(result, 1)


def test_known_zero_and_interpolated_receipt_time_quality_remain_distinct():
    rows = (
        hour(amount="0", interpolated=True, provenance="ha_receipt"),
        hour(START + timedelta(hours=1), "0"),
    )
    result = prepare(hours=rows)
    assert result.complete and result.rows[0].line.net_amount == 0
    quality = result.rows[0].measurement
    assert quality.known_hours == quality.priced_hours == 2
    assert quality.observed_kwh == 0
    assert quality.interpolated_hours == quality.receipt_time_hours == 1


def test_duplicates_are_idempotent_but_conflicting_hours_stay_missing():
    first, second = hour(), hour(START + timedelta(hours=1))
    assert (
        prepare(hours=(first, first, second)).rows
        == prepare(hours=(first, second)).rows
    )
    conflicted = prepare(
        hours=(
            first,
            replace(first, block=replace(first.block, imported_kwh=D(9))),
            first,
            second,
        )
    )
    assert conflicted.rows[0].line.net_amount is None
    assert conflicted.rows[0].measurement.known_hours == 1
    assert conflicted.rows[0].measurement.observed_kwh == 1
    assert "measurement_conflict" in reasons(conflicted)


@pytest.mark.parametrize("other", [("sensor.other", 0), ("sensor.import", 1)])
def test_source_and_epoch_changes_are_not_automatically_combined(other):
    result = prepare(
        hours=(hour(), hour(START + timedelta(hours=1), "100", scope=other))
    )
    assert result.rows[0].line.net_amount is None
    assert result.rows[0].measurement.known_hours == 1
    assert result.rows[0].measurement.observed_kwh == 1


def test_price_change_at_an_hour_boundary_uses_each_exact_net_rate():
    source = annual_tariff()
    changed = replace(
        source,
        components=tuple(
            replace(c, net=D(".4"), gross=D(".5")) if c.role == "transfer" else c
            for c in source.components
        ),
    )
    prices = (
        GridPrices(str(ZONE))
        .change(START, source, None)
        .change(START + timedelta(hours=1), changed, None)
    )
    result = prepare(
        hours=(hour(amount="2"), hour(START + timedelta(hours=1), "3")), prices=prices
    )
    assert result.complete
    assert result.rows[0].line.net_amount == D("1.568")
    assert result.rows[0].measurement.priced_hours == 2


@pytest.mark.parametrize("changed_rate", [True, False])
def test_mid_hour_change_is_not_time_prorated_unless_the_net_rate_is_unchanged(
    changed_rate,
):
    source = annual_tariff()
    changed = replace(
        source,
        product="new-product",
        components=tuple(
            replace(c, net=D(".4"), gross=D(".5"))
            if c.role == "transfer" and changed_rate
            else c
            for c in source.components
        ),
    )
    prices = (
        GridPrices(str(ZONE))
        .change(START, source, None)
        .change(START + timedelta(minutes=30), changed, None)
    )
    result = prepare(prices=prices)
    if changed_rate:
        assert result.rows[0].line.net_amount is None
        assert result.rows[0].measurement.known_hours == 2
        assert result.rows[0].measurement.priced_hours == 1
        assert "price_change_within_hour" in reasons(result)
    else:
        assert result.complete and result.rows[0].line.net_amount == D(".368")


@pytest.mark.parametrize("role", ["transfer", "fixed"])
def test_price_expiry_and_manual_periods_never_supply_fallback_net(role):
    start = local(1, 23).astimezone(UTC)
    period = InvoicePeriod(start, start + timedelta(hours=2))
    source = replace(annual_tariff(), valid_until=local(2).date())
    prices = GridPrices(str(ZONE)).change(start, source, D(9999))
    result = prepare(
        period=period,
        rows=[GridInvoiceRow(role, role, period)],
        hours=(hour(start), hour(start + timedelta(hours=1))),
        prices=prices,
    )
    assert result.rows[0].line.net_amount is None
    if role == "transfer":
        assert result.rows[0].measurement.priced_hours == 1
    else:
        assert result.rows[0].measurement is None
    assert "price_gap" in reasons(result)
    manual = prepare(
        prices=GridPrices(str(ZONE)), rows=[GridInvoiceRow(role, role, PERIOD)]
    )
    assert manual.rows[0].line.net_amount is None
    assert reasons(manual) == {"manual_net_missing"}


@pytest.mark.parametrize(
    "fault",
    [
        "missing",
        "operator",
        "tariff",
        "component",
        "expired",
        "conflict",
        "price_mismatch",
    ],
)
def test_vat_needs_matching_explicit_evidence_not_a_country_or_gross_ratio(fault):
    source = annual_tariff()
    declarations = evidence(source)
    if fault == "missing":
        declarations = ()
    if fault == "operator":
        declarations = tuple(replace(e, operator="other") for e in declarations)
    if fault == "tariff":
        declarations = tuple(replace(e, tariff_id="other") for e in declarations)
    if fault == "component":
        declarations = tuple(replace(e, component_id="other") for e in declarations)
    if fault == "expired":
        declarations = tuple(
            replace(e, period=InvoicePeriod(START - timedelta(hours=1), START))
            for e in declarations
        )
    if fault == "conflict":
        declarations += tuple(replace(e, rate=D(20)) for e in declarations)
    if fault == "price_mismatch":
        declarations = tuple(replace(e, rate=D(20)) for e in declarations)
    result = prepare(vat=declarations)
    assert not result.complete
    assert result.rows[0].line.net_amount == D(".368")
    assert result.rows[0].line.vat_rate is None
    expected = (
        "vat_conflict"
        if fault == "conflict"
        else "vat_price_mismatch"
        if fault == "price_mismatch"
        else "vat_missing"
    )
    assert expected in reasons(result)


def test_vat_validity_gap_withholds_gross_even_for_zero_consumption():
    source = annual_tariff()
    declarations = evidence(
        source, period=InvoicePeriod(START, START + timedelta(hours=1))
    )
    result = prepare(
        hours=(hour(amount="0"), hour(START + timedelta(hours=1), "0")),
        vat=declarations,
    )
    assert result.rows[0].line.net_amount == 0 and result.rows[0].line.vat_rate is None
    assert "vat_missing" in reasons(result)


def test_vat_changes_require_explicit_nonoverlapping_invoice_rows():
    source = annual_tariff()
    changed = replace(
        source,
        components=tuple(
            replace(c, gross=c.net * D("1.12")) for c in source.components
        ),
    )
    middle = START + timedelta(hours=1)
    prices = (
        GridPrices(str(ZONE)).change(START, source, None).change(middle, changed, None)
    )
    declarations = evidence(source, period=InvoicePeriod(START, middle)) + evidence(
        changed, "12", InvoicePeriod(middle, PERIOD.end)
    )
    result = prepare(prices=prices, vat=declarations)
    assert result.rows[0].line.net_amount == D(".368")
    assert result.rows[0].line.vat_rate is None and "vat_changed_in_row" in reasons(
        result
    )
    split = prepare(
        prices=prices,
        vat=declarations,
        rows=[
            GridInvoiceRow("before", "transfer", InvoicePeriod(START, middle)),
            GridInvoiceRow("after", "transfer", InvoicePeriod(middle, PERIOD.end)),
        ],
    )
    assert split.complete and [r.line.vat_rate for r in split.rows] == [25, 12]
    assert split.rows[0].line.net_amount == split.rows[1].line.net_amount == D(".184")


def test_zero_source_prices_still_require_vat_but_can_use_an_explicit_zero_rate():
    source = replace(
        annual_tariff(),
        components=tuple(
            replace(c, net=D(0), gross=D(0)) for c in annual_tariff().components
        ),
    )
    prices = GridPrices(str(ZONE)).change(START, source, None)
    unknown = prepare(prices=prices, vat=())
    assert (
        unknown.rows[0].line.net_amount == 0 and unknown.rows[0].line.vat_rate is None
    )
    known = prepare(prices=prices, vat=evidence(source, "0"))
    assert (
        known.complete
        and known.rows[0].line.vat_rate == known.rows[0].line.net_amount == 0
    )


def test_old_fixed_basis_and_new_cutover_survive_json_restoration():
    period = InvoicePeriod(START, START + timedelta(days=1))
    source = annual_tariff("3650")
    old = GridPrices(str(ZONE), 1, (GridPeriod(START, source, None),))
    changed = old.change(START + timedelta(hours=12), source, None)
    changed = GridPrices.from_dict(json.loads(json.dumps(changed.as_dict())), str(ZONE))
    result = prepare(
        period=period,
        rows=[GridInvoiceRow("fixed", "fixed", period)],
        hours=None,
        prices=changed,
    )
    expected = D(2920) / 12 / 31 / 2 + D(4)
    assert result.rows[0].line.net_amount.quantize(
        D(".000000000001")
    ) == expected.quantize(D(".000000000001"))
    assert changed.periods[0].fixed_accrual_version == 1
    assert changed.periods[1].fixed_accrual_version == 2


@pytest.mark.parametrize("day,month,hours", [(29, 3, 23), (25, 10, 25)])
def test_dst_days_count_elapsed_hours_but_accrue_one_fixed_calendar_day(
    day, month, hours
):
    period = InvoicePeriod(local(day, month=month), local(day + 1, month=month))
    rows = [
        GridInvoiceRow("fixed", "fixed", period),
        GridInvoiceRow("transfer", "transfer", period),
    ]
    prices = GridPrices(str(ZONE)).change(period.start, annual_tariff("3650"), None)
    records = tuple(hour(period.start + timedelta(hours=i)) for i in range(hours))
    result = prepare(period=period, rows=rows, prices=prices, hours=records)
    assert result.complete and result.rows[0].line.net_amount == 8
    assert (
        result.rows[1].measurement.expected_hours
        == result.rows[1].measurement.known_hours
        == hours
    )
    assert result.rows[1].line.net_amount == D(hours) * D(".184")


def test_partial_hour_boundaries_cannot_split_a_measured_hour_by_time():
    period = InvoicePeriod(START + timedelta(minutes=30), PERIOD.end)
    result = prepare(period=period)
    assert result.rows[0].line.net_amount is None
    assert result.rows[0].measurement.expected_hours == D("1.5")
    assert result.rows[0].measurement.known_hours == 1
    assert "measurement_gap" in reasons(result)


def test_open_period_withholds_future_fixed_fees_and_consumption():
    result = prepare(
        as_of=START + timedelta(hours=1),
        hours=(hour(),),
        rows=[
            GridInvoiceRow("fixed", "fixed", PERIOD),
            GridInvoiceRow("transfer", "transfer", PERIOD),
        ],
    )
    assert all(
        r.line.net_amount is None and "open_period" in reasons(result, i)
        for i, r in enumerate(result.rows)
    )
    assert result.rows[1].measurement.known_hours == 1
    future = prepare(as_of=START - timedelta(hours=1), hours=None)
    assert future.rows[0].line.net_amount is None and "open_period" in reasons(future)


def test_retention_or_initial_collection_gap_does_not_become_a_complete_quarter():
    period = InvoicePeriod(local(1, month=9), START + timedelta(hours=2))
    result = prepare(period=period)
    assert result.rows[0].line.net_amount is None
    assert result.rows[0].measurement.known_hours == 2
    assert result.rows[0].measurement.expected_hours > 2160
    assert "measurement_gap" in reasons(result)


def test_fixed_monthly_and_annual_components_use_each_original_unit():
    source = annual_tariff("3650")
    extra = next(c for c in tariff("62").components if c.role == "fixed")
    source = replace(
        source, components=(*source.components, replace(extra, id="monthly-extra"))
    )
    period = InvoicePeriod(START, START + timedelta(days=1))
    prices = GridPrices(str(ZONE)).change(START, source, None)
    result = prepare(
        period=period,
        rows=[GridInvoiceRow("fixed", "fixed", period)],
        prices=prices,
        hours=None,
    )
    assert result.complete and result.rows[0].line.net_amount == D("9.6")


@pytest.mark.parametrize(
    "year,previous_days,days", [(2027, 365, 365), (2028, 365, 366), (2029, 366, 365)]
)
def test_fixed_net_follows_year_and_month_boundaries_without_daily_rounding(
    year, previous_days, days
):
    period = InvoicePeriod(local(31, year=year - 1), local(2, month=1, year=year))
    source = annual_tariff("3650", year=year - 1, end_year=year + 1)
    prices = GridPrices(str(ZONE)).change(period.start, source, None)
    result = prepare(
        period=period,
        rows=[GridInvoiceRow("fixed", "fixed", period)],
        prices=prices,
        hours=None,
    )
    expected = D(2920) / previous_days + D(2920) / days
    assert result.complete
    assert result.rows[0].line.net_amount.quantize(
        D(".000000000001")
    ) == expected.quantize(D(".000000000001"))


def test_fixed_price_change_midday_preserves_both_net_periods_after_restore():
    period = InvoicePeriod(START, START + timedelta(days=1))
    prices = (
        GridPrices(str(ZONE))
        .change(START, annual_tariff("3650"), None)
        .change(START + timedelta(hours=12), annual_tariff("7300"), None)
    )
    restored = GridPrices.from_dict(json.loads(json.dumps(prices.as_dict())), str(ZONE))
    result = prepare(
        period=period,
        rows=[GridInvoiceRow("fixed", "fixed", period)],
        prices=restored,
        hours=None,
    )
    assert result.complete and result.rows[0].line.net_amount == 12
    assert restored == prices


def test_return_to_manual_keeps_previous_net_row_but_withholds_manual_row():
    middle = START + timedelta(hours=1)
    prices = (
        GridPrices(str(ZONE))
        .change(START, annual_tariff(), None)
        .change(middle, None, D("999"))
    )
    result = prepare(
        prices=prices,
        rows=[
            GridInvoiceRow("imported", "transfer", InvoicePeriod(START, middle)),
            GridInvoiceRow("manual", "transfer", InvoicePeriod(middle, PERIOD.end)),
        ],
    )
    assert result.rows[0].line.net_amount == D(".184")
    assert result.rows[0].line.vat_rate == 25
    assert result.rows[1].line.net_amount is None
    assert reasons(result, 1) == {"manual_net_missing"}


def test_preparation_preserves_the_callers_decimal_context_and_source_values():
    prices = GridPrices(str(ZONE)).change(START, annual_tariff(), None)
    expected = prepare(prices=prices)
    with localcontext() as context:
        context.prec = 6
        actual = prepare(prices=prices)
        assert context.prec == 6
    assert actual == expected


def test_snapshot_prices_evidence_and_existing_invoice_inputs_are_not_mutated():
    prices = GridPrices(str(ZONE)).change(START, annual_tariff(), None)
    records = (
        hour(interpolated=True, provenance="ha_receipt"),
        hour(START + timedelta(hours=1)),
    )
    declarations = evidence(annual_tariff())
    rows = [GridInvoiceRow("transfer", "transfer", PERIOD)]
    before = deepcopy((prices.as_dict(), records, declarations, rows))
    first = prepare(hours=records, prices=prices, vat=declarations, rows=rows)
    second = prepare(hours=records, prices=prices, vat=declarations, rows=rows)
    assert first == second
    assert (prices.as_dict(), records, declarations, rows) == before
    rows.clear()
    assert len(first.rows) == 1
    with pytest.raises(FrozenInstanceError):
        first.rows[0].line.net_amount = D(0)


@pytest.mark.parametrize(
    "fault",
    [
        "duplicate",
        "overlap",
        "outside",
        "mixed_currency",
        "empty",
        "bad_scope",
        "naive",
        "uncommitted",
        "future_hour",
    ],
)
def test_invalid_or_uncommitted_input_is_rejected_without_fallback(fault):
    kwargs = {}
    if fault == "duplicate":
        kwargs["rows"] = [GridInvoiceRow("a", "transfer", PERIOD)] * 2
    if fault == "overlap":
        kwargs["rows"] = [
            GridInvoiceRow("a", "transfer", PERIOD),
            GridInvoiceRow("b", "transfer", PERIOD),
        ]
    if fault == "outside":
        kwargs["rows"] = [
            GridInvoiceRow(
                "a", "transfer", InvoicePeriod(START - timedelta(hours=1), PERIOD.end)
            )
        ]
    if fault == "mixed_currency":
        kwargs["rows"] = [
            GridInvoiceRow("a", "transfer", PERIOD),
            GridInvoiceRow("b", "fixed", PERIOD, "EUR"),
        ]
    if fault == "empty":
        kwargs["rows"] = []
    if fault == "bad_scope":
        kwargs["scope"] = ("sensor.import", True)
    if fault == "naive":
        kwargs["as_of"] = datetime(2026, 12, 1)
    if fault == "uncommitted":
        kwargs["revision"] = 0
    if fault == "future_hour":
        kwargs["hours"] = (hour(PERIOD.end),)
    with pytest.raises(ValueError):
        prepare(**kwargs)


@pytest.mark.parametrize(
    "fault", ["id", "role", "vat_source", "vat_rate", "vat_unknown"]
)
def test_invalid_row_and_vat_declarations_are_rejected(fault):
    with pytest.raises(ValueError):
        if fault == "id":
            GridInvoiceRow("", "transfer", PERIOD)
        if fault == "role":
            GridInvoiceRow("a", "", PERIOD)
        if fault == "vat_source":
            replace(evidence(annual_tariff())[0], reference="")
        if fault == "vat_rate":
            replace(evidence(annual_tariff())[0], rate=D(101))
        if fault == "vat_unknown":
            replace(evidence(annual_tariff())[0], rate=None)


def test_foreign_currency_prices_are_not_converted_to_invoice_units():
    result = prepare(rows=[GridInvoiceRow("transfer", "transfer", PERIOD, "EUR")])
    assert result.rows[0].line.net_amount is None
    assert "currency_mismatch" in reasons(result)
