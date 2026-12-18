"""The matching engine on plain values: no database, no model. The plan's acceptance cases live here."""
from decimal import Decimal as D

import pytest

from app.processing.matching import claims, match, pair

GSTIN = "27AAPFU0939F1ZV"


def line(**over):
    base = dict(description="Steel rod 16mm", unit="KG", price=D("80"), tax_rate=D("18"), ordered=D("100"),
                received=D("100"), accepted=D("100"), rejected=D("0"), mode="receipt", quantity_pct=D("0"), price_pct=D("0"))
    return base | {k: D(v) if isinstance(v, int) else v for k, v in over.items()}


def item(quantity="100", **over):
    base = dict(description="Steel rod 16mm", unit="KG", quantity=D(quantity), unit_price=D("80"), discount=None,
                tax_rate=D("18"), line_total=None, order_line=1, is_freight=False)
    return base | over


def run(items=None, lines=None, total=None, **over):
    items = [item()] if items is None else items
    invoice = {"supplier_name": "Acme Steels", "supplier_gstin": GSTIN, "total": None if total is None else D(total)}
    args = dict(lines=lines or {1: line()}, supplier={"name": "Acme Steels", "gstin": GSTIN}, order_cancelled=False,
                duplicates=[], claimed={}, claimed_freight=D(0), freight=D(0), amount_tolerance=D(1))
    args.update(over)
    return match(invoice | over.pop("invoice", {}), items, **{k: v for k, v in args.items() if k != "invoice"})


def types(found):
    return [f["type"] for f in found]


def test_100_received_95_accepted_100_invoiced_in_inspection_mode():
    found = run(lines={1: line(accepted=95, rejected=0, mode="inspection")})
    assert types(found) == ["missing_qc"] and found[0]["team"] == "qc" and found[0]["acceptable"]


def test_rejected_goods_are_not_payable_in_receipt_mode():
    found = run(lines={1: line(accepted=95, rejected=5)})
    assert types(found) == ["quantity_variance"] and found[0]["team"] == "warehouse"
    assert types(run(lines={1: line(accepted=95, rejected=5, mode="inspection")})) == ["quantity_variance"]


def test_pending_inspection_does_not_block_receipt_mode():
    assert run(lines={1: line(accepted=0)}) == []


def test_95_accepted_95_invoiced_matches():
    assert run([item("95")], {1: line(accepted=95, rejected=5, mode="inspection")}) == []


def test_order_mode_needs_no_receipt():
    assert run(lines={1: line(received=0, accepted=0, mode="order")}) == []


def test_claims_reduce_what_is_left_and_tolerance_is_not_repeated():
    lines = {1: line(quantity_pct=1)}
    assert run([item("51")], lines, claimed={1: D(50)}) == []
    assert types(run([item("1")], lines, claimed={1: D("101")})) == ["over_invoiced"]


def test_beyond_the_order_is_over_invoiced():
    found = run([item("60")], claimed={1: D(50)})
    assert types(found) == ["over_invoiced"]
    assert "110" in found[0]["message"] and "80" not in found[0]["message"]


def test_kept_extra_delivery_can_be_billed():
    assert run([item("110")], {1: line(received=110, accepted=110)}) == []


def test_two_lines_of_one_invoice_add_up():
    assert types(run([item("60"), item("60")])) == ["over_invoiced"]


@pytest.mark.parametrize("price,expected", [("81.6", []), ("81.61", ["rate_variance"])])
def test_price_tolerance_boundary(price, expected):
    assert types(run([item(unit_price=D(price))], {1: line(price_pct=2)})) == expected


def test_discounted_order_price_matches_net_price():
    lines = {1: line(price=D("72"))}
    assert run([item(unit_price=D("72"))], lines) == []
    assert run([item(discount=D("800"))], lines) == []


def test_cheaper_is_fine():
    assert run([item(unit_price=D("70"))]) == []


def test_tax_rate_differs():
    assert types(run([item(tax_rate=D("28"))])) == ["tax_variance"]


def test_freight_over_the_order_freight():
    freight = item("1", description="Freight charges", unit=None, unit_price=D("500"), order_line=None, is_freight=True, tax_rate=None)
    assert run([item(), freight], freight=D(500)) == []
    assert types(run([item(), freight], freight=D(400))) == ["freight_variance"]
    assert types(run([item(), freight], freight=D(900), claimed_freight=D(500))) == ["freight_variance"]


def test_unexplained_total():
    assert run(total="9440") == []
    found = run(total="9600")
    assert types(found) == ["total_variance"] and found[0]["team"] == "purchase"


def test_supplier_by_gstin_then_name():
    other = {"name": "Acme Steels", "gstin": "29AAGCB7383J1Z4"}
    assert types(run(supplier=other)) == ["supplier_mismatch"]
    assert run(supplier={"name": "ACME STEELS PVT. LTD.", "gstin": None}) == []
    found = run(supplier={"name": "Bharat Metals", "gstin": None})
    assert types(found) == ["supplier_mismatch"] and not found[0]["acceptable"]


@pytest.mark.parametrize("over,kind", [
    ({"order_line": 9}, "unpaired_line"), ({"unit": "NOS"}, "unit_mismatch"),
    ({"unit_price": None}, "incomplete_line"), ({"quantity": D(0)}, "incomplete_line"),
])
def test_unpaired_unit_and_incomplete_lines_cannot_be_accepted(over, kind):
    found = run([item(**over)])
    assert types(found) == [kind] and not found[0]["acceptable"]


def test_no_lines_cancelled_and_duplicate():
    assert types(run([])) == ["no_lines"]
    found = run(order_cancelled=True, duplicates=["b.pdf"])
    assert {f["type"]: f["acceptable"] for f in found} == {"order_cancelled": False, "duplicate": True}


def test_fingerprint_changes_with_the_figures():
    first = run([item("60")], claimed={1: D(50)})[0]
    same = run([item("60.0000")], claimed={1: D("50.0")})[0]
    more = run([item("60")], claimed={1: D(55)})[0]
    assert first["fingerprint"] == same["fingerprint"] != more["fingerprint"]
    assert first["key"] == more["key"]


def test_claims_add_up_pairs_and_freight():
    items = [item("10"), item("5"), item("1", unit_price=D("300"), order_line=None, is_freight=True)]
    assert claims(items, pair(items, {1: line()})) == ({1: D(15)}, D(300))


def test_pairing_suggestions():
    lines = {1: line(), 2: line(description="Copper wire 4mm")}
    bare = lambda text: item(description=text, order_line=None)
    assert [p["order_line"] for p in pair([bare("TMT steel rod 16 mm"), bare("Copper wire"), bare("Paint")], lines)] == [1, 2, None]
    assert pair([bare("Transport charges")], lines) == [{"order_line": None, "freight": True}]
    assert pair([item(order_line=2)], lines) == [{"order_line": 2, "freight": False}]
    assert pair([bare("Anything at all")], {1: line()}) == [{"order_line": 1, "freight": False}]


def test_a_line_that_fits_no_order_line_stays_unpaired():
    lines = {1: line(), 2: line(description="Copper wire 4mm")}
    found = run([item(description="Paint", order_line=None)], lines)
    assert types(found) == ["unpaired_line"] and not found[0]["acceptable"]


def test_an_inflated_total_is_flagged_beside_other_differences():
    dear = item(unit_price=D("90"))  # 9,000 before tax: 10,620 with it
    assert types(run([dear], total="10620")) == ["rate_variance"]
    assert types(run([dear], total="20000")) == ["rate_variance", "total_variance"]
    assert types(run([item(tax_rate=D("28"))], total="10240")) == ["tax_variance"]


@pytest.mark.parametrize("over", [{"unit_price": D("90")}, {"tax_rate": D("28")}])
def test_an_acceptance_of_a_price_or_tax_difference_covers_only_that_quantity(over):
    assert run([item("10", **over)])[0]["fingerprint"] != run([item("50", **over)])[0]["fingerprint"]
