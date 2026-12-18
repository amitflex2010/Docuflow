"""Goods receipts. Every change locks the order first, so two receipts cannot both take the same balance.
Nothing here returns a price: warehouse and quality staff work from quantities."""
import uuid
from decimal import Decimal

from sqlalchemy import delete, func, select

from app.api.deps import TenantContext
from app.models.tables import AuditLog, GoodsReceipt, GoodsReceiptLine, PurchaseOrder, QcInspection, Supplier
from app.services import approvals, deliveries, matching, rfqs
from app.services import purchase_orders as orders
from app.services import settings as org_settings
from app.services.masters import Missing

PAGE = 50
HEADER = ("received_on", "challan_number", "notes")


def _audit(context: TenantContext, action: str, receipt: GoodsReceipt, **detail) -> None:
    context.db.add(AuditLog(tenant_id=context.tenant_id, user_id=context.user_id, action=action,
                            detail={"id": str(receipt.id), "number": receipt.number, "order_id": str(receipt.order_id), **detail}))


def _find(context: TenantContext, receipt_id: uuid.UUID) -> GoodsReceipt:
    found = context.db.scalar(
        select(GoodsReceipt).where(GoodsReceipt.tenant_id == context.tenant_id, GoodsReceipt.id == receipt_id))
    if found is None:
        raise Missing
    return found


def locked(context: TenantContext, receipt_id: uuid.UUID) -> tuple[PurchaseOrder, GoodsReceipt]:
    """The order, then the receipt: the one order in which these locks are taken."""
    order = orders.find(context, _find(context, receipt_id).order_id, lock=True)
    receipt = context.db.scalar(
        select(GoodsReceipt).where(GoodsReceipt.tenant_id == context.tenant_id, GoodsReceipt.id == receipt_id)
        .with_for_update().execution_options(populate_existing=True))
    return order, receipt


def lines_of(context: TenantContext, receipt_id: uuid.UUID) -> list[GoodsReceiptLine]:
    return list(context.db.scalars(
        select(GoodsReceiptLine)
        .where(GoodsReceiptLine.tenant_id == context.tenant_id, GoodsReceiptLine.receipt_id == receipt_id)
        .order_by(GoodsReceiptLine.rfq_line_no)))


def entered_by(context: TenantContext, receipt: GoodsReceipt) -> set:
    """Whoever wrote the draft or changed it: each of them had a say in the quantities."""
    changers = context.db.scalars(select(AuditLog.user_id).where(
        AuditLog.tenant_id == context.tenant_id, AuditLog.action == "receipt.changed",
        AuditLog.detail["id"].astext == str(receipt.id)))
    return {receipt.created_by, *changers}


def view(context: TenantContext, receipt_id: uuid.UUID) -> dict:
    receipt = _find(context, receipt_id)
    number, supplier = context.db.execute(
        select(PurchaseOrder.number, Supplier.name)
        .join(Supplier, (Supplier.tenant_id == PurchaseOrder.tenant_id) & (Supplier.id == PurchaseOrder.supplier_id))
        .where(PurchaseOrder.tenant_id == context.tenant_id, PurchaseOrder.id == receipt.order_id)).one()
    lines = [{k: getattr(line, k) for k in ("rfq_line_no", "description", "unit_code", "quantity")}
             for line in lines_of(context, receipt.id)]
    found = orders.decided(context, GoodsReceipt.id == receipt.id)
    for line in lines:
        line["accepted"], line["rejected"] = found.get(line["rfq_line_no"], (Decimal(0), Decimal(0)))
        line["undecided"] = line["quantity"] - line["accepted"] - line["rejected"]
    inspected = context.db.scalar(select(func.count()).select_from(QcInspection).where(
        QcInspection.tenant_id == context.tenant_id, QcInspection.receipt_id == receipt.id, QcInspection.status == "posted"))
    progress = "awaiting" if not inspected else "complete" if not any(line["undecided"] for line in lines) else "partial"
    return {
        **{c.name: getattr(receipt, c.name) for c in GoodsReceipt.__table__.columns},
        "order_number": number, "supplier_name": supplier, "inspection_status": progress, "lines": lines,
    }


def list_all(context: TenantContext, order_id: uuid.UUID | None, page: int) -> list[dict]:
    query = (select(GoodsReceipt.id).where(GoodsReceipt.tenant_id == context.tenant_id)
             .order_by(GoodsReceipt.created_at.desc()).limit(PAGE).offset((page - 1) * PAGE))
    if order_id:
        query = query.where(GoodsReceipt.order_id == order_id)
    return [view(context, receipt_id) for receipt_id in context.db.scalars(query).all()]


def receivable_orders(context: TenantContext) -> list[dict]:
    """Orders goods may be booked against, with what is expected and what has arrived."""
    rows = context.db.execute(
        select(PurchaseOrder, Supplier.name)
        .join(Supplier, (Supplier.tenant_id == PurchaseOrder.tenant_id) & (Supplier.id == PurchaseOrder.supplier_id))
        .where(PurchaseOrder.tenant_id == context.tenant_id, PurchaseOrder.status == "acknowledged")
        .order_by(PurchaseOrder.number.desc()).limit(200)
    ).all()
    return [
        {"id": order.id, "number": order.number, "supplier_name": name, "receipt_status": order.receipt_status,
         "expected_delivery": orders.current(context, order, order.sent_version).expected_delivery,
         "lines": list(orders.balances(context, order).values()),
         "schedule": deliveries.schedule_of(context, order.id), "notices": deliveries.notices_of(context, order.id)}
        for order, name in rows
    ]


def _checked_lines(context: TenantContext, order: PurchaseOrder, receipt_id: uuid.UUID, wanted: list[dict]) -> list[GoodsReceiptLine]:
    ordered = deliveries.ordered(context, order)
    numbers = [line["rfq_line_no"] for line in wanted]
    if len(set(numbers)) != len(numbers) or any(number not in ordered for number in numbers):
        raise rfqs.Invalid("Give each line of the order one quantity.")
    return [
        GoodsReceiptLine(tenant_id=context.tenant_id, receipt_id=receipt_id, rfq_line_no=line["rfq_line_no"], quantity=line["quantity"],
                         description=ordered[line["rfq_line_no"]].description, unit_code=ordered[line["rfq_line_no"]].unit_code)
        for line in wanted
    ]


def _check_date(context: TenantContext, values: dict) -> None:
    if values["received_on"] > org_settings.local_today(context.db, context.tenant_id):
        raise rfqs.Invalid("Goods cannot have been received in the future.")


def create(context: TenantContext, values: dict) -> dict:
    order = orders.find(context, values["order_id"], lock=True)
    if not orders.receivable(order):
        raise rfqs.WrongState
    _check_date(context, values)
    receipt = GoodsReceipt(
        id=uuid.uuid4(), tenant_id=context.tenant_id, order_id=order.id, created_by=context.user_id,
        number=org_settings.next_number(context.db, context.tenant_id, "goods_receipt"), **{k: values[k] for k in HEADER})
    lines = _checked_lines(context, order, receipt.id, values["lines"])
    context.db.add(receipt)
    context.db.flush()
    context.db.add_all(lines)
    _audit(context, "receipt.created", receipt)
    context.db.commit()
    return view(context, receipt.id)


def update(context: TenantContext, receipt_id: uuid.UUID, values: dict) -> dict:
    order, receipt = locked(context, receipt_id)
    if receipt.status != "draft":
        raise rfqs.WrongState
    _check_date(context, values)
    lines = _checked_lines(context, order, receipt.id, values["lines"])
    for key in HEADER:
        setattr(receipt, key, values[key])
    context.db.execute(delete(GoodsReceiptLine).where(
        GoodsReceiptLine.tenant_id == context.tenant_id, GoodsReceiptLine.receipt_id == receipt.id))
    context.db.add_all(lines)
    _audit(context, "receipt.changed", receipt)
    context.db.commit()
    return view(context, receipt.id)


def discard(context: TenantContext, receipt_id: uuid.UUID) -> dict:
    _, receipt = locked(context, receipt_id)
    if receipt.status != "draft":
        raise rfqs.WrongState
    receipt.status = "discarded"
    _audit(context, "receipt.discarded", receipt)
    context.db.commit()
    return view(context, receipt.id)


def post(context: TenantContext, receipt_id: uuid.UUID, override_reason: str | None) -> dict:
    order, receipt = locked(context, receipt_id)
    if receipt.status != "draft" or not orders.receivable(order):
        raise rfqs.WrongState
    balances = orders.balances(context, order)
    lines = lines_of(context, receipt.id)
    if any(line.rfq_line_no not in balances for line in lines):
        raise rfqs.Invalid("A line on this receipt is no longer on the order.")
    over = any(line.quantity > balances[line.rfq_line_no]["balance"] for line in lines)
    if over:
        # More than was ordered is someone else's call, never that of whoever entered it.
        if "receipts.override" not in context.permissions or context.user_id in entered_by(context, receipt):
            raise approvals.Forbidden
        if not override_reason:
            raise rfqs.Invalid("This is more than the order's balance. Say why it is being kept.")
        receipt.override_reason = override_reason
    elif "receipts.record" not in context.permissions:
        raise approvals.Forbidden
    now = context.db.scalar(select(func.now()))  # before the change: this query would otherwise write half of it
    receipt.status, receipt.posted_by, receipt.posted_at = "posted", context.user_id, now
    orders.refresh_receipt_status(context, order)
    matching.rematch(context, order.id)
    _audit(context, "receipt.posted", receipt, **({"override_reason": override_reason} if over else {}))
    context.db.commit()
    return view(context, receipt.id)


def reverse(context: TenantContext, receipt_id: uuid.UUID, reason: str) -> dict:
    """Take a posted receipt out of the balances. Its inspections have to be reversed first."""
    order, receipt = locked(context, receipt_id)
    inspected = context.db.scalar(select(func.count()).select_from(QcInspection).where(
        QcInspection.tenant_id == context.tenant_id, QcInspection.receipt_id == receipt.id, QcInspection.status == "posted"))
    if receipt.status != "posted" or inspected:
        raise rfqs.WrongState
    now = context.db.scalar(select(func.now()))
    receipt.status, receipt.reversed_by, receipt.reversed_at, receipt.reversal_reason = "reversed", context.user_id, now, reason
    orders.refresh_receipt_status(context, order)
    matching.rematch(context, order.id)
    _audit(context, "receipt.reversed", receipt, reason=reason)
    context.db.commit()
    return view(context, receipt.id)
