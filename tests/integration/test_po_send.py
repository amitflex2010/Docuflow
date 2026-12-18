"""Sending an approved order: the PDF, the frozen version, and who can see it in the portal."""
from datetime import date, timedelta
from decimal import Decimal

import pypdfium2
import pytest
from sqlalchemy.exc import DBAPIError

from helpers import tenant_sql
from test_po_approval import change, dearer, submit_order
from test_purchase_orders import awarded, create, current, order


def pdf_text(data: bytes) -> str:
    document = pypdfium2.PdfDocument(data)
    return "\n".join(page.get_textpage().get_text_range() for page in document)


def approved(world, **kwargs):
    """A's and B's orders from a split award, both approved; returns (a's order, b's order, a, b)."""
    a, b, award = awarded(world, **kwargs)
    made = {o["supplier_id"]: o for o in create(world, award).json()}
    for found in made.values():
        assert submit_order(world, found).status_code == 200
    return made[a], made[b], a, b


def send(world, found, who="buyer"):
    world.team["as"](who)
    return world.client.post(f"/api/v1/purchase-orders/{found['id']}/send")


def order_mail(world):
    return [(to, subject, body) for to, subject, body in world.mailbox if "purchase order" in subject.lower()]


def sample(**over):
    line = {"line_no": 1, "description": "Steel rod", "specification": "12mm TMT", "quantity": Decimal("100"), "unit_code": "KG",
            "unit_price": Decimal("55.5"), "discount_pct": Decimal("10"), "tax_rate": Decimal("18"), "amount": Decimal("5894.10")}
    return {
        "number": "PO-2627-0001", "version_no": 2, "date": date(2026, 12, 18),
        "buyer": {"name": "Asha Traders", "address": "Plot 4, Pune", "gstin": "27AAAPL1234C1ZV"},
        "supplier": {"name": "Shree Steel", "address": "MIDC, Nashik", "gstin": None},
        "delivery_address": "Gate 2, Pune", "expected_delivery": date(2026, 12, 23), "delivery_terms": "Ex works",
        "payment_terms": "Net 30", "notes": "Call before <delivery> & unload", "change_reason": "Quantity raised",
        "lines": [line, {**line, "line_no": 2, "description": "Flat bar", "amount": Decimal("177")}],
        "net_total": Decimal("5145"), "tax_total": Decimal("926.1"), "freight": Decimal("500"), "total": Decimal("6571.1"),
        **over,
    }


def test_the_pdf_says_everything_the_order_says():
    from app.services import po_pdf

    text = pdf_text(po_pdf.build(sample()))
    for expected in ["PO-2627-0001", "Version 2", "Asha Traders", "27AAAPL1234C1ZV", "Shree Steel", "Gate 2, Pune", "23 Dec 2026",
                     "Steel rod", "12mm TMT", "Flat bar", "55.50", "5894.10", "177.00", "Net 30", "Ex works", "INR", "6571.10",
                     "Call before <delivery> & unload", "Quantity raised"]:
        assert expected in text, expected


def test_text_the_pdf_font_cannot_draw_does_not_stop_the_order():
    from app.services import po_pdf

    line = sample()["lines"][0]
    text = pdf_text(po_pdf.build(sample(lines=[{**line, "description": "इस्पात rod ₹"}])))
    assert "rod" in text and "?" in text


def test_only_an_approved_order_is_sent_and_only_once(world, storage_spy):
    _, _, award = awarded(world, split=False)
    [made] = create(world, award).json()
    assert send(world, made).status_code == 409
    submit_order(world, made)
    world.mailbox.clear()
    done = send(world, made)
    assert done.status_code == 200, done.text
    body = done.json()
    assert (body["status"], current(body)["status"], body["sent_version"]) == ("sent", "sent", 1)
    assert current(body)["sent_at"] is not None and len(storage_spy["put"]) == 1
    assert send(world, made).status_code == 409
    [(to, subject, text)] = order_mail(world)
    assert to == "s0@x.example" and made["number"] in subject and "/portal" in text
    assert "Supplier 1" not in text and "s1@x.example" not in text
    link = world.client.get(f"/api/v1/purchase-orders/{made['id']}/pdf?version=1")
    assert link.status_code == 200 and storage_spy["put"][0] in link.json()["url"]
    assert order(world, made["id"]).json()["email_problem"] is False


def test_a_failed_email_is_shown_to_the_buyer(world, monkeypatch):
    from app.services import email

    first, _, _, _ = approved(world)

    def refuse(*args):
        raise OSError("mail server is away")

    monkeypatch.setattr(email, "deliver", refuse)
    assert send(world, first).status_code == 200
    assert order(world, first["id"]).json()["email_problem"] is True


def test_nothing_is_left_behind_when_sending_fails(world, storage_spy, failing_commit):
    first, _, _, _ = approved(world)
    world.team["as"]("buyer")
    failing_commit()
    with pytest.raises(RuntimeError):
        world.client.post(f"/api/v1/purchase-orders/{first['id']}/send")
    assert storage_spy["put"] == storage_spy["delete"] and len(storage_spy["put"]) == 1
    assert order(world, first["id"]).json()["status"] == "approved"


def test_an_inactive_supplier_is_not_sent_an_order(world):
    first, _, a, _ = approved(world)
    world.team["as"]("owner")
    assert world.client.post(f"/api/v1/suppliers/{a}/status", json={"status": "on_hold", "reason": "Quality"}).status_code == 200
    refused = send(world, first)
    assert refused.status_code == 422 and "not active" in refused.json()["detail"]


def test_a_sent_version_and_its_lines_cannot_be_altered(world):
    first, _, _, _ = approved(world)
    send(world, first)
    for statement in ["update purchase_order_versions set freight = 0", "update purchase_order_versions set status = 'draft'",
                      "update purchase_order_lines set quantity = 1", "delete from purchase_order_lines",
                      "insert into purchase_order_lines (tenant_id, version_id, line_no, rfq_line_no, description, quantity, unit_price, discount_pct, tax_rate, amount) "
                      "select tenant_id, id, 9, 9, 'x', 1, 1, 0, 0, 1 from purchase_order_versions where status = 'sent'"]:
        where = {"update purchase_order_versions": " where status = 'sent'",
                 "update purchase_order_lines": " where version_id in (select id from purchase_order_versions where status = 'sent')",
                 "delete from purchase_order_lines": " where version_id in (select id from purchase_order_versions where status = 'sent')"}
        statement += next((clause for start, clause in where.items() if statement.startswith(start)), "")
        with pytest.raises(DBAPIError, match="order_immutable"):
            tenant_sql(world.tenant, statement + " returning 1")


def test_a_supplier_sees_only_its_own_sent_orders(world, storage_spy):
    first, second, _, _ = approved(world)
    assert world.a.get("/api/v1/portal/orders").json() == []  # approved but not sent
    assert world.a.get(f"/api/v1/portal/orders/{first['id']}").status_code == 404
    send(world, first)
    [listed] = world.a.get("/api/v1/portal/orders").json()
    assert (listed["number"], listed["status"], listed["total"]) == (first["number"], "sent", "6394.10")
    seen = world.a.get(f"/api/v1/portal/orders/{first['id']}").json()
    [version] = seen["versions"]
    assert version["delivery_address"] and version["lines"][0]["description"] and version["total"] == "6394.10"
    assert "award" not in str(seen) and "submitted_by" not in str(seen)
    link = world.a.get(f"/api/v1/portal/orders/{first['id']}/pdf")
    assert link.status_code == 200 and storage_spy["put"][0] in link.json()["url"]
    assert world.b.get("/api/v1/portal/orders").json() == []
    assert world.b.get(f"/api/v1/portal/orders/{first['id']}").status_code == 404
    assert world.b.get(f"/api/v1/portal/orders/{first['id']}/pdf").status_code == 404
    assert world.a.get(f"/api/v1/portal/orders/{second['id']}").status_code == 404


def test_another_organization_cannot_send_or_fetch_an_order(world, register, login):
    first, _, _, _ = approved(world)
    register("rival@x.com", "Rival Co")
    login("rival@x.com")
    assert world.client.post(f"/api/v1/purchase-orders/{first['id']}/send").status_code == 404
    assert world.client.get(f"/api/v1/purchase-orders/{first['id']}/pdf?version=1").status_code == 404


def test_an_unsent_version_has_no_pdf(world):
    _, _, award = awarded(world, split=False)
    [made] = create(world, award).json()
    change(world, made, dearer)
    world.team["as"]("buyer")
    assert world.client.get(f"/api/v1/purchase-orders/{made['id']}/pdf?version=1").status_code == 404


def reminders(world, after=timedelta(0)):
    from app.services import po_mail

    world.mailbox.clear()
    count = po_mail.send_reminders(after)
    assert count == len(world.mailbox)
    return [(to, subject) for to, subject, _ in world.mailbox]


def test_an_unanswered_order_is_reminded_once(world):
    first, second, _, _ = approved(world)
    assert reminders(world) == []  # approved, not sent
    send(world, first)
    assert reminders(world, timedelta(days=2)) == []  # sent just now
    [(to, subject)] = reminders(world)
    assert to == "s0@x.example" and subject.startswith("Reminder") and first["number"] in subject
    assert reminders(world) == []
    from app.services import po_mail
    assert po_mail.send_reminders() == 0


def test_answered_cancelled_and_revised_orders_are_not_reminded(world):
    first, second, _, _ = approved(world)
    send(world, first)
    send(world, second)
    assert world.a.post(f"/api/v1/portal/orders/{first['id']}/acknowledge", json={"version_no": 1, "decision": "accepted"}).status_code == 200
    world.team["as"]("buyer")
    assert world.client.post(f"/api/v1/purchase-orders/{second['id']}/revisions", json={"reason": "Change"}).status_code == 200
    assert reminders(world) == []
    world.client.delete(f"/api/v1/purchase-orders/{second['id']}/revisions")
    assert world.client.post(f"/api/v1/purchase-orders/{second['id']}/cancel", json={"reason": "No"}).status_code == 200
    assert reminders(world) == []


def test_a_new_version_can_be_reminded_again(world):
    first, _, _, _ = approved(world)
    send(world, first)
    assert len(reminders(world)) == 1
    world.team["as"]("buyer")
    world.client.post(f"/api/v1/purchase-orders/{first['id']}/revisions", json={"reason": "Change"})
    assert submit_order(world, first).status_code == 200
    assert send(world, first).status_code == 200
    assert len(reminders(world)) == 1


def test_very_long_text_does_not_stop_the_order():
    from app.services import po_pdf

    line = sample()["lines"][0]
    text = pdf_text(po_pdf.build(sample(
        lines=[{**line, "description": "steel rod " * 100, "specification": "grade\n" * 160 + "LAST-SPEC-LINE"}],
        buyer={"name": "Asha Traders", "address": "Plot\n" * 240 + "LAST-ADDRESS-LINE", "gstin": None},
    )))
    assert "LAST-SPEC-LINE" in text and "LAST-ADDRESS-LINE" in text and "6571.10" in text


def test_names_in_another_script_do_not_stop_the_order():
    from app.services import po_pdf

    hindi = "श्री स्टील"
    party = {"name": hindi, "address": hindi, "gstin": None}
    assert "PO-2627-0001" in pdf_text(po_pdf.build(sample(buyer=party, supplier=party, delivery_address=hindi, notes=hindi)))
