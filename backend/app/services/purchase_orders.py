"""Purchase orders: one per winning supplier of an approved award, copied from it and never re-derived.
Every path that changes an order locks its row first; creating from an award locks the RFQ row first."""
import json
import uuid
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

from sqlalchemy import delete, func, select

from app.api.deps import TenantContext
from app.core.permissions import roles_granting
from app.models.tables import (
    ApprovalInstance,
    ApprovalPolicy,
    ApprovalTask,
    AuditLog,
    GoodsReceipt,
    GoodsReceiptLine,
    PoAcknowledgement,
    PurchaseOrder,
    PurchaseOrderLine,
    PurchaseOrderVersion,
    QcInspection,
    QcLine,
    Rfq,
    RfqInvitation,
    Supplier,
    SupplierAward,
    SupplierAwardLine,
    SupplierQuoteLine,
    SupplierQuoteVersion,
    SupplierUser,
    Tenant,
    TenantUser,
)
from app.services import approvals, awards, comparison, files, po_mail, po_pdf, rfqs
from app.services import settings as org_settings
from app.services.masters import Missing
from app.services.quote_math import line_net, money, totals
from app.services.storage import Storage

PAGE = 50
OBJECT = "purchase_order"
APPROVE = "purchase_orders.approve"
POLICY_DEFAULT = {"approve_every_order": False}
DEFAULT_STEPS = [{"step": 1, "approver": "anyone", "permission": APPROVE, **POLICY_DEFAULT}]


class GoodsReceived(Exception):
    pass


def receivable(order: PurchaseOrder) -> bool:
    """May goods be received against it? Only once the supplier has accepted what was last sent."""
    return order.status == "acknowledged"


def _audit(context: TenantContext, action: str, order: PurchaseOrder, **detail) -> None:
    context.db.add(
        AuditLog(tenant_id=context.tenant_id, user_id=context.user_id, action=action,
                 detail={"id": str(order.id), "number": order.number, **detail})
    )


def find(context: TenantContext, order_id: uuid.UUID, lock: bool = False) -> PurchaseOrder:
    query = select(PurchaseOrder).where(PurchaseOrder.tenant_id == context.tenant_id, PurchaseOrder.id == order_id)
    found = context.db.scalar(query.with_for_update() if lock else query)
    if found is None:
        raise Missing
    return found


def current(context: TenantContext, order: PurchaseOrder, number: int | None = None) -> PurchaseOrderVersion:
    return context.db.scalar(
        select(PurchaseOrderVersion).where(
            PurchaseOrderVersion.tenant_id == context.tenant_id, PurchaseOrderVersion.order_id == order.id,
            PurchaseOrderVersion.version_no == (number or order.current_version),
        )
    )


def lines_of(context: TenantContext, version_id: uuid.UUID) -> list[PurchaseOrderLine]:
    return list(context.db.scalars(
        select(PurchaseOrderLine)
        .where(PurchaseOrderLine.tenant_id == context.tenant_id, PurchaseOrderLine.version_id == version_id)
        .order_by(PurchaseOrderLine.line_no)
    ))


def decided(context: TenantContext, *where) -> dict[int, tuple[Decimal, Decimal]]:
    """Per line, what posted inspections of posted receipts accepted and rejected."""
    rows = context.db.execute(
        select(QcLine.rfq_line_no, func.sum(QcLine.accepted), func.sum(QcLine.rejected))
        .join(QcInspection, (QcInspection.tenant_id == QcLine.tenant_id) & (QcInspection.id == QcLine.inspection_id))
        .join(GoodsReceipt, (GoodsReceipt.tenant_id == QcInspection.tenant_id) & (GoodsReceipt.id == QcInspection.receipt_id))
        .where(QcLine.tenant_id == context.tenant_id, QcInspection.status == "posted", GoodsReceipt.status == "posted", *where)
        .group_by(QcLine.rfq_line_no)
    )
    return {number: (accepted, rejected) for number, accepted, rejected in rows}


def balances(context: TenantContext, order: PurchaseOrder) -> dict[int, dict]:
    """Per RFQ line of the sent version: ordered, and what the posted receipts add up to. Summed, never stored."""
    sent = current(context, order, order.sent_version)
    received = dict(context.db.execute(
        select(GoodsReceiptLine.rfq_line_no, func.sum(GoodsReceiptLine.quantity))
        .join(GoodsReceipt, (GoodsReceipt.tenant_id == GoodsReceiptLine.tenant_id) & (GoodsReceipt.id == GoodsReceiptLine.receipt_id))
        .where(GoodsReceipt.tenant_id == context.tenant_id, GoodsReceipt.order_id == order.id, GoodsReceipt.status == "posted")
        .group_by(GoodsReceiptLine.rfq_line_no)
    ).all())
    inspected = decided(context, GoodsReceipt.order_id == order.id)
    found = {}
    for line in lines_of(context, sent.id):
        got = received.get(line.rfq_line_no, Decimal(0))
        accepted, rejected = inspected.get(line.rfq_line_no, (Decimal(0), Decimal(0)))
        found[line.rfq_line_no] = {
            "rfq_line_no": line.rfq_line_no, "description": line.description, "specification": line.specification,
            "unit_code": line.unit_code, "ordered": line.quantity, "received": got, "balance": max(line.quantity - got, Decimal(0)),
            "accepted": accepted, "rejected": rejected, "undecided": got - accepted - rejected,
        }
    return found


def _rematch(context: TenantContext, order: PurchaseOrder) -> None:
    from app.services import matching  # matching reads this module

    matching.rematch(context, order.id)


def refresh_receipt_status(context: TenantContext, order: PurchaseOrder) -> None:
    """Called with the order locked, whenever what was ordered or what was received changes."""
    context.db.flush()
    lines = balances(context, order).values()
    if not any(line["received"] for line in lines):
        order.receipt_status = "none"
    else:
        order.receipt_status = "full" if all(line["received"] >= line["ordered"] for line in lines) else "partial"


def _recalculate(version: PurchaseOrderVersion, lines: list[PurchaseOrderLine]) -> None:
    """The same rounding as a submitted quote: each line and its tax to 2 decimals before they are added."""
    for line in lines:
        net = line_net(line.quantity, line.unit_price, line.discount_pct)
        line.amount = net + money(net * line.tax_rate / 100)
    found = totals([SimpleNamespace(no_bid=False, **{k: getattr(line, k) for k in ("quantity", "unit_price", "discount_pct", "tax_rate")})
                    for line in lines], version.freight)
    version.net_total, version.tax_total, version.total = found.subtotal, found.tax_total, found.grand_total


def _item(order: PurchaseOrder, version: PurchaseOrderVersion, supplier_name: str) -> dict:
    data = {c.name: getattr(order, c.name) for c in PurchaseOrder.__table__.columns}
    return {**data, "supplier_name": supplier_name, "total": money(version.total), "expected_delivery": version.expected_delivery}


def _version_out(context: TenantContext, version: PurchaseOrderVersion) -> dict:
    data = {c.name: getattr(version, c.name) for c in PurchaseOrderVersion.__table__.columns}
    for key in ("freight", "net_total", "tax_total", "total"):
        data[key] = money(data[key])
    data["approvals"] = _approvals(context, version.id)
    data["lines"] = [
        {**{c.name: getattr(line, c.name) for c in PurchaseOrderLine.__table__.columns}, "amount": money(line.amount)}
        for line in lines_of(context, version.id)
    ]
    return data


def view(context: TenantContext, order_id: uuid.UUID) -> dict:
    order = find(context, order_id)
    versions = context.db.scalars(
        select(PurchaseOrderVersion)
        .where(PurchaseOrderVersion.tenant_id == context.tenant_id, PurchaseOrderVersion.order_id == order.id)
        .order_by(PurchaseOrderVersion.version_no.desc())
    ).all()
    name = context.db.scalar(select(Supplier.name).where(Supplier.tenant_id == context.tenant_id, Supplier.id == order.supplier_id))
    shown = next(v for v in versions if v.version_no == order.current_version)
    received = list(balances(context, order).values()) if order.sent_version else []
    return {**_item(order, shown, name), "balances": received, "differences": differences(context, order), "email_problem": _email_problem(context, order),
            "responses": _responses(context, order), "closed_reason": _closed_reason(context, order), "versions": [_version_out(context, v) for v in versions]}


def list_all(context: TenantContext, status: str | None, supplier_id: uuid.UUID | None, page: int) -> list[dict]:
    query = (
        select(PurchaseOrder, PurchaseOrderVersion, Supplier.name)
        .join(PurchaseOrderVersion, (PurchaseOrderVersion.tenant_id == PurchaseOrder.tenant_id)
              & (PurchaseOrderVersion.order_id == PurchaseOrder.id) & (PurchaseOrderVersion.version_no == PurchaseOrder.current_version))
        .join(Supplier, (Supplier.tenant_id == PurchaseOrder.tenant_id) & (Supplier.id == PurchaseOrder.supplier_id))
        .where(PurchaseOrder.tenant_id == context.tenant_id)
        .order_by(PurchaseOrder.created_at.desc(), PurchaseOrder.number.desc())
        .limit(PAGE).offset((page - 1) * PAGE)
    )
    if status:
        query = query.where(PurchaseOrder.status == status)
    if supplier_id:
        query = query.where(PurchaseOrder.supplier_id == supplier_id)
    return [_item(order, version, name) for order, version, name in context.db.execute(query)]


def _orders_of(context: TenantContext, award_id: uuid.UUID) -> list[PurchaseOrder]:
    return list(context.db.scalars(
        select(PurchaseOrder)
        .where(PurchaseOrder.tenant_id == context.tenant_id, PurchaseOrder.award_id == award_id, PurchaseOrder.status != "cancelled")
        .order_by(PurchaseOrder.number)
    ))


def from_award(context: TenantContext, award_id: uuid.UUID) -> list[dict]:
    """The orders of an approved award, making any that are missing. Asking again changes nothing."""
    award = context.db.scalar(select(SupplierAward).where(SupplierAward.tenant_id == context.tenant_id, SupplierAward.id == award_id))
    if award is None:
        raise Missing
    rfq = rfqs.find(context, award.rfq_id, lock=True)  # two clicks at once take turns here
    if award.status != "approved":
        raise rfqs.WrongState
    have = {order.supplier_id for order in _orders_of(context, award.id)}
    awarded = context.db.scalars(
        select(SupplierAwardLine)
        .where(SupplierAwardLine.tenant_id == context.tenant_id, SupplierAwardLine.award_id == award.id)
        .order_by(SupplierAwardLine.rfq_line_no)
    ).all()
    described = {line.line_no: line for line in rfqs._lines(context, rfq.id)}
    tenant = context.db.get(Tenant, context.tenant_id)
    today = org_settings.local_today(context.db, context.tenant_id)
    for supplier_id in dict.fromkeys(line.supplier_id for line in awarded):
        if supplier_id in have:
            continue
        won = [line for line in awarded if line.supplier_id == supplier_id]
        quote = context.db.scalar(
            select(SupplierQuoteVersion).where(SupplierQuoteVersion.tenant_id == context.tenant_id, SupplierQuoteVersion.id == won[0].version_id)
        )
        line_days = context.db.execute(
            select(SupplierQuoteLine.rfq_line_no, SupplierQuoteLine.line_delivery_days)
            .where(SupplierQuoteLine.tenant_id == context.tenant_id, SupplierQuoteLine.version_id == quote.id)
        ).all()
        numbers = {line.rfq_line_no for line in won}
        days = max([quote.delivery_days, *(d for n, d in line_days if n in numbers and d is not None)])
        order = PurchaseOrder(
            id=uuid.uuid4(), tenant_id=context.tenant_id, rfq_id=rfq.id, award_id=award.id, supplier_id=supplier_id,
            number=org_settings.next_number(context.db, context.tenant_id, "purchase_order"), created_by=context.user_id,
        )
        context.db.add(order)
        context.db.flush()
        version = PurchaseOrderVersion(
            id=uuid.uuid4(), tenant_id=context.tenant_id, order_id=order.id, version_no=1,
            delivery_address=tenant.address or "", delivery_terms=rfq.delivery_terms,
            payment_terms=quote.payment_terms or rfq.payment_terms, expected_delivery=today + timedelta(days=days),
            freight=quote.freight, net_total=0, tax_total=0, total=0,
        )
        lines = [
            PurchaseOrderLine(
                tenant_id=context.tenant_id, version_id=version.id, line_no=number, rfq_line_no=won_line.rfq_line_no,
                description=described[won_line.rfq_line_no].description,
                specification=described[won_line.rfq_line_no].specification,
                **{k: getattr(won_line, k) for k in ("quantity", "unit_code", "unit_price", "discount_pct", "tax_rate", "amount")},
            )
            for number, won_line in enumerate(won, start=1)
        ]
        _recalculate(version, lines)
        context.db.add(version)
        context.db.flush()
        context.db.add_all(lines)
        _audit(context, "order.created", order, award_id=str(award.id))
    context.db.flush()
    ids = [order.id for order in _orders_of(context, award.id)]
    context.db.commit()
    return [view(context, order_id) for order_id in ids]


def draft(context: TenantContext, order_id: uuid.UUID) -> tuple[PurchaseOrder, PurchaseOrderVersion]:
    """The order, locked, and its current version if that is still a draft."""
    order = find(context, order_id, lock=True)
    version = current(context, order)
    if order.status not in ("draft", "revision_pending") or version.status != "draft":
        raise rfqs.WrongState
    return order, version


def update_draft(context: TenantContext, order_id: uuid.UUID, values: dict) -> dict:
    order, version = draft(context, order_id)
    if values["edit_version"] != version.edit_version:
        raise rfqs.Stale
    old = {line.line_no: line for line in lines_of(context, version.id)}
    if any(line["line_no"] not in old for line in values["lines"]):
        raise rfqs.Invalid("A line cannot be added to an order. It can only hold what was awarded.")
    if order.sent_version:
        wanted_by_line = {old[line["line_no"]].rfq_line_no: line["quantity"] for line in values["lines"]}
        for number, line in balances(context, order).items():
            if line["received"] and wanted_by_line.get(number, 0) < line["received"]:
                raise rfqs.Invalid(f"{line['description']}: {_number(line['received'])} has already been received, "
                                   "so the order cannot ask for less.")
    for key in ("delivery_address", "delivery_terms", "payment_terms", "expected_delivery", "notes", "freight"):
        setattr(version, key, values[key])
    kept = []
    for wanted in sorted(values["lines"], key=lambda line: line["line_no"]):
        line = old[wanted["line_no"]]
        kept.append(PurchaseOrderLine(
            tenant_id=context.tenant_id, version_id=version.id,
            **{k: getattr(line, k) for k in ("line_no", "rfq_line_no", "description", "specification", "unit_code")},
            **{k: wanted[k] for k in ("quantity", "unit_price", "discount_pct", "tax_rate")},
        ))
    _recalculate(version, kept)
    version.edit_version += 1
    context.db.execute(delete(PurchaseOrderLine).where(
        PurchaseOrderLine.tenant_id == context.tenant_id, PurchaseOrderLine.version_id == version.id))
    context.db.add_all(kept)
    _audit(context, "order.changed", order, version=version.version_no)
    context.db.commit()
    return view(context, order.id)


def policy(context: TenantContext) -> ApprovalPolicy:
    return approvals._policy(context, OBJECT, DEFAULT_STEPS)


def read_policy(context: TenantContext) -> dict:
    step = policy(context).steps[0]
    context.db.commit()
    return {key: step[key] for key in POLICY_DEFAULT}


def replace_policy(context: TenantContext, values: dict) -> dict:
    current_policy = policy(context)
    before = {key: current_policy.steps[0][key] for key in POLICY_DEFAULT}
    current_policy.active = False
    context.db.add(ApprovalPolicy(tenant_id=context.tenant_id, object_type=OBJECT, version=current_policy.version + 1,
                                  steps=[{**current_policy.steps[0], **values}]))
    context.db.add(AuditLog(tenant_id=context.tenant_id, user_id=context.user_id, action="order_policy.changed",
                            detail={"before": before, "after": values}))
    context.db.commit()
    return values


def _number(value) -> str:
    return f"{value.normalize():f}"


def differences(context: TenantContext, order: PurchaseOrder) -> list[str]:
    """What the current version says that the approved award and its quote did not, in words."""
    version = current(context, order)
    awarded = context.db.scalars(
        select(SupplierAwardLine).where(
            SupplierAwardLine.tenant_id == context.tenant_id, SupplierAwardLine.award_id == order.award_id,
            SupplierAwardLine.supplier_id == order.supplier_id,
        ).order_by(SupplierAwardLine.rfq_line_no)
    ).all()
    quote = context.db.scalar(select(SupplierQuoteVersion).where(
        SupplierQuoteVersion.tenant_id == context.tenant_id, SupplierQuoteVersion.id == awarded[0].version_id))
    rfq = context.db.scalar(select(Rfq).where(Rfq.tenant_id == context.tenant_id, Rfq.id == order.rfq_id))
    ordered = {line.rfq_line_no: line for line in lines_of(context, version.id)}
    found = []
    if quote.valid_until < comparison.today():
        found.append(f"The quoted prices were valid until {quote.valid_until:%d %b %Y}.")
    for number, agreed in enumerate(awarded, start=1):
        line = ordered.get(agreed.rfq_line_no)
        if line is None:
            found.append(f"Line {number} of the award was left out.")
            continue
        for key, name in (("quantity", "quantity"), ("unit_price", "unit price"), ("discount_pct", "discount"), ("tax_rate", "tax")):
            if getattr(line, key) != getattr(agreed, key):
                found.append(f"Line {line.line_no}: {name} changed from {_number(getattr(agreed, key))} to {_number(getattr(line, key))}.")
    if version.freight != quote.freight:
        found.append(f"Freight changed from {money(quote.freight)} to {money(version.freight)}.")
    for name, agreed, now in (("Payment terms", quote.payment_terms or rfq.payment_terms, version.payment_terms),
                              ("Delivery terms", rfq.delivery_terms, version.delivery_terms)):
        if (agreed or "") != (now or ""):
            found.append(f"{name} changed.")
    return found


def _draft_status(order: PurchaseOrder) -> str:
    return "revision_pending" if order.sent_version else "draft"


def submit(context: TenantContext, order_id: uuid.UUID) -> dict:
    order, version = draft(context, order_id)
    if not version.delivery_address.strip():
        raise rfqs.Invalid("Add a delivery address. You can set your organization's address in Settings.")
    active = policy(context)
    changed = differences(context, order)
    version.submitted_by, version.submitted_at = context.user_id, context.db.scalar(select(func.now()))
    if not changed and not active.steps[0]["approve_every_order"]:
        version.status = order.status = "approved"
        _audit(context, "order.approved", order, version=version.version_no, by="matches_award")
        context.db.commit()
        return view(context, order.id)
    limit = awards.policy(context).steps[0]["high_value_threshold"]
    # An award that was high value for its item categories stays so: changing its order must not lower who decides.
    awarded_at = context.db.scalar(select(SupplierAward.required_permission).where(
        SupplierAward.tenant_id == context.tenant_id, SupplierAward.id == order.award_id))
    permission = awards.APPROVE_HIGH if version.total > Decimal(limit) or awarded_at == awards.APPROVE_HIGH else APPROVE
    others = context.db.scalar(
        select(func.count()).select_from(TenantUser).where(
            TenantUser.tenant_id == context.tenant_id, TenantUser.user_id != context.user_id,
            TenantUser.roles.overlap(roles_granting(permission, "approvals.read")),
        )
    )
    if not others:
        context.db.rollback()
        raise approvals.NoApprover
    version.status = order.status = "approval_pending"
    instance = ApprovalInstance(id=uuid.uuid4(), tenant_id=context.tenant_id, object_type=OBJECT, object_id=version.id,
                                policy_id=active.id, policy_version=active.version)
    context.db.add(instance)
    context.db.flush()
    context.db.add(ApprovalTask(tenant_id=context.tenant_id, instance_id=instance.id, step_no=1, assignee_permission=permission))
    _audit(context, "order.submitted", order, version=version.version_no, differences=len(changed))
    context.db.commit()
    return view(context, order.id)


def decide(context: TenantContext, task: ApprovalTask, instance: ApprovalInstance, action: str, reason: str | None) -> list[dict]:
    """The caller holds the task row."""
    version = context.db.scalar(select(PurchaseOrderVersion).where(
        PurchaseOrderVersion.tenant_id == context.tenant_id, PurchaseOrderVersion.id == instance.object_id))
    order = find(context, version.order_id, lock=True)
    context.db.refresh(version)
    if version.submitted_by == context.user_id or task.assignee_permission not in context.permissions:
        raise approvals.Forbidden
    if task.status != "pending" or version.status != "approval_pending" or order.status != "approval_pending":
        raise approvals.WrongState
    if action != "approve" and reason is None:
        raise approvals.ReasonRequired
    outcome = approvals.OUTCOMES[action][0]
    now = context.db.scalar(select(func.now()))
    task.status, task.decided_by, task.decided_at, task.reason = outcome, context.user_id, now, reason
    instance.status, instance.decided_at = outcome, now
    if action == "approve":
        version.status = order.status = "approved"
    else:
        version.status, order.status = "draft", _draft_status(order)
    _audit(context, f"order.{outcome}", order, version=version.version_no, reason=reason)
    context.db.commit()
    return []


def inbox(context: TenantContext) -> list[dict]:
    """Orders waiting for this person, never ones they sent for approval."""
    rows = context.db.execute(
        select(ApprovalTask, PurchaseOrderVersion, PurchaseOrder, Supplier.name)
        .join(ApprovalInstance, ApprovalInstance.id == ApprovalTask.instance_id)
        .join(PurchaseOrderVersion, PurchaseOrderVersion.id == ApprovalInstance.object_id)
        .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderVersion.order_id)
        .join(Supplier, Supplier.id == PurchaseOrder.supplier_id)
        .where(
            ApprovalTask.tenant_id == context.tenant_id, ApprovalTask.status == "pending",
            ApprovalInstance.object_type == OBJECT, ApprovalTask.assignee_permission.in_(sorted(context.permissions)),
            PurchaseOrderVersion.submitted_by != context.user_id,
        )
        .order_by(ApprovalTask.created_at)
    ).all()
    return [
        {
            "task_id": task.id, "step_no": task.step_no, "object_type": OBJECT, "object_id": version.id, "order_id": order.id,
            "rfq_id": order.rfq_id, "number": order.number, "title": name, "requester_id": version.submitted_by,
            "total_estimate": f"{version.total:.2f}", "submitted_at": version.submitted_at,
            "differences": differences(context, order),
        }
        for task, version, order, name in rows
    ]


def _email_problem(context: TenantContext, order: PurchaseOrder) -> bool:
    """Whether the last notice about this order could not be delivered."""
    latest = context.db.scalar(
        select(AuditLog.action)
        .where(AuditLog.tenant_id == context.tenant_id, AuditLog.action.in_((po_mail.SENT, po_mail.FAILED)),
               AuditLog.detail["id"].astext == str(order.id))
        .order_by(AuditLog.created_at.desc()).limit(1)
    )
    return latest == po_mail.FAILED


def delivery_for(context: TenantContext, order: PurchaseOrder) -> dict:
    """Where a notice about this order goes: the contact who was invited to quote."""
    to = context.db.scalar(select(RfqInvitation.contact_email).where(
        RfqInvitation.tenant_id == context.tenant_id, RfqInvitation.rfq_id == order.rfq_id,
        RfqInvitation.supplier_id == order.supplier_id))
    return {"order_id": order.id, "number": order.number, "supplier_id": order.supplier_id, "to": to}


def _document(context: TenantContext, order: PurchaseOrder, version: PurchaseOrderVersion, supplier: Supplier) -> dict:
    tenant = context.db.get(Tenant, context.tenant_id)
    return {
        "number": order.number, "date": org_settings.local_today(context.db, context.tenant_id),
        "buyer": {"name": tenant.name, "address": tenant.address, "gstin": tenant.gstin},
        "supplier": {"name": supplier.name, "address": supplier.address, "gstin": supplier.gstin},
        **{c.name: getattr(version, c.name) for c in PurchaseOrderVersion.__table__.columns},
        "lines": [{c.name: getattr(line, c.name) for c in PurchaseOrderLine.__table__.columns} for line in lines_of(context, version.id)],
    }


def send(context: TenantContext, storage: Storage, order_id: uuid.UUID) -> tuple[dict, dict]:
    """Freeze the approved version as a stored PDF. Returns the order and the notice to send."""
    stored: list[str] = []
    try:
        return _send(context, storage, order_id, stored)
    except BaseException:
        context.db.rollback()
        files.discard(storage, context.tenant_id, stored)  # nothing points at this object any more
        raise


def _send(context: TenantContext, storage: Storage, order_id: uuid.UUID, stored: list) -> tuple[dict, dict]:
    order = find(context, order_id, lock=True)
    version = current(context, order)
    if order.status != "approved" or version.status != "approved":
        raise rfqs.WrongState
    supplier = context.db.scalar(select(Supplier).where(Supplier.tenant_id == context.tenant_id, Supplier.id == order.supplier_id))
    if supplier.status != "active":
        raise rfqs.Invalid("This supplier is not active, so the order cannot be sent.")
    now = context.db.scalar(select(func.now()))
    key = storage.put(context.tenant_id, version.id, po_pdf.build(_document(context, order, version, supplier)), "application/pdf", "pdf", now)
    stored.append(key)
    if order.sent_version:
        current(context, order, order.sent_version).status = "superseded"
        context.db.flush()
    version.status, version.sent_at, version.pdf_storage_key = "sent", now, key
    order.status, order.sent_version, order.acknowledged_version = "sent", version.version_no, None
    order.reminded_at = order.overdue_alerted_at = None
    refresh_receipt_status(context, order)
    delivery = delivery_for(context, order)
    _audit(context, "order.sent", order, version=version.version_no)
    context.db.commit()
    return view(context, order.id), delivery


def pdf_url(context: TenantContext, storage: Storage, order_id: uuid.UUID, version_no: int | None) -> str:
    order = find(context, order_id)
    version = current(context, order, version_no or order.sent_version or order.current_version)
    if version is None or not version.pdf_storage_key:
        raise Missing
    return storage.signed_url(context.tenant_id, version.pdf_storage_key)


def _responses(context: TenantContext, order: PurchaseOrder) -> list[dict]:
    rows = context.db.execute(
        select(PoAcknowledgement, SupplierUser.full_name)
        .outerjoin(SupplierUser, SupplierUser.id == PoAcknowledgement.supplier_user_id)
        .where(PoAcknowledgement.tenant_id == context.tenant_id, PoAcknowledgement.order_id == order.id)
        .order_by(PoAcknowledgement.created_at.desc())
    )
    return [{**{c.name: getattr(a, c.name) for c in PoAcknowledgement.__table__.columns}, "answered_by": name} for a, name in rows]


REVISABLE = ("sent", "acknowledged", "change_requested", "rejected_by_supplier")
ENDED = ("cancelled", "closed")
ANSWERED = {"accepted": "acknowledged", "rejected": "rejected_by_supplier", "change_requested": "change_requested"}


def _approvals(context: TenantContext, version_id: uuid.UUID) -> list[dict]:
    rows = context.db.scalars(
        select(ApprovalTask).join(ApprovalInstance, ApprovalInstance.id == ApprovalTask.instance_id)
        .where(ApprovalTask.tenant_id == context.tenant_id, ApprovalInstance.object_type == OBJECT,
               ApprovalInstance.object_id == version_id)
        .order_by(ApprovalTask.created_at)
    )
    return [{"status": t.status, "decided_by": t.decided_by, "decided_at": t.decided_at, "reason": t.reason} for t in rows]


def _closed_reason(context: TenantContext, order: PurchaseOrder) -> str | None:
    if order.status not in ENDED:
        return None
    return context.db.scalar(
        select(AuditLog.detail["reason"].astext).where(
            AuditLog.tenant_id == context.tenant_id, AuditLog.action == f"order.{order.status}",
            AuditLog.detail["id"].astext == str(order.id)).limit(1)
    )


def _may(context: TenantContext, order: PurchaseOrder) -> None:
    """Ending an order nobody outside has seen is purchasing work; ending a sent one is an approver's."""
    if ("purchase_orders.approve" if order.sent_version else "purchase_orders.manage") not in context.permissions:
        raise approvals.Forbidden


def revise(context: TenantContext, order_id: uuid.UUID, reason: str) -> dict:
    order = find(context, order_id, lock=True)
    if order.status not in REVISABLE:
        raise rfqs.WrongState
    sent = current(context, order, order.sent_version)
    number = 1 + context.db.scalar(select(func.max(PurchaseOrderVersion.version_no)).where(
        PurchaseOrderVersion.tenant_id == context.tenant_id, PurchaseOrderVersion.order_id == order.id))
    keys = ("delivery_address", "delivery_terms", "payment_terms", "expected_delivery", "notes", "freight",
            "net_total", "tax_total", "total")
    version = PurchaseOrderVersion(id=uuid.uuid4(), tenant_id=context.tenant_id, order_id=order.id, version_no=number,
                                   change_reason=reason, **{k: getattr(sent, k) for k in keys})
    context.db.add(version)
    context.db.flush()
    kept = [c.name for c in PurchaseOrderLine.__table__.columns if c.name not in ("id", "version_id")]
    context.db.add_all(PurchaseOrderLine(version_id=version.id, **{k: getattr(line, k) for k in kept})
                       for line in lines_of(context, sent.id))
    order.status, order.current_version = "revision_pending", number
    _audit(context, "order.revision_started", order, version=number, reason=reason)
    context.db.commit()
    return view(context, order.id)


def discard_revision(context: TenantContext, order_id: uuid.UUID) -> dict:
    """Drop a revision that has not been sent. The order stands where the supplier's answer left it."""
    order = find(context, order_id, lock=True)
    if not order.sent_version or order.current_version == order.sent_version or order.status not in ("revision_pending", "approved"):
        raise rfqs.WrongState
    current(context, order).status = "discarded"
    answered = context.db.scalar(select(PoAcknowledgement.decision).where(
        PoAcknowledgement.tenant_id == context.tenant_id, PoAcknowledgement.order_id == order.id,
        PoAcknowledgement.version_no == order.sent_version))
    _audit(context, "order.revision_discarded", order, version=order.current_version)
    order.status, order.current_version = ANSWERED.get(answered, "sent"), order.sent_version
    context.db.commit()
    return view(context, order.id)


def _waiting(context: TenantContext, order_id: uuid.UUID):
    """The order's pending approval tasks, locked. Deciding locks the task before the order, so this is taken first."""
    return context.db.execute(
        select(ApprovalTask, ApprovalInstance)
        .join(ApprovalInstance, ApprovalInstance.id == ApprovalTask.instance_id)
        .join(PurchaseOrderVersion, PurchaseOrderVersion.id == ApprovalInstance.object_id)
        .where(ApprovalTask.tenant_id == context.tenant_id, ApprovalTask.status == "pending",
               ApprovalInstance.object_type == OBJECT, PurchaseOrderVersion.order_id == order_id)
        .with_for_update(of=ApprovalTask)
    ).all()


def cancel(context: TenantContext, order_id: uuid.UUID, reason: str) -> tuple[dict, dict | None]:
    """Returns the order and, when the supplier had it, the notice to send."""
    _waiting(context, order_id)
    order = find(context, order_id, lock=True)
    _may(context, order)
    if order.status in ENDED:
        raise rfqs.WrongState
    if order.receipt_status != "none":
        raise GoodsReceived
    now = context.db.scalar(select(func.now()))
    for task, instance in _waiting(context, order_id):
        task.status, task.decided_by, task.decided_at, task.reason = "returned", context.user_id, now, "The order was cancelled."
        instance.status, instance.decided_at = "returned", now
    delivery = delivery_for(context, order) if order.sent_version else None
    order.status = "cancelled"
    _rematch(context, order)
    _audit(context, "order.cancelled", order, reason=reason)
    context.db.commit()
    return view(context, order.id), delivery


def close(context: TenantContext, order_id: uuid.UUID, reason: str) -> dict:
    order = find(context, order_id, lock=True)
    _may(context, order)
    # With goods in, cancelling is not possible, so a revision nobody has accepted must not leave the order stuck.
    if order.status != "acknowledged" and not (order.receipt_status != "none" and order.status in REVISABLE):
        raise rfqs.WrongState
    order.status = "closed"
    _rematch(context, order)
    _audit(context, "order.closed", order, reason=reason)
    context.db.commit()
    return view(context, order.id)
