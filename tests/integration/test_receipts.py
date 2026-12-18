"""Goods received against an accepted order: part receipts, the balance, and who may exceed it."""
import threading

import pytest
from sqlalchemy.exc import DBAPIError

from helpers import tenant_sql
from test_awards import set_roles
from test_deliveries import accepted, line_of, notify
from test_po_send import approved

PRICE_WORDS = ("unit_price", "tax_rate", "discount_pct", "amount", "total", "freight")


def warehouse(world):
    """A's accepted order, its line, and "other" as the warehouse."""
    view, second = accepted(world)
    set_roles(world, "other", "warehouse_executive")
    return view, line_of(view), second


def draft(world, view, quantity, who="other", line=None, **over):
    world.team["as"](who)
    body = {"order_id": view["id"], "received_on": "2026-01-05", "challan_number": "DC-1", "notes": None,
            "lines": [{"rfq_line_no": line or line_of(view)["rfq_line_no"], "quantity": str(quantity)}], **over}
    return world.client.post("/api/v1/receipts", json=body)


def post(world, receipt, who="other", reason=None):
    world.team["as"](who)
    return world.client.post(f"/api/v1/receipts/{receipt['id']}/post", json={"override_reason": reason})


def received(world, view, quantity, **kwargs):
    made = draft(world, view, quantity, **kwargs)
    assert made.status_code == 201, made.text
    done = post(world, made.json())
    assert done.status_code == 200, done.text
    return done.json()


def balance(world, view):
    world.team["as"]("buyer")
    found = world.client.get(f"/api/v1/purchase-orders/{view['id']}").json()
    [line] = found["balances"]
    return found["receipt_status"], float(line["received"]), float(line["balance"])


def test_a_part_receipt_then_the_rest_fill_the_order(world):
    view, line, _ = warehouse(world)
    total = float(line["quantity"])
    first = received(world, view, 60)
    assert first["number"].startswith("GRN-") and first["status"] == "posted"
    assert balance(world, view) == ("partial", 60.0, total - 60)
    second = received(world, view, total - 60)
    assert second["number"] != first["number"]
    assert balance(world, view) == ("full", total, 0.0)


def test_fractions_add_up_to_fully_received(world):
    view, line, _ = warehouse(world)
    total = float(line["quantity"])
    for quantity in ("0.125", "0.125", str(total - 0.25)):
        received(world, view, quantity)
    assert balance(world, view) == ("full", total, 0.0)


def test_receiving_needs_an_accepted_order(world):
    first, _, _, _ = approved(world)
    set_roles(world, "other", "warehouse_executive")
    assert draft(world, {"id": first["id"]}, 1, line=1).status_code == 409


def test_a_line_must_be_on_the_order_once_and_positive(world):
    view, line, _ = warehouse(world)
    assert draft(world, view, 1, line=99).status_code == 422
    assert draft(world, view, 0).status_code == 422
    twice = [{"rfq_line_no": line["rfq_line_no"], "quantity": "1"}] * 2
    assert draft(world, view, 1, lines=twice).status_code == 422


def test_over_receipt_needs_another_persons_override(world):
    view, line, _ = warehouse(world)
    over = float(line["quantity"]) + 5
    made = draft(world, view, over).json()
    assert post(world, made).status_code == 403  # the warehouse cannot override
    assert post(world, made, who="buyer").status_code == 422  # a manager must say why
    done = post(world, made, who="buyer", reason="Supplier packed extra; we keep it.")
    assert done.status_code == 200, done.text
    assert done.json()["override_reason"].startswith("Supplier packed")
    assert balance(world, view) == ("full", over, 0.0)
    own = draft(world, view, 1, who="owner").json()
    assert post(world, own, who="owner", reason="Mine.").status_code == 403


def test_two_posts_at_once_cannot_exceed_the_balance(world):
    view, line, _ = warehouse(world)
    drafts = [draft(world, view, line["quantity"]).json() for _ in range(2)]
    world.team["as"]("other")
    codes = []
    threads = [threading.Thread(target=lambda d=d: codes.append(
        world.client.post(f"/api/v1/receipts/{d['id']}/post", json={}).status_code)) for d in drafts]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(codes) == [200, 403]
    assert balance(world, view)[1] == float(line["quantity"])


def test_a_posted_receipt_cannot_be_changed(world):
    view, line, _ = warehouse(world)
    done = received(world, view, 10)
    world.team["as"]("other")
    body = {"received_on": "2026-01-05", "challan_number": "X", "notes": None,
            "lines": [{"rfq_line_no": line["rfq_line_no"], "quantity": "1"}]}
    assert world.client.put(f"/api/v1/receipts/{done['id']}", json=body).status_code == 409
    assert world.client.post(f"/api/v1/receipts/{done['id']}/discard").status_code == 409
    assert post(world, done).status_code == 409
    for sql in ("update goods_receipts set challan_number = 'X'", "update goods_receipt_lines set quantity = 1"):
        with pytest.raises(DBAPIError, match="receipt_immutable"):
            tenant_sql(world.tenant, sql)


def test_a_draft_can_be_changed_and_discarded(world):
    view, line, _ = warehouse(world)
    made = draft(world, view, 10).json()
    body = {"received_on": "2026-01-06", "challan_number": "DC-2", "notes": "recounted",
            "lines": [{"rfq_line_no": line["rfq_line_no"], "quantity": "12"}]}
    changed = world.client.put(f"/api/v1/receipts/{made['id']}", json=body).json()
    assert (changed["challan_number"], float(changed["lines"][0]["quantity"])) == ("DC-2", 12.0)
    assert world.client.post(f"/api/v1/receipts/{made['id']}/discard").json()["status"] == "discarded"
    assert balance(world, view)[0] == "none"


def test_receipts_carry_no_prices(world):
    view, _, _ = warehouse(world)
    done = received(world, view, 10)
    for path in ("/api/v1/receipts/orders", f"/api/v1/receipts/{done['id']}", "/api/v1/receipts"):
        answer = world.client.get(path)
        assert answer.status_code == 200, answer.text
        assert not any(word in answer.text for word in PRICE_WORDS), path


def test_the_warehouse_sees_the_dispatch_notice_and_schedule(world):
    view, line, _ = warehouse(world)
    notify(world.a, view)
    world.team["as"]("buyer")
    rows = [{"rfq_line_no": line["rfq_line_no"], "due_date": "2027-01-10", "quantity": "5"}]
    world.client.put(f"/api/v1/purchase-orders/{view['id']}/schedule", json={"rows": rows})
    world.team["as"]("other")
    [found] = world.client.get("/api/v1/receipts/orders").json()
    assert found["notices"][0]["challan_number"] == "DC-77" and float(found["notices"][0]["lines"][0]["quantity"]) == 40
    assert found["schedule"][0]["due_date"] == "2027-01-10"
    assert float(found["lines"][0]["balance"]) == float(line["quantity"])


def test_a_receipt_date_cannot_be_in_the_future(world):
    view, _, _ = warehouse(world)
    assert draft(world, view, 1, received_on="2099-01-01").status_code == 422


def test_receipts_stay_inside_their_organization(world, register, login):
    view, _, _ = warehouse(world)
    done = received(world, view, 10)
    register("other@elsewhere.com", organization="Elsewhere")
    login("other@elsewhere.com")
    assert world.client.get(f"/api/v1/receipts/{done['id']}").status_code == 404
    assert world.client.get("/api/v1/receipts").json() == []
    assert world.client.get("/api/v1/receipts/orders").json() == []
    assert world.client.post(f"/api/v1/receipts/{done['id']}/post", json={}).status_code == 404


PDF = b"%PDF-1.4\n%evidence"


def attach(world, receipt_id, name="challan.pdf", data=PDF, who="other"):
    world.team["as"](who)
    return world.client.post(f"/api/v1/receipts/{receipt_id}/attachments", files=[("files", (name, data, "application/octet-stream"))])


def test_a_challan_is_attached_and_downloaded(world):
    view, _, _ = warehouse(world)
    made = draft(world, view, 1).json()
    done = attach(world, made["id"], data=PDF + b"x" * 3_000_000)  # a scan is larger than an ordinary request may be
    assert done.status_code == 201, done.text
    [found] = world.client.get(f"/api/v1/receipts/{made['id']}/attachments").json()
    assert found["filename"] == "challan.pdf"
    link = world.client.get(f"/api/v1/receipts/{made['id']}/attachments/{found['id']}/file").json()["url"]
    assert "http" in link


def test_evidence_on_a_posted_receipt_cannot_be_removed(world):
    view, _, _ = warehouse(world)
    made = draft(world, view, 1).json()
    attach(world, made["id"])
    second = attach(world, made["id"], "photo.pdf").json()["attachments"][0]
    assert world.client.delete(f"/api/v1/receipts/{made['id']}/attachments/{second['id']}").status_code == 204
    assert post(world, made).status_code == 200
    assert attach(world, made["id"], "late.pdf").status_code == 201
    for found in world.client.get(f"/api/v1/receipts/{made['id']}/attachments").json():
        assert world.client.delete(f"/api/v1/receipts/{made['id']}/attachments/{found['id']}").status_code == 409
    with pytest.raises(DBAPIError, match="receipt_immutable"):
        tenant_sql(world.tenant, "delete from receipt_attachments")


def test_a_wrong_file_type_is_refused(world):
    view, _, _ = warehouse(world)
    made = draft(world, view, 1).json()
    refused = attach(world, made["id"], "run.exe", b"MZ....")
    assert refused.status_code == 422 and refused.json()["rejected"][0]["filename"] == "run.exe"


def test_attachments_stay_inside_their_organization(world, register, login):
    view, _, _ = warehouse(world)
    made = draft(world, view, 1).json()
    attach(world, made["id"])
    register("other@elsewhere.com", organization="Elsewhere")
    login("other@elsewhere.com")
    assert world.client.get(f"/api/v1/receipts/{made['id']}/attachments").status_code == 404
