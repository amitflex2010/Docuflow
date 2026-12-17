"""Files attached to a requisition. Stored privately; never read or processed by the server."""
import logging
import uuid
from collections.abc import Iterable
from datetime import datetime, timezone

from sqlalchemy import func, select

from app.api.deps import TenantContext
from app.models.tables import AuditLog, RequisitionAttachment
from app.services import files, requisitions
from app.services.masters import Missing
from app.services.storage import Storage

log = logging.getLogger("docuflow.attachments")
MAX_ATTACHMENTS = 10


class TooMany(Exception):
    pass


def _editable_by_me(context: TenantContext, requisition_id: uuid.UUID):
    requisition = requisitions._own_editable(context, requisition_id)
    if requisition.status not in requisitions.EDITABLE:
        raise requisitions.WrongState
    return requisition


def _audit(context: TenantContext, action: str, requisition_id: uuid.UUID, attachment_id: uuid.UUID) -> None:
    context.db.add(
        AuditLog(
            tenant_id=context.tenant_id,
            user_id=context.user_id,
            action=action,
            detail={"requisition_id": str(requisition_id), "attachment_id": str(attachment_id)},
        )
    )


def add(
    context: TenantContext, storage: Storage, requisition_id: uuid.UUID, incoming: Iterable[tuple[str, bytes]]
) -> tuple[list[RequisitionAttachment], list[dict]]:
    """Store each acceptable file. A failed write removes whatever was stored for it."""
    stored: list[str] = []
    try:
        return _add(context, storage, requisition_id, incoming, stored)
    except BaseException:
        context.db.rollback()
        files.discard(storage, context.tenant_id, stored)  # nothing points at these objects any more
        raise


def _add(context, storage, requisition_id, incoming, stored):
    _editable_by_me(context, requisition_id)
    existing = context.db.scalar(
        select(func.count())
        .select_from(RequisitionAttachment)
        .where(RequisitionAttachment.tenant_id == context.tenant_id, RequisitionAttachment.requisition_id == requisition_id)
    )
    incoming = list(incoming)
    if existing + len(incoming) > MAX_ATTACHMENTS:
        raise TooMany
    accepted: list[RequisitionAttachment] = []
    rejected: list[dict] = []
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
        attachment = RequisitionAttachment(
            id=attachment_id,
            tenant_id=context.tenant_id,
            requisition_id=requisition_id,
            filename=name,
            content_type=content_type,
            size_bytes=len(data),
            storage_key=key,
            uploaded_by=context.user_id,
        )
        context.db.add(attachment)
        _audit(context, "requisition.attachment_added", requisition_id, attachment_id)
        accepted.append(attachment)
    context.db.commit()
    return accepted, rejected


def list_for(context: TenantContext, requisition_id: uuid.UUID) -> list[RequisitionAttachment]:
    requisitions.find(context, requisition_id)
    return list(
        context.db.scalars(
            select(RequisitionAttachment)
            .where(RequisitionAttachment.tenant_id == context.tenant_id, RequisitionAttachment.requisition_id == requisition_id)
            .order_by(RequisitionAttachment.created_at, RequisitionAttachment.filename)
        )
    )


def _one(context: TenantContext, requisition_id: uuid.UUID, attachment_id: uuid.UUID) -> RequisitionAttachment:
    found = next((a for a in list_for(context, requisition_id) if a.id == attachment_id), None)
    if found is None:
        raise Missing
    return found


def file_url(context: TenantContext, storage: Storage, requisition_id: uuid.UUID, attachment_id: uuid.UUID) -> str:
    attachment = _one(context, requisition_id, attachment_id)
    return storage.signed_url(context.tenant_id, attachment.storage_key)


def remove(context: TenantContext, storage: Storage, requisition_id: uuid.UUID, attachment_id: uuid.UUID) -> None:
    _editable_by_me(context, requisition_id)
    attachment = _one(context, requisition_id, attachment_id)
    key = attachment.storage_key
    context.db.delete(attachment)
    _audit(context, "requisition.attachment_removed", requisition_id, attachment_id)
    context.db.commit()
    # After the commit: if this fails the row is already gone, and a stray file is the lesser harm.
    try:
        storage.delete(context.tenant_id, key)
    except Exception:
        log.exception("a removed attachment's file could not be deleted")
