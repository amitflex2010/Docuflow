from decimal import Decimal

import pytest

from app.processing.quote_normalize import RfqLineInfo, normalize
from app.processing.quote_schema import QuoteData, QuoteItemData

RFQ = [
    RfqLineInfo(1, "Steel rod 12mm TMT", Decimal("100"), "KG"),
    RfqLineInfo(2, "Copper wire 2.5 sq mm", Decimal("40"), "MTR"),
]


def item(**over):
    base = {
        "description": None, "quantity": None, "unit": None, "unit_price": None, "discount": None,
        "tax_rate": None, "line_total": None, "delivery_days": None,
    }
    return QuoteItemData(**{**base, **over})


def quote(items=None, **over):
    base = {
        "document_type": "quotation", "supplier_name": "Shree Steel", "rfq_reference": "RFQ-2026-27-0001",
        "valid_until": "2099-03-31", "delivery_days": "14", "warranty": "12 months", "payment_terms": "Net 30",
        "freight": "1,500.00", "currency": "INR", "items": items if items is not None else CLEAN,
    }
    return QuoteData(**{**base, **over})


CLEAN = [
    item(description="Steel rod 12mm TMT", quantity="100", unit="Kgs", unit_price="55.50", discount="10%", tax_rate="18%", line_total="4,995.00"),
    item(description="Copper wire 2.5 sq mm", quantity="40", unit="metres", unit_price="1,20,000.50", tax_rate="18", line_total=None),
]


def codes(result):
    return sorted(i["code"] for i in result.issues)


def test_a_clean_quotation_has_no_issues_and_maps_every_line():
    result = normalize(quote(), RFQ, "RFQ-2026-27-0001")
    assert result.issues == [] and result.status == "extracted"
    assert result.header == {"valid_until": "2099-03-31", "delivery_days": 14, "warranty_months": 12, "payment_terms": "Net 30", "freight": "1500.00"}
    first, second = result.lines
    assert (first["rfq_line_no"], first["quantity"], first["unit_code"], first["unit_price"], first["discount_pct"], first["tax_rate"]) == (
        1, "100", "KG", "55.50", "10", "18",
    )
    assert second["rfq_line_no"] == 2 and second["unit_price"] == "120000.50" and second["unit_code"] == "MTR"


@pytest.mark.parametrize("written,unit,fine", [("kgs", "KG", True), ("Kilogram", "KG", True), ("Nos", "PCS", True), ("pieces", "NOS", True), ("metre", "KG", False), ("box", "KG", False)])
def test_unit_aliases(written, unit, fine):
    rfq = [RfqLineInfo(1, "Steel rod", Decimal(5), unit)]
    result = normalize(quote([item(description="Steel rod", quantity="5", unit=written, unit_price="10")]), rfq, "RFQ-2026-27-0001")
    assert ("unit_mismatch" not in codes(result)) is fine


def test_an_explicit_line_number_wins_over_the_words():
    items = [item(description="Line 2 - something described differently", unit_price="9", quantity="1"), item(description="Steel rod 12mm TMT", unit_price="5", quantity="1")]
    result = normalize(quote(items), RFQ, "RFQ-2026-27-0001")
    assert [l["rfq_line_no"] for l in result.lines] == [2, 1]


def test_descriptions_match_on_a_single_clear_best():
    result = normalize(quote([item(description="TMT steel rod, 12 mm", unit_price="5", quantity="1")]), RFQ, "RFQ-2026-27-0001")
    assert result.lines[0]["rfq_line_no"] == 1


def test_an_item_that_could_be_two_lines_is_left_unmatched():
    rfq = [RfqLineInfo(1, "Steel rod 12mm", Decimal(5), "KG"), RfqLineInfo(2, "Steel rod 12mm", Decimal(5), "KG")]
    result = normalize(quote([item(description="Steel rod 12mm", unit_price="5", quantity="1")]), rfq, "RFQ-2026-27-0001")
    assert result.lines[0]["rfq_line_no"] is None and "unmatched_item" in codes(result)


def test_each_line_and_each_item_is_used_once():
    twice = [item(description="Steel rod 12mm TMT", unit_price="5", quantity="1"), item(description="Steel rod 12mm TMT", unit_price="6", quantity="1")]
    result = normalize(quote(twice), RFQ, "RFQ-2026-27-0001")
    assert [l["rfq_line_no"] for l in result.lines] == [1, None]
    assert codes(result) == ["unmapped_rfq_line", "unmatched_item"]


def test_nothing_resembling_any_line_is_unmatched():
    result = normalize(quote([item(description="Hydraulic jack", unit_price="5", quantity="1")]), RFQ, "RFQ-2026-27-0001")
    assert result.lines[0]["rfq_line_no"] is None
    assert codes(result) == ["unmapped_rfq_line", "unmapped_rfq_line", "unmatched_item"]


def test_something_that_is_not_a_quotation_fills_nothing():
    result = normalize(quote(document_type="invoice"), RFQ, "RFQ-2026-27-0001")
    assert codes(result) == ["not_a_quotation"] and result.lines == [] and result.header == {} and result.status == "needs_review"
    assert codes(normalize(quote(document_type=None), RFQ, "RFQ-2026-27-0001")) == ["not_a_quotation"]


def test_a_reference_to_another_rfq_is_flagged_but_a_matching_one_in_other_spelling_is_not():
    assert "rfq_reference_mismatch" in codes(normalize(quote(rfq_reference="RFQ-2026-27-0099"), RFQ, "RFQ-2026-27-0001"))
    assert "rfq_reference_mismatch" not in codes(normalize(quote(rfq_reference="Ref: rfq/2026-27/0001 dated 3 Jan"), RFQ, "RFQ-2026-27-0001"))
    assert "rfq_reference_mismatch" not in codes(normalize(quote(rfq_reference=None), RFQ, "RFQ-2026-27-0001"))


def test_other_currencies_are_flagged():
    assert "currency_not_inr" in codes(normalize(quote(currency="USD"), RFQ, "RFQ-2026-27-0001"))
    assert "currency_not_inr" not in codes(normalize(quote(currency="Rs."), RFQ, "RFQ-2026-27-0001"))


@pytest.mark.parametrize("over,code", [({"valid_until": None}, "missing_valid_until"), ({"valid_until": "31/03/2099"}, "missing_valid_until"), ({"delivery_days": None}, "missing_delivery"), ({"delivery_days": "two weeks"}, "missing_delivery")])
def test_missing_header_values_are_flagged(over, code):
    assert code in codes(normalize(quote(**over), RFQ, "RFQ-2026-27-0001"))


def test_a_missing_price_and_a_total_that_does_not_add_up_are_flagged():
    items = [item(description="Steel rod 12mm TMT", quantity="100", unit_price=None), item(description="Copper wire 2.5 sq mm", quantity="40", unit_price="10", line_total="500")]
    result = normalize(quote(items), RFQ, "RFQ-2026-27-0001")
    assert {"missing_price", "total_mismatch"} <= set(codes(result))
    assert result.lines[0]["unit_price"] is None


def test_a_total_within_one_percent_is_accepted():
    result = normalize(quote([item(description="Steel rod 12mm TMT", quantity="100", unit_price="10", line_total="1005"), item(description="Copper wire 2.5 sq mm", quantity="40", unit_price="1", unit="mtr")]), RFQ, "RFQ-2026-27-0001")
    assert "total_mismatch" not in codes(result)


def test_numbers_that_cannot_be_read_never_become_values():
    result = normalize(quote([item(description="Steel rod 12mm TMT", quantity="lots", unit_price="cheap", discount="150", tax_rate="-3")]), RFQ, "RFQ-2026-27-0001")
    line = result.lines[0]
    assert line["unit_price"] is None and line["discount_pct"] == "0" and line["tax_rate"] == "0" and line["quantity"] == "100"
    assert "missing_price" in codes(result)


@pytest.mark.parametrize("text,months", [("12 months", 12), ("2 years", 24), ("1 yr", 12), ("6", 6), ("none", None), ("99 years", None)])
def test_warranty_text(text, months):
    assert normalize(quote(warranty=text), RFQ, "RFQ-2026-27-0001").header["warranty_months"] == months


def test_the_same_input_always_gives_the_same_output():
    assert normalize(quote(), RFQ, "RFQ-2026-27-0001") == normalize(quote(), RFQ, "RFQ-2026-27-0001")
