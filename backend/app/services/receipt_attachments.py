"""Files on a receipt or on one of its inspections. Stored privately; never read by the server."""
import uuid
from collections.abc import Iterable
from datetime import datetime, timezone

from sqlalchemy import func, select

from app.api.deps import TenantContext
from app.models.tables import AuditLog, ReceiptAttachment
from app.services import files, receipts, rfqs
from app.services.masters import Missing
from app.services.storage import Storage

MAX_ATTACHMENTS = 10


class TooMany(Exception):
    pass


def _audit(context: TenantContext, action: str, attachment: ReceiptAttachment) -> None:
    context.db.add(AuditLog(tenant_id=context.tenant_id, user_id=context.user_id, action=action,
                            detail={"receipt_id": str(attachment.receipt_id), "attachment_id": str(attachment.id)}))


def _query(context: TenantContext, receipt_id: uuid.UUID, inspection_id: uuid.UUID | None):
    """A receipt's own files, or those of one inspection of it."""
    return select(ReceiptAttachment).where(
        ReceiptAttachment.tenant_id == context.tenant_id, ReceiptAttachment.receipt_id == receipt_id,
        ReceiptAttachment.inspection_id == inspection_id,
    )


def list_for(context: TenantContext, receipt_id: uuid.UUID, inspection_id: uuid.UUID | None = None) -> list[ReceiptAttachment]:
    receipts._find(context, receipt_id)
    return list(context.db.scalars(_query(context, receipt_id, inspection_id).order_by(ReceiptAttachment.created_at)))


def add(context: TenantContext, storage: Storage, receipt_id: uuid.UUID, incoming: Iterable[tuple[str, bytes]],
        inspection_id: uuid.UUID | None = None) -> tuple[list[ReceiptAttachment], list[dict]]:
    """Store each acceptable file. A failed write removes whatever was stored for it."""
    stored: list[str] = []
    try:
        return _add(context, storage, receipt_id, list(incoming), inspection_id, stored)
    except BaseException:
        context.db.rollback()
        files.discard(storage, context.tenant_id, stored)  # nothing points at these objects any more
        raise


def _add(context, storage, receipt_id, incoming, inspection_id, stored):
    _, receipt = receipts.locked(context, receipt_id)
    if receipt.status not in ("draft", "posted"):
        raise rfqs.WrongState
    existing = context.db.scalar(select(func.count()).select_from(_query(context, receipt_id, inspection_id).subquery()))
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
        attachment = ReceiptAttachment(
            id=attachment_id, tenant_id=context.tenant_id, receipt_id=receipt_id, inspection_id=inspection_id, filename=name,
            content_type=content_type, size_bytes=len(data), storage_key=key, uploaded_by=context.user_id)
        context.db.add(attachment)
        _audit(context, "receipt.attachment_added", attachment)
        accepted.append(attachment)
    context.db.commit()
    return accepted, rejected


def _one(context: TenantContext, receipt_id: uuid.UUID, attachment_id: uuid.UUID) -> ReceiptAttachment:
    found = context.db.scalar(select(ReceiptAttachment).where(
        ReceiptAttachment.tenant_id == context.tenant_id, ReceiptAttachment.receipt_id == receipt_id,
        ReceiptAttachment.id == attachment_id))
    if found is None:
        raise Missing
    return found


def file_url(context: TenantContext, storage: Storage, receipt_id: uuid.UUID, attachment_id: uuid.UUID) -> str:
    return storage.signed_url(context.tenant_id, _one(context, receipt_id, attachment_id).storage_key)


def remove(context: TenantContext, storage: Storage, receipt_id: uuid.UUID, attachment_id: uuid.UUID) -> None:
    _, receipt = receipts.locked(context, receipt_id)
    attachment = _one(context, receipt_id, attachment_id)
    if receipt.status != "draft" or attachment.inspection_id:
        raise rfqs.WrongState
    key = attachment.storage_key
    _audit(context, "receipt.attachment_removed", attachment)
    context.db.delete(attachment)
    context.db.commit()
    files.discard(storage, context.tenant_id, [key])
