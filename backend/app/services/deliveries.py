"""What is expected against an order: the buyer's schedule. A line is known by its RFQ line number,
which stays the same across the order's versions."""
import uuid
from collections import defaultdict
from decimal import Decimal

from sqlalchemy import delete, select

from app.api.deps import TenantContext
from app.models.tables import AuditLog, DeliveryNotice, DeliveryNoticeLine, PoDeliverySchedule, PurchaseOrder
from app.services import purchase_orders as orders
from app.services import rfqs


def ordered(context: TenantContext, order: PurchaseOrder) -> dict[int, object]:
    """The lines of the version the supplier has, by RFQ line number."""
    sent = orders.current(context, order, order.sent_version)
    return {line.rfq_line_no: line for line in orders.lines_of(context, sent.id)}


def schedule_of(context: TenantContext, order_id: uuid.UUID) -> list[dict]:
    rows = context.db.scalars(
        select(PoDeliverySchedule)
        .where(PoDeliverySchedule.tenant_id == context.tenant_id, PoDeliverySchedule.order_id == order_id)
        .order_by(PoDeliverySchedule.rfq_line_no, PoDeliverySchedule.due_date)
    )
    return [{"rfq_line_no": r.rfq_line_no, "due_date": r.due_date, "quantity": r.quantity} for r in rows]


def schedule(context: TenantContext, order_id: uuid.UUID) -> list[dict]:
    orders.find(context, order_id)
    return schedule_of(context, order_id)


def replace_schedule(context: TenantContext, order_id: uuid.UUID, rows: list[dict]) -> list[dict]:
    order = orders.find(context, order_id, lock=True)
    if not order.sent_version or order.status in orders.ENDED:
        raise rfqs.WrongState
    lines = ordered(context, order)
    totals: dict[int, Decimal] = defaultdict(Decimal)
    for row in rows:
        if row["rfq_line_no"] not in lines:
            raise rfqs.Invalid("That line is not on the order.")
        totals[row["rfq_line_no"]] += row["quantity"]
    if len({(row["rfq_line_no"], row["due_date"]) for row in rows}) != len(rows):
        raise rfqs.Invalid("Give each line one quantity for each date.")
    if any(total > lines[number].quantity for number, total in totals.items()):
        raise rfqs.Invalid("The schedule asks for more than was ordered.")
    context.db.execute(delete(PoDeliverySchedule).where(
        PoDeliverySchedule.tenant_id == context.tenant_id, PoDeliverySchedule.order_id == order.id))
    order.overdue_alerted_at = None  # new dates: late against these is worth saying again
    context.db.add_all(PoDeliverySchedule(tenant_id=context.tenant_id, order_id=order.id, **row) for row in rows)
    context.db.add(AuditLog(tenant_id=context.tenant_id, user_id=context.user_id, action="order.schedule_changed",
                            detail={"id": str(order.id), "number": order.number, "rows": len(rows)}))
    context.db.commit()
    return schedule_of(context, order.id)


def notices_of(context: TenantContext, order_id: uuid.UUID) -> list[dict]:
    """The supplier's dispatch notices, newest first."""
    notices = context.db.scalars(
        select(DeliveryNotice)
        .where(DeliveryNotice.tenant_id == context.tenant_id, DeliveryNotice.order_id == order_id)
        .order_by(DeliveryNotice.created_at.desc())
    ).all()
    lines = defaultdict(list)
    for line in context.db.scalars(
        select(DeliveryNoticeLine)
        .where(DeliveryNoticeLine.tenant_id == context.tenant_id, DeliveryNoticeLine.notice_id.in_([n.id for n in notices]))
        .order_by(DeliveryNoticeLine.rfq_line_no)
    ):
        lines[line.notice_id].append({k: getattr(line, k) for k in ("rfq_line_no", "description", "unit_code", "quantity")})
    keys = ("id", "challan_number", "dispatched_on", "expected_on", "transporter", "notes", "created_at")
    return [{**{k: getattr(n, k) for k in keys}, "lines": lines[n.id]} for n in notices]


def notices(context: TenantContext, order_id: uuid.UUID) -> list[dict]:
    orders.find(context, order_id)
    return notices_of(context, order_id)
