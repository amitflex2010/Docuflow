"""Questions from suppliers and the buyer's answers. An answer goes to the asker, or to every invited supplier without
saying who asked."""
import uuid

from sqlalchemy import func, insert, select

from app.api.deps import TenantContext
from app.models.tables import RfqClarification, RfqInvitation, Supplier
from app.services import quotes, rfqs
from app.services.masters import Missing
from app.services.portal import PortalContext

MAX_QUESTIONS = 20


# ---- buyer ---------------------------------------------------------------------------------------------------------
def buyer_list(context: TenantContext, rfq_id: uuid.UUID) -> list[dict]:
    rfqs.find(context, rfq_id)
    rows = context.db.execute(
        select(RfqClarification, Supplier.name)
        .join(Supplier, (Supplier.tenant_id == RfqClarification.tenant_id) & (Supplier.id == RfqClarification.supplier_id))
        .where(RfqClarification.tenant_id == context.tenant_id, RfqClarification.rfq_id == rfq_id)
        .order_by(RfqClarification.asked_at, RfqClarification.id)
    )
    return [
        {**{c.name: getattr(row, c.name) for c in RfqClarification.__table__.columns}, "supplier_name": name} for row, name in rows
    ]


def answer(context: TenantContext, rfq_id: uuid.UUID, clarification_id: uuid.UUID, text: str, share_with_all: bool) -> tuple[dict, dict]:
    """Record the answer once. Returns the row and the delivery for the notice to the asker, sent after the commit."""
    rfq = rfqs.find(context, rfq_id)
    row = context.db.scalar(
        select(RfqClarification)
        .where(RfqClarification.tenant_id == context.tenant_id, RfqClarification.rfq_id == rfq_id, RfqClarification.id == clarification_id)
        .with_for_update()
    )
    if row is None:
        raise Missing
    if row.answer is not None:
        raise rfqs.WrongState
    answered_at = context.db.scalar(select(func.now()))
    row.answer, row.share_with_all, row.answered_by, row.answered_at = text, share_with_all, context.user_id, answered_at
    invitation = context.db.scalar(
        select(RfqInvitation).where(
            RfqInvitation.tenant_id == context.tenant_id, RfqInvitation.rfq_id == rfq_id, RfqInvitation.supplier_id == row.supplier_id
        )
    )
    rfqs._event(context, rfq_id, "clarification_answered", invitation_id=invitation.id, shared=share_with_all)
    rfqs._audit(context, "rfq.clarification_answered", rfq, clarification_id=str(row.id), shared=share_with_all)
    context.db.commit()
    name = context.db.scalar(select(Supplier.name).where(Supplier.tenant_id == context.tenant_id, Supplier.id == row.supplier_id))
    out = {**{c.name: getattr(row, c.name) for c in RfqClarification.__table__.columns}, "supplier_name": name}
    delivery = {
        "invitation_id": invitation.id,
        "supplier_id": invitation.supplier_id,
        "to": invitation.contact_email,
        "rfq_id": rfq.id,
        "rfq_number": rfq.number,
        "title": rfq.title,
        "deadline": rfq.deadline,
    }
    return out, delivery


# ---- supplier ------------------------------------------------------------------------------------------------------
def _out(context: PortalContext, row) -> dict:
    return {
        "id": row.id,
        "question": row.question,
        "asked_at": row.asked_at,
        "answer": row.answer,
        "answered_at": row.answered_at,
        "mine": row.supplier_id == context.supplier_id,
    }


def supplier_list(context: PortalContext, rfq_id: uuid.UUID) -> list[dict]:
    quotes._rfq(context, rfq_id)
    # Row policy decides what comes back: this supplier's own questions, and answers shared with everyone invited.
    # Named columns only: the supplier role may not read who answered.
    rows = context.db.execute(
        select(
            RfqClarification.id, RfqClarification.supplier_id, RfqClarification.question, RfqClarification.asked_at,
            RfqClarification.answer, RfqClarification.answered_at,
        )
        .where(RfqClarification.tenant_id == context.tenant_id, RfqClarification.rfq_id == rfq_id)
        .order_by(RfqClarification.asked_at, RfqClarification.id)
    )
    return [_out(context, r) for r in rows]


def ask(context: PortalContext, rfq_id: uuid.UUID, question: str) -> dict:
    quotes._require_open(context, rfq_id)
    asked = context.db.scalar(
        select(func.count()).select_from(RfqClarification).where(
            RfqClarification.tenant_id == context.tenant_id, RfqClarification.rfq_id == rfq_id, RfqClarification.supplier_id == context.supplier_id
        )
    )
    if asked >= MAX_QUESTIONS:
        raise quotes.Invalid(f"You can ask at most {MAX_QUESTIONS} questions about one request.")
    new_id = uuid.uuid4()
    context.db.execute(
        insert(RfqClarification).values(id=new_id, tenant_id=context.tenant_id, rfq_id=rfq_id, supplier_id=context.supplier_id, question=question)
    )
    context.db.commit()
    row = next(r for r in supplier_list(context, rfq_id) if r["id"] == new_id)
    return row
