"""Declared invoice rows, candidate policies and read-only comparisons."""

from copy import deepcopy
from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D, ROUND_DOWN, ROUND_FLOOR, localcontext
from zoneinfo import ZoneInfo

import pytest

from custom_components.electricity_pro.invoice_reconciliation import (
    InvoiceLine,
    InvoicePeriod,
    InvoiceRoundingProfile,
    reconcile_invoice,
)

ZONE = ZoneInfo("Europe/Stockholm")
PERIOD = InvoicePeriod(
    datetime(2026, 9, 1, tzinfo=ZONE), datetime(2026, 12, 1, tzinfo=ZONE)
)
RATE = InvoiceRoundingProfile("half_up", "rate")
LINE = InvoiceRoundingProfile("half_up", "line")


def row(key="fixed", net="1", vat="25", period=PERIOD, currency="SEK"):
    return InvoiceLine(
        key,
        period,
        D(net) if net is not None else None,
        D(vat) if vat is not None else None,
        currency,
    )


def test_observed_three_month_example_matches_both_candidate_vat_groupings():
    rows = [
        row(
            "demand-september",
            str((D("11.425") + D("6.841") + D("4.760")) / 3 * D("39.20")),
            period=InvoicePeriod(PERIOD.start, datetime(2026, 10, 1, tzinfo=ZONE)),
        ),
        row(
            "demand-october",
            str(D("7.006") * D("39.20")),
            period=InvoicePeriod(
                datetime(2026, 10, 1, tzinfo=ZONE), datetime(2026, 11, 1, tzinfo=ZONE)
            ),
        ),
        row(
            "demand-november",
            str((D("10.081") + D("5.460") + D("5.026")) / 3 * D("39.20")),
            period=InvoicePeriod(datetime(2026, 11, 1, tzinfo=ZONE), PERIOD.end),
        ),
        row("transfer", str(D("3669.403") * D(".184"))),
        row("fixed", str(D(1968) * 91 / 365)),
        row("tax", str(D("3669.403") * D(".36"))),
    ]
    for profile in (RATE, LINE):
        result = reconcile_invoice(PERIOD, rows, profile, invoice_gross=D("4163.83"))
        assert result.complete
        assert result.net == D("3331.06")
        assert result.vat == D("832.77")
        assert result.gross == D("4163.83")
        assert result.difference == 0
        assert result.vat_rounding_difference == 0
        assert [r.net for r in result.lines] == list(
            map(D, ["300.87", "274.64", "268.74", "675.17", "490.65", "1320.99"])
        )


def test_annual_net_line_rounding_before_vat_reproduces_613_31():
    amount = D(1968) * 91 / 365
    result = reconcile_invoice(PERIOD, [row(net=str(amount))], RATE)
    assert result.lines[0].source.net_amount == amount
    assert result.net == D("490.65")
    assert result.vat == D("122.66")
    assert result.gross == D("613.31")
    assert result.invoice_gross is None and result.difference is None


@pytest.mark.parametrize("sign", [1, -1])
def test_vat_policy_difference_is_visible_and_never_forces_a_match(sign):
    rows = [row("a", str(sign * D(".02"))), row("b", str(sign * D(".02")))]
    per_line = reconcile_invoice(PERIOD, rows, LINE, invoice_gross=sign * D(".07"))
    per_rate = reconcile_invoice(PERIOD, rows, RATE, invoice_gross=sign * D(".07"))
    assert per_line.vat == sign * D(".02")
    assert per_rate.vat == sign * D(".01")
    assert per_line.gross == sign * D(".06")
    assert per_rate.gross == sign * D(".05")
    assert per_line.vat_rounding_difference == 0
    assert per_rate.vat_rounding_difference == -sign * D(".01")
    assert per_line.difference == -sign * D(".01")
    assert per_rate.difference == -sign * D(".02")


@pytest.mark.parametrize(
    "net,up,even",
    [
        ("1.005", "1.01", "1.00"),
        ("-1.005", "-1.01", "-1.00"),
        ("-.005", "-.01", "0.00"),
    ],
)
def test_ties_and_credit_lines_follow_the_explicit_profile(net, up, even):
    a = reconcile_invoice(PERIOD, [row(net=net, vat="0")], RATE)
    b = reconcile_invoice(
        PERIOD, [row(net=net, vat="0")], replace(RATE, rounding="half_even")
    )
    assert a.net == a.gross == D(up)
    assert b.net == b.gross == D(even)
    if b.net == 0:
        assert b.net.as_tuple().sign == 0


def test_vat_uses_the_rounded_net_and_does_not_add_it_twice():
    result = reconcile_invoice(PERIOD, [row(net="1.004")], RATE)
    assert result.net == D("1.00")
    assert result.vat == D(".25")
    assert result.gross == D("1.25")


def test_vat_groups_keep_distinct_rates_and_recognize_known_zero():
    rows = [
        row("a", "10", "25"),
        row("b", "20", "12"),
        row("c", "30", "6"),
        row("d", "40", "0"),
        row("e", "0", "25.0"),
    ]
    result = reconcile_invoice(PERIOD, rows, RATE)
    assert [(g.rate, g.net, g.vat) for g in result.vat_groups] == [
        (D(0), D(40), D(0)),
        (D(6), D(30), D("1.80")),
        (D(12), D(20), D("2.40")),
        (D(25), D(10), D("2.50")),
    ]
    assert result.net == D(100)
    assert result.vat == D("6.70")
    assert result.gross == D("106.70")
    assert reconcile_invoice(PERIOD, rows[::-1], RATE).gross == result.gross


def test_known_zero_is_complete_even_with_a_zero_invoice_reference():
    result = reconcile_invoice(
        PERIOD, [row(net="0", vat="0")], RATE, invoice_gross=D(0)
    )
    assert result.complete and result.missing_lines == ()
    assert result.net == result.vat == result.gross == result.difference == 0


@pytest.mark.parametrize(
    "net,vat,expected_net", [(None, "25", None), ("0", None, D(0)), (None, None, None)]
)
def test_unknown_values_do_not_look_like_a_zero_bill(net, vat, expected_net):
    result = reconcile_invoice(
        PERIOD, [row(net=net, vat=vat)], RATE, invoice_gross=D(0)
    )
    assert not result.complete
    assert result.missing_lines == ("fixed",)
    assert result.net == expected_net
    assert result.vat_groups == ()
    assert (
        result.vat
        is result.gross
        is result.difference
        is result.vat_rounding_difference
        is None
    )


def test_partial_input_retains_known_net_lines_without_a_partial_gross_total():
    result = reconcile_invoice(PERIOD, [row("known", "10"), row("gap", None)], RATE)
    assert [r.net for r in result.lines] == [D("10.00"), None]
    assert result.missing_lines == ("gap",)
    assert result.net is result.vat is result.gross is None


def test_fully_missing_input_without_a_reference_still_has_no_total():
    result = reconcile_invoice(PERIOD, [row(net=None, vat=None)], RATE)
    assert not result.complete and result.missing_lines == ("fixed",)
    assert result.net is result.vat is result.gross is result.difference is None


def test_price_segments_are_aggregated_before_the_declared_billing_row_rounds():
    first = InvoicePeriod(PERIOD.start, datetime(2026, 10, 15, 12, tzinfo=ZONE))
    second = InvoicePeriod(first.end, PERIOD.end)
    first_net, second_net = D("1.0049"), D("2.0049")
    combined = reconcile_invoice(
        PERIOD, [row(net=str(first_net + second_net), vat="0")], RATE
    )
    split = reconcile_invoice(
        PERIOD,
        [
            row("before", str(first_net), "0", first),
            row("after", str(second_net), "0", second),
        ],
        RATE,
    )
    assert combined.gross == D("3.01")
    assert split.gross == D("3.00")
    # These are different explicit billing-row groupings, not monthly sensors.
    assert [r.source.period for r in split.lines] == [first, second]


@pytest.mark.parametrize("day,month,hours", [(29, 3, 23), (25, 10, 25)])
def test_local_invoice_boundaries_keep_dst_instants_without_inventing_hours(
    day, month, hours
):
    period = InvoicePeriod(
        datetime(2026, month, day, tzinfo=ZONE),
        datetime(2026, month, day + 1, tzinfo=ZONE),
    )
    assert (period.end - period.start).total_seconds() == hours * 3600
    equivalent = InvoicePeriod(period.start, period.end)
    result = reconcile_invoice(period, [row(net="10", period=equivalent)], RATE)
    assert result.gross == D("12.50")
    assert result.period.start.tzinfo == UTC


@pytest.mark.parametrize("fault", ["before", "after", "starts_at_end"])
def test_invoice_rows_cannot_extend_outside_the_exclusive_period(fault):
    start, end = PERIOD.start, PERIOD.end
    if fault == "before":
        start -= timedelta(seconds=1)
    if fault == "after":
        end += timedelta(seconds=1)
    if fault == "starts_at_end":
        start, end = end, end + timedelta(hours=1)
    with pytest.raises(ValueError, match="periods"):
        reconcile_invoice(PERIOD, [row(period=InvoicePeriod(start, end))], RATE)


@pytest.mark.parametrize(
    "fault", ["empty", "duplicate", "currency", "period_type", "profile_type"]
)
def test_invalid_invoice_declarations_are_rejected(fault):
    rows, period, profile = [row()], PERIOD, RATE
    if fault == "empty":
        rows = []
    if fault == "duplicate":
        rows *= 2
    if fault == "currency":
        rows = [row(currency="EUR")]
    if fault == "period_type":
        period = None
    if fault == "profile_type":
        profile = None
    with pytest.raises(ValueError):
        reconcile_invoice(period, rows, profile)


@pytest.mark.parametrize("bad", [D("NaN"), D("Infinity"), D("-Infinity"), 0.1, 1])
def test_net_vat_and_reference_require_exact_finite_decimals(bad):
    with pytest.raises(ValueError):
        replace(row(), net_amount=bad)
    with pytest.raises(ValueError):
        replace(row(), vat_rate=bad)
    with pytest.raises(ValueError):
        reconcile_invoice(PERIOD, [row()], RATE, invoice_gross=bad)


@pytest.mark.parametrize("bad", [D("-.01"), D("100.01")])
def test_invalid_vat_rates_are_not_inferred_or_clamped(bad):
    with pytest.raises(ValueError, match="VAT"):
        replace(row(), vat_rate=bad)


@pytest.mark.parametrize("bad", ["", "sek", "EURO", "S3K", None])
def test_currency_labels_are_explicit_and_never_converted(bad):
    with pytest.raises(ValueError):
        row(currency=bad)
    with pytest.raises(ValueError):
        reconcile_invoice(PERIOD, [row()], RATE, currency=bad)


def test_matching_currency_label_is_preserved_without_conversion():
    result = reconcile_invoice(PERIOD, [row(currency="EUR")], RATE, currency="EUR")
    assert result.currency == "EUR" and result.gross == D("1.25")


@pytest.mark.parametrize(
    "field,bad",
    [
        ("rounding", "half_down"),
        ("vat_basis", "auto"),
        ("decimal_places", True),
        ("decimal_places", -1),
        ("decimal_places", 7),
    ],
)
def test_unsupported_profiles_are_rejected(field, bad):
    with pytest.raises(ValueError):
        replace(RATE, **{field: bad})


def test_explicit_precision_does_not_round_away_an_invoice_difference():
    result = reconcile_invoice(
        PERIOD, [row(net="1.2345")], replace(RATE, decimal_places=3)
    )
    assert result.net == D("1.235") and result.vat == D(".309")
    assert result.gross == D("1.544")
    with pytest.raises(ValueError, match="precision"):
        reconcile_invoice(PERIOD, [row()], RATE, invoice_gross=D("1.001"))


def test_low_ambient_precision_cannot_lose_cents_and_the_context_is_restored():
    rows = [
        row("large", "1000000000000000000000000000000.01"),
        row("credit", "-1000000000000000000000000000000"),
        row("small", ".01"),
    ]
    with localcontext() as context:
        context.prec = 4
        context.rounding = ROUND_DOWN
        result = reconcile_invoice(PERIOD, rows, RATE)
        assert result.net == D(".02")
        assert result.vat == D(".01")
        assert result.gross == D(".03")
        assert context.prec == 4 and context.rounding == ROUND_DOWN


def test_comparison_does_not_mutate_input_amounts_periods_or_profiles():
    rows = [row(net="1.005"), row("credit", "-.004", "0")]
    before = deepcopy((rows, PERIOD, RATE))
    result = reconcile_invoice(PERIOD, rows, RATE)
    assert (rows, PERIOD, RATE) == before
    assert result.lines[0].source.net_amount == D("1.005")
    rows.clear()
    assert len(result.lines) == 2
    with pytest.raises(FrozenInstanceError):
        result.gross = D(0)
    with pytest.raises(FrozenInstanceError):
        result.lines[0].source.net_amount = D(0)


def test_ambient_rounding_cannot_change_exact_cancellation_into_negative_zero():
    with localcontext() as context:
        context.rounding = ROUND_FLOOR
        result = reconcile_invoice(
            PERIOD, [row("fee", "1"), row("credit", "-1")], RATE, invoice_gross=D(0)
        )
        assert result.net == result.vat == result.gross == result.difference == 0
        assert all(
            v.as_tuple().sign == 0
            for v in (result.net, result.vat, result.gross, result.difference)
        )
        assert context.rounding == ROUND_FLOOR


@pytest.mark.parametrize(
    "fault", ["naive", "not_datetime", "empty", "backwards", "line_id", "line_period"]
)
def test_invalid_periods_and_unidentified_lines_fail_before_comparison(fault):
    with pytest.raises(ValueError):
        if fault == "naive":
            InvoicePeriod(datetime(2026, 9, 1), PERIOD.end)
        if fault == "not_datetime":
            InvoicePeriod("2026-09-01", PERIOD.end)
        if fault == "empty":
            InvoicePeriod(PERIOD.start, PERIOD.start)
        if fault == "backwards":
            InvoicePeriod(PERIOD.end, PERIOD.start)
        if fault == "line_id":
            row(key=" ")
        if fault == "line_period":
            row(period=None)
