import hashlib
import uuid

import pytest
from alembic import command
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

import samples
from app.core.db import SessionLocal, set_context
from app.models.tables import Document, InvoiceChange


def upload(client, data=None):
    response = client.post("/api/v1/documents", files=[("files", ("a.pdf", data or samples.pdf(), "application/pdf"))])
    return uuid.UUID(response.json()["documents"][0]["id"])


def test_upload_records_the_file_hash(client, signed_in, enqueued):
    data = samples.pdf()  # each call writes its own timestamp
    document_id = upload(client, data)
    with SessionLocal() as db, db.begin():
        set_context(db, tenant_id=uuid.UUID(signed_in["tenant_id"]))
        document = db.get(Document, document_id)
        assert document.sha256 == hashlib.sha256(data).hexdigest()
        assert (document.source, document.review_status, document.edit_version) == ("internal", "pending", 1)


def test_the_original_reading_cannot_be_updated(two_tenants):
    with pytest.raises(DBAPIError, match="permission denied"):
        with SessionLocal() as db, db.begin():
            set_context(db, tenant_id=two_tenants["a"][0])
            db.execute(text("update extractions set model = 'x'"))


def test_changes_are_append_only_and_tenant_bound(client, signed_in, enqueued, two_tenants):
    tenant = uuid.UUID(signed_in["tenant_id"])
    document_id = upload(client)
    with SessionLocal() as db, db.begin():
        set_context(db, tenant_id=tenant)
        db.add(InvoiceChange(tenant_id=tenant, document_id=document_id, field="total", before="1.00", after="2.00"))
    with SessionLocal() as db, db.begin():
        set_context(db, tenant_id=two_tenants["b"][0])
        assert list(db.scalars(select(InvoiceChange))) == []
    for statement in ("update invoice_changes set field = 'x'", "delete from invoice_changes"):
        with pytest.raises(DBAPIError, match="permission denied"):
            with SessionLocal() as db, db.begin():
                set_context(db, tenant_id=tenant)
                db.execute(text(statement))
    # Another organization cannot attach a change to this document.
    with pytest.raises(DBAPIError):
        with SessionLocal() as db, db.begin():
            set_context(db, tenant_id=two_tenants["b"][0])
            db.add(InvoiceChange(tenant_id=two_tenants["b"][0], document_id=document_id, field="total"))


def test_upgrade_backfills_hashes(alembic_config, owner_engine, migrated):
    command.downgrade(alembic_config, "0033")
    tenant, document = uuid.uuid4(), uuid.uuid4()
    try:
        with owner_engine.begin() as c:
            c.execute(text("select set_config('app.tenant_id', :t, true)"), {"t": str(tenant)})
            c.execute(text("insert into tenants (id, name) values (:t, 'T')"), {"t": tenant})
            c.execute(text("insert into documents (id, tenant_id, filename, content_type, extension, size_bytes, storage_key, status) "
                           "values (:d, :t, 'a.pdf', 'application/pdf', 'pdf', 1, 'k', 'completed')"), {"d": document, "t": tenant})
            c.execute(text("insert into audit_logs (tenant_id, action, detail) values (:t, 'document.uploaded', "
                           "jsonb_build_object('document_id', cast(:d as text), 'sha256', 'abc'))"), {"t": tenant, "d": str(document)})
    finally:
        command.upgrade(alembic_config, "head")
    with owner_engine.begin() as c:
        c.execute(text("select set_config('app.tenant_id', :t, true)"), {"t": str(tenant)})
        assert c.scalar(text("select sha256 from documents where id = :d"), {"d": document}) == "abc"
        forced = c.execute(text("select relforcerowsecurity from pg_class where relname in ('documents', 'audit_logs')")).scalars().all()
        assert forced == [True, True]
        c.execute(text("truncate tenants cascade"))
