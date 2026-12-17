"""Requests for quotation: made from an approved requisition, sent to chosen suppliers."""
import uuid

from sqlalchemy import delete, func, select, text

from app.api.deps import TenantContext
from app.core.db import SessionLocal, set_context
from app.models.tables import (
    AuditLog,
    Requisition,
    Rfq,
    RfqEvent,
    RfqInvitation,
    RfqLine,
    Supplier,
    SupplierContact,
    Tenant,
    Unit,
)
from app.services import requisitions
from app.services import settings as org_settings
from app.services.masters import Missing, _save


class WrongState(Exception):
    pass


class Stale(Exception):
    pass


class Invalid(Exception):
    def __init__(self, message: str):
        self.message = message


HEADER = ("title", "specification", "delivery_terms", "payment_terms", "deadline")


def _audit(context: TenantContext, action: str, rfq: Rfq, **detail) -> None:
    context.db.add(
        AuditLog(
            tenant_id=context.tenant_id,
            user_id=context.user_id,
            action=action,
            detail={"id": str(rfq.id), "number": rfq.number, **detail},
        )
    )


def _event(context: TenantContext, rfq_id: uuid.UUID, kind: str, invitation_id: uuid.UUID | None = None, **detail) -> None:
    context.db.add(RfqEvent(tenant_id=context.tenant_id, rfq_id=rfq_id, invitation_id=invitation_id, kind=kind, detail=detail))


def find(context: TenantContext, rfq_id: uuid.UUID, lock: bool = False) -> Rfq:
    query = select(Rfq).where(Rfq.tenant_id == context.tenant_id, Rfq.id == rfq_id)
    found = context.db.scalar(query.with_for_update() if lock else query)
    if found is None:
        raise Missing
    return found


def _lines(context: TenantContext, rfq_id: uuid.UUID) -> list[RfqLine]:
    return list(context.db.scalars(select(RfqLine).where(RfqLine.tenant_id == context.tenant_id, RfqLine.rfq_id == rfq_id).order_by(RfqLine.line_no)))


def _invitations(context: TenantContext, rfq_id: uuid.UUID) -> list[tuple[RfqInvitation, str]]:
    return list(
        context.db.execute(
            select(RfqInvitation, Supplier.name)
            .join(Supplier, (Supplier.tenant_id == RfqInvitation.tenant_id) & (Supplier.id == RfqInvitation.supplier_id))
            .where(RfqInvitation.tenant_id == context.tenant_id, RfqInvitation.rfq_id == rfq_id)
            .order_by(Supplier.name)
        ).all()
    )


def view(context: TenantContext, rfq: Rfq) -> dict:
    data = {c.name: getattr(rfq, c.name) for c in Rfq.__table__.columns}
    invitations = [
        {**{c.name: getattr(i, c.name) for c in RfqInvitation.__table__.columns}, "supplier_name": name}
        for i, name in _invitations(context, rfq.id)
    ]
    return {**data, "lines": _lines(context, rfq.id), "invitations": invitations}


def list_all(context: TenantContext, status: str | None = None) -> list[dict]:
    query = select(Rfq).where(Rfq.tenant_id == context.tenant_id)
    if status:
        query = query.where(Rfq.status == status)
    return [view(context, r) for r in context.db.scalars(query.order_by(Rfq.created_at.desc()))]


def get(context: TenantContext, rfq_id: uuid.UUID) -> dict:
    return view(context, find(context, rfq_id))


def create_from_requisition(context: TenantContext, requisition_id: uuid.UUID, values: dict) -> dict:
    requisition = requisitions.find(context, requisition_id)
    if requisition.status != "approved":
        raise Invalid("Only an approved requisition can be sent out for quotation.")
    source = requisitions._lines(context, requisition_id)
    wanted = values.get("line_nos")
    if wanted is not None:
        by_number = {l.line_no: l for l in source}
        if not wanted or any(n not in by_number for n in wanted):
            raise Invalid("Choose at least one line, and only lines of this requisition.")
        source = [by_number[n] for n in sorted(set(wanted))]
    rfq = Rfq(
        tenant_id=context.tenant_id,
        requisition_id=requisition_id,
        created_by=context.user_id,
        **{k: values.get(k) for k in HEADER},
    )
    context.db.add(rfq)
    _save(context)
    codes = {u.id: u.code for u in context.db.scalars(select(Unit).where(Unit.tenant_id == context.tenant_id))}
    # Copied, so later changes to the requisition cannot change what suppliers were asked.
    for number, line in enumerate(source, start=1):
        context.db.add(
            RfqLine(
                tenant_id=context.tenant_id,
                rfq_id=rfq.id,
                line_no=number,
                source_line_no=line.line_no,
                item_id=line.item_id,
                description=line.description,
                quantity=line.quantity,
                unit_id=line.unit_id,
                unit_code=codes.get(line.unit_id),
                specification=line.specification,
            )
        )
    _save(context)
    _event(context, rfq.id, "created", lines=len(source))
    _audit(context, "rfq.created", rfq, requisition_id=str(requisition_id))
    context.db.commit()
    return view(context, rfq)


def _draft(context: TenantContext, rfq_id: uuid.UUID) -> Rfq:
    rfq = find(context, rfq_id, lock=True)
    if rfq.status != "draft":
        raise WrongState
    return rfq


def update(context: TenantContext, rfq_id: uuid.UUID, values: dict) -> dict:
    rfq = _draft(context, rfq_id)
    if values["version"] != rfq.version:
        raise Stale
    for key in HEADER:
        setattr(rfq, key, values.get(key))
    rfq.version += 1
    _audit(context, "rfq.updated", rfq, version=rfq.version)
    context.db.commit()
    return view(context, rfq)


def set_invitations(context: TenantContext, rfq_id: uuid.UUID, entries: list[dict]) -> dict:
    rfq = _draft(context, rfq_id)
    ids = [e["supplier_id"] for e in entries]
    if len(set(ids)) != len(ids):
        raise Invalid("A supplier can be invited once.")
    suppliers = {
        s.id: s
        for s in context.db.scalars(select(Supplier).where(Supplier.tenant_id == context.tenant_id, Supplier.id.in_(ids)))
    }
    chosen = []
    for entry in entries:
        supplier = suppliers.get(entry["supplier_id"])
        if supplier is None:
            raise Invalid("A supplier is not in this organization.")
        if supplier.status != "active":
            raise Invalid(f"{supplier.name} is not an active supplier.")
        contact = context.db.scalar(
            select(SupplierContact).where(
                SupplierContact.tenant_id == context.tenant_id,
                SupplierContact.id == entry["contact_id"],
                SupplierContact.supplier_id == supplier.id,
            )
        )
        if contact is None:
            raise Invalid(f"The contact chosen for {supplier.name} does not belong to it.")
        if not contact.email:
            raise Invalid(f"The contact chosen for {supplier.name} has no email address.")
        chosen.append((supplier, contact))
    existing = {i.supplier_id: i for i, _ in _invitations(context, rfq_id)}
    keep = {s.id for s, _ in chosen}
    gone = [i.id for sid, i in existing.items() if sid not in keep]
    if gone:
        context.db.execute(delete(RfqInvitation).where(RfqInvitation.tenant_id == context.tenant_id, RfqInvitation.id.in_(gone)))
    for supplier, contact in chosen:
        if supplier.id in existing:
            existing[supplier.id].contact_id, existing[supplier.id].contact_email = contact.id, contact.email
        else:
            context.db.add(
                RfqInvitation(
                    tenant_id=context.tenant_id, rfq_id=rfq_id, supplier_id=supplier.id, contact_id=contact.id, contact_email=contact.email
                )
            )
    _save(context)
    _audit(context, "rfq.invitations_set", rfq, suppliers=len(chosen))
    context.db.commit()
    return view(context, rfq)


def publish(context: TenantContext, rfq_id: uuid.UUID) -> tuple[dict, list[dict]]:
    """Open the RFQ to its invited suppliers. Returns the RFQ and the emails to send once this is committed."""
    rfq = _draft(context, rfq_id)
    if not _lines(context, rfq_id):
        raise Invalid("The RFQ has no lines.")
    pairs = _invitations(context, rfq_id)
    if not pairs:
        raise Invalid("Invite at least one supplier first.")
    now = context.db.scalar(select(func.now()))
    if rfq.deadline is None or rfq.deadline <= now:
        raise Invalid("Set a deadline in the future first.")
    requisition = context.db.scalar(
        select(Requisition).where(Requisition.tenant_id == context.tenant_id, Requisition.id == rfq.requisition_id)
    )
    if requisition is None or requisition.status != "approved":
        raise Invalid("The requisition is no longer approved.")
    for invitation, name in pairs:
        supplier = context.db.scalar(select(Supplier).where(Supplier.tenant_id == context.tenant_id, Supplier.id == invitation.supplier_id))
        if supplier.status != "active":
            raise Invalid(f"{name} is no longer an active supplier.")
        contact = context.db.scalar(
            select(SupplierContact).where(SupplierContact.tenant_id == context.tenant_id, SupplierContact.id == invitation.contact_id)
        ) if invitation.contact_id else None
        if contact is not None:
            if not contact.email:
                raise Invalid(f"The contact chosen for {name} has no email address.")
            invitation.contact_email = contact.email
    rfq.number = org_settings.next_number(context.db, context.tenant_id, "rfq")
    rfq.status, rfq.published_at = "published", now
    buyer = context.db.get(Tenant, context.tenant_id).name
    deliveries = []
    for invitation, name in pairs:
        invitation.invited_at = now
        _event(context, rfq_id, "invited", invitation.id)
        deliveries.append(
            {
                "invitation_id": invitation.id,
                "supplier_id": invitation.supplier_id,
                "supplier_name": name,
                "to": invitation.contact_email,
                "rfq_id": rfq.id,
                "rfq_number": rfq.number,
                "title": rfq.title,
                "deadline": rfq.deadline,
                "buyer": buyer,
            }
        )
    _event(context, rfq_id, "published", suppliers=len(pairs))
    _audit(context, "rfq.published", rfq, suppliers=len(pairs))
    context.db.commit()
    return view(context, rfq), deliveries


def close(context: TenantContext, rfq_id: uuid.UUID) -> dict:
    rfq = find(context, rfq_id, lock=True)
    if rfq.status != "published":
        raise WrongState
    rfq.status, rfq.closed_at = "closed", context.db.scalar(select(func.now()))
    _event(context, rfq_id, "closed", by="user")
    _audit(context, "rfq.closed", rfq)
    context.db.commit()
    return view(context, rfq)


def cancel(context: TenantContext, rfq_id: uuid.UUID) -> dict:
    rfq = find(context, rfq_id, lock=True)
    if rfq.status not in ("draft", "published"):
        raise WrongState
    rfq.status = "cancelled"
    _event(context, rfq_id, "cancelled")
    _audit(context, "rfq.cancelled", rfq)
    context.db.commit()
    return view(context, rfq)


def events(context: TenantContext, rfq_id: uuid.UUID) -> list[RfqEvent]:
    find(context, rfq_id)
    return list(
        context.db.scalars(
            select(RfqEvent).where(RfqEvent.tenant_id == context.tenant_id, RfqEvent.rfq_id == rfq_id).order_by(RfqEvent.created_at, RfqEvent.id)
        )
    )


def close_expired() -> int:
    """Close every published RFQ whose deadline has passed, in every organization. Returns how many."""
    with SessionLocal() as db:
        expired = db.execute(text("select tenant_id, rfq_id from rfq_expired()")).all()
    closed = 0
    for tenant_id, rfq_id in expired:
        with SessionLocal() as db:
            set_context(db, tenant_id=tenant_id)
            rfq = db.scalar(select(Rfq).where(Rfq.tenant_id == tenant_id, Rfq.id == rfq_id).with_for_update())
            now = db.scalar(select(func.now()))
            # Re-checked under the lock: someone may have closed or cancelled it meanwhile.
            if rfq is None or rfq.status != "published" or rfq.deadline > now:
                continue
            rfq.status, rfq.closed_at = "closed", now
            db.add(RfqEvent(tenant_id=tenant_id, rfq_id=rfq_id, kind="closed", detail={"by": "deadline"}))
            db.add(AuditLog(tenant_id=tenant_id, user_id=None, action="rfq.closed", detail={"id": str(rfq_id), "number": rfq.number, "by": "deadline"}))
            db.commit()
            closed += 1
    return closed
