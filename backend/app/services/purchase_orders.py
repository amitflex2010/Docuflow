"""Purchase orders: one per winning supplier of an approved award, copied from it and never re-derived.
Every path that changes an order locks its row first; creating from an award locks the RFQ row first."""
import uuid
from datetime import timedelta
from types import SimpleNamespace

from sqlalchemy import delete, select

from app.api.deps import TenantContext
from app.models.tables import (
    AuditLog,
    PurchaseOrder,
    PurchaseOrderLine,
    PurchaseOrderVersion,
    Supplier,
    SupplierAward,
    SupplierAwardLine,
    SupplierQuoteLine,
    SupplierQuoteVersion,
    Tenant,
)
from app.services import rfqs
from app.services import settings as org_settings
from app.services.masters import Missing
from app.services.quote_math import line_net, money, totals

PAGE = 50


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
    return {**_item(order, shown, name), "versions": [_version_out(context, v) for v in versions]}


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
