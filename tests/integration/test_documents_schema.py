import uuid

import pytest
from alembic import command
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError

from app.core.db import SessionLocal, set_context
from app.models.tables import Document, DocumentPage, Extraction, Invoice, InvoiceItem, ProcessingJob

MODELS = (Document, DocumentPage, ProcessingJob, Extraction, Invoice, InvoiceItem)
TABLES = {m.__tablename__ for m in MODELS}


def seed_document(tenant_id, user_id, job_status="queued"):
    """One document with a row in every dependent table."""
    document_id, job_id, invoice_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with SessionLocal() as db, db.begin():
        set_context(db, tenant_id=tenant_id)
        db.add(Document(id=document_id, tenant_id=tenant_id, uploaded_by=user_id, filename="a.pdf",
                        content_type="application/pdf", extension="pdf", size_bytes=1, storage_key="k", status="queued"))
        db.flush()
        db.add(ProcessingJob(id=job_id, tenant_id=tenant_id, document_id=document_id, status=job_status))
        db.add(DocumentPage(tenant_id=tenant_id, document_id=document_id, page_number=1, source="embedded", text="t"))
        db.flush()
        db.add(Extraction(tenant_id=tenant_id, document_id=document_id, job_id=job_id, provider="fake",
                          model="m", prompt_version="1", duration_ms=1, raw={}))
        db.add(Invoice(id=invoice_id, tenant_id=tenant_id, document_id=document_id))
        db.flush()
        db.add(InvoiceItem(tenant_id=tenant_id, invoice_id=invoice_id, line_number=1))
    return document_id, job_id


def test_new_tables_force_rls(migrated, owner_engine):
    with owner_engine.connect() as c:
        rows = c.execute(
            text("select relname from pg_class where relrowsecurity and relforcerowsecurity and relname = any(:t)"),
            {"t": list(TABLES)},
        ).scalars()
        assert set(rows) == TABLES


@pytest.mark.parametrize("model", MODELS)
def test_other_tenant_rows_invisible(two_tenants, model):
    (tenant_a, user_a), (tenant_b, user_b) = two_tenants["a"], two_tenants["b"]
    seed_document(tenant_a, user_a)
    seed_document(tenant_b, user_b)
    with SessionLocal() as db, db.begin():
        set_context(db, tenant_id=tenant_a)
        assert set(db.scalars(select(model.tenant_id))) == {tenant_a}


def test_cannot_reference_another_tenants_document(two_tenants):
    (tenant_a, user_a), (tenant_b, user_b) = two_tenants["a"], two_tenants["b"]
    document_b, _ = seed_document(tenant_b, user_b)
    with pytest.raises(IntegrityError):
        with SessionLocal() as db, db.begin():
            set_context(db, tenant_id=tenant_a)
            db.add(ProcessingJob(tenant_id=tenant_a, document_id=document_b, status="queued"))


@pytest.mark.parametrize("duplicate", ["invoice", "active_job"])
def test_one_invoice_and_one_active_job_per_document(two_tenants, duplicate):
    tenant_a, user_a = two_tenants["a"]
    document_id, _ = seed_document(tenant_a, user_a)
    with pytest.raises(IntegrityError):
        with SessionLocal() as db, db.begin():
            set_context(db, tenant_id=tenant_a)
            if duplicate == "invoice":
                db.add(Invoice(tenant_id=tenant_a, document_id=document_id))
            else:
                db.add(ProcessingJob(tenant_id=tenant_a, document_id=document_id, status="retrying"))


def test_stale_jobs_finds_only_stuck_work_across_tenants(two_tenants, owner_engine):
    (tenant_a, user_a), (tenant_b, user_b) = two_tenants["a"], two_tenants["b"]
    _, old_queued = seed_document(tenant_a, user_a)
    _, dead_running = seed_document(tenant_b, user_b, "running")
    seed_document(tenant_a, user_a)  # fresh queued
    _, live_running = seed_document(tenant_b, user_b, "running")
    with owner_engine.begin() as c:
        for tenant, job, column, value in (
            (tenant_a, old_queued, "updated_at", "now() - interval '11 minutes'"),
            (tenant_b, dead_running, "locked_until", "now() - interval '1 minute'"),
            (tenant_b, live_running, "locked_until", "now() + interval '1 minute'"),
        ):
            c.execute(text("select set_config('app.tenant_id', :t, true)"), {"t": str(tenant)})
            c.execute(text(f"update processing_jobs set {column} = {value} where id = :j"), {"j": job})
    with SessionLocal() as db, db.begin():
        found = {tuple(r) for r in db.execute(text("select tenant_id, job_id from stale_jobs()"))}
    assert found == {(tenant_a, old_queued), (tenant_b, dead_running)}


def test_upgrade_from_clean_database_includes_documents(alembic_config, owner_engine, migrated):
    command.downgrade(alembic_config, "base")
    command.upgrade(alembic_config, "head")
    assert TABLES <= set(inspect(owner_engine).get_table_names())
