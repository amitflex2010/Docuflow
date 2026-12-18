"""Matching stored against an order, and re-run whenever the facts change."""
import itertools
import threading
from decimal import Decimal

import pytest

from helpers import tenant_sql
from test_awards import set_roles
from test_inspections import inspect
from test_invoice_review import DOCS, confirm, desk, item, read, reject, save  # noqa: F401  (desk is a fixture)
from test_po_changes import act
from test_receipts import draft, post, received, reverse

NUMBERS = itertools.count(1)


def order_line(desk):
    version = next(v for v in desk.order["versions"] if v["version_no"] == desk.order["sent_version"])
    return version["lines"][0]


def bill(desk, quantity, price=None, do_confirm=True, number=None):
    """An invoice for this much of the order's line, linked and confirmed by accounts."""
    desk.world.team["as"]("head")
    line = order_line(desk)
    quantity = Decimal(str(quantity))
    price = Decimal(price or line["unit_price"]) if price else (
        Decimal(line["unit_price"]) * (1 - Decimal(line["discount_pct"]) / 100))
    net = (quantity * price).quantize(Decimal("0.01"))
    half = (net * Decimal(line["tax_rate"]) / 200).quantize(Decimal("0.01"))
    document_id = desk.upload(
        invoice_number=number or f"INV-{next(NUMBERS)}", taxable_amount=str(net), cgst=str(half), sgst=str(half),
        total=str(net + 2 * half), po_number=None,
        items=[item(description=line["description"], quantity=str(quantity), unit=line["unit_code"],
                    unit_price=str(price), tax_rate=line["tax_rate"], line_total=str(net))])
    assert save(desk, document_id, order_id=desk.order["id"]).status_code == 200
    if do_confirm:
        done = confirm(desk, document_id, note="Checked.")
        assert done.status_code == 200, done.text
    return document_id


def matched(desk, document_id):
    desk.world.team["as"]("head")
    found = read(desk, document_id)["match"]
    return found["status"], sorted(e["type"] for e in found["exceptions"] if e["status"] == "open")


@pytest.fixture
def goods(desk):
    """"other" is the warehouse and "req" is quality."""
    set_roles(desk.world, "other", "warehouse_executive")
    set_roles(desk.world, "req", "qc_executive")
    return desk


def arrive(desk, quantity):
    return received(desk.world, desk.order, quantity)


def test_confirming_with_nothing_received_raises_an_exception(goods):
    document_id = bill(goods, 100)
    assert matched(goods, document_id) == ("exception", ["quantity_variance"])
    assert read(goods, document_id)["document"]["match_status"] == "exception"


def test_an_unconfirmed_invoice_is_not_matched_but_shows_the_pairing(goods):
    found = read(goods, bill(goods, 100, do_confirm=False))["match"]
    assert found["status"] is None and found["exceptions"] == []
    assert found["pairs"] == [{"order_line": order_line(goods)["rfq_line_no"], "freight": False}]
    assert found["order_lines"][0]["description"] == order_line(goods)["description"]


def test_receiving_the_goods_clears_it(goods):
    document_id = bill(goods, 100)
    arrive(goods, 100)
    assert matched(goods, document_id) == ("matched", [])


def test_partial_receipts_and_partial_invoices_reconcile(goods):
    arrive(goods, 60)
    first = bill(goods, 60)
    second = bill(goods, 40)
    assert matched(goods, first) == ("matched", [])
    assert matched(goods, second) == ("exception", ["quantity_variance"])
    arrive(goods, 40)
    assert matched(goods, second) == ("matched", [])
    assert matched(goods, bill(goods, 10)) == ("exception", ["over_invoiced"])


def test_reversing_a_receipt_reopens_the_match(goods):
    receipt = arrive(goods, 100)
    document_id = bill(goods, 100)
    assert matched(goods, document_id) == ("matched", [])
    assert reverse(goods.world, receipt).status_code == 200
    assert matched(goods, document_id) == ("exception", ["quantity_variance"])


def test_inspection_rejection_and_reversal_rematch(goods):
    receipt = arrive(goods, 100)
    document_id = bill(goods, 100)
    made = inspect(goods.world, receipt, 100, 95, rejected=5, reason="Rust", who="req")
    assert made.status_code == 201, made.text
    assert matched(goods, document_id) == ("exception", ["quantity_variance"])
    goods.world.team["as"]("req")
    undone = goods.client.post(f"/api/v1/inspections/{made.json()['id']}/reverse", json={"reason": "Wrong lot."})
    assert undone.status_code == 200, undone.text
    assert matched(goods, document_id) == ("matched", [])


def test_rejecting_an_invoice_frees_its_quantity(goods):
    arrive(goods, 100)
    first, second = bill(goods, 100), bill(goods, 100)
    assert matched(goods, second) == ("exception", ["over_invoiced"])
    goods.world.team["as"]("head")
    assert reject(goods, first).status_code == 200
    assert matched(goods, second) == ("matched", [])
    assert read(goods, first)["match"]["status"] is None


def test_a_correction_returns_it_to_pending_and_unmatched(goods):
    arrive(goods, 100)
    document_id = bill(goods, 100)
    detail = read(goods, document_id)
    assert save(goods, document_id, detail, buyer_state="Gujarat").status_code == 200
    found = read(goods, document_id)
    assert found["document"]["match_status"] is None and found["match"]["status"] is None


def test_a_chosen_order_line_is_recorded_as_a_correction(goods):
    document_id = bill(goods, 10, do_confirm=False)
    detail = read(goods, document_id)
    items = [detail["invoice"]["items"][0] | {"order_line": order_line(goods)["rfq_line_no"]}]
    saved = save(goods, document_id, detail, items=items)
    assert saved.status_code == 200 and saved.json()["changes"][-1]["field"] == "items"


def test_the_price_is_the_accepted_versions(goods):
    arrive(goods, 100)
    line = order_line(goods)
    dearer = str(Decimal(line["unit_price"]) * 2)
    document_id = bill(goods, 100, price=dearer)
    assert matched(goods, document_id) == ("exception", ["rate_variance"])


def test_a_receipt_and_a_confirm_at_once(goods):
    document_id = bill(goods, 100, do_confirm=False)
    drafted = draft(goods.world, goods.order, 100).json()
    goods.world.team["as"]("owner")
    version = read(goods, document_id)["review"]["edit_version"]
    codes = []
    calls = [
        lambda: goods.client.post(f"/api/v1/receipts/{drafted['id']}/post", json={}),
        lambda: goods.client.post(f"{DOCS}/{document_id}/confirm", json={"edit_version": version, "note": "ok"}),
    ]
    threads = [threading.Thread(target=lambda call=call: codes.append(call().status_code)) for call in calls]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert codes == [200, 200]
    assert matched(goods, document_id) == ("matched", [])


def test_snapshots_keep_policy_version_and_only_grow_on_change(goods):
    document_id = bill(goods, 100)
    rows = lambda: tenant_sql(goods.tenant, "select policy_version, status from match_results where document_id = :d order by created_at", d=document_id)
    assert len(rows()) == 1
    goods.world.team["as"]("head")
    assert goods.client.post(f"{DOCS}/{document_id}/match").status_code == 200
    assert len(rows()) == 1
    goods.world.team["as"]("owner")
    policy = {"mode": "order", "quantity_pct": "0", "price_pct": "0", "amount": "1", "categories": []}
    assert goods.client.put("/api/v1/settings/match-policy", json=policy).status_code == 200
    goods.world.team["as"]("head")
    done = goods.client.post(f"{DOCS}/{document_id}/match")
    assert done.json()["match"]["status"] == "matched"
    assert [(r.policy_version, r.status) for r in rows()] == [(0, "exception"), (1, "matched")]


def test_match_again_needs_a_confirmed_invoice(goods):
    document_id = bill(goods, 100, do_confirm=False)
    assert goods.client.post(f"{DOCS}/{document_id}/match").status_code == 409


def test_match_tables_stay_inside_the_organization(goods, register):
    bill(goods, 100)
    other = register("z@x.com", "Zed Works")["tenant_id"]
    for table in ("match_results", "match_exceptions"):
        assert tenant_sql(goods.tenant, f"select 1 from {table}")
        assert tenant_sql(other, f"select 1 from {table}") == []
