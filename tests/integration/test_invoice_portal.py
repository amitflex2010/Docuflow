"""A supplier sends an invoice against its own order. The portal role writes through one function and reads through another."""
import uuid
from decimal import Decimal

import pytest

import samples
from app.processing.errors import PermanentError
from app.processing.pipeline import process_job
from app.processing.schema import ItemData
from app.worker import match_order
from app.services import invoice_portal
from app.services.storage import get_storage
from helpers import tenant_sql
from test_awards import set_roles
from test_po_changes import act
from test_po_response import answer, sent
from test_po_send import order, send
from test_receipts import received, reverse
from test_pipeline import Fake
from test_po_approval import change, decide, order_tasks, submit_order

PDF = samples.pdf()
DOCS = "/api/v1/documents"


def upload(browser, found, data=PDF, name="inv.pdf"):
    return browser.post(f"/api/v1/portal/orders/{found['id']}/invoices", files={"file": (name, data, "application/pdf")})


def shown(browser, found):
    return browser.get(f"/api/v1/portal/orders/{found['id']}").json()


def documents(world, columns="status, source, review_status"):
    return tenant_sql(world.tenant, f"select {columns} from documents order by created_at")


@pytest.fixture
def order_a(world, enqueued):
    """A's order, accepted."""
    first, second = sent(world)
    assert answer(world.a, first).status_code == 200
    enqueued.clear()
    return first


def read_next(world, enqueued, error=None, **values):
    tenant_id, job_id = enqueued.pop()
    process_job(tenant_id, job_id, storage=get_storage(), extractor=Fake(error, **values), enqueue=lambda *a, **k: None)


def as_accounts(world):
    set_roles(world, "head", "accounts_executive")
    world.team["as"]("head")


def test_a_submitted_invoice_is_tied_to_supplier_and_order_and_queued(world, enqueued, order_a):
    done = upload(world.a, order_a)
    assert done.status_code == 201, done.text
    [shown_invoice] = done.json()["invoices"]
    assert (shown_invoice["filename"], shown_invoice["state"], shown_invoice["invoice_number"], shown_invoice["total"]) == (
        "inv.pdf", "received", None, None)
    [row] = documents(world, "source, order_id, supplier_id, supplier_user_id, uploaded_by, sha256, storage_key")
    assert (row.source, str(row.order_id), row.uploaded_by) == ("portal", order_a["id"], None)
    assert row.supplier_id and row.supplier_user_id and len(row.sha256) == 64
    assert f"/{world.tenant}/" in row.storage_key
    assert len(enqueued) == 1


def test_the_same_file_again_makes_no_second_record(world, enqueued, order_a, storage_spy):
    assert upload(world.a, order_a).status_code == 201
    again = upload(world.a, order_a, name="copy.pdf")
    assert again.status_code == 201 and len(again.json()["invoices"]) == 1
    assert len(documents(world)) == 1 and len(enqueued) == 1
    assert len(storage_spy["put"]) == 2 and storage_spy["delete"] == storage_spy["put"][1:]


def test_a_rejected_file_may_be_sent_again_and_the_supplier_sees_why(world, enqueued, order_a):
    upload(world.a, order_a)
    read_next(world, enqueued)
    as_accounts(world)
    [row] = world.client.get(DOCS).json()
    assert world.client.post(f"{DOCS}/{row['id']}/reject", json={"edit_version": 1, "reason": "Wrong buyer."}).status_code == 200
    [invoice] = shown(world.a, order_a)["invoices"]
    assert (invoice["state"], invoice["reason"], invoice["total"]) == ("rejected", "Wrong buyer.", None)
    assert upload(world.a, order_a).status_code == 201
    assert len(documents(world)) == 2


def bill_values(world, found, quantity="10"):
    """What the reader would find on an invoice that agrees with the order's one line."""
    version = next(v for v in shown(world.a, found)["versions"] if v["status"] == "sent")
    line = version["lines"][0]
    price = Decimal(line["unit_price"]) * (1 - Decimal(line["discount_pct"]) / 100)
    net = Decimal(quantity) * price
    total = (net * (1 + Decimal(line["tax_rate"]) / 100)).quantize(Decimal("0.01"))
    empty = {name: None for name in ItemData.model_fields}
    item = ItemData(**(empty | {"description": line["description"], "quantity": quantity, "unit": line["unit_code"],
                                "unit_price": str(price), "tax_rate": line["tax_rate"]}))
    return dict(total=str(total), invoice_number="S-1", supplier_name="Supplier 0", invoice_date="2026-03-05", items=[item])


def confirm_newest(world):
    as_accounts(world)
    row = world.client.get(DOCS).json()[0]
    done = world.client.post(f"{DOCS}/{row['id']}/confirm", json={"edit_version": 1, "note": "Checked."})
    assert done.status_code == 200, done.text
    return done.json()


def states(world, found):
    return [(i["state"], i["invoice_number"], i["total"]) for i in shown(world.a, found)["invoices"]]


def warehouse_view(world, found):
    set_roles(world, "other", "warehouse_executive")
    world.team["as"]("buyer")
    return order(world, found["id"]).json()


def test_the_supplier_sees_values_only_once_accepted_and_never_internal_errors(world, enqueued, order_a):
    upload(world.a, order_a)
    values = bill_values(world, order_a)
    read_next(world, enqueued, **values)
    assert states(world, order_a) == [("under_review", None, None)]
    view = warehouse_view(world, order_a)
    received(world, view, 10)
    assert confirm_newest(world)["document"]["match_status"] == "matched"
    assert states(world, order_a) == [("accepted", "S-1", values["total"])]

    upload(world.a, order_a, samples.pdf(lines=["another"]))
    read_next(world, enqueued, PermanentError("Secret internal reason."))
    body = world.a.get(f"/api/v1/portal/orders/{order_a['id']}").text
    assert "Secret" not in body and '"under_review"' in body


def test_accepted_only_once_matched(world, enqueued, order_a):
    upload(world.a, order_a)
    read_next(world, enqueued, **bill_values(world, order_a))
    assert confirm_newest(world)["document"]["match_status"] == "exception"  # nothing received yet
    assert states(world, order_a) == [("under_review", None, None)]
    received(world, warehouse_view(world, order_a), 10)
    assert states(world, order_a)[0][0] == "accepted"


def test_a_reversed_receipt_takes_accepted_back(world, enqueued, order_a):
    upload(world.a, order_a)
    read_next(world, enqueued, **bill_values(world, order_a))
    receipt = received(world, warehouse_view(world, order_a), 10)
    confirm_newest(world)
    assert states(world, order_a)[0][0] == "accepted"
    assert reverse(world, receipt).status_code == 200
    assert states(world, order_a) == [("under_review", None, None)]


def test_accepting_a_new_version_rematches(world, enqueued, order_a, match_jobs):
    upload(world.a, order_a)
    read_next(world, enqueued, **bill_values(world, order_a, "95"))
    received(world, warehouse_view(world, order_a), 95)
    confirm_newest(world)
    assert states(world, order_a)[0][0] == "accepted"
    assert act(world, order_a, "revisions", "Fewer rods").status_code == 200
    change(world, order_a, lambda b: b["lines"][0].update(unit_price="1"))
    assert submit_order(world, order_a).status_code == 200
    for task in order_tasks(world):
        assert decide(world, task["task_id"]).status_code == 200
    assert send(world, order_a).status_code == 200
    assert states(world, order_a)[0][0] == "accepted"  # not yet agreed to: the accepted price still holds
    match_jobs.clear()
    assert answer(world.a, order_a, version=2).status_code == 200
    [(tenant_id, order_id)] = match_jobs
    match_order(str(tenant_id), str(order_id))
    assert states(world, order_a) == [("under_review", None, None)]


def test_an_order_not_yet_accepted_takes_no_invoice(world, enqueued):
    first, second = sent(world)
    assert send(world, second).status_code == 200
    assert shown(world.a, first)["can_invoice"] is False
    assert upload(world.a, first).status_code == 409
    assert answer(world.a, first, "rejected", "No.").status_code == 200
    assert upload(world.a, first).status_code == 409
    assert documents(world) == []


def test_another_suppliers_order_is_not_found(world, order_a):
    assert upload(world.b, order_a).status_code == 404
    assert documents(world) == []


def test_a_closed_order_still_takes_its_invoice(world, order_a):
    set_roles(world, "other", "finance_approver")
    assert act(world, order_a, "close", "All received", who="other").status_code == 200
    assert shown(world.a, order_a)["can_invoice"] is True
    assert upload(world.a, order_a).status_code == 201


def test_a_revision_does_not_take_the_right_to_invoice_away(world, order_a):
    assert act(world, order_a, "revisions", "More rods needed").status_code == 200
    assert upload(world.a, order_a).status_code == 201
    change(world, order_a, lambda b: b["lines"][0].update(quantity="120"))
    assert submit_order(world, order_a).status_code == 200
    [task] = order_tasks(world)
    assert decide(world, task["task_id"]).status_code == 200
    assert send(world, order_a).status_code == 200  # sent again, not yet answered
    assert upload(world.a, order_a, samples.pdf(lines=["second"])).status_code == 201


def test_a_cancelled_order_takes_no_invoice(world, order_a):
    set_roles(world, "other", "finance_approver")
    assert act(world, order_a, "cancel", who="other").status_code == 200
    assert shown(world.a, order_a)["can_invoice"] is False
    assert upload(world.a, order_a).status_code == 409


def test_over_the_daily_limit_the_invoice_is_kept_for_accounts_to_read(world, enqueued, order_a, monkeypatch):
    monkeypatch.setattr(invoice_portal, "READS_PER_DAY", 1)
    upload(world.a, order_a)
    assert upload(world.a, order_a, samples.pdf(lines=["two"])).status_code == 201
    assert [r.status for r in documents(world)] == ["queued", "waiting"] and len(enqueued) == 1
    as_accounts(world)
    waiting = next(r for r in world.client.get(DOCS).json() if r["status"] == "waiting")
    assert "daily limit" in waiting["error"]
    assert world.client.post(f"{DOCS}/{waiting['id']}/retry").status_code == 202
    assert len(enqueued) == 2


@pytest.mark.parametrize("name,data", [("x.xlsx", b"PK\x03\x04junk"), ("x.pdf", b"not a pdf"), ("x.pdf", b"%PDF-" + b"0" * (10 * 1024 * 1024))])
def test_only_pdf_and_images_of_a_reasonable_size(world, order_a, name, data):
    assert upload(world.a, order_a, data, name).status_code == 422
    assert documents(world) == []


def test_an_order_holds_a_limited_number_of_invoices(world, order_a, monkeypatch):
    tenant_sql(world.tenant, """insert into documents (tenant_id, filename, content_type, extension, size_bytes, storage_key,
        status, source, order_id, sha256) select cast(:t as uuid), 'x', 'application/pdf', 'pdf', 1, 'k', 'completed', 'portal',
        cast(:o as uuid), 'h' || n from generate_series(1, 50) n""", t=world.tenant, o=order_a["id"])
    assert upload(world.a, order_a).status_code == 409


def test_accounts_cannot_upload_the_same_file_twice_over(world, order_a):
    upload(world.a, order_a)
    as_accounts(world)
    again = world.client.post(DOCS, files=[("files", ("mine.pdf", PDF, "application/pdf"))])
    assert again.status_code == 422 and "already uploaded as inv.pdf" in again.text
