import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text

import samples
from app.core.db import SessionLocal, set_context
from app.models.tables import Document, Invoice, InvoiceItem, ProcessingJob


def upload(client, name="a.pdf"):
    response = client.post("/api/v1/documents", files=[("files", (name, samples.pdf(), "application/pdf"))])
    return response.json()["documents"][0]["id"]


def set_status(tenant_id, document_id, status):
    with SessionLocal() as db, db.begin():
        set_context(db, tenant_id=uuid.UUID(tenant_id))
        db.get(Document, uuid.UUID(document_id)).status = status
        job_status = {"completed": "succeeded"}.get(status, status)
        db.query(ProcessingJob).update({"status": job_status})


@pytest.fixture
def other_document(client, register, login):
    """A document belonging to another organization; A stays signed in."""
    register("b@x.com", "Bala Mills")
    login("b@x.com")
    document_id = upload(client, "b.pdf")
    register()
    login()
    return document_id


def test_list_and_detail_show_own_documents_only(client, other_document):
    mine = upload(client)
    assert [d["id"] for d in client.get("/api/v1/documents").json()] == [mine]
    detail = client.get(f"/api/v1/documents/{mine}").json()
    assert detail["document"]["filename"] == "a.pdf"
    assert [j["status"] for j in detail["jobs"]] == ["queued"]
    assert detail["invoice"] is None


@pytest.mark.parametrize(
    "method,suffix", [("get", ""), ("get", "/file"), ("post", "/retry")]
)
def test_other_tenants_document_is_404(client, other_document, method, suffix):
    assert getattr(client, method)(f"/api/v1/documents/{other_document}{suffix}").status_code == 404


def test_detail_includes_the_invoice(client, signed_in):
    document_id = upload(client)
    tenant = uuid.UUID(signed_in["tenant_id"])
    with SessionLocal() as db, db.begin():
        set_context(db, tenant_id=tenant)
        invoice = Invoice(id=uuid.uuid4(), tenant_id=tenant, document_id=uuid.UUID(document_id),
                          invoice_number="INV-1", total=Decimal("2950.00"))
        db.add(invoice)
        db.flush()
        db.add(InvoiceItem(tenant_id=tenant, invoice_id=invoice.id, line_number=1, description="Wire"))
    detail = client.get(f"/api/v1/documents/{document_id}").json()
    assert detail["invoice"]["invoice_number"] == "INV-1"
    assert detail["invoice"]["total"] == "2950.00"
    assert [i["description"] for i in detail["invoice"]["items"]] == ["Wire"]


def test_file_link_is_signed_for_this_tenant(client, signed_in):
    url = client.get(f"/api/v1/documents/{upload(client)}/file").json()["url"]
    assert signed_in["tenant_id"] in url and "X-Amz-Signature=" in url


@pytest.mark.parametrize("status", ["failed", "waiting"])
def test_retry_queues_a_new_job(client, signed_in, enqueued, status):
    document_id = upload(client)
    set_status(signed_in["tenant_id"], document_id, status)
    assert client.post(f"/api/v1/documents/{document_id}/retry").status_code == 202
    detail = client.get(f"/api/v1/documents/{document_id}").json()
    assert detail["document"]["status"] == "queued"
    assert sorted(j["status"] for j in detail["jobs"]) == sorted([status, "queued"])
    assert len(enqueued) == 2


@pytest.mark.parametrize("status", ["queued", "completed"])
def test_retry_refused_unless_failed_or_waiting(client, signed_in, enqueued, status):
    document_id = upload(client)
    set_status(signed_in["tenant_id"], document_id, status)
    assert client.post(f"/api/v1/documents/{document_id}/retry").status_code == 409
    assert len(enqueued) == 1


def test_approver_can_read_but_not_retry(client, signed_in, owner_engine):
    document_id = upload(client)
    set_status(signed_in["tenant_id"], document_id, "failed")
    with owner_engine.begin() as c:
        c.execute(text("select set_config('app.tenant_id', :t, true)"), {"t": signed_in["tenant_id"]})
        c.execute(text("update tenant_users set roles = array['finance_approver']"))
    assert client.get(f"/api/v1/documents/{document_id}").status_code == 200
    assert client.post(f"/api/v1/documents/{document_id}/retry").status_code == 403
