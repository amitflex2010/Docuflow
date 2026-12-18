"""Quality inspections. The order, then the receipt, is locked, so inspections and reversals take turns."""
import uuid

from sqlalchemy import func, select

from app.api.deps import TenantContext
from app.models.tables import AuditLog, QcInspection, QcLine
from app.services import approvals, matching, receipts, rfqs
from app.services.masters import Missing


def find(context: TenantContext, inspection_id: uuid.UUID) -> QcInspection:
    found = context.db.scalar(
        select(QcInspection).where(QcInspection.tenant_id == context.tenant_id, QcInspection.id == inspection_id))
    if found is None:
        raise Missing
    return found


def view(context: TenantContext, inspection: QcInspection) -> dict:
    lines = context.db.scalars(
        select(QcLine).where(QcLine.tenant_id == context.tenant_id, QcLine.inspection_id == inspection.id)
        .order_by(QcLine.rfq_line_no))
    keys = ("rfq_line_no", "inspected", "accepted", "rejected", "pending", "rejection_reason")
    return {**{c.name: getattr(inspection, c.name) for c in QcInspection.__table__.columns},
            "lines": [{k: getattr(line, k) for k in keys} for line in lines]}


def list_for(context: TenantContext, receipt_id: uuid.UUID) -> list[dict]:
    receipts._find(context, receipt_id)
    found = context.db.scalars(
        select(QcInspection).where(QcInspection.tenant_id == context.tenant_id, QcInspection.receipt_id == receipt_id)
        .order_by(QcInspection.inspected_at.desc())).all()
    return [view(context, inspection) for inspection in found]


def create(context: TenantContext, values: dict) -> dict:
    _, receipt = receipts.locked(context, values["receipt_id"])
    if receipt.status != "posted":
        raise rfqs.WrongState
    if context.user_id in {receipt.posted_by, *receipts.entered_by(context, receipt)}:
        raise approvals.Forbidden
    open_lines = {line["rfq_line_no"]: line["undecided"] for line in receipts.view(context, receipt.id)["lines"]}
    numbers = [line["rfq_line_no"] for line in values["lines"]]
    if len(set(numbers)) != len(numbers) or any(number not in open_lines for number in numbers):
        raise rfqs.Invalid("Give each line of the receipt one result.")
    for line in values["lines"]:
        if line["accepted"] + line["rejected"] + line["pending"] != line["inspected"]:
            raise rfqs.Invalid("Accepted, rejected and pending must add up to the quantity inspected.")
        if line["rejected"] and not line["rejection_reason"]:
            raise rfqs.Invalid("Say why it was rejected.")
        if line["inspected"] > open_lines[line["rfq_line_no"]]:
            raise rfqs.Invalid("That is more than is still waiting for a decision.")
    inspection = QcInspection(id=uuid.uuid4(), tenant_id=context.tenant_id, receipt_id=receipt.id,
                              notes=values["notes"], inspected_by=context.user_id)
    context.db.add(inspection)
    context.db.flush()
    context.db.add_all(QcLine(tenant_id=context.tenant_id, inspection_id=inspection.id, **line) for line in values["lines"])
    matching.rematch(context, receipt.order_id)
    context.db.add(AuditLog(tenant_id=context.tenant_id, user_id=context.user_id, action="inspection.posted",
                            detail={"id": str(inspection.id), "receipt_id": str(receipt.id), "number": receipt.number}))
    context.db.commit()
    return view(context, find(context, inspection.id))


def reverse(context: TenantContext, inspection_id: uuid.UUID, reason: str) -> dict:
    receipts.locked(context, find(context, inspection_id).receipt_id)
    inspection = find(context, inspection_id)
    context.db.refresh(inspection)  # someone may have reversed it while we waited for the lock
    if inspection.status != "posted":
        raise rfqs.WrongState
    now = context.db.scalar(select(func.now()))
    inspection.status, inspection.reversed_by, inspection.reversed_at, inspection.reversal_reason = "reversed", context.user_id, now, reason
    matching.rematch(context, receipts._find(context, inspection.receipt_id).order_id)
    context.db.add(AuditLog(tenant_id=context.tenant_id, user_id=context.user_id, action="inspection.reversed",
                            detail={"id": str(inspection.id), "receipt_id": str(inspection.receipt_id), "reason": reason}))
    context.db.commit()
    return view(context, find(context, inspection_id))
