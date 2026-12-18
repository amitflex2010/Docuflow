"""Matching kept up to date. An order's confirmed invoices are matched together, oldest confirmation first, so each
claims what the earlier ones left. The order row is locked by whoever calls: order first, then document."""
import hashlib
import json
import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select

from app.api.deps import TenantContext
from app.core import queue
from app.models.tables import (
    AuditLog, Document, GoodsReceipt, GoodsReceiptLine, Invoice, Item, MatchException, MatchExplanation, MatchResult,
    PoAcknowledgement, PurchaseOrder, RfqLine, Supplier,
)
from app.processing import match_explain
from app.processing import matching as engine
from app.services import explanations, invoice_review, match_policy, purchase_orders

# Each is a paid model call.
EXPLANATIONS_PER_INVOICE = 5


class Unmatched(Exception):
    pass


class Limit(Exception):
    pass


def _digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _explanations(context: TenantContext, document_id) -> list[MatchExplanation]:
    query = select(MatchExplanation).where(
        MatchExplanation.tenant_id == context.tenant_id, MatchExplanation.document_id == document_id)
    return list(context.db.scalars(query.order_by(MatchExplanation.created_at.desc())))


def request_explanation(context: TenantContext, document_id) -> bool:
    """Queue one, unless these figures are already explained or waiting. False if there is no such document."""
    where = (Document.tenant_id == context.tenant_id, Document.id == document_id)
    document = context.db.scalar(select(Document).where(*where).with_for_update())  # two clicks make one paid call
    if document is None:
        return False
    if not document.match_status:
        raise Unmatched
    fields = match_explain.payload(latest(context, document_id).snapshot)
    digest = _digest(fields)
    rows = _explanations(context, document_id)
    found = next((r for r in rows if r.payload_hash == digest and r.status != "failed"), None)
    if found is None:
        if len(rows) >= EXPLANATIONS_PER_INVOICE:
            raise Limit
        found = MatchExplanation(id=uuid.uuid4(), tenant_id=context.tenant_id, document_id=document_id, payload=fields,
                                 payload_hash=digest, created_by=context.user_id)
        context.db.add(found)
        context.db.add(AuditLog(tenant_id=context.tenant_id, user_id=context.user_id, action="invoice.explanation_requested",
                                detail={"document_id": str(document_id)}))
    elif not explanations._lost(found):
        context.db.commit()
        return True
    row_id = found.id
    context.db.commit()
    queue.enqueue_match_explanation(context.tenant_id, row_id)
    return True


def _explanation(context: TenantContext, document_id) -> dict | None:
    """The one that describes the figures as they are now."""
    digest = _digest(match_explain.payload(latest(context, document_id).snapshot))
    row = next((r for r in _explanations(context, document_id) if r.payload_hash == digest), None)
    return None if row is None else {"status": row.status, "statements": row.statements, "error": row.error}


def _order(context: TenantContext, order_id, lock: bool = False) -> PurchaseOrder:
    query = select(PurchaseOrder).where(PurchaseOrder.tenant_id == context.tenant_id, PurchaseOrder.id == order_id)
    return context.db.scalar(query.with_for_update() if lock else query)


def _facts(context: TenantContext, order: PurchaseOrder, policy: dict) -> tuple[int | None, dict, Decimal]:
    """(the accepted version, its lines with what has arrived and passed inspection, its freight)."""
    accepted_no = context.db.scalar(select(func.max(PoAcknowledgement.version_no)).where(
        PoAcknowledgement.tenant_id == context.tenant_id, PoAcknowledgement.order_id == order.id,
        PoAcknowledgement.decision == "accepted"))
    if accepted_no is None:
        return None, {}, Decimal(0)
    version = purchase_orders.current(context, order, accepted_no)
    received = dict(context.db.execute(
        select(GoodsReceiptLine.rfq_line_no, func.sum(GoodsReceiptLine.quantity))
        .join(GoodsReceipt, (GoodsReceipt.tenant_id == GoodsReceiptLine.tenant_id) & (GoodsReceipt.id == GoodsReceiptLine.receipt_id))
        .where(GoodsReceipt.tenant_id == context.tenant_id, GoodsReceipt.order_id == order.id, GoodsReceipt.status == "posted")
        .group_by(GoodsReceiptLine.rfq_line_no)).all())
    inspected = purchase_orders.decided(context, GoodsReceipt.order_id == order.id)
    categories = dict(context.db.execute(
        select(RfqLine.line_no, Item.category_id)
        .join(Item, (Item.tenant_id == RfqLine.tenant_id) & (Item.id == RfqLine.item_id))
        .where(RfqLine.tenant_id == context.tenant_id, RfqLine.rfq_id == order.rfq_id)).all())
    overrides = {entry["category_id"]: entry for entry in policy["categories"]}
    lines = {}
    for line in purchase_orders.lines_of(context, version.id):
        rules = overrides.get(str(categories.get(line.rfq_line_no)), policy)
        accepted, rejected = inspected.get(line.rfq_line_no, (Decimal(0), Decimal(0)))
        lines[line.rfq_line_no] = {
            "description": line.description, "unit": line.unit_code, "ordered": line.quantity,
            "price": (line.unit_price * (1 - line.discount_pct / 100)).quantize(Decimal("0.0001")),
            "tax_rate": line.tax_rate, "received": received.get(line.rfq_line_no, Decimal(0)),
            "accepted": accepted, "rejected": rejected, "mode": rules["mode"],
            "quantity_pct": Decimal(str(rules["quantity_pct"])), "price_pct": Decimal(str(rules["price_pct"])),
        }
    return accepted_no, lines, version.freight


def _plain(value):
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, Decimal):
        return format(value.normalize(), "f")
    return value.isoformat() if isinstance(value, date) else value


def _exceptions(context: TenantContext, document_id) -> dict[str, MatchException]:
    query = select(MatchException).where(MatchException.tenant_id == context.tenant_id, MatchException.document_id == document_id)
    return {row.key: row for row in context.db.scalars(query)}


def _store(context: TenantContext, document_id, differences: list[dict]) -> str:
    """Keep the differences as exceptions. An acceptance stays only while the figures are the ones accepted."""
    rows = _exceptions(context, document_id)
    for found in differences:
        row = rows.pop(found["key"], None)
        if row is None:
            context.db.add(MatchException(tenant_id=context.tenant_id, document_id=document_id, status="open", **found))
            continue
        if row.status == "closed" or row.fingerprint != found["fingerprint"]:
            row.status, row.decided_by, row.decided_note, row.decided_at = "open", None, None, None
        row.message, row.fingerprint, row.acceptable = found["message"], found["fingerprint"], found["acceptable"]
    for row in rows.values():
        row.status = "closed"
    context.db.flush()
    kept = _exceptions(context, document_id)
    if not differences:
        return "matched"
    return "approved" if all(kept[found["key"]].status == "accepted" for found in differences) else "exception"


def rematch(context: TenantContext, order_id) -> None:
    """Match every confirmed invoice of an order again. The caller holds the order's lock and commits."""
    if order_id is None:
        return
    context.db.flush()
    order = _order(context, order_id)
    documents = list(context.db.scalars(
        select(Document).where(Document.tenant_id == context.tenant_id, Document.order_id == order_id)
        .order_by(Document.reviewed_at, Document.id).execution_options(populate_existing=True)))
    confirmed = [d for d in documents if d.review_status == "reviewed"]
    for document in documents:
        if document.review_status != "reviewed":
            document.match_status = None
    if not confirmed:
        return

    policy = match_policy.read(context)
    version_no, lines, freight = _facts(context, order, policy)
    master = context.db.scalar(select(Supplier).where(Supplier.tenant_id == context.tenant_id, Supplier.id == order.supplier_id))
    supplier = {"name": master.name, "gstin": master.gstin}
    flagged = invoice_review.duplicates(context, [d.id for d in confirmed])
    claimed, claimed_freight = {}, Decimal(0)
    for document in confirmed:
        invoice = context.db.scalar(select(Invoice).where(Invoice.tenant_id == context.tenant_id, Invoice.document_id == document.id))
        values = {c.name: getattr(invoice, c.name) for c in Invoice.__table__.columns}
        items = invoice_review.items_of(context, invoice)
        facts = dict(lines=lines, supplier=supplier, order_cancelled=order.status == "cancelled",
                     duplicates=flagged.get(document.id, []), claimed=dict(claimed), claimed_freight=claimed_freight,
                     freight=freight, amount_tolerance=Decimal(str(policy["amount"])))
        differences = engine.match(values, items, **facts)
        for found in differences:  # what was accepted on one order is not accepted on another
            found["fingerprint"] = f"{order_id}|{found['fingerprint']}"
        status = _store(context, document.id, differences)
        document.match_status = "exception" if status == "exception" else "matched"
        pairs = engine.pair(items, lines)
        if status != "exception":
            quantities, billed = engine.claims(items, pairs)
            for line, quantity in quantities.items():
                claimed[line] = claimed.get(line, Decimal(0)) + quantity
            claimed_freight += billed

        compared = {name: values[name] for name in ("supplier_name", "supplier_gstin", "invoice_number", "total")}
        snapshot = _plain({"policy_version": policy["version"], "order_version": version_no, "invoice": compared,
                           "items": items, "pairs": pairs, **facts, "differences": differences})
        digest = _digest(snapshot)
        last = latest(context, document.id)
        if last is None or last.input_hash != digest or last.status != status:
            context.db.add(MatchResult(
                tenant_id=context.tenant_id, document_id=document.id, order_id=order_id, status=status,
                policy_version=policy["version"], input_hash=digest, snapshot=snapshot, created_at=func.clock_timestamp()))
            context.db.flush()


def latest(context: TenantContext, document_id) -> MatchResult | None:
    query = select(MatchResult).where(MatchResult.tenant_id == context.tenant_id, MatchResult.document_id == document_id)
    return context.db.scalar(query.order_by(MatchResult.created_at.desc()).limit(1))


def lock_and_rematch(context: TenantContext, order_id) -> None:
    _order(context, order_id, lock=True)
    rematch(context, order_id)


def view(context: TenantContext, document: Document) -> dict | None:
    """For the review screen: the order's lines, how the invoice's lines pair with them, and what differs."""
    if document.order_id is None:
        return None
    order = _order(context, document.order_id)
    _, lines, _ = _facts(context, order, match_policy.read(context))
    invoice = context.db.scalar(select(Invoice).where(Invoice.tenant_id == context.tenant_id, Invoice.document_id == document.id))
    status, matched_at, found, explanation = None, None, [], None
    if document.match_status:
        result = latest(context, document.id)
        status, matched_at = result.status, result.created_at
        found = [row for row in _exceptions(context, document.id).values() if row.status != "closed"]
        explanation = _explanation(context, document.id)
    keys = ("id", "type", "line", "message", "acceptable", "team", "status", "decided_note")
    return {
        "status": status, "matched_at": matched_at, "explanation": explanation,
        "order_lines": [{"line_no": number, "description": line["description"], "unit": line["unit"],
                         "quantity": line["ordered"], "price": line["price"]} for number, line in lines.items()],
        "pairs": engine.pair(invoice_review.items_of(context, invoice), lines),
        "exceptions": [{name: getattr(row, name) for name in keys} for row in sorted(found, key=lambda r: (r.line, r.type))],
    }
