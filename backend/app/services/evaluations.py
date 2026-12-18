"""Judging the quotes of a closed RFQ. Starting an evaluation pins each supplier's latest submitted version, and from
then on no supplier can add or change anything, until the buyer reopens it."""
import uuid

from sqlalchemy import func, select, update

from app.api.deps import TenantContext
from app.models.tables import QuoteEvaluation, RfqInvitation, SupplierQuote, SupplierQuoteVersion
from app.services import rfqs

# The states in which the buyer may see quotes: the request has closed.
OPENED = ("closed", "evaluation", "awarded")


def latest_submitted(context: TenantContext, rfq_id: uuid.UUID) -> dict[uuid.UUID, uuid.UUID]:
    """supplier_id -> the id of its latest submitted version."""
    rows = context.db.execute(
        select(SupplierQuote.supplier_id, SupplierQuoteVersion.id)
        .join(SupplierQuoteVersion, (SupplierQuoteVersion.tenant_id == SupplierQuote.tenant_id) & (SupplierQuoteVersion.quote_id == SupplierQuote.id))
        .where(SupplierQuote.tenant_id == context.tenant_id, SupplierQuote.rfq_id == rfq_id, SupplierQuoteVersion.status == "submitted")
        .order_by(SupplierQuoteVersion.version_no)
    )
    return {supplier: version for supplier, version in rows}


def active(context: TenantContext, rfq_id: uuid.UUID, lock: bool = False) -> QuoteEvaluation | None:
    query = select(QuoteEvaluation).where(
        QuoteEvaluation.tenant_id == context.tenant_id, QuoteEvaluation.rfq_id == rfq_id, QuoteEvaluation.active
    )
    return context.db.scalar(query.with_for_update() if lock else query)


def start(context: TenantContext, rfq_id: uuid.UUID) -> dict:
    # The lock comes first: a submit under a revision grant either finishes before the versions are read, or is refused.
    rfq = rfqs.find(context, rfq_id, lock=True)
    if rfq.status != "closed":
        raise rfqs.WrongState
    ended = context.db.execute(
        update(RfqInvitation)
        .where(RfqInvitation.tenant_id == context.tenant_id, RfqInvitation.rfq_id == rfq_id, RfqInvitation.revision_until > func.now())
        .values(revision_until=None)
    ).rowcount
    versions = latest_submitted(context, rfq_id)
    if not versions:
        context.db.rollback()
        raise rfqs.Invalid("No supplier has submitted a quote, so there is nothing to evaluate.")
    rfq.status = "evaluation"
    context.db.add(
        QuoteEvaluation(
            tenant_id=context.tenant_id, rfq_id=rfq_id, created_by=context.user_id,
            versions={str(supplier): str(version) for supplier, version in versions.items()},
        )
    )
    rfqs._event(context, rfq_id, "evaluation_started", quotes=len(versions), grants_ended=ended)
    rfqs._audit(context, "rfq.evaluation_started", rfq, quotes=len(versions))
    context.db.commit()
    return rfqs.view(context, rfq)


def reopen(context: TenantContext, rfq_id: uuid.UUID, reason: str) -> dict:
    """Back to closed, for example to let a supplier revise. The next evaluation is a new one."""
    rfq = rfqs.find(context, rfq_id, lock=True)
    if rfq.status != "evaluation":
        raise rfqs.WrongState
    evaluation = active(context, rfq_id, lock=True)
    if evaluation is not None:
        evaluation.active = False
    rfq.status = "closed"
    rfqs._event(context, rfq_id, "evaluation_reopened")
    rfqs._audit(context, "rfq.evaluation_reopened", rfq, reason=reason)
    context.db.commit()
    return rfqs.view(context, rfq)
