"""Files attached to an RFQ (drawings, specifications). Stored privately; changed only while the RFQ is a draft."""
import logging
import uuid
from collections.abc import Iterable
from datetime import datetime, timezone

from sqlalchemy import func, select

from app.api.deps import TenantContext
from app.models.tables import AuditLog, RfqAttachment
from app.services import files, rfqs
from app.services.masters import Missing
from app.services.storage import Storage

log = logging.getLogger("docuflow.rfq_attachments")
MAX_ATTACHMENTS = 10


class TooMany(Exception):
    pass


def _audit(context: TenantContext, action: str, rfq_id: uuid.UUID, attachment_id: uuid.UUID) -> None:
    context.db.add(
        AuditLog(
            tenant_id=context.tenant_id,
            user_id=context.user_id,
            action=action,
            detail={"rfq_id": str(rfq_id), "attachment_id": str(attachment_id)},
        )
    )


def add(context: TenantContext, storage: Storage, rfq_id: uuid.UUID, incoming: Iterable[tuple[str, bytes]]):
    """Store each acceptable file. A failed write removes whatever was stored for it."""
    stored: list[str] = []
    try:
        return _add(context, storage, rfq_id, incoming, stored)
    except BaseException:
        context.db.rollback()
        files.discard(storage, context.tenant_id, stored)  # nothing points at these objects any more
        raise


def _add(context, storage, rfq_id, incoming, stored):
    rfqs._draft(context, rfq_id)
    existing = context.db.scalar(
        select(func.count()).select_from(RfqAttachment).where(RfqAttachment.tenant_id == context.tenant_id, RfqAttachment.rfq_id == rfq_id)
    )
    incoming = list(incoming)
    if existing + len(incoming) > MAX_ATTACHMENTS:
        raise TooMany
    accepted, rejected = [], []
    for raw_name, data in incoming:
        name = files.clean_filename(raw_name)
        try:
            extension, content_type = files.sniff(name, data, files.ATTACHMENT_TYPES)
        except files.Rejected as error:
            rejected.append({"filename": name, "reason": error.reason})
            continue
        attachment_id = uuid.uuid4()
        key = storage.put(context.tenant_id, attachment_id, data, content_type, extension, datetime.now(timezone.utc))
        stored.append(key)
        attachment = RfqAttachment(
            id=attachment_id,
            tenant_id=context.tenant_id,
            rfq_id=rfq_id,
            filename=name,
            content_type=content_type,
            size_bytes=len(data),
            storage_key=key,
            uploaded_by=context.user_id,
        )
        context.db.add(attachment)
        _audit(context, "rfq.attachment_added", rfq_id, attachment_id)
        accepted.append(attachment)
    context.db.commit()
    return accepted, rejected


def list_for(context: TenantContext, rfq_id: uuid.UUID) -> list[RfqAttachment]:
    rfqs.find(context, rfq_id)
    return list(
        context.db.scalars(
            select(RfqAttachment)
            .where(RfqAttachment.tenant_id == context.tenant_id, RfqAttachment.rfq_id == rfq_id)
            .order_by(RfqAttachment.created_at, RfqAttachment.filename)
        )
    )


def _one(context: TenantContext, rfq_id: uuid.UUID, attachment_id: uuid.UUID) -> RfqAttachment:
    found = next((a for a in list_for(context, rfq_id) if a.id == attachment_id), None)
    if found is None:
        raise Missing
    return found


def file_url(context: TenantContext, storage: Storage, rfq_id: uuid.UUID, attachment_id: uuid.UUID) -> str:
    return storage.signed_url(context.tenant_id, _one(context, rfq_id, attachment_id).storage_key)


def remove(context: TenantContext, storage: Storage, rfq_id: uuid.UUID, attachment_id: uuid.UUID) -> None:
    rfqs._draft(context, rfq_id)
    attachment = _one(context, rfq_id, attachment_id)
    key = attachment.storage_key
    context.db.delete(attachment)
    _audit(context, "rfq.attachment_removed", rfq_id, attachment_id)
    context.db.commit()
    try:
        storage.delete(context.tenant_id, key)
    except Exception:
        log.exception("a removed attachment's file could not be deleted")
