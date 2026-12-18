"""A person checks what was read: link the order, correct, confirm or reject."""
import uuid
from types import SimpleNamespace

import pytest

import samples
from app.core.config import settings
from app.processing.errors import PermanentError
from app.processing.pipeline import process_job
from app.processing.schema import ItemData
from app.services.storage import get_storage
from helpers import tenant_sql
from test_awards import set_roles
from test_deliveries import accepted
from test_pipeline import Fake
from test_po_changes import act

GSTIN = "27AAPFU0939F1ZV"
DOCS = "/api/v1/documents"


def item(**values):
    empty = {name: None for name in ItemData.model_fields}
    return ItemData(**(empty | {"description": "Wire", "quantity": "10", "unit": "KG", "unit_price": "250",
                                "tax_rate": "18", "line_total": "2500"} | values))


def consistent(**values):
    base = dict(supplier_name="Supplier 0", supplier_gstin=GSTIN, currency="INR", taxable_amount="2500", cgst="225",
                sgst="225", total="2950", document_type="invoice", items=[item()])
    return base | values


@pytest.fixture
def desk(world, enqueued):
    """A's accepted order, with "head" as accounts; reads files the way the worker would."""
    view, unanswered = accepted(world)
    set_roles(world, "head", "accounts_executive")
    world.team["as"]("head")
    tenant = uuid.UUID(world.tenant)

    def upload(error=None, **values):
        response = world.client.post(DOCS, files=[("files", ("a.pdf", samples.pdf(), "application/pdf"))])
        assert response.status_code == 201, response.text
        document_id = response.json()["documents"][0]["id"]
        _, job_id = enqueued.pop()
        process_job(tenant, job_id, storage=get_storage(), extractor=Fake(error, **consistent(**values)),
                    enqueue=lambda *a, **k: None)
        return document_id

    return SimpleNamespace(world=world, client=world.client, order=view, unanswered=unanswered, upload=upload, tenant=tenant)


def read(desk, document_id):
    found = desk.client.get(f"{DOCS}/{document_id}")
    assert found.status_code == 200, found.text
    return found.json()


def codes(detail):
    return {c["code"] for c in detail["checks"]}


def form(detail, **changes):
    """What the screen sends back: everything shown, with the edits."""
    invoice = dict(detail["invoice"] or {"items": []})
    return {"edit_version": detail["review"]["edit_version"], "order_id": detail["review"]["order_id"], **invoice, **changes}


def save(desk, document_id, detail=None, **changes):
    detail = detail or read(desk, document_id)
    return desk.client.put(f"{DOCS}/{document_id}/invoice", json=form(detail, **changes))


def linked(desk, **values):
    document_id = desk.upload(**values)
    assert save(desk, document_id, order_id=desk.order["id"]).status_code == 200
    return document_id


def confirm(desk, document_id, note=None, version=None):
    version = version or read(desk, document_id)["review"]["edit_version"]
    return desk.client.post(f"{DOCS}/{document_id}/confirm", json={"edit_version": version, "note": note})


def reject(desk, document_id, reason="Not ours."):
    version = read(desk, document_id)["review"]["edit_version"]
    return desk.client.post(f"{DOCS}/{document_id}/reject", json={"edit_version": version, "reason": reason})


def test_a_read_invoice_waits_for_review_and_asks_for_its_order(desk):
    detail = read(desk, desk.upload())
    assert detail["review"] == {"status": "pending", "note": None, "edit_version": 1, "order_id": None,
                                "order_number": None, "supplier_name": None, "source": "internal"}
    assert codes(detail) == {"no_order"}
    assert detail["invoice"]["document_type"] == "invoice"
    assert detail["original"]["total"] == "2950"
    assert detail["changes"] == []


def test_only_accepted_orders_are_offered(desk):
    offered = desk.client.get(f"{DOCS}/orders").json()
    assert offered == [{"id": desk.order["id"], "number": desk.order["number"], "supplier_name": "Supplier 0"}]
    document_id = desk.upload()
    assert save(desk, document_id, order_id=desk.unanswered["id"]).status_code == 422
    assert save(desk, document_id, order_id=str(uuid.uuid4())).status_code == 422


def test_linking_the_order_sets_the_supplier_and_is_recorded(desk):
    detail = read(desk, linked(desk))
    assert (detail["review"]["order_number"], detail["review"]["supplier_name"]) == (desk.order["number"], "Supplier 0")
    assert codes(detail) == set()
    [change] = detail["changes"]
    assert (change["field"], change["before"], change["after"], change["by"]) == ("order", None, desk.order["number"], "head@x.com")


def test_a_correction_keeps_the_original_and_says_who_changed_what(desk):
    document_id = linked(desk)
    saved = save(desk, document_id, total="3000.00", currency="rs")
    assert saved.status_code == 200, saved.text
    detail = saved.json()
    assert detail["invoice"]["total"] == "3000.00" and detail["original"]["total"] == "2950"
    assert "header_total" in codes(detail)
    changed = [c for c in detail["changes"] if c["field"] != "order"]
    assert [(c["field"], c["before"], c["after"]) for c in changed] == [("total", "2950.00", "3000.00")]


def test_saving_without_changes_records_nothing(desk):
    document_id = linked(desk)
    before = read(desk, document_id)
    after = save(desk, document_id, before).json()
    assert after["review"]["edit_version"] == before["review"]["edit_version"]
    assert after["changes"] == before["changes"]


def test_lines_can_be_corrected(desk):
    document_id = linked(desk)
    detail = read(desk, document_id)
    line = detail["invoice"]["items"][0] | {"unit": "nos", "quantity": "9"}
    saved = save(desk, document_id, detail, items=[line]).json()
    assert saved["invoice"]["items"][0]["unit"] == "NOS"
    assert "line_amount" in codes(saved)
    assert saved["changes"][-1]["field"] == "items"


def test_two_people_saving_at_once_the_second_is_told(desk):
    document_id = linked(desk)
    stale = read(desk, document_id)
    assert save(desk, document_id, stale, invoice_number="A-1").status_code == 200
    assert save(desk, document_id, stale, invoice_number="B-1").status_code == 409
    assert confirm(desk, document_id, version=stale["review"]["edit_version"]).status_code == 409
    assert read(desk, document_id)["invoice"]["invoice_number"] == "A-1"


def test_a_clean_invoice_is_confirmed_and_a_later_change_reopens_it(desk):
    document_id = linked(desk)
    done = confirm(desk, document_id)
    assert done.status_code == 200, done.text
    assert done.json()["review"]["status"] == "reviewed"
    assert confirm(desk, document_id).status_code == 409
    reopened = save(desk, document_id, invoice_number="INV-9").json()
    assert reopened["review"]["status"] == "pending"


def test_missing_values_stop_confirmation_and_other_findings_need_a_note(desk):
    document_id = desk.upload(invoice_number=None, total="3000")
    refused = confirm(desk, document_id)
    assert refused.status_code == 422 and "purchase order" in refused.json()["detail"]
    save(desk, document_id, order_id=desk.order["id"], invoice_number="INV-7")
    without = confirm(desk, document_id, "  ")
    assert without.status_code == 422 and "note" in without.json()["detail"].lower()
    accepted_with_note = confirm(desk, document_id, "Rounding agreed with the supplier.")
    assert accepted_with_note.json()["review"] | {"edit_version": 0} == {
        "status": "reviewed", "note": "Rounding agreed with the supplier.", "edit_version": 0,
        "order_id": desk.order["id"], "order_number": desk.order["number"], "supplier_name": "Supplier 0", "source": "internal"}


def test_rejecting_needs_a_reason_and_is_final(desk):
    document_id = linked(desk)
    assert reject(desk, document_id, "   ").status_code == 422
    assert reject(desk, document_id).json()["review"]["status"] == "rejected"
    assert save(desk, document_id, invoice_number="X").status_code == 409
    assert confirm(desk, document_id).status_code == 409
    assert reject(desk, document_id).status_code == 409
    assert desk.client.post(f"{DOCS}/{document_id}/retry").status_code == 409


def test_the_same_number_from_one_supplier_is_flagged_until_one_is_fixed_or_rejected(desk):
    first = linked(desk, invoice_number="inv/2041")
    second = desk.upload(invoice_number="INV-2041")  # no order yet: matched on the supplier's GSTIN
    assert "possible_duplicate" in codes(read(desk, second)) and "possible_duplicate" in codes(read(desk, first))
    rows = {r["id"]: r for r in desk.client.get(DOCS).json()}
    assert rows[first]["possible_duplicate"] and rows[second]["possible_duplicate"]
    assert rows[first]["order_number"] == desk.order["number"] and rows[second]["order_number"] is None

    assert save(desk, second, invoice_number="INV-2042").status_code == 200
    assert "possible_duplicate" not in codes(read(desk, first))
    save(desk, second, invoice_number="INV 2041")
    assert reject(desk, second).status_code == 200
    assert "possible_duplicate" not in codes(read(desk, first))


def test_the_same_number_from_another_supplier_is_not_a_duplicate(desk):
    linked(desk)
    other = desk.upload(supplier_name="Another Mill", supplier_gstin="29AAGCB7383J1Z4")
    assert "possible_duplicate" not in codes(read(desk, other))


def test_an_unreadable_file_can_be_typed_in_and_is_not_read_again(desk):
    document_id = desk.upload(PermanentError("The AI could not read this document as an invoice."))
    detail = read(desk, document_id)
    assert detail["invoice"] is None and codes(detail) == {"no_invoice", "no_order"}
    saved = desk.client.put(f"{DOCS}/{document_id}/invoice", json={
        "edit_version": 1, "order_id": desk.order["id"], "invoice_number": "H-1", "invoice_date": "2026-03-05",
        "supplier_name": "Supplier 0", "total": "100", "items": []})
    assert saved.status_code == 200, saved.text
    assert saved.json()["invoice"]["invoice_number"] == "H-1" and saved.json()["original"] is None
    assert desk.client.post(f"{DOCS}/{document_id}/retry").status_code == 409


def test_nothing_is_changed_while_the_file_is_being_read(desk, enqueued):
    response = desk.client.post(DOCS, files=[("files", ("b.pdf", samples.pdf(), "application/pdf"))])
    document_id = response.json()["documents"][0]["id"]
    body = {"edit_version": 1, "order_id": None, "items": []}
    assert desk.client.put(f"{DOCS}/{document_id}/invoice", json=body).status_code == 409
    assert desk.client.post(f"{DOCS}/{document_id}/reject", json={"edit_version": 1, "reason": "x"}).status_code == 409


def test_an_order_cancelled_afterwards_is_pointed_out(desk):
    document_id = linked(desk)
    set_roles(desk.world, "owner", "owner")
    assert act(desk.world, desk.order, "cancel", who="owner").status_code == 200
    desk.world.team["as"]("head")
    assert "order_cancelled" in codes(read(desk, document_id))
    assert save(desk, document_id, invoice_number="INV-5").status_code == 200  # the link may stay


def test_an_auditor_reads_but_changes_nothing(desk):
    document_id = linked(desk)
    detail = read(desk, document_id)
    set_roles(desk.world, "req", "auditor")
    desk.world.team["as"]("req")
    assert read(desk, document_id)["invoice"] is not None
    assert save(desk, document_id, detail).status_code == 403
    assert desk.client.post(f"{DOCS}/{document_id}/confirm", json={"edit_version": 2}).status_code == 403
    assert desk.client.post(f"{DOCS}/{document_id}/reject", json={"edit_version": 2, "reason": "x"}).status_code == 403


def test_another_organization_cannot_touch_an_invoice_or_borrow_an_order(desk, register, login):
    document_id = linked(desk)
    detail = read(desk, document_id)
    elsewhere = register("z@elsewhere.com", organization="Elsewhere")
    login("z@elsewhere.com")
    assert save(desk, document_id, detail).status_code == 404
    assert desk.client.post(f"{DOCS}/{document_id}/confirm", json={"edit_version": 2}).status_code == 404
    assert desk.client.post(f"{DOCS}/{document_id}/reject", json={"edit_version": 2, "reason": "x"}).status_code == 404
    assert desk.client.get(f"{DOCS}/orders").json() == []
    own = desk.client.post(DOCS, files=[("files", ("c.pdf", samples.pdf(), "application/pdf"))]).json()["documents"][0]["id"]
    tenant_sql(uuid.UUID(elsewhere["tenant_id"]), "update documents set status = 'failed' where id = :d", d=own)
    body = {"edit_version": 1, "order_id": desk.order["id"], "items": []}
    assert desk.client.put(f"{DOCS}/{own}/invoice", json=body).status_code == 422


@pytest.mark.parametrize("rates,cost", [(("", ""), None), (("1.00", "4.00"), "0.000029")])
def test_the_reading_reports_its_cost_only_when_rates_are_set(desk, monkeypatch, rates, cost):
    monkeypatch.setattr(settings, "ai_input_usd_per_mtok", rates[0])
    monkeypatch.setattr(settings, "ai_output_usd_per_mtok", rates[1])
    reading = read(desk, desk.upload())["reading"]
    assert (reading["model"], reading["prompt_version"], reading["input_tokens"], reading["output_tokens"]) == ("fake-1", "2", 5, 6)
    assert reading["cost_usd"] == cost


def test_a_file_rejected_by_mistake_can_be_uploaded_again(desk):
    data = samples.pdf()
    send = lambda: desk.client.post(DOCS, files=[("files", ("m.pdf", data, "application/pdf"))])
    first = send().json()["documents"][0]["id"]
    tenant_sql(desk.tenant, "update documents set status = 'completed' where id = :d", d=first)
    assert send().status_code == 422
    assert reject(desk, first).status_code == 200
    assert send().status_code == 201


def test_an_empty_list_is_just_empty(desk):
    assert desk.client.get(DOCS).json() == []
