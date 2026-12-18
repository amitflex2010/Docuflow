"""The deterministic part of reading an invoice: how values are normalised and what is flagged."""
from datetime import date
from decimal import Decimal

import pytest

from app.processing.invoice_checks import check, gstin_ok, number_key
from app.processing.schema import to_currency, to_decimal, to_document_type, to_gstin, to_invoice_date, to_unit

GSTIN = "27AAPFU0939F1ZV"  # a published example; its check digit was also worked out by hand
TODAY = date(2026, 12, 18)
D = Decimal


@pytest.mark.parametrize("printed,value", [
    ("₹ 1,18,000.00", "118000.00"), ("Rs. 2,950/-", "2950"), ("INR 10", "10"), ("rs2,950", "2950"),
])
def test_indian_amounts(printed, value):
    assert to_decimal(printed) == D(value)


def test_words_are_not_amounts():
    assert to_decimal("abc") is None


@pytest.mark.parametrize("printed", ["2026-03-05", "05/03/2026", "05-03-2026", "05.03.2026", "5 Mar 2026", "05-Mar-2026"])
def test_dates_put_the_day_first(printed):
    assert to_invoice_date(printed) == date(2026, 3, 5)


@pytest.mark.parametrize("printed", ["2026/13/01", "31/02/2026", "03/2026", "soon"])
def test_impossible_dates_are_empty(printed):
    assert to_invoice_date(printed) is None


def test_currencies_units_gstin_and_type():
    assert [to_currency(v) for v in ("₹", "Rs", "Rs.", "inr", "usd", " ", None)] == ["INR"] * 4 + ["USD", None, None]
    assert [to_unit(v) for v in ("nos", "Pcs", "kgs", "Mtr", "ltr", "tonne", "roll", None)] == [
        "NOS", "NOS", "KG", "M", "L", "MT", "ROLL", None]
    assert to_gstin(" 27aapfu0939f1zv ") == GSTIN
    assert [to_document_type(v) for v in ("Invoice", "credit_note", "Credit Note", "quotation", None)] == [
        "invoice", "credit_note", "credit_note", "other", None]


def test_gstin_checksum():
    assert gstin_ok(GSTIN)
    assert not gstin_ok(GSTIN[:-1] + "W")
    assert not gstin_ok(GSTIN[:-1])


def test_number_key_ignores_case_and_separators():
    assert number_key("inv/2041-A ") == "INV2041A"
    assert number_key(None) == ""


def invoice(**over):
    base = {
        "document_type": "invoice", "invoice_number": "INV-2041", "invoice_date": date(2026, 12, 1),
        "supplier_name": "Shree Steel", "supplier_gstin": GSTIN, "buyer_gstin": GSTIN, "po_number": "PO-1",
        "currency": "INR", "taxable_amount": D("2500"), "discount": None, "round_off": None, "cgst": D("225"),
        "sgst": D("225"), "igst": None, "cess": None, "total": D("2950"),
    }
    return base | over


def line(**over):
    base = {"quantity": D("10"), "unit_price": D("250"), "discount": None, "tax_rate": D("18"), "line_total": D("2500")}
    return base | over


def codes(inv=None, items=None, **context):
    context = {"order_number": "PO-1", "master_gstin": GSTIN, "duplicates": [], "today": TODAY} | context
    found = check(invoice() if inv is None else inv, [line()] if items is None else items, **context)
    return {i["code"]: i["blocking"] for i in found}


def test_a_consistent_invoice_has_nothing_to_report():
    assert codes() == {}


def test_nothing_read_is_blocking():
    found = check(None, [], order_number=None, master_gstin=None, duplicates=[], today=TODAY)
    assert {i["code"]: i["blocking"] for i in found} == {"no_invoice": True, "no_order": True}


@pytest.mark.parametrize("over,context,code", [
    ({"po_number": None}, {"order_number": None}, "no_order"),
    ({"invoice_number": None}, {}, "missing_invoice_number"),
    ({"invoice_date": None}, {}, "missing_invoice_date"),
    ({"supplier_name": None}, {}, "missing_supplier_name"),
    ({"total": None}, {}, "missing_total"),
    ({"document_type": "credit_note"}, {}, "not_an_invoice"),
    ({"document_type": "other"}, {}, "not_an_invoice"),
])
def test_what_stops_an_invoice_being_confirmed(over, context, code):
    assert codes(invoice(**over), **context) == {code: True}


@pytest.mark.parametrize("over,items,context,code", [
    ({"taxable_amount": None}, None, {}, "missing_taxable_amount"),
    ({}, [], {}, "no_lines"),
    ({}, [line(quantity=D("9"), line_total=D("2500"), tax_rate=None)], {}, "line_amount"),
    ({"buyer_gstin": GSTIN[:-1] + "W"}, None, {}, "buyer_gstin_invalid"),
    ({"po_number": "PO-9"}, None, {}, "po_mismatch"),
    ({"currency": "USD"}, None, {}, "currency_not_inr"),
    ({"invoice_date": date(2026, 12, 19)}, None, {}, "date_in_future"),
    ({}, None, {"duplicates": ["a.pdf"]}, "possible_duplicate"),
    ({}, None, {"order_cancelled": True}, "order_cancelled"),
    ({"total": D("3000")}, None, {}, "header_total"),
    ({"cgst": D("450"), "sgst": None}, None, {}, "tax_split"),
    ({"cgst": D("0"), "sgst": D("225"), "igst": D("225")}, None, {}, "tax_split"),
])
def test_what_is_flagged_but_can_be_accepted_with_a_note(over, items, context, code):
    assert codes(invoice(**over), items, **context) == {code: False}


def test_supplier_gstin_is_checked_and_compared_with_the_supplier_record():
    bad = GSTIN[:-1] + "W"
    assert codes(invoice(supplier_gstin=bad)) == {"gstin_invalid": False, "gstin_mismatch": False}
    assert codes(master_gstin="29AAGCB7383J1Z4") == {"gstin_mismatch": False}
    assert codes(master_gstin=None) == {}


def test_lines_must_add_up_to_the_taxable_amount():
    assert set(codes(invoice(taxable_amount=D("2400"), total=D("2850")))) == {"lines_total"}


def test_tax_must_follow_from_the_rates():
    assert set(codes(invoice(cgst=D("150"), sgst=D("150"), total=D("2800")))) == {"tax_amount"}


def test_a_line_total_may_include_tax():
    assert codes(items=[line(line_total=D("2950"))]) == {}


def test_round_off_and_a_header_discount_are_accepted():
    assert codes(invoice(round_off=D("-0.40"), total=D("2949.60"))) == {}
    assert codes(invoice(discount=D("100"), total=D("2850"))) == {}


@pytest.mark.parametrize("total,flagged", [("2951.00", False), ("2949.00", False), ("2951.01", True)])
def test_one_rupee_of_tolerance(total, flagged):
    assert ("header_total" in codes(invoice(total=D(total)))) is flagged
