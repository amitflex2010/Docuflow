import hashlib
import uuid
from collections.abc import Iterable
from datetime import datetime, timezone

from sqlalchemy import select, text

from app.api.deps import TenantContext
from app.core import queue
from app.models.tables import AuditLog, Document, Invoice, InvoiceItem, ProcessingJob
from app.services import files
from app.services.storage import Storage


def _already_uploaded(context: TenantContext, digest: str) -> str | None:
    """The name of a live document with this exact content, if this organization has one.

    The digest is already in the audit log from each upload, so no new column is needed.
    A failed or rejected document does not count: uploading it again is the natural retry."""
    return context.db.scalar(
        text(
            "SELECT d.filename FROM audit_logs a JOIN documents d ON d.id = (a.detail->>'document_id')::uuid "
            "AND d.tenant_id = a.tenant_id WHERE a.tenant_id = :t AND a.action = 'document.uploaded' "
            "AND a.detail->>'sha256' = :h AND d.status <> 'failed' AND d.review_status <> 'rejected' LIMIT 1"
        ),
        {"t": context.tenant_id, "h": digest},
    )


def upload(
    context: TenantContext, storage: Storage, incoming: Iterable[tuple[str, bytes]]
) -> tuple[list[Document], list[dict]]:
    """Store each acceptable file and queue it. Commits, then enqueues."""
    db, tenant_id = context.db, context.tenant_id
    accepted: list[Document] = []
    jobs: list[uuid.UUID] = []
    rejected: list[dict] = []
    seen: dict[str, str] = {}
    stored: list[str] = []
    try:
        return _store_all(context, storage, incoming, accepted, jobs, rejected, seen, stored)
    except BaseException:
        db.rollback()
        files.discard(storage, tenant_id, stored)  # nothing points at these objects any more
        raise


def _store_all(context, storage, incoming, accepted, jobs, rejected, seen, stored):
    db, tenant_id = context.db, context.tenant_id
    for raw_name, data in incoming:
        name = files.clean_filename(raw_name)
        try:
            extension, content_type = files.sniff(name, data)
        except files.Rejected as error:
            rejected.append({"filename": name, "reason": error.reason})
            continue
        digest = hashlib.sha256(data).hexdigest()
        earlier = seen.get(digest) or _already_uploaded(context, digest)
        if earlier:
            rejected.append({"filename": name, "reason": f"This file was already uploaded as {earlier}."})
            continue
        seen[digest] = name
        document_id, job_id = uuid.uuid4(), uuid.uuid4()
        key = storage.put(tenant_id, document_id, data, content_type, extension, datetime.now(timezone.utc))
        stored.append(key)
        document = Document(
            id=document_id,
            tenant_id=tenant_id,
            uploaded_by=context.user_id,
            filename=name,
            content_type=content_type,
            extension=extension,
            size_bytes=len(data),
            storage_key=key,
            status="queued",
            sha256=digest,
        )
        db.add(document)
        db.flush()
        db.add(ProcessingJob(id=job_id, tenant_id=tenant_id, document_id=document_id, status="queued"))
        db.add(
            AuditLog(
                tenant_id=tenant_id,
                user_id=context.user_id,
                action="document.uploaded",
                detail={"document_id": str(document_id), "sha256": digest},
            )
        )
        accepted.append(document)
        jobs.append(job_id)
    db.commit()
    # Only after the commit, or the worker could look before the row exists.
    for job_id in jobs:
        queue.enqueue(tenant_id, job_id)
    return accepted, rejected


class NotRetryable(Exception):
    pass


def _find(context: TenantContext, document_id: uuid.UUID, lock: bool = False) -> Document | None:
    query = select(Document).where(Document.tenant_id == context.tenant_id, Document.id == document_id)
    return context.db.scalar(query.with_for_update() if lock else query)


def recent(context: TenantContext, limit: int = 100) -> list[Document]:
    query = select(Document).where(Document.tenant_id == context.tenant_id)
    return list(context.db.scalars(query.order_by(Document.created_at.desc()).limit(limit)))


def detail(context: TenantContext, document_id: uuid.UUID) -> dict | None:
    document = _find(context, document_id)
    if document is None:
        return None
    db, tenant_id = context.db, context.tenant_id
    jobs = db.scalars(
        select(ProcessingJob)
        .where(ProcessingJob.tenant_id == tenant_id, ProcessingJob.document_id == document_id)
        .order_by(ProcessingJob.created_at)
    )
    invoice = db.scalar(select(Invoice).where(Invoice.tenant_id == tenant_id, Invoice.document_id == document_id))
    if invoice is not None:
        items = db.scalars(
            select(InvoiceItem)
            .where(InvoiceItem.tenant_id == tenant_id, InvoiceItem.invoice_id == invoice.id)
            .order_by(InvoiceItem.line_number)
        )
        invoice = {c.name: getattr(invoice, c.name) for c in Invoice.__table__.columns} | {"items": list(items)}
    return {"document": document, "jobs": list(jobs), "invoice": invoice}


def file_url(context: TenantContext, storage: Storage, document_id: uuid.UUID) -> str | None:
    document = _find(context, document_id)
    if document is None:
        return None
    url = storage.signed_url(context.tenant_id, document.storage_key)
    _audit(context, "document.file_opened", document_id)
    context.db.commit()
    return url


def retry(context: TenantContext, document_id: uuid.UUID) -> bool:
    """Queue a failed or waiting document again. False if there is no such document."""
    document = _find(context, document_id, lock=True)
    if document is None:
        return False
    # A new reading would compete with what a person entered, or reopen a finished review.
    entered = context.db.scalar(select(Invoice.id).where(Invoice.tenant_id == context.tenant_id, Invoice.document_id == document_id))
    if document.status not in ("failed", "waiting") or entered or document.review_status != "pending":
        raise NotRetryable
    job_id = uuid.uuid4()
    document.status, document.error = "queued", None
    context.db.add(ProcessingJob(id=job_id, tenant_id=context.tenant_id, document_id=document_id, status="queued"))
    _audit(context, "document.retried", document_id)
    context.db.commit()
    queue.enqueue(context.tenant_id, job_id)
    return True


def _audit(context: TenantContext, action: str, document_id: uuid.UUID) -> None:
    context.db.add(
        AuditLog(tenant_id=context.tenant_id, user_id=context.user_id, action=action,
                 detail={"document_id": str(document_id)})
    )
