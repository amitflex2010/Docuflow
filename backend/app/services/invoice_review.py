"""A person checks what was read from an invoice: which order it belongs to, what needs correcting,
and whether it is accepted or rejected. The AI's own reading is kept as it was."""
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

from sqlalchemy import delete, func, select, text

from app.api.deps import TenantContext
from app.core.config import settings
from app.models.tables import (
    AuditLog, Document, Extraction, Invoice, InvoiceChange, InvoiceItem, PurchaseOrder, Supplier, User,
)
from app.processing.invoice_checks import check
from app.processing.schema import to_currency, to_gstin, to_unit

INDIA = timezone(timedelta(hours=5, minutes=30))
ITEM_FIELDS = ("description", "hsn_sac", "quantity", "unit", "unit_price", "discount", "tax_rate", "line_total",
               "order_line", "is_freight")
BEING_READ = ("queued", "processing")


class Invalid(Exception):
    pass


class Conflict(Exception):
    pass


STALE = "Someone else changed this invoice. Reload it and try again."

# Orders an invoice may be for: the supplier accepted a version at some time, and the order was not cancelled.
ORDERS = """SELECT o.id, o.number, s.name AS supplier_name, o.supplier_id FROM purchase_orders o
    JOIN suppliers s ON s.tenant_id = o.tenant_id AND s.id = o.supplier_id
    WHERE o.tenant_id = :t AND o.status <> 'cancelled' AND EXISTS (SELECT 1 FROM po_acknowledgements a
        WHERE a.tenant_id = o.tenant_id AND a.order_id = o.id AND a.decision = 'accepted')"""


def _key(column: str) -> str:
    return f"NULLIF(regexp_replace(upper({column}), '[^A-Z0-9]', '', 'g'), '')"


# Worked out when read, so it follows every correction and rejection. Two linked suppliers are never each other's duplicate.
DUPLICATES = f"""SELECT d.id, o.filename FROM documents d
    JOIN invoices i ON i.tenant_id = d.tenant_id AND i.document_id = d.id
    JOIN invoices j ON j.tenant_id = i.tenant_id AND j.document_id <> i.document_id
    JOIN documents o ON o.tenant_id = j.tenant_id AND o.id = j.document_id
    WHERE d.tenant_id = :t AND d.id = ANY(:ids) AND o.review_status <> 'rejected'
      AND {_key('i.invoice_number')} = {_key('j.invoice_number')}
      AND NOT COALESCE(d.supplier_id <> o.supplier_id, false)
      AND (d.supplier_id = o.supplier_id OR upper(i.supplier_gstin) = upper(j.supplier_gstin)
           OR {_key('i.supplier_name')} = {_key('j.supplier_name')})
    ORDER BY o.created_at"""


def orders(context: TenantContext) -> list[dict]:
    rows = context.db.execute(text(ORDERS + " ORDER BY o.number DESC"), {"t": context.tenant_id})
    return [{"id": r.id, "number": r.number, "supplier_name": r.supplier_name} for r in rows]


def duplicates(context: TenantContext, ids: list[uuid.UUID]) -> dict[uuid.UUID, list[str]]:
    found: dict[uuid.UUID, list[str]] = {}
    for row in context.db.execute(text(DUPLICATES), {"t": context.tenant_id, "ids": ids}):
        found.setdefault(row.id, []).append(row.filename)
    return found


def _names(context: TenantContext, model, column, ids) -> dict:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    query = select(model.id, column).where(model.tenant_id == context.tenant_id, model.id.in_(ids))
    return dict(context.db.execute(query).all())


def rows(context: TenantContext, documents: list[Document]) -> list[dict]:
    """The list screen's rows."""
    suppliers = _names(context, Supplier, Supplier.name, [d.supplier_id for d in documents])
    numbers = _names(context, PurchaseOrder, PurchaseOrder.number, [d.order_id for d in documents])
    flagged = duplicates(context, [d.id for d in documents])
    return [
        {c.name: getattr(d, c.name) for c in Document.__table__.columns}
        | {"supplier_name": suppliers.get(d.supplier_id), "order_number": numbers.get(d.order_id),
           "possible_duplicate": d.id in flagged and d.review_status != "rejected"}
        for d in documents
    ]


def _invoice(context: TenantContext, document_id: uuid.UUID) -> Invoice | None:
    return context.db.scalar(select(Invoice).where(Invoice.tenant_id == context.tenant_id, Invoice.document_id == document_id))


def items_of(context: TenantContext, invoice: Invoice | None) -> list[dict]:
    if invoice is None:
        return []
    found = context.db.scalars(
        select(InvoiceItem).where(InvoiceItem.tenant_id == context.tenant_id, InvoiceItem.invoice_id == invoice.id)
        .order_by(InvoiceItem.line_number)
    )
    return [{name: getattr(item, name) for name in ITEM_FIELDS} for item in found]


def _values(invoice: Invoice) -> dict:
    return {c.name: getattr(invoice, c.name) for c in Invoice.__table__.columns}


def _order(context: TenantContext, order_id: uuid.UUID | None) -> PurchaseOrder | None:
    if order_id is None:
        return None
    return context.db.scalar(select(PurchaseOrder).where(PurchaseOrder.tenant_id == context.tenant_id, PurchaseOrder.id == order_id))


def _checks(context: TenantContext, document: Document) -> list[dict]:
    invoice = _invoice(context, document.id)
    order = _order(context, document.order_id)
    supplier = None
    if document.supplier_id:
        supplier = context.db.scalar(select(Supplier).where(Supplier.tenant_id == context.tenant_id, Supplier.id == document.supplier_id))
    return check(
        None if invoice is None else _values(invoice), items_of(context, invoice),
        order_number=order.number if order else None, order_cancelled=bool(order and order.status == "cancelled"),
        master_gstin=supplier.gstin if supplier else None,
        duplicates=duplicates(context, [document.id]).get(document.id, []), today=datetime.now(INDIA).date(),
    )


def _cost(extraction: Extraction) -> str | None:
    try:
        rates = Decimal(settings.ai_input_usd_per_mtok), Decimal(settings.ai_output_usd_per_mtok)
    except InvalidOperation:
        return None
    if extraction.input_tokens is None or extraction.output_tokens is None:
        return None
    cost = (extraction.input_tokens * rates[0] + extraction.output_tokens * rates[1]) / 1_000_000
    return str(cost.quantize(Decimal("0.000001")))


def extras(context: TenantContext, document: Document) -> dict:
    """What the review screen needs beside the file and the values."""
    from app.services import matching  # matching reads this module, so the import waits until it is needed
    order = _order(context, document.order_id)
    supplier = _names(context, Supplier, Supplier.name, [document.supplier_id]).get(document.supplier_id)
    extraction = context.db.scalar(select(Extraction).where(Extraction.tenant_id == context.tenant_id, Extraction.document_id == document.id))
    changes = context.db.execute(
        select(InvoiceChange, User.full_name).outerjoin(User, User.id == InvoiceChange.user_id)
        .where(InvoiceChange.tenant_id == context.tenant_id, InvoiceChange.document_id == document.id)
        .order_by(InvoiceChange.created_at, InvoiceChange.field)
    )
    reading = None
    if extraction is not None:
        names = ("model", "prompt_version", "duration_ms", "input_tokens", "output_tokens")
        reading = {name: getattr(extraction, name) for name in names} | {"cost_usd": _cost(extraction)}
    return {
        "review": {"status": document.review_status, "note": document.review_note, "edit_version": document.edit_version,
                   "order_id": document.order_id, "order_number": order.number if order else None,
                   "supplier_name": supplier, "source": document.source},
        "checks": _checks(context, document),
        "original": extraction.raw.get("fields") if extraction else None,
        "match": matching.view(context, document),
        "changes": [{"field": c.field, "before": c.before, "after": c.after, "by": name, "at": c.created_at} for c, name in changes],
        "reading": reading,
    }


def _lock_orders(context: TenantContext, ids) -> None:
    """Orders are locked before any document, always in the same order, so two changes cannot deadlock."""
    wanted = sorted({i for i in ids if i})
    if wanted:
        context.db.execute(select(PurchaseOrder.id).where(
            PurchaseOrder.tenant_id == context.tenant_id, PurchaseOrder.id.in_(wanted))
            .order_by(PurchaseOrder.id).with_for_update())


def _locked(context: TenantContext, document_id: uuid.UUID, edit_version: int, new_order=None) -> Document | None:
    """The document, locked with its order, if it is still as the person saw it and may be changed."""
    where = (Document.tenant_id == context.tenant_id, Document.id == document_id)
    old = context.db.scalar(select(Document.order_id).where(*where))
    _lock_orders(context, [old, new_order])
    document = context.db.scalar(select(Document).where(*where).with_for_update().execution_options(populate_existing=True))
    if document is not None and document.order_id != old:
        raise Conflict(STALE)
    if document is None:
        return None
    if document.status in BEING_READ:
        raise Conflict("The file is still being read. Try again in a moment.")
    if document.review_status == "rejected":
        raise Conflict("This invoice was rejected.")
    if document.edit_version != edit_version:
        raise Conflict(STALE)
    return document


def _clean(values: dict) -> dict:
    """Strings trimmed and written the same way as what is read from a file."""
    values = {k: (v.replace("\x00", "").strip() or None) if isinstance(v, str) else v for k, v in values.items()}
    for name, convert in (("currency", to_currency), ("unit", to_unit), ("supplier_gstin", to_gstin), ("buyer_gstin", to_gstin)):
        if name in values:
            values[name] = convert(values[name])
    return values


def _json(value):
    if isinstance(value, list):
        return [{k: _json(v) for k, v in item.items()} for item in value]
    return str(value) if isinstance(value, (Decimal, date)) else value


def _record(context: TenantContext, document_id: uuid.UUID, field: str, before, after) -> None:
    context.db.add(InvoiceChange(tenant_id=context.tenant_id, document_id=document_id, field=field,
                                 before=_json(before), after=_json(after), user_id=context.user_id))


def _audit(context: TenantContext, action: str, document_id: uuid.UUID) -> None:
    context.db.add(AuditLog(tenant_id=context.tenant_id, user_id=context.user_id, action=action,
                            detail={"document_id": str(document_id)}))


def _link(context: TenantContext, document: Document, order_id: uuid.UUID | None) -> bool:
    if order_id == document.order_id:
        return False  # an order cancelled after it was linked stays linked
    if document.source == "portal":
        raise Invalid("The supplier submitted this against its order, so the order cannot be changed.")
    found = None
    if order_id is not None:
        found = context.db.execute(text(ORDERS + " AND o.id = :o"), {"t": context.tenant_id, "o": order_id}).first()
        if found is None:
            raise Invalid("Choose an order the supplier has accepted.")
    old = _order(context, document.order_id)
    _record(context, document.id, "order", old.number if old else None, found.number if found else None)
    document.order_id, document.supplier_id = order_id, found.supplier_id if found else None
    return True


def save(context: TenantContext, document_id: uuid.UUID, body: dict) -> bool:
    """Replace the invoice's values with the ones given, recording each that differs. False if there is no such document."""
    from app.services import matching

    document = _locked(context, document_id, body.pop("edit_version"), new_order=body.get("order_id"))
    if document is None:
        return False
    before_order = document.order_id
    changed = _link(context, document, body.pop("order_id"))
    items = [_clean(item) for item in body.pop("items")]
    if before_order and before_order != document.order_id:  # the pairing named lines of the other order
        items = [item | {"order_line": None} for item in items]
    values = _clean(body)

    invoice = _invoice(context, document_id)
    if invoice is None:
        invoice = Invoice(id=uuid.uuid4(), tenant_id=context.tenant_id, document_id=document_id)
        context.db.add(invoice)
        context.db.flush()
        document.status, document.error = "completed", None
        changed = True
    for name, value in values.items():
        before = getattr(invoice, name)
        if before != value:
            _record(context, document_id, name, before, value)
            setattr(invoice, name, value)
            changed = True
    old_items = items_of(context, invoice)
    if old_items != items:
        _record(context, document_id, "items", old_items, items)
        context.db.execute(delete(InvoiceItem).where(InvoiceItem.tenant_id == context.tenant_id, InvoiceItem.invoice_id == invoice.id))
        for number, item in enumerate(items, start=1):
            context.db.add(InvoiceItem(tenant_id=context.tenant_id, invoice_id=invoice.id, line_number=number, **item))
        changed = True

    if changed:
        document.edit_version += 1
        # What was confirmed is no longer what is there.
        document.review_status, document.review_note, document.reviewed_by, document.reviewed_at = "pending", None, None, None
        _audit(context, "invoice.corrected", document_id)
        for order_id in {before_order, document.order_id}:
            matching.rematch(context, order_id)
    context.db.commit()
    return True


def _decide(context: TenantContext, document: Document, status: str, note: str | None) -> None:
    document.review_status, document.review_note = status, note
    document.reviewed_by, document.reviewed_at = context.user_id, func.now()
    document.edit_version += 1
    _audit(context, "invoice.confirmed" if status == "reviewed" else "invoice.rejected", document.id)
    from app.services import matching

    context.db.flush()
    matching.rematch(context, document.order_id)
    context.db.commit()


def confirm(context: TenantContext, document_id: uuid.UUID, edit_version: int, note: str | None) -> bool:
    document = _locked(context, document_id, edit_version)
    if document is None:
        return False
    if document.review_status == "reviewed":
        raise Conflict("This invoice is already confirmed.")
    found = _checks(context, document)
    blocking = [issue["message"] for issue in found if issue["blocking"]]
    if blocking:
        raise Invalid(" ".join(blocking))
    note = (note or "").strip() or None
    if found and note is None:
        raise Invalid("Add a note saying why this can be accepted: " + " ".join(issue["message"] for issue in found))
    _decide(context, document, "reviewed", note)
    return True


def match_again(context: TenantContext, document_id: uuid.UUID) -> bool:
    from app.services import matching

    where = (Document.tenant_id == context.tenant_id, Document.id == document_id)
    found = context.db.execute(select(Document.order_id, Document.review_status).where(*where)).first()
    if found is None:
        return False
    if found.review_status != "reviewed":
        raise Conflict("Only a confirmed invoice is matched.")
    matching.lock_and_rematch(context, found.order_id)
    _audit(context, "invoice.matched", document_id)
    context.db.commit()
    return True


def reject(context: TenantContext, document_id: uuid.UUID, edit_version: int, reason: str) -> bool:
    reason = reason.strip()
    document = _locked(context, document_id, edit_version)
    if document is None:
        return False
    if not reason:
        raise Invalid("Say why it is rejected.")
    _decide(context, document, "rejected", reason)
    return True
