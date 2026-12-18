import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select, text

import samples
from app.core.db import SessionLocal, set_context
from app.models.tables import Document, DocumentPage, Extraction, Invoice, InvoiceItem, ProcessingJob
from app.processing.errors import NotConfigured, PermanentError, TransientError
from app.processing.extractor import Result
from app.processing.pipeline import process_job
from app.processing.schema import InvoiceData, ItemData
from app.processing.text import Page
from app.services.storage import get_storage


class Fake:
    provider = "fake"

    def __init__(self, error=None, **values):
        self.error, self.values, self.calls = error, values, 0

    def extract(self, text):
        self.calls += 1
        if self.error:
            raise self.error
        item = {name: None for name in ItemData.model_fields} | {"description": "Wire", "quantity": "10"}
        empty = {name: None for name in InvoiceData.model_fields}
        data = InvoiceData(**(empty | {"invoice_number": "INV-2041", "invoice_date": "2026-03-05",
                                       "total": "2950.00", "items": [ItemData(**item)]} | self.values))
        return Result(data, {"output_text": self.values.get("supplier_name") or ""}, "fake-1", 5, 6)


@pytest.fixture
def queued(client, signed_in, enqueued):
    client.post("/api/v1/documents", files=[("files", ("a.pdf", samples.pdf(), "application/pdf"))])
    [(tenant_id, job_id)] = enqueued
    enqueued.clear()
    return tenant_id, job_id


@pytest.fixture
def run(queued):
    requeued = []

    def _run(extractor, tenant_id=None, **kwargs):
        return process_job(
            tenant_id or queued[0], queued[1], storage=get_storage(), extractor=extractor,
            enqueue=lambda t, j, countdown=0: requeued.append(countdown), **kwargs,
        )

    _run.requeued = requeued
    return _run


def rows(tenant_id, model):
    with SessionLocal() as db, db.begin():
        set_context(db, tenant_id=tenant_id)
        return list(db.scalars(select(model)))


def state(tenant_id):
    [document], [job] = rows(tenant_id, Document), rows(tenant_id, ProcessingJob)
    return document, job


def test_success_stores_everything(queued, run):
    tenant = queued[0]
    assert run(Fake()) == "succeeded"
    document, job = state(tenant)
    assert (document.status, document.page_count, document.error) == ("completed", 1, None)
    assert (job.status, job.attempts) == ("succeeded", 1)
    [page] = rows(tenant, DocumentPage)
    assert "INV-2041" in page.text
    [extraction] = rows(tenant, Extraction)
    assert (extraction.provider, extraction.model, extraction.prompt_version) == ("fake", "fake-1", "2")
    assert (extraction.input_tokens, extraction.output_tokens) == (5, 6)
    assert extraction.duration_ms >= 0
    [invoice] = rows(tenant, Invoice)
    assert (invoice.invoice_number, invoice.invoice_date, invoice.total) == (
        "INV-2041", date(2026, 3, 5), Decimal("2950.00"))
    assert [(i.line_number, i.description, i.quantity) for i in rows(tenant, InvoiceItem)] == [(1, "Wire", Decimal(10))]


def test_second_delivery_does_nothing(queued, run):
    extractor = Fake()
    assert run(extractor) == "succeeded"
    assert run(extractor) == "skipped"
    assert extractor.calls == 1
    assert len(rows(queued[0], Invoice)) == 1 and len(rows(queued[0], Extraction)) == 1


def test_wrong_tenant_cannot_touch_the_job(queued, run, two_tenants):
    assert run(Fake(), tenant_id=two_tenants["a"][0]) == "skipped"
    assert state(queued[0])[1].status == "queued"


def test_transient_errors_retry_then_give_up(queued, run):
    extractor = Fake(TransientError("OpenAI is busy or unreachable."))
    assert [run(extractor), run(extractor), run(extractor)] == ["retrying", "retrying", "failed"]
    assert run.requeued == [60, 120]
    document, job = state(queued[0])
    assert (document.status, job.attempts) == ("failed", 3)
    assert document.error == "OpenAI is busy or unreachable."


def test_permanent_error_fails_at_once(queued, run):
    assert run(Fake(PermanentError("Nope."))) == "failed"
    assert state(queued[0])[0].error == "Nope." and run.requeued == []


def test_without_configuration_the_job_waits_and_keeps_the_text(queued, run):
    assert run(Fake(NotConfigured("Add a key."))) == "waiting"
    assert state(queued[0])[0].status == "waiting"
    assert len(rows(queued[0], DocumentPage)) == 1
    assert rows(queued[0], Invoice) == []


def test_unexpected_errors_show_a_generic_message(queued, run):
    assert run(Fake(RuntimeError("secret internals"))) == "failed"
    assert state(queued[0])[0].error == "Processing failed unexpectedly."


def test_nul_characters_are_never_stored(queued, run):
    read = lambda data, extension: [Page(1, "embedded", "In\x00voice")]
    assert run(Fake(supplier_name="Sha\x00rma"), read=read) == "succeeded"
    [invoice], [page] = rows(queued[0], Invoice), rows(queued[0], DocumentPage)
    assert (invoice.supplier_name, page.text) == ("Sharma", "Invoice")
    assert "\x00" not in str(rows(queued[0], Extraction)[0].raw)


def test_unusable_values_are_left_empty(queued, run):
    assert run(Fake(total="1e30", cgst="NaN", invoice_date="31/02/2026", supplier_name="  ")) == "succeeded"
    [invoice] = rows(queued[0], Invoice)
    assert (invoice.total, invoice.cgst, invoice.invoice_date, invoice.supplier_name) == (None, None, None, None)


def test_a_superseded_attempt_is_discarded(queued, run, owner_engine):
    tenant = queued[0]

    class Overtaken(Fake):
        def extract(self, text_):
            with owner_engine.begin() as c:
                c.execute(text("select set_config('app.tenant_id', :t, true)"), {"t": str(tenant)})
                c.execute(text("update processing_jobs set attempts = attempts + 1"))
            return super().extract(text_)

    assert run(Overtaken()) == "skipped"
    assert rows(tenant, Invoice) == []


def test_a_job_that_keeps_dying_is_abandoned(queued, run, owner_engine):
    tenant = queued[0]
    with owner_engine.begin() as c:
        c.execute(text("select set_config('app.tenant_id', :t, true)"), {"t": str(tenant)})
        c.execute(text("update processing_jobs set status='running', attempts=3, locked_until=now() - interval '1 second'"))
    extractor = Fake()
    assert run(extractor) == "failed"
    assert extractor.calls == 0 and state(tenant)[0].status == "failed"


def test_a_dead_workers_job_is_taken_over(queued, run, owner_engine):
    tenant = queued[0]
    with owner_engine.begin() as c:
        c.execute(text("select set_config('app.tenant_id', :t, true)"), {"t": str(tenant)})
        c.execute(text("update processing_jobs set status='running', attempts=1, locked_until=now() - interval '1 second'"))
    assert run(Fake()) == "succeeded"
    assert state(tenant)[1].attempts == 2 and len(rows(tenant, Invoice)) == 1


def test_what_was_read_is_normalised(queued, run):
    item = ItemData(**({name: None for name in ItemData.model_fields} | {"description": "Wire", "unit": "nos."}))
    run(Fake(currency="Rs.", document_type="Invoice", invoice_date="05/03/2026", total="₹ 2,950/-",
             supplier_gstin=" 27aapfu0939f1zv ", items=[item]))
    [invoice] = rows(queued[0], Invoice)
    assert (invoice.currency, invoice.document_type, invoice.invoice_date, invoice.total, invoice.supplier_gstin) == (
        "INR", "invoice", date(2026, 3, 5), Decimal("2950.00"), "27AAPFU0939F1ZV")
    assert [i.unit for i in rows(queued[0], InvoiceItem)] == ["NOS"]


def test_a_reading_never_overwrites_an_entered_invoice(queued, run):
    tenant = queued[0]
    [document] = rows(tenant, Document)
    with SessionLocal() as db, db.begin():
        set_context(db, tenant_id=tenant)
        db.add(Invoice(tenant_id=tenant, document_id=document.id, invoice_number="TYPED-1"))
    assert run(Fake()) == "succeeded"
    assert [i.invoice_number for i in rows(tenant, Invoice)] == ["TYPED-1"]
