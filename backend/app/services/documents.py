import hashlib
import uuid
from collections.abc import Iterable
from datetime import datetime, timezone

from app.api.deps import TenantContext
from app.core import queue
from app.models.tables import AuditLog, Document, ProcessingJob
from app.services import files
from app.services.storage import Storage


def upload(
    context: TenantContext, storage: Storage, incoming: Iterable[tuple[str, bytes]]
) -> tuple[list[Document], list[dict]]:
    """Store each acceptable file and queue it. Commits, then enqueues."""
    db, tenant_id = context.db, context.tenant_id
    accepted: list[Document] = []
    jobs: list[uuid.UUID] = []
    rejected: list[dict] = []
    for raw_name, data in incoming:
        name = files.clean_filename(raw_name)
        try:
            extension, content_type = files.sniff(name, data)
        except files.Rejected as error:
            rejected.append({"filename": name, "reason": error.reason})
            continue
        document_id, job_id = uuid.uuid4(), uuid.uuid4()
        key = storage.put(tenant_id, document_id, data, content_type, extension, datetime.now(timezone.utc))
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
        )
        db.add(document)
        db.flush()
        db.add(ProcessingJob(id=job_id, tenant_id=tenant_id, document_id=document_id, status="queued"))
        db.add(
            AuditLog(
                tenant_id=tenant_id,
                user_id=context.user_id,
                action="document.uploaded",
                detail={"document_id": str(document_id), "sha256": hashlib.sha256(data).hexdigest()},
            )
        )
        accepted.append(document)
        jobs.append(job_id)
    db.commit()
    # Only after the commit, or the worker could look before the row exists.
    for job_id in jobs:
        queue.enqueue(tenant_id, job_id)
    return accepted, rejected
