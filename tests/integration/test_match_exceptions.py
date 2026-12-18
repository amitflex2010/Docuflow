"""The queue of differences: who sees what, assigning, evidence and a manager's acceptance."""
import json
from decimal import Decimal

import pytest

from helpers import tenant_sql
from test_awards import set_roles
from test_invoice_review import desk, read  # noqa: F401  (desk is a fixture)
from test_matching import arrive, bill, goods, matched, order_line  # noqa: F401

QUEUE = "/api/v1/exceptions"
PDF = b"%PDF-1.4 evidence"


def queue(desk, who="head", query=""):
    desk.world.team["as"](who)
    found = desk.client.get(QUEUE + query)
    assert found.status_code == 200, found.text
    return found.json()


def one(desk, who="head"):
    [found] = queue(desk, who)
    return found


def accept(desk, found, who="buyer", note="Agreed with the supplier."):
    desk.world.team["as"](who)
    return desk.client.post(f"{QUEUE}/{found['id']}/accept", json={"note": note, "fingerprint": found["fingerprint"]})


def assign(desk, found, team, who="head"):
    desk.world.team["as"](who)
    return desk.client.post(f"{QUEUE}/{found['id']}/assign", json={"team": team})


def dear(desk):
    """A matched quantity at twice the price: one money difference."""
    arrive(desk, 100)
    return bill(desk, 100, price=str(Decimal(order_line(desk)["unit_price"]) * 2))


def test_the_queue_lists_open_differences(goods):
    assert queue(goods) == []
    document_id = bill(goods, 100)
    found = one(goods)
    assert (found["type"], found["team"], found["status"], found["document_id"]) == (
        "quantity_variance", "warehouse", "open", document_id)
    assert found["order_number"] == goods.order["number"] and found["supplier_name"] == "Supplier 0"
    arrive(goods, 100)
    assert queue(goods) == []


def test_assigning_and_noting_are_audited_with_evidence(goods):
    bill(goods, 100)
    found = one(goods)
    assert assign(goods, found, "accounts").status_code == 200
    goods.world.team["as"]("head")
    noted = goods.client.post(f"{QUEUE}/{found['id']}/notes", data={"note": "Challan attached."},
                              files={"file": ("challan.pdf", PDF, "application/pdf")})
    assert noted.status_code == 201, noted.text
    detail = goods.client.get(f"{QUEUE}/{found['id']}").json()
    assert detail["team"] == "accounts"
    assert [(n["kind"], n["note"], n["by"], n["filename"]) for n in detail["notes"]] == [
        ("assigned", "accounts", "head@x.com", None), ("note", "Challan attached.", "head@x.com", "challan.pdf")]
    link = goods.client.get(f"{QUEUE}/{found['id']}/notes/{detail['notes'][1]['id']}/file")
    assert link.status_code == 200 and link.json()["url"].startswith("http")
    actions = {r.action for r in tenant_sql(goods.tenant, "select action from audit_logs")}
    assert {"exception.assigned", "exception.noted"} <= actions


def test_a_note_needs_words_and_a_real_file(goods):
    bill(goods, 100)
    found = one(goods)
    url = f"{QUEUE}/{found['id']}/notes"
    assert goods.client.post(url, data={"note": "  "}).status_code == 422
    assert goods.client.post(url, data={"note": "x"}, files={"file": ("a.pdf", b"not a pdf", "application/pdf")}).status_code == 422


def test_a_manager_accepts_and_the_invoice_is_matched(goods):
    document_id = dear(goods)
    found = one(goods, "buyer")
    assert found["can_accept"] is True
    done = accept(goods, found)
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "accepted" and done.json()["decided_note"] == "Agreed with the supplier."
    assert matched(goods, document_id) == ("approved", [])
    assert read(goods, document_id)["document"]["match_status"] == "matched"
    assert queue(goods) == [] and [e["status"] for e in queue(goods, query="?all=true")] == ["accepted"]


def test_an_executive_cannot_accept(goods):
    dear(goods)
    found = one(goods)
    assert found["can_accept"] is False
    assert accept(goods, found, who="head").status_code == 403


def test_some_differences_cannot_be_accepted(goods):
    arrive(goods, 100)
    document_id = bill(goods, 100, do_confirm=False)
    detail = read(goods, document_id)
    items = [detail["invoice"]["items"][0] | {"unit": "NOS"}]
    from test_invoice_review import confirm, save
    assert save(goods, document_id, detail, items=items).status_code == 200
    assert confirm(goods, document_id, note="ok").status_code == 200
    found = one(goods, "buyer")
    assert (found["type"], found["acceptable"], found["can_accept"]) == ("unit_mismatch", False, False)
    assert accept(goods, found).status_code == 422


def test_an_acceptance_lapses_when_the_figures_change(goods):
    receipt = arrive(goods, 60)
    document_id = bill(goods, 100)
    assert accept(goods, one(goods, "buyer")).status_code == 200
    assert matched(goods, document_id) == ("approved", [])
    stale = queue(goods, query="?all=true")[0]
    assert accept(goods, stale).status_code == 409
    from test_receipts import reverse
    assert reverse(goods.world, receipt).status_code == 200
    assert matched(goods, document_id) == ("exception", ["quantity_variance"])
    assert accept(goods, stale).status_code == 409  # the figures it showed are gone


def test_accepted_quantity_counts_against_later_invoices(goods):
    arrive(goods, 60)
    bill(goods, 60)
    second = bill(goods, 20)
    assert accept(goods, one(goods, "buyer")).status_code == 200
    third = bill(goods, 30)
    assert matched(goods, second) == ("approved", [])
    assert matched(goods, third) == ("exception", ["over_invoiced"])


def test_warehouse_sees_quantities_only(goods):
    arrive(goods, 100)
    bill(goods, 100, price=str(Decimal(order_line(goods)["unit_price"]) * 2))
    assert queue(goods, "other") == []
    bill(goods, 200)  # beyond the order: a quantity difference
    money = [e for e in queue(goods, "head") if e["type"] == "rate_variance"]
    [mine] = queue(goods, "other")
    assert mine["type"] == "over_invoiced" and mine["can_accept"] is False
    assert mine["document_id"] is None and mine["filename"] is None
    goods.world.team["as"]("other")
    text = json.dumps(goods.client.get(f"{QUEUE}/{mine['id']}").json())
    assert order_line(goods)["unit_price"] not in text and "a.pdf" not in text
    assert goods.client.get(f"{QUEUE}/{money[0]['id']}").status_code == 404
    assert goods.client.post(f"{QUEUE}/{money[0]['id']}/notes", data={"note": "x"}).status_code == 404
    assert queue(goods, "req") == []  # quality has nothing assigned


def test_money_differences_cannot_be_assigned_to_warehouse(goods):
    dear(goods)
    assert assign(goods, one(goods), "warehouse").status_code == 422
    assert assign(goods, one(goods), "purchase").status_code == 200


def test_assignment_survives_a_rematch(goods):
    bill(goods, 100)
    assert assign(goods, one(goods), "accounts").status_code == 200
    arrive(goods, 10)
    assert one(goods)["team"] == "accounts"


def test_a_requester_has_no_queue(goods):
    set_roles(goods.world, "req", "requester")
    goods.world.team["as"]("req")
    assert goods.client.get(QUEUE).status_code == 403


def test_exceptions_stay_inside_their_organization(goods, register, login):
    bill(goods, 100)
    found = one(goods)
    other = register("z@x.com", "Zed Works")["tenant_id"]
    login("z@x.com")
    goods.client.put("/api/v1/session/tenant", json={"tenant_id": other})
    assert goods.client.get(QUEUE).json() == []
    assert goods.client.get(f"{QUEUE}/{found['id']}").status_code == 404
    assert tenant_sql(other, "select 1 from exception_notes") == []


def test_an_acceptance_belongs_to_one_order(goods):
    dear(goods)
    assert one(goods)["fingerprint"].startswith(f"{goods.order['id']}|")
