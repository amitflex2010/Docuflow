"""The queue of differences between invoices and what was ordered and received.

Someone who may not see prices (warehouse, quality) sees only the quantity differences assigned to their team."""
import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select

from app.api.deps import TenantContext
from app.models.tables import (
    AuditLog, Document, ExceptionNote, Invoice, MatchException, PurchaseOrder, Supplier, User,
)
from app.processing.matching import QUANTITY_TYPES
from app.services import files, matching
from app.services.masters import Missing
from app.services.storage import Storage

MAX_NOTES = 50


class Invalid(Exception):
    pass


class Conflict(Exception):
    pass


def _priced(context: TenantContext) -> bool:
    return "purchase_orders.read" in context.permissions


def _teams(context: TenantContext) -> list[str]:
    mine = {"receipts.record": "warehouse", "inspections.record": "qc"}
    return [team for permission, team in mine.items() if permission in context.permissions]


def _query(context: TenantContext):
    """Exceptions of confirmed invoices that this person may see, with what names them."""
    query = (
        select(MatchException, Document, PurchaseOrder.number, Supplier.name, Invoice.invoice_number)
        .join(Document, (Document.tenant_id == MatchException.tenant_id) & (Document.id == MatchException.document_id))
        .join(PurchaseOrder, (PurchaseOrder.tenant_id == Document.tenant_id) & (PurchaseOrder.id == Document.order_id))
        .join(Supplier, (Supplier.tenant_id == PurchaseOrder.tenant_id) & (Supplier.id == PurchaseOrder.supplier_id))
        .outerjoin(Invoice, (Invoice.tenant_id == Document.tenant_id) & (Invoice.document_id == Document.id))
        .where(MatchException.tenant_id == context.tenant_id, MatchException.status != "closed",
               Document.review_status == "reviewed")
    )
    if not _priced(context):
        query = query.where(MatchException.type.in_(QUANTITY_TYPES), MatchException.team.in_(_teams(context)))
    return query


def _item(context: TenantContext, row) -> dict:
    found, document, order_number, supplier_name, invoice_number = row
    keys = ("id", "type", "line", "message", "team", "status", "acceptable", "fingerprint", "decided_note", "created_at")
    return {name: getattr(found, name) for name in keys} | {
        "order_number": order_number, "supplier_name": supplier_name, "invoice_number": invoice_number,
        "document_id": document.id if _priced(context) else None,
        "filename": document.filename if _priced(context) else None,
        "can_accept": found.acceptable and found.status == "open" and "exceptions.accept" in context.permissions,
    }


def queue(context: TenantContext, everything: bool) -> list[dict]:
    query = _query(context)
    if not everything:
        query = query.where(MatchException.status == "open", Document.match_status == "exception")
    rows = context.db.execute(query.order_by(MatchException.created_at, MatchException.id).limit(500))
    return [_item(context, row) for row in rows]


def _row(context: TenantContext, exception_id: uuid.UUID):
    row = context.db.execute(_query(context).where(MatchException.id == exception_id)).first()
    if row is None:
        raise Missing
    return row


def _notes(context: TenantContext, exception_id: uuid.UUID) -> list[dict]:
    rows = context.db.execute(
        select(ExceptionNote, User.full_name).outerjoin(User, User.id == ExceptionNote.user_id)
        .where(ExceptionNote.tenant_id == context.tenant_id, ExceptionNote.exception_id == exception_id)
        .order_by(ExceptionNote.created_at))
    return [{"id": n.id, "kind": n.kind, "note": n.note, "filename": n.filename, "by": name, "at": n.created_at}
            for n, name in rows]


def detail(context: TenantContext, exception_id: uuid.UUID) -> dict:
    return _item(context, _row(context, exception_id)) | {"notes": _notes(context, exception_id)}


def _record(context: TenantContext, found: MatchException, kind: str, note: str, action: str, **file) -> None:
    context.db.add(ExceptionNote(tenant_id=context.tenant_id, exception_id=found.id, user_id=context.user_id,
                                 kind=kind, note=note, **file))
    context.db.add(AuditLog(tenant_id=context.tenant_id, user_id=context.user_id, action=action,
                            detail={"exception_id": str(found.id), "document_id": str(found.document_id), "note": note}))


def add_note(context: TenantContext, storage: Storage, exception_id: uuid.UUID, note: str,
             upload: tuple[str, bytes] | None) -> None:
    note = note.strip()
    if not note or len(note) > 2000:
        raise Invalid("Write a note of up to 2000 characters.")
    found = _row(context, exception_id)[0]
    count = context.db.scalar(select(func.count()).select_from(ExceptionNote).where(
        ExceptionNote.tenant_id == context.tenant_id, ExceptionNote.exception_id == exception_id))
    if count >= MAX_NOTES:
        raise Invalid("This difference already has as many notes as it can take.")
    file, key = {}, None
    if upload is not None:
        name = files.clean_filename(upload[0])
        extension, content_type = files.sniff(name, upload[1], files.ATTACHMENT_TYPES)
        key = storage.put(context.tenant_id, uuid.uuid4(), upload[1], content_type, extension, datetime.now(timezone.utc))
        file = {"filename": name, "content_type": content_type, "size_bytes": len(upload[1]), "storage_key": key}
    try:
        _record(context, found, "note", note, "exception.noted", **file)
        context.db.commit()
    except BaseException:
        context.db.rollback()
        if key:
            files.discard(storage, context.tenant_id, [key])
        raise


def file_url(context: TenantContext, storage: Storage, exception_id: uuid.UUID, note_id: uuid.UUID) -> str:
    _row(context, exception_id)
    key = context.db.scalar(select(ExceptionNote.storage_key).where(
        ExceptionNote.tenant_id == context.tenant_id, ExceptionNote.exception_id == exception_id, ExceptionNote.id == note_id))
    if key is None:
        raise Missing
    return storage.signed_url(context.tenant_id, key)


def _locked(context: TenantContext, exception_id: uuid.UUID) -> tuple[MatchException, Document]:
    """The exception as it is once its order is ours: a rematch may have been changing it."""
    order_id = _row(context, exception_id)[1].order_id
    context.db.execute(select(PurchaseOrder.id).where(
        PurchaseOrder.tenant_id == context.tenant_id, PurchaseOrder.id == order_id).with_for_update())
    found, document, *_ = _row(context, exception_id)
    context.db.refresh(found)
    return found, document


def assign(context: TenantContext, exception_id: uuid.UUID, team: str) -> dict:
    found, _ = _locked(context, exception_id)
    if team in ("warehouse", "qc") and found.type not in QUANTITY_TYPES:
        raise Invalid("Only quantity differences can go to the warehouse or quality: the others show prices.")
    before = _item(context, _row(context, exception_id))
    found.team = team
    _record(context, found, "assigned", team, "exception.assigned")
    context.db.commit()
    return before | {"team": team, "notes": _notes(context, exception_id)}  # they may not be able to see it any more


def accept(context: TenantContext, exception_id: uuid.UUID, note: str, fingerprint: str) -> dict:
    note = note.strip()
    if not note:
        raise Invalid("Say why the difference is accepted.")
    found, document = _locked(context, exception_id)
    if not found.acceptable:
        raise Invalid("This cannot be accepted. Correct the invoice, fix the record, or reject the invoice.")
    if found.status != "open" or found.fingerprint != fingerprint:
        raise Conflict("The figures changed since you looked. Reload and check again.")
    found.status, found.decided_by, found.decided_note, found.decided_at = "accepted", context.user_id, note, func.now()
    _record(context, found, "accepted", note, "exception.accepted")
    matching.rematch(context, document.order_id)
    context.db.commit()
    return detail(context, exception_id)
